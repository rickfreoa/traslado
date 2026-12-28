# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Modelo de documento v2 sobre o motor `classic` (E2 da 3.0.0) e projeção `--schema 1`.

`para_v2` constrói o `document.json` v2 (contrato `docs/contratos/modelo-v2.schema.json`) a partir do `Document`
do `classic` e do seu `MarkdownLayout`; `para_documento_v1` reconstrói, só do v2, o `Document` que o renderizador,
os chunks e o resumo de avisos consomem. A identidade da projeção é verificada a cada conversão pelo worker
(`projecao-schema1.md`, §4, item 3): divergência, ou bloco renderizado que o render_map não explica, é erro de
integridade (código `internal`).

O v2 desta etapa é anotação mínima: blocos, papéis, geometria e `render_map`; seções, notas, relações e rótulos de
página chegam nas etapas seguintes. O `document.json` v1 continua emitido do `Document` do próprio `classic`.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

from .errors import ConversionError
from .model import Block, Document, Page
from .render import MarkdownLayout

NEUTRAS = ("tesseract", "tessdata")  # caminhos absolutos da máquina: fora de config.options
OPERACIONAIS = ("job_timeout", "ocr_timeout", "ocr_workers", "advanced_timeout", "max_memory_mb", "overwrite")


class ProjecaoDivergente(ConversionError):
    """Erro de integridade do v2 ou da projeção `--schema 1` (código `internal`)."""

    def __init__(self, message: str):
        super().__init__("internal", message)


def _removivel(c: str) -> bool:
    """O que a renderização do `classic` pode tirar da fonte: branco Unicode (str.strip) e hífen discricionário."""
    return c.isspace() or c == "\u00ad"


