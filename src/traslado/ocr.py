# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
from __future__ import annotations

import csv
import io
import os
import re
from pathlib import Path
import shutil
import tempfile
from typing import Callable

from .errors import ConversionError

from .model import Block, Options, finite_box
from .runtime import managed_tesseract, managed_tessdata_for
from .safety import run_bounded


def _candidates(directory: Path, windows: bool, pathext: str | None) -> list[Path]:
    """Executable names in PATH order; empty or missing PATHEXT falls back like shutil.which on Windows."""
    if not windows:
        return [directory / "tesseract"]
    extensions = [e for e in (pathext or "").split(os.pathsep) if e] or [".COM", ".EXE", ".BAT", ".CMD"]
    return [directory / ("tesseract" + e.lower()) for e in extensions]


def find_tesseract(explicit: str | None = None) -> str | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise ConversionError("missing_part", "Informe o caminho absoluto do Tesseract")
        return str(path)
    managed = managed_tesseract()
    if managed:
        return managed
    # which() on Windows may prepend CWD even with an explicit PATH.
    current = Path.cwd().resolve()
    for entry in os.get_exec_path():
        directory = Path(entry.strip('"'))
        if not directory.is_absolute() or directory.resolve() == current:
            continue
        # No lookup by shutil.which: before Python 3.12 it ignores PATHEXT for a path with a directory part.
        for found in _candidates(directory, os.name == "nt", os.environ.get("PATHEXT")):
            if found.is_file() and os.access(found, os.X_OK):
                return str(found.resolve())
    for variable in ("LOCALAPPDATA", "ProgramFiles"):
        root = os.environ.get(variable)
        if root:
            root = Path(root).expanduser()
            if not root.is_absolute():
                continue
            for relative in ("Programs/Tesseract-OCR/tesseract.exe", "Tesseract-OCR/tesseract.exe"):
                candidate = root / relative
                if candidate.is_file():
                    return str(candidate.resolve())
    return None


def recognize(image: Path, workspace: Path, options: Options) -> tuple[Block, list[str]]:
    block, warnings, _ = _recognize(image, workspace, options)
    return block, warnings


