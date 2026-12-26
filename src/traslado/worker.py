# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
import sys
import time

from .errors import ConversionError, classify, partial_error

from .formats import extract
from .model import Document, Options
from .enrich import enriquecer_e_validar
from .model_v2 import ProjecaoDivergente, para_documento_v1, para_v2
from .render import layout
from .review import review_text
from .safety import is_link, sha256


def _content_layout(document, suffix):
    """Use the detected format for presentation, retaining the source title.

    The renderer uses source_name's suffix to enable PDF/OCR line joining.
    Keep that existing policy for renamed inputs without altering provenance.
    """
    if Path(document.source_name).suffix.lower() == suffix:
        return layout(document)
    name = str(Path(document.source_name).with_suffix(suffix))
    rendered = layout(replace(document, source_name=name))
    old = "# " + name.replace("\n", " ")
    new = "# " + document.source_name.replace("\n", " ")
    delta = len(new) - len(old)
    rendered.markdown = new + rendered.markdown[len(old):]
    for ref in rendered.refs:
        ref["char_start"] += delta
        ref["char_end"] += delta
    rendered.atomic = [(start + delta, end + delta) for start, end in rendered.atomic]
    if rendered.review_notice is not None:
        rendered.review_notice = tuple(offset + delta for offset in rendered.review_notice)
    return rendered


