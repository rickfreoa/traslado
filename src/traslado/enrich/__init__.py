# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Módulos próprios da 3.0.0 (E3): enriquecem o v2 de base depois da projeção `--schema 1`.

Ordem: fatos → mobiliário e texto girado → página impressa → notas (com divisão de bloco em fronteira de linha) →
estrutura → tabelas → sinais de qualidade. O `document.md`, a `representation` e a projeção não mudam (a projeção
já foi emitida do v2 de base); `block.text` só muda por divisão em fronteira de linha, sempre como substring exata,
e o `render_map` cobre os mesmos intervalos do Markdown. O v2 enriquecido é validado pelo validador do contrato
(cópia empacotada, idêntica em bytes a scripts/validar_modelo_v2.py), só pelas invariantes, sem `jsonschema`;
violação é erro `internal`.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from ..model import Document
from ..model_v2 import ProjecaoDivergente
from . import fatos, footnotes, furniture, pagination, sinais, structure, tables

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


def enriquecer(v2: dict[str, Any], documento: Document, snapshot: Path | None = None) -> dict[str, Any]:
    """Enriquece `v2` no lugar e o devolve. Não lê nem altera o Markdown."""
    ctx = fatos.coletar(v2, documento, snapshot)
    try:
        furniture.aplicar(ctx)
        pagination.aplicar(ctx)
        footnotes.aplicar(ctx)
        structure.aplicar(ctx)
        tables.aplicar(ctx)
        sinais.aplicar(ctx)
    finally:
        ctx.fechar()
    return v2


def enriquecer_e_validar(v2: dict[str, Any], documento: Document, snapshot: Path | None = None) -> dict[str, Any]:
    enriquecer(v2, documento, snapshot)
    erros = validar(v2)
    if erros:
        codigo, detalhe = erros[0]
        raise ProjecaoDivergente(f"v2 enriquecido viola o contrato: {codigo}: {detalhe}"[:500])
    return v2