def _sha(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def config_sha256(options: dict[str, Any]) -> str:
    return _sha(_canon({k: v for k, v in options.items() if k not in NEUTRAS and k not in OPERACIONAIS}))


def block_id(source_sha256: str, config: str, page: int, ordinal: int, bbox: list[float] | None, text: str) -> str:
    """Identificador determinístico: mesma fonte, configuração e resultado (sem promessa entre motores)."""
    caixa = "null" if bbox is None else ",".join(repr(float(x)) for x in bbox)
    base = f"{source_sha256}|{config}|{page}|{ordinal}|{caixa}|{_sha(text.encode('utf-8'))}"
    return "b-" + _sha(base.encode("utf-8"))[:32]


def _papel(block: Block) -> str:
    if block.kind in ("table", "html_table"):
        return "table"
    if block.kind == "image":
        return "figure"
    if getattr(block, "level", None):
        return "heading"
    return {"body": "body", "furniture": "furniture"}.get(getattr(block, "role", None), "unknown")


def _comum(a: str, i: int, b: str, j: int) -> int:
    """Comprimento do maior prefixo comum de a[i:] e b[j:], por comparação de fatias (busca exponencial e binária)."""
    limite = min(len(a) - i, len(b) - j)
    if limite <= 0 or a[i] != b[j]:
        return 0
    lo, k = 1, 2
    while k <= limite and a[i:i + k] == b[j:j + k]:
        lo, k = k, k * 2
    hi = min(k, limite + 1)  # a[i:i+lo] confere; a[i:i+hi] não confere (ou hi = limite + 1)
    while hi - lo > 1:
        meio = (lo + hi) // 2
        if a[i:i + meio] == b[j:j + meio]:
            lo = meio
        else:
            hi = meio
    return lo


def _alinhar(fonte: str, saida: str) -> list[tuple[int, int, int, int]] | None:
    """Corridas literais (fs, fe, ss, se) entre block.text e o trecho renderizado.

    A renderização do `classic` só remove branco Unicode e hífen discricionário da fonte e só insere espaço ASCII;
    devolve None se a saída não for explicável assim. Mesmo resultado do alinhamento guloso caractere a caractere
    (casamento primeiro, depois remoção, depois inserção), com as corridas medidas por fatias."""
    i = j = 0
    corridas: list[list[int]] = []
    while j < len(saida):
        n = _comum(fonte, i, saida, j)
        if n:
            if corridas and corridas[-1][1] == i and corridas[-1][3] == j:
                corridas[-1][1] += n
                corridas[-1][3] += n
            else:
                corridas.append([i, i + n, j, j + n])
            i += n
            j += n
        elif i < len(fonte) and _removivel(fonte[i]):
            i += 1
        elif saida[j] == " ":
            j += 1
        else:
            return None
    if not all(_removivel(c) for c in fonte[i:]):
        return None
    return [tuple(c) for c in corridas]  # type: ignore[misc]


def _intervalos(bid: str, base: int, fonte: str, saida: str) -> list[dict[str, Any]] | None:
    corridas = _alinhar(fonte, saida)
    if corridas is None:
        return None
    out: list[dict[str, Any]] = []
    for fs, fe, ss, se in corridas:
        ant = out[-1] if out else None
        if ant and "\u00ad" in fonte[ant["source_end"]:fs] and ant["char_end"] == base + ss:
            # Junção por hífen discricionário: a remoção fica declarada em `removed` (emenda D2).
            ant["transform"] = "soft_hyphen_join"
            ant.setdefault("removed", []).append({"text_start": ant["source_end"], "text_end": fs})
            ant["source_end"], ant["char_end"] = fe, base + se
        else:
            out.append({"char_start": base + ss, "char_end": base + se, "block_id": bid,
                        "transform": "literal", "source_start": fs, "source_end": fe})
    return out


def para_v2(document: Document, rendered: MarkdownLayout) -> dict[str, Any]:
    """`document.json` v2 do `classic`. Não altera `document` nem `rendered`.

    Lê os atributos por `getattr` com o padrão dos modelos anteriores, para que testes de paridade com revisões
    antigas do `classic` (Document, Page e Block de outra versão) atravessem a mesma camada."""
    md = rendered.markdown
    options = getattr(document, "options", None) or {}
    opts = {k: v for k, v in options.items() if k not in NEUTRAS}
    cfg = config_sha256(options)
    paginas, ids = [], {}
    for page in document.pages:
        geo = getattr(page, "geometry", None) or {}
        blocos = []
        for k, b in enumerate(page.blocks):
            bid = block_id(document.source_sha256, cfg, page.number, k, b.bbox, b.text)
            ids[(page.number, k + 1)] = bid
            nb: dict[str, Any] = {"id": bid, "page": page.number, "ordinal": k, "bbox": b.bbox,
                                  "coord_system": "pdf_points_top_left", "text": b.text, "role": _papel(b),
                                  "level": getattr(b, "level", None), "engine": b.engine, "confidence": getattr(b, "confidence", None),
                                  "rows": (b.rows or []) if b.kind == "table" else b.rows, "warnings": []}
            if getattr(b, "asset", None) is not None:
                nb["asset"] = b.asset
            if (getattr(b, "details", None) or {}).get("run_in_heading"):
                nb["run_in_heading"] = True
            if getattr(b, "line_confidence", None) is not None:
                nb["line_confidence"] = b.line_confidence
            blocos.append(nb)
        qs: dict[str, Any] = {}
        metrics = getattr(page, "metrics", None) or {}
        if "scan_page_image_in_source_pdf" in metrics or "scan_previews_exported" in metrics:
            qs["page_image"] = {"in_source": bool(metrics.get("scan_page_image_in_source_pdf")),
                                "preview_exported": bool(metrics.get("scan_previews_exported"))}
        paginas.append({"index": page.number, "width": geo.get("width"), "height": geo.get("height"),
                        "rotation": geo.get("rotation", 0), "route": page.route,
                        "labels": {"declared": None, "observed": None, "inferred": None, "state": "unknown"},
                        "blocks": blocos, "quality_signals": qs, "warnings": list(page.warnings)})
    por_id = {b["id"]: b for pg in paginas for b in pg["blocks"]}
    rmap: list[dict[str, Any]] = []
    for ref in rendered.refs:
        bid = ids[(ref["page"], ref["block"])]
        b = por_id[bid]
        if ref["kind"] in ("table", "html_table", "image"):
            rmap.append({"char_start": ref["char_start"], "char_end": ref["char_end"], "block_id": bid,
                         "transform": "image_ref" if ref["kind"] == "image" else "table_render",
                         "source_start": 0, "source_end": len(b["text"])})
            continue
        trecho = md[ref["char_start"]:ref["char_end"]]
        intervalos = _intervalos(bid, ref["char_start"], b["text"], trecho)
        if intervalos is None:
            # Renderização não explicável por remoção de branco e hífen discricionário: nenhum intervalo inventado,
            # nenhum bloco omitido do render_map; a conversão falha por integridade.
            raise ProjecaoDivergente("render_map: renderização de bloco de texto não explicável pela fonte")
        rmap.extend(intervalos)
    return {"schema_version": 2, "source_name": document.source_name, "source_sha256": document.source_sha256,
            "converter_version": getattr(document, "converter_version", ""), "status": document.status, "fidelity": "unverified",
            "duration_seconds": max(0.0, float(getattr(document, "duration_seconds", 0) or 0)),
            "config": {"config_sha256": cfg, "options": opts},
            "engines": [{"name": "classic", "version": getattr(document, "converter_version", ""), "role": "layout", "models": []}],
            "representation": {"markdown_file": "document.md", "markdown_sha256": _sha(md.encode("utf-8")),
                               "offset_unit": "unicode_code_points", "interval": "half_open"},
            "pages": paginas, "sections": [], "notes": [], "relations": [], "render_map": rmap,
            "warnings": list(document.warnings)}


def _bloco_v1(b: dict[str, Any]) -> Block:
    papel = b["role"]
    if papel == "table":
        kind = "table" if b.get("rows") is not None else "html_table"
    elif papel == "figure":
        kind = "image"
    else:
        kind = "text"
    role = {"body": "body", "furniture": "furniture"}.get(papel) if kind == "text" else None
    return Block(kind=kind, text=b["text"], bbox=b["bbox"], asset=b.get("asset"), engine=b["engine"],
                 rows=b.get("rows"), confidence=b.get("confidence"), role="body" if papel == "heading" else role,
                 level=b.get("level") if papel == "heading" else None,
                 details={"run_in_heading": True} if b.get("run_in_heading") else {})


def para_documento_v1(v2: dict[str, Any], original: Document) -> Document:
    """`Document` v1 reconstruído do v2, para render, chunks e avisos.

    Conteúdo e opções vêm do v2; do original só as opções neutralizadas fora de config.options (caminhos do OCR) e
    campos que nenhum desses consumidores lê (submotor, duração exata)."""
    def metricas(p: dict[str, Any]) -> dict[str, Any]:
        im = p["quality_signals"].get("page_image")
        return {} if im is None else {"scan_page_image_in_source_pdf": im["in_source"],
                                      "scan_previews_exported": im["preview_exported"]}
    options = {**v2["config"]["options"], **{k: original.options[k] for k in NEUTRAS if k in (original.options or {})}}
    pages = [Page(number=p["index"], route=p["route"],
                  blocks=[_bloco_v1(b) for b in sorted(p["blocks"], key=lambda x: x["ordinal"])],
                  warnings=list(p["warnings"]), metrics=metricas(p)) for p in v2["pages"]]
    return replace(original, source_name=v2["source_name"], source_sha256=v2["source_sha256"], pages=pages,
                   warnings=list(v2["warnings"]), status=v2["status"], converter_version=v2["converter_version"],
                   options=options)