def main() -> int:
    # Tracebacks must also remain UTF-8 under -I with Windows pipes. stdout too: PyMuPDF prints MuPDF
    # diagnostics there from inside C calls, and an encoding error turns into SystemError (internal).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    workspace = Path(request["workspace"])
    options = Options(**request["options"])
    document_options = {key: value for key, value in request["options"].items() if key not in ("legacy", "structure") or value}
    document = Document(request["source_name"], request["sha256"], options=document_options)
    start = time.monotonic()
    try:
        snapshot = Path(request["snapshot"])
        if is_link(snapshot):
            raise ConversionError("io", "Snapshot não corresponde ao hash de origem")
        if snapshot.stat().st_size > options.max_input_bytes:
            raise ConversionError("resource_limit", "Snapshot não corresponde ao hash de origem")
        if sha256(snapshot) != request["sha256"]:
            raise ConversionError("io", "Snapshot não corresponde ao hash de origem")
        document.warnings.extend(request.get("warnings", []))
        extract(snapshot, workspace, options, document)
        if options.advanced_kit:
            if Path(request["snapshot"]).suffix == ".pdf":
                from .advanced import refine
                refine(Path(request["snapshot"]), workspace, options, document)
            else:
                document.warnings.append("advanced_pdf_only")
        if sha256(snapshot) != request["sha256"]:
            raise ConversionError("io", "Snapshot mudou durante a leitura")
        if any(p.warnings for p in document.pages) or document.warnings:
            document.status = "partial"
        document.duration_seconds = time.monotonic() - start
        present = (lambda doc: _content_layout(doc, snapshot.suffix)) if request.get("warnings") else layout
        rendered = present(document)
        # E2 (3.0.0): the classic output passes through the v2 model; --schema 1 is projected from it and
        # must reproduce the classic presentation exactly (projecao-schema1.md, section 4, item 3).
        v2 = para_v2(document, rendered)
        projected = para_documento_v1(v2, document)
        reprojected = present(projected)
        if (reprojected.markdown != rendered.markdown or reprojected.refs != rendered.refs
                or reprojected.atomic != rendered.atomic or reprojected.review_notice != rendered.review_notice
                or review_text(projected) != review_text(document)):
            raise ProjecaoDivergente("Projeção --schema 1 do modelo v2 diverge da saída do motor classic")
        # E3 (3.0.0): own modules enrich the base v2 only after the --schema 1 projection above, which stays derived
        # from the base v2; the enriched v2 must satisfy the contract validator or the conversion fails (internal).
        # Only when the v2 is requested (--schema 2, measurement hooks): --schema 1 never reads the enriched v2, so the
        # default path carries neither its cost nor its failure modes (pre-publication audit, N5).
        if request.get("v2_out") or request.get("chunks_v2_out"):
            v2 = enriquecer_e_validar(v2, document, snapshot, refazer_base=lambda: para_v2(document, rendered))
        data = document.to_dict()
        data["fidelity"] = "unverified"
        data["presentation"] = {"markdown": "document.md", "layout": "document-layout.json",
                                "raw_blocks": "pages[].blocks[]", "policy": "conservative_pdf_ocr_reflow"}
        (workspace / "document.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        markdown = rendered.markdown
        # Canonical LF bytes: chunk hashes/offsets refer to this physical file,
        # never to newline-normalized read_text() content on Windows.
        (workspace / "document.md").write_bytes(markdown.encode("utf-8"))
        mapping = {"schema_version": 1, "source_sha256": document.source_sha256,
                   "markdown_file": "document.md", "markdown_sha256": sha256(workspace / "document.md"),
                   "source_blocks_file": "document.json", "offset_unit": "unicode_code_points",
                   "interval": "half_open", "blocks": rendered.refs}
        (workspace / "document-layout.json").write_bytes(
            (json.dumps(mapping, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        review = review_text(document)
        (workspace / "LEIA-AVISOS.txt").write_text(review, encoding="utf-8")
        if options.chunks:
            from .chunks import write_chunks
            remaining = options.max_output_bytes - sum(p.stat().st_size for p in workspace.rglob("*") if p.is_file())
            if remaining < 1:
                raise ConversionError('resource_limit', "Conversão excede limite de saída antes dos chunks")
            write_chunks(projected, markdown, workspace / "chunks",
                         size_chars=options.chunk_size_chars, overlap_chars=options.chunk_overlap_chars,
                         max_output_bytes=remaining, rendered=reprojected)
        # The v2 files (--schema 2 and measurement hooks) live outside the workspace but share its output budget:
        # each is checked against the remaining bytes before it is written, so nothing partial is left behind.
        privados = [Path(request[k]) for k in ("v2_out", "chunks_v2_out") if request.get(k)]

        def restante() -> int:
            usados = sum(p.stat().st_size for p in workspace.rglob("*") if p.is_file())
            return options.max_output_bytes - usados - sum(p.stat().st_size for p in privados if p.is_file())
        if request.get("v2_out"):
            dados = (json.dumps(v2, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
            if len(dados) > restante():
                raise ConversionError('resource_limit', "Modelo v2 excede limite de saída")
            Path(request["v2_out"]).write_bytes(dados)
        if request.get("chunks_v2_out"):
            # E4 (3.0.0): chunks v2 only on the v2 path (scripts/emitir_v2.py), outside the published package, from the
            # same ranges as the v1 chunks; --schema 1 and chunks.jsonl are untouched.
            from .chunks_v2 import OpcoesChunksV2, emitir as emitir_chunks_v2
            emitir_chunks_v2(v2, markdown, projected, reprojected, Path(request["chunks_v2_out"]),
                             size_chars=options.chunk_size_chars, overlap_chars=options.chunk_overlap_chars,
                             opcoes=OpcoesChunksV2.de_pedido(request.get("chunks_v2")), max_bytes=restante())
        (workspace / "progress.json").unlink(missing_ok=True)
        (workspace / ".progress.json.tmp").unlink(missing_ok=True)
        total = sum(p.stat().st_size for p in workspace.rglob("*") if p.is_file())
        total += sum(p.stat().st_size for p in privados if p.is_file())
        if total > options.max_output_bytes:
            raise ConversionError('resource_limit', "Conversão excede limite de saída")
        issue = partial_error(document) if document.status == "partial" else None
        if issue is not None:
            (Path(sys.argv[1]).parent / "partial-error.json").write_text(
                json.dumps({"code": issue.code, "data": issue.data or {}}), encoding="utf-8")
        return 0
    except Exception as exc:
        for chave in ("v2_out", "chunks_v2_out"):  # no v2 file survives a failed conversion
            if request.get(chave):
                try:
                    Path(request[chave]).unlink(missing_ok=True)
                except OSError:
                    pass
        issue = classify(exc)
        # Diagnostics are control data, outside the monitored output budget.
        # A second write failure must not erase the original, typed cause.
        payload = json.dumps({"type": type(exc).__name__, "error": str(exc)[:2000],
                              "code": issue.code, "data": issue.data or {}}, ensure_ascii=False)
        (Path(sys.argv[1]).parent / "worker-error.json").write_text(payload, encoding="utf-8")
        try:
            (workspace / "error.json").write_text(payload, encoding="utf-8")
        except OSError:
            pass  # The authoritative diagnostic is already outside the budget.
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
