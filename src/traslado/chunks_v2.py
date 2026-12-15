# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Chunks v2 (E4 da 3.0.0): `chunks-v2.jsonl` do v2 enriquecido e do `document.md` (docs/contratos/chunks-v2.schema.json).

Política de chunking: a do `classic`. Os intervalos são exatamente os dos chunks v1 (mesma função, mesmo tamanho e
sobreposição, mesmo Markdown), de modo que o chunk v1 de índice k e o chunk v2 contíguo de índice k têm o mesmo
intervalo, o mesmo `chunk_id` e o mesmo `text`; a política só muda por promoção na E7. Os campos v1 conservam nome e
significado, com duas adaptações exigidas pelo contrato: `headings` e `headings_in_chunk` trazem só os títulos
(cadeias), e `source_markdown`/`asset_base` apontam para o `document.md` vizinho do arquivo.

Campos v2:
- `context.section_path`: títulos das seções do v2 (`sections[]`) que contêm o início do chunk, da mais externa à
  mais interna; sem seções no v2, lista vazia (os títulos do Markdown continuam em `headings`).
- `printed_pages` = `context.printed_pages`: rótulos das páginas físicas do chunk (`pages`) com `labels.state`
  `confirmed` (`declared`, ou `observed` se `declared` for nulo ou vazio), em ordem de página e sem repetição; inferido
  nunca entra (pré-registro 12.2 e 13.2).
- `footnote_ids` = `context.footnote_ids`: `notes[].id` cujas partes (blocos no `render_map`) ou chamadas (âncora
  `footnote_call` de uma relação `footnote_link`, de qualquer estado) tocam o intervalo do chunk, em ordem de posição.
  Chamada não localizada conta pela extensão do seu bloco.

Capacidades opcionais, desligadas por padrão (`OpcoesChunksV2`):
- `embed_text`: `embed_text` = cabeçalho sintético (caminho de seções unido por " > " e, se houver, "p. " com as
  páginas impressas) + "\\n\\n" + `text`; sem contexto, igual a `text`. Com `embed_sha256` e `embed_synthetic`.
- `compostos`: para cada chunk contíguo que contém o início de uma chamada com `footnote_link` `confirmed` cuja nota
  tem parte fora do chunk, um chunk composto a mais, depois de todos os contíguos: spans = união ordenada e sem
  sobreposição do intervalo do chunk com a extensão de cada parte dessas notas; `text` = trechos unidos por "\\n\\n";
  `chunk_id` sobre os spans; `actual_overlap_chars` 0 e `overlap_adjustment` nulo. Os contíguos não mudam de índice.

Todo chunk sai conferido pelas invariantes do validador do contrato (cópia empacotada, idêntica em bytes a
scripts/validar_chunks_v2.py); divergência é erro de integridade (`internal`), sem arquivo parcial.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any, Iterable

from .model_v2 import ProjecaoDivergente

_VALIDADOR = Path(__file__).resolve().parent / "enrich" / "contrato" / "scripts" / "validar_chunks_v2.py"
_mod = None


@dataclass(frozen=True)
class OpcoesChunksV2:
    """Capacidades opcionais dos chunks v2; ambas desligadas por padrão (adoção decidida na E7)."""
    embed_text: bool = False
    compostos: bool = False

    @classmethod
    def de_pedido(cls, dados: Any) -> "OpcoesChunksV2":
        dados = dados if isinstance(dados, dict) else {}
        return cls(embed_text=dados.get("embed_text") is True, compostos=dados.get("compostos") is True)


def validador():
    global _mod
    if _mod is None:
        spec = importlib.util.spec_from_file_location("traslado_validar_chunks_v2", _VALIDADOR)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _mod = mod
    return _mod


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