def recognize_blocks(image: Path, workspace: Path, options: Options,
                     transform: Callable[[float, float], tuple[float, float]]) -> tuple[list[Block], list[str]]:
    """Map raster word corners to native page coordinates, using the same OCR run.

    Geometry is all-or-nothing: malformed TSV or a TXT/token mismatch preserves
    the original TXT block and declares the fallback rather than mixing sources.
    """
    original, warnings, rows = _recognize(image, workspace, options)
    words = [row for row in rows if row.get("level") == "5" and (row.get("text") or "").strip()]
    if [row["text"].strip() for row in words] != original.text.split():
        return [original], warnings + ["ocr_geometry_fallback"]
    paragraphs = {}
    try:
        for row in words:
            key = (int(row["block_num"]), int(row["par_num"]))
            line = int(row["line_num"])
            left, top, width, height = (float(row[name]) for name in ("left", "top", "width", "height"))
            finite_box((left, top, width, height))
            if width <= 0 or height <= 0:
                raise ValueError("Invalid word box")
            score = float(row["conf"]) / 100
            paragraph = paragraphs.setdefault(key, {"lines": {}, "boxes": [], "scores": [], "line_scores": {}})
            paragraph["lines"].setdefault(line, []).append(row["text"].strip())
            paragraph["boxes"].append((left, top, left + width, top + height))
            line_scores = paragraph["line_scores"].setdefault(line, [])
            if 0 <= score <= 1:  # an unscored word (conf -1) keeps its box but stays out of the mean
                paragraph["scores"].append(score)
                line_scores.append(score)
        blocks = []
        for key, paragraph in paragraphs.items():
            boxes = paragraph["boxes"]
            x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
            x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
            corners = [transform(x, y) for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
            box = finite_box((min(p[0] for p in corners), min(p[1] for p in corners),
                              max(p[0] for p in corners), max(p[1] for p in corners)))
            block = Block("text", "\n".join(" ".join(line) for line in paragraph["lines"].values()),
                                bbox=box, engine="tesseract",
                                confidence=(sum(paragraph["scores"]) / len(paragraph["scores"])
                                            if paragraph["scores"] else None),
                                details={**original.details, "ocr_paragraph": list(key),
                                         "geometry": "tesseract_tsv_word_boxes"})
            # Atributo de instância só do v2 (como Page.geometry): média das palavras de cada linha do texto, na ordem.
            block.line_confidence = [round(sum(scores) / len(scores), 4) if scores else None
                                     for scores in paragraph["line_scores"].values()]
            blocks.append(block)
        # Also reject interleaved paragraph/line IDs that would reorder tokens.
        if [token for block in blocks for token in block.text.split()] != original.text.split():
            raise ValueError("TSV grouping changes word order")
    except (KeyError, TypeError, ValueError, OverflowError):
        return [original], warnings + ["ocr_geometry_fallback"]
    return blocks or [original], warnings


def _recognize(image: Path, workspace: Path, options: Options) -> tuple[Block, list[str], list[dict]]:
    exe = find_tesseract(options.tesseract)
    if not exe:
        raise ConversionError('needs_ocr', "OCR necessário: instale Tesseract e os idiomas solicitados; consulte doctor")
    with tempfile.TemporaryDirectory(prefix="ocr-", dir=workspace) as raw:
        temp = Path(raw)
        base = temp / "result"
        data = managed_tessdata_for(exe, options.tessdata)
        languages = _validate_languages(exe, data, options, temp)
        argv = [exe, str(image), str(base), "-l", options.language, "--psm", "3"]
        if data:
            argv.extend(["--tessdata-dir", data])
        # Direct flags also work with a traineddata-only directory (no configs/).
        argv.extend(["-c", "tessedit_create_txt=1", "-c", "tessedit_create_tsv=1"])
        log = temp / "stderr.log"
        code = run_bounded(argv, temp, options.ocr_timeout, log,
                           env={**os.environ, "OMP_THREAD_LIMIT": "1"}, share_session=True,
                           max_memory_bytes=options.max_memory_mb * 1024 * 1024)
        diagnostics = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        if code != 0 or re.search(r"failed loading language|error opening data file|couldn't load any languages|lstm requested, but not present", diagnostics, re.I):
            raise ConversionError('missing_part', "Tesseract falhou ao carregar/executar os idiomas solicitados (" + options.language + "); confira tessdata e doctor. " + diagnostics[-1500:])
        text_file, tsv_file = base.with_suffix(".txt"), base.with_suffix(".tsv")
        if not text_file.is_file() or not tsv_file.is_file():
            raise ConversionError("missing_part", "OCR não produziu o contrato esperado")
        if text_file.stat().st_size + tsv_file.stat().st_size > options.max_output_bytes:
            raise ConversionError('resource_limit', "OCR excede o limite de saída")
        text = text_file.read_text(encoding="utf-8").strip()
        confidences = []
        tsv = tsv_file.read_text(encoding="utf-8")
        # QUOTE_NONE: Tesseract does not escape quotes, and a word starting with '"' would otherwise swallow
        # tabs and following rows (wrong confidence, or csv.Error above 131,072 characters).
        rows = list(csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE))
        for row in rows:
            try:
                value = float(row["conf"])
                if value >= 0 and row.get("text", "").strip():
                    confidences.append(value / 100)
            except (KeyError, TypeError, AttributeError, ValueError):  # short row: missing fields come as None
                continue
        confidence = sum(confidences) / len(confidences) if confidences else None
        warnings = ["ocr_empty"] if not text else []
        if confidence is not None and confidence < .8:
            warnings.append("ocr_low_confidence")
        return Block("text", text, engine="tesseract", confidence=confidence,
                     details={"language": options.language, "requested_languages": options.language.split("+"),
                              "available_languages": languages, "language_validation": "listed_and_no_load_error",
                              "confidence_kind": "mean_word_score_not_accuracy"}), warnings, rows


def _validate_languages(exe: str, data: str | None, options: Options, temp: Path) -> list[str]:
    """Use the same executable and tessdata as OCR; never silently drop languages."""
    argv = [exe]
    if data:
        argv += ["--tessdata-dir", data]
    log = temp / "languages.log"
    code = run_bounded(argv + ["--list-langs"], temp, options.ocr_timeout, log,
                       env={**os.environ, "OMP_THREAD_LIMIT": "1"}, share_session=True,
                           max_memory_bytes=options.max_memory_mb * 1024 * 1024)
    if code != 0 or not log.is_file():
        raise ConversionError('missing_part', "Não foi possível validar os idiomas do Tesseract; confira doctor")
    available = sorted({line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
                        if re.fullmatch(r"[a-zA-Z_]+", line.strip())})
    missing = sorted(set(options.language.split("+")) - set(available))
    if missing:
        raise ConversionError('missing_part', "Idiomas OCR ausentes: " + ", ".join(missing) + "; instale os modelos em tessdata ou selecione idiomas disponíveis: " + ", ".join(available))
    return available
