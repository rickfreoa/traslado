# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Módulos próprios da 3.0.0 (E3): enriquecem o v2 de base depois da projeção `--schema 1`.

Ordem: fatos → mobiliário e texto girado → página impressa → notas (com divisão de bloco em fronteira de linha) →
estrutura → tabelas → sinais de qualidade. O `document.md`, a `representation` e a projeção não mudam (a projeção
já foi emitida do v2 de base); `block.text` só muda por divisão em fronteira de linha, sempre como substring exata,
e o `render_map` cobre os mesmos intervalos do Markdown. O v2 enriquecido é validado pelo validador do contrato
(cópia empacotada, idêntica em bytes a scripts/validar_modelo_v2.py), só pelas invariantes, sem `jsonschema`.

Isolamento (tentativa 2 da E3): o enriquecimento nunca faz falhar uma conversão que a base conclui. Exceção de
qualquer módulo, ou v2 enriquecido que viole o contrato, devolve o v2 de BASE com o aviso de documento
`enrich_failed: <módulo>` (sem trecho de conteúdo) e `status: partial`. Só o v2 de base inválido continua sendo erro `internal`.
"""
from __future__ import annotations

import gc
import importlib.util
import marshal
from pathlib import Path
from typing import Any

from ..model import Document
from ..model_v2 import ProjecaoDivergente
from . import fatos, sinais

_VALIDADOR = Path(__file__).resolve().parent / "contrato" / "scripts" / "validar_modelo_v2.py"
_mod = None


def validador():
    global _mod
    if _mod is None:
        spec = importlib.util.spec_from_file_location("traslado_enrich_validar_modelo_v2", _VALIDADOR)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _mod = mod
    return _mod


def validar(v2: dict[str, Any], estrutura: bool = False) -> list[tuple[str, str]]:
    """Erros do contrato pelas invariantes do validador; com `estrutura`, antes a estrutura (exige `jsonschema`).

    O worker chama sem estrutura, mesmo com `jsonschema` instalado (decisão da coordenação de 14/12/2026): custo e
    comportamento independentes do ambiente. A validação estrutural completa fica nos testes, no CI e em
    `scripts/emitir_v2.py --validar-estrutura`."""
    v = validador()
    if estrutura:
        est = v.estrutura(v2)
        if est is None:
            return [("estrutura_nao_verificada", "jsonschema ausente")]
        if est:
            return est
    try:
        return v.invariantes(v2)
    except (KeyError, TypeError) as exc:
        return [("estrutura_incompleta", repr(exc))]


class FalhaDeEnriquecimento(Exception):
    """Falha isolada do enriquecimento: o módulo (ou "contrato") que falhou, sem conteúdo do documento."""

    def __init__(self, modulo: str):
        super().__init__(modulo)
        self.modulo = modulo


def enriquecer(v2: dict[str, Any], documento: Document, snapshot: Path | None = None) -> dict[str, Any]:
    """Enriquece `v2` no lugar e o devolve. Não lê nem altera o Markdown. Falha de módulo vira FalhaDeEnriquecimento."""
    etapa, ctx = "fatos", None
    try:
        ctx = fatos.coletar(v2, documento, snapshot)
        if ctx.tipo == "pdf":  # módulos de layout só carregam para PDF: fonte de texto não paga a importação
            from . import footnotes, furniture, pagination, structure, tables
            for etapa, modulo in (("pagination", pagination), ("furniture", furniture), ("footnotes", footnotes),
                                  ("structure", structure), ("tables", tables)):
                modulo.aplicar(ctx)
        etapa = "sinais"
        sinais.aplicar(ctx)
    except Exception as exc:
        raise FalhaDeEnriquecimento(etapa) from exc
    finally:
        if ctx is not None:
            ctx.fechar()
    return v2


def enriquecer_e_validar(v2: dict[str, Any], documento: Document, snapshot: Path | None = None,
                         refazer_base=None) -> dict[str, Any]:
    """v2 enriquecido e válido; senão o v2 de base com `enrich_failed`; v2 de base inválido é erro `internal`.

    `refazer_base`, se dado, reconstrói o v2 de base (determinístico) só em caso de falha; sem ele, guarda-se uma
    cópia antes de qualquer mutação."""
    if not modelo_atual(documento, v2):
        # Document de revisão anterior (testes de paridade com o classic antigo): enriquecimento e validação são
        # pulados explicitamente, como na E2; a saída --schema 1 já foi emitida e não depende disso.
        v2["warnings"].append("enrich_skipped_legacy_model")
        return v2
    base = refazer_base if refazer_base is not None else marshal.loads(marshal.dumps(v2))
    # O grafo já existente (Document, v2) sai da varredura do coletor cíclico enquanto os módulos alocam: medido em
    # 2.000 páginas, ~0,6 s a menos. Nada no enriquecimento depende de ciclo coletado.
    gc.freeze()
    try:
        return _enriquecer_isolado(v2, base, documento, snapshot)
    finally:
        gc.unfreeze()


def modelo_atual(documento: Document, v2: dict[str, Any]) -> bool:
    """O Document vem do extrator atual: blocos com o campo `lines` e, em PDF, páginas com geometria registrada."""
    pdf = fatos.tipo_da_fonte(v2.get("source_name", "")) == "pdf"
    for page in getattr(documento, "pages", []):
        if pdf and page.blocks and not hasattr(page, "geometry"):
            return False
        if any(not hasattr(b, "lines") for b in page.blocks):
            return False
    return True


def _enriquecer_isolado(v2, base, documento, snapshot):
    try:
        enriquecer(v2, documento, snapshot)
        try:
            erros = validar(v2)
        except Exception as exc:
            raise FalhaDeEnriquecimento("contrato") from exc
        if erros:
            raise FalhaDeEnriquecimento("contrato")
        return v2
    except FalhaDeEnriquecimento as falha:
        if callable(base):
            try:
                base = base()
            except Exception as exc:
                raise ProjecaoDivergente(f"v2 de base não reconstruído: {type(exc).__name__}") from exc
        base["warnings"].append(f"enrich_failed: {falha.modulo}")
        # O v2 de base que substitui o enriquecido é resultado parcial (enum do contrato: complete | partial); o
        # --schema 1 não lê este v2 e não muda.
        base["status"] = "partial"
        try:
            erros = validar(base)
        except Exception as exc:
            raise ProjecaoDivergente(f"v2 de base viola o contrato: {type(exc).__name__}") from exc
        if erros:
            codigo, detalhe = erros[0]
            raise ProjecaoDivergente(f"v2 de base viola o contrato: {codigo}: {detalhe}"[:500])
        return base