class _Intervalos:
    """Intervalos [a, b) com carga, consultados por sobreposição a [s, e) em O(log n + k)."""

    def __init__(self, itens: list[tuple[int, int, Any]]):
        self.itens = sorted(itens, key=lambda x: (x[0], x[1]))
        self.inicios = [a for a, _, _ in self.itens]
        self.alcance, topo = [], -1
        for a, b, _ in self.itens:
            topo = max(topo, b, a + 1)  # largura zero conta como o caractere da posição
            self.alcance.append(topo)

    def tocam(self, s: int, e: int) -> list[tuple[int, int, Any]]:
        primeiro = bisect.bisect_right(self.alcance, s)
        fim = bisect.bisect_left(self.inicios, e)
        return [x for x in self.itens[primeiro:fim] if max(x[1], x[0] + 1) > s]


def _titulo(texto: str) -> str:
    return " ".join(texto.split())


class _Indice:
    """O que os chunks consultam do v2, montado uma vez por documento."""

    def __init__(self, v2: dict[str, Any]):
        self.blocos = {b["id"]: b for p in v2["pages"] for b in p["blocks"]}
        self.entradas: dict[str, list[dict]] = {}
        for ri in v2["render_map"]:
            self.entradas.setdefault(ri["block_id"], []).append(ri)
        self.extensao = {bid: (min(r["char_start"] for r in rs), max(r["char_end"] for r in rs))
                         for bid, rs in self.entradas.items()}
        self.rotulo: dict[int, str] = {}
        for p in v2["pages"]:
            lab = p.get("labels") or {}
            if lab.get("state") == "confirmed":
                valor = lab.get("declared") or lab.get("observed")
                if valor:
                    self.rotulo[p["index"]] = valor
        ancoras = {a["id"]: (b["id"], a) for b in self.blocos.values() for a in b.get("anchors", ())
                   if a.get("kind") == "footnote_call"}
        notas = {n["id"]: n for n in v2.get("notes", [])}
        self.partes: dict[str, list[tuple[int, int]]] = {}
        toques: list[tuple[int, int, str]] = []
        for nid, n in notas.items():
            ext = [self.extensao[x] for x in n["parts"] if x in self.extensao]
            self.partes[nid] = ext
            toques += [(a, b, nid) for a, b in ext]
        chamadas: list[tuple[int, int, tuple[str, bool]]] = []
        for r in v2.get("relations", []):
            if r.get("type") != "footnote_link" or r.get("to_note") not in notas or r.get("from_anchor") not in ancoras:
                continue
            bid, ancora = ancoras[r["from_anchor"]]
            pos = self._posicao(bid, ancora)
            if pos is None:
                continue
            toques.append((pos[0], pos[1], r["to_note"]))
            chamadas.append((pos[0], pos[0], (r["to_note"], r.get("state") == "confirmed")))
        self.notas = _Intervalos(toques)
        self.chamadas = _Intervalos(chamadas)
        self.secoes = self._secoes(v2.get("sections", []))

    def _posicao(self, bid: str, ancora: dict) -> tuple[int, int] | None:
        """Intervalo da chamada no Markdown: linear em intervalo literal; senão o intervalo renderizado inteiro."""
        entradas = self.entradas.get(bid)
        if not entradas:
            return None
        ts, te = ancora.get("text_start"), ancora.get("text_end")
        if ancora.get("located") and isinstance(ts, int) and isinstance(te, int):
            for ri in entradas:
                if ri["source_start"] <= ts < ri["source_end"]:
                    if ri["transform"] == "literal":
                        a = ri["char_start"] + (ts - ri["source_start"])
                        return a, min(ri["char_end"], a + max(te - ts, 0))
                    return ri["char_start"], ri["char_end"]
        return self.extensao[bid]

    def _secoes(self, raiz: list[dict]) -> list[tuple[int, int, str, list]]:
        """Árvore de (início, fim, título, filhas) só com seções medidas (fim > início), sem recursão."""
        saida: list = []
        pilha = [(raiz, saida)]
        while pilha:
            secoes, destino = pilha.pop()
            for s in secoes:
                if s["char_end"] <= s["char_start"]:
                    continue
                titulo = self.blocos.get(s["title_block_id"], {}).get("text", "")
                filhas: list = []
                destino.append((s["char_start"], s["char_end"], _titulo(titulo), filhas))
                pilha.append((s.get("children", []), filhas))
        return saida

    def caminho(self, posicao: int) -> list[str]:
        caminho, nivel = [], self.secoes
        while nivel:
            achada = None
            for s in reversed(nivel):
                if s[0] <= posicao < s[1]:
                    achada = s
                    break
            if achada is None:
                break
            caminho.append(achada[2])
            nivel = achada[3]
        return caminho

    def impressas(self, paginas: Iterable[int]) -> list[str]:
        return list(dict.fromkeys(self.rotulo[p] for p in sorted(paginas) if p in self.rotulo))

    def notas_em(self, spans: list[tuple[int, int]]) -> list[str]:
        achadas = []
        for s, e in spans:
            achadas += [(a, nid) for a, _b, nid in self.notas.tocam(s, e)]
        return list(dict.fromkeys(nid for _, nid in sorted(achadas, key=lambda x: x[0])))


def _contexto(chunk: dict, indice: _Indice, inicio: int, spans: list[tuple[int, int]], opcoes: OpcoesChunksV2) -> None:
    secao = indice.caminho(inicio)
    impressas = indice.impressas(chunk["pages"])
    notas = indice.notas_em(spans)
    chunk["context"] = {"section_path": secao, "printed_pages": impressas, "footnote_ids": notas}
    chunk["printed_pages"] = list(impressas)
    chunk["footnote_ids"] = list(notas)
    if opcoes.embed_text:
        cabecalho = [x for x in (" > ".join(secao), "p. " + ", ".join(impressas) if impressas else "") if x]
        embed = "\n".join(cabecalho) + "\n\n" + chunk["text"] if cabecalho else chunk["text"]
        chunk["embed_text"], chunk["embed_sha256"], chunk["embed_synthetic"] = embed, _sha(embed), True


def _base(c: dict) -> dict[str, Any]:
    return {"schema_version": 2, "source_name": c["source_name"], "source_sha256": c["source_sha256"],
            "markdown_sha256": c["markdown_sha256"], "source_markdown": "document.md", "asset_base": "",
            "offset_unit": c["offset_unit"], "target_size_chars": c["target_size_chars"],
            "requested_overlap_chars": c["requested_overlap_chars"], "headings": [h["title"] for h in c["headings"]],
            "headings_in_chunk": [h["title"] for h in c["headings_in_chunk"]], "document_status": c["document_status"],
            "fidelity": "unverified"}


def _uniao(intervalos: list[tuple[int, int]]) -> list[tuple[int, int]]:
    saida: list[list[int]] = []
    for a, b in sorted(intervalos):
        if saida and a <= saida[-1][1]:
            saida[-1][1] = max(saida[-1][1], b)
        else:
            saida.append([a, b])
    return [(a, b) for a, b in saida]


def gerar(v2: dict[str, Any], markdown: str, v1: Iterable[dict[str, Any]], refs: list[dict[str, Any]],
          opcoes: OpcoesChunksV2 = OpcoesChunksV2()) -> list[dict[str, Any]]:
    """Chunks v2 a partir dos chunks v1 do `classic` (mesmos intervalos), do v2 enriquecido e do Markdown exato."""
    md_sha = _sha(markdown)
    if v2["representation"]["markdown_sha256"] != md_sha:
        raise ProjecaoDivergente("chunks v2: Markdown diverge do v2")
    indice = _Indice(v2)
    contiguos: list[dict] = []
    compostos: list[dict] = []
    por_ref = _Intervalos([(r["char_start"], r["char_end"], r) for r in refs]) if opcoes.compostos else None
    for c in v1:
        s, e = c["char_start"], c["char_end"]
        if c["markdown_sha256"] != md_sha or markdown[s:e] != c["text"]:
            raise ProjecaoDivergente("chunks v2: chunk v1 diverge do Markdown")
        k = {**_base(c), "chunk_id": c["chunk_id"], "index": c["index"], "char_start": s, "char_end": e,
             "char_count": c["char_count"], "actual_overlap_chars": c["actual_overlap_chars"],
             "overlap_adjustment": c["overlap_adjustment"], "pages": list(c["pages"]), "blocks": c["blocks"],
             "warnings": list(c["warnings"]), "text": c["text"], "text_sha256": _sha(c["text"])}
        _contexto(k, indice, s, [(s, e)], opcoes)
        contiguos.append(k)
        if not opcoes.compostos:
            continue
        ligadas = list(dict.fromkeys(nid for a, _b, (nid, confirmada) in indice.chamadas.tocam(s, e)
                                     if confirmada and s <= a < e))
        partes = [p for nid in ligadas for p in indice.partes.get(nid, ()) if not (s <= p[0] and p[1] <= e)]
        if not partes:
            continue
        spans = _uniao([(s, e), *partes])
        if len(spans) < 2:
            continue
        blocos, chaves = [], set()
        for a, b in spans:
            for _ra, _rb, r in por_ref.tocam(a, b):
                if (r["page"], r["block"]) not in chaves:
                    chaves.add((r["page"], r["block"]))
                    blocos.append(dict(r))
        avisos = list(c["warnings"])
        for r in blocos:
            avisos.extend(r.get("warnings", []))
        texto = "\n\n".join(markdown[a:b] for a, b in spans)
        base = ";".join(f"{a}-{b}" for a, b in spans)
        comp = {**_base(c), "chunk_id": _sha(f"{c['source_sha256']}:{md_sha}:spans:{base}"),
                "spans": [{"char_start": a, "char_end": b} for a, b in spans],
                "envelope_char_start": spans[0][0], "envelope_char_end": spans[-1][1],
                "actual_overlap_chars": 0, "overlap_adjustment": None,
                "pages": sorted({r["page"] for r in blocos} | set(c["pages"])), "blocks": blocos,
                "warnings": list(dict.fromkeys(avisos)), "text": texto, "text_sha256": _sha(texto)}
        _contexto(comp, indice, s, spans, opcoes)
        compostos.append(comp)
    todos = contiguos + compostos
    for k, c in enumerate(todos, 1):
        c["index"] = k
        c["total"] = len(todos)
    return todos


def conferir(chunks: list[dict], markdown: str, v2: dict[str, Any]) -> None:
    """Invariantes do contrato (sem `jsonschema`); violação é erro de integridade."""
    try:
        erros = validador().invariantes(chunks, markdown, v2)
    except (KeyError, TypeError) as exc:
        raise ProjecaoDivergente(f"chunks v2: estrutura incompleta: {type(exc).__name__}") from exc
    if erros:
        codigo, detalhe = erros[0]
        raise ProjecaoDivergente(f"chunks v2 violam o contrato: {codigo}: {detalhe}"[:500])


def linhas(chunks: list[dict]) -> bytes:
    return b"".join((json.dumps(c, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
                    for c in chunks)


def emitir(v2: dict[str, Any], markdown: str, documento, rendered, destino: Path, *, size_chars: int,
           overlap_chars: int, opcoes: OpcoesChunksV2 = OpcoesChunksV2(), max_bytes: int | None = None) -> int:
    """Gera, confere e grava `chunks-v2.jsonl` em `destino` (fora do pacote publicado); devolve o número de chunks.

    `documento` e `rendered` são o `Document` projetado e o seu `MarkdownLayout`, os mesmos que alimentam os chunks v1."""
    from .chunks import _advanced_images, _iter_chunks
    imagens = _advanced_images(markdown, rendered.refs)
    v1 = _iter_chunks(documento, markdown, rendered, imagens, size_chars=size_chars, overlap_chars=overlap_chars)
    chunks = gerar(v2, markdown, v1, rendered.refs, opcoes)
    conferir(chunks, markdown, v2)
    dados = linhas(chunks)
    if max_bytes is not None and len(dados) > max_bytes:  # checked before writing: no partial file
        from .errors import ConversionError
        raise ConversionError("resource_limit", "chunks v2 excedem limite de saída")
    Path(destino).write_bytes(dados)
    return len(chunks)
