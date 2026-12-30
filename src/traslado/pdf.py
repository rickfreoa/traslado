# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
from __future__ import annotations

from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from ctypes import c_float
import os
import json
import math
from pathlib import Path
import re
import tempfile
from typing import Any

from .errors import ConversionError, exception_name, localized

from .model import Block, Document, Options, Page, finite_box, text_metrics
from .ocr import recognize, recognize_blocks


def reading_order(blocks: list[Block], width: float) -> tuple[list[Block], bool]:
    mid = width / 2
    # Input indices keep distinct equal-valued blocks distinct and make membership
    # disjoint. Narrow central blocks belong to the spanning set, never both sides.
    left, right, spanning = [], [], []
    for index, block in enumerate(blocks):
        on_left = bool(block.bbox and block.bbox[2] <= mid + 3)
        on_right = bool(block.bbox and block.bbox[0] >= mid - 3)
        if on_left and not on_right:
            left.append(index)
        elif on_right and not on_left:
            right.append(index)
        else:
            spanning.append(index)
    overlap = bool(left and right and min(max(blocks[i].bbox[3] for i in left), max(blocks[i].bbox[3] for i in right)) >
                   max(min(blocks[i].bbox[1] for i in left), min(blocks[i].bbox[1] for i in right)))
    chars = sum(len(b.text) for b in blocks) or 1
    columns = (len(left) >= 2 and len(right) >= 2 and overlap and
               sum(len(blocks[i].text) for i in left) / chars >= .2 and
               sum(len(blocks[i].text) for i in right) / chars >= .2)
    key = lambda i: (blocks[i].bbox[1] if blocks[i].bbox else 0,
                     blocks[i].bbox[0] if blocks[i].bbox else 0, i)
    if not columns:
        return [blocks[i] for i in sorted(range(len(blocks)), key=key)], False
    out = []
    left_remaining, right_remaining = left[:], right[:]
    for span in sorted(spanning, key=key):
        y = blocks[span].bbox[1] if blocks[span].bbox else 0
        left_before = [i for i in left_remaining if blocks[i].bbox[1] < y]
        right_before = [i for i in right_remaining if blocks[i].bbox[1] < y]
        out.extend(sorted(left_before, key=key))
        out.extend(sorted(right_before, key=key))
        out.append(span)
        left_remaining = [i for i in left_remaining if i not in left_before]
        right_remaining = [i for i in right_remaining if i not in right_before]
    out.extend(sorted(left_remaining, key=key))
    out.extend(sorted(right_remaining, key=key))
    return [blocks[i] for i in out], True


def _geometry(page: Any) -> dict[str, Any] | None:
    """Displayed page size in points and rotation, for the v2 model; None if MuPDF does not report it."""
    try:
        width, height, rotation = float(page.rect.width), float(page.rect.height), int(page.rotation) % 360
    except Exception:
        return None
    if not (width > 0 and height > 0) or rotation not in (0, 90, 180, 270):
        return None
    return {"width": width, "height": height, "rotation": rotation}


# Uma folha A4 a 150 DPI tem 2,2 milhões de pixels: abaixo disso, reduzir a escala não deixa texto legível.
_MIN_OCR_PIXELS = 2_000_000
_A4_300_DPI = 9_000_000  # Resolução usual para OCR.
_MAX_SIDE = 32_765  # O Tesseract recusa lado acima de 32.767 pixels; a folga de 2 cobre o arredondamento.


def _raster_scale(page: Any, rect: Any, options: Options) -> float:
    """Escala do DPI pedido; se o raster não couber nos limites, a da imagem embutida, entre 9 MP e o teto.

    Há digitalização que declara 1 pixel = 1 ponto (folha de 29 x 50 polegadas): no DPI pedido ela estoura max_pixels e a
    página ficava sem OCR. Ampliá-la até o teto custa o dobro do tempo e lê pior do que a resolução da própria imagem."""
    scale = options.dpi / 72
    w, h = rect.width, rect.height
    if options.max_pixels < _MIN_OCR_PIXELS or (
            max(w, h) * scale <= _MAX_SIDE and (w * scale + 1) * (h * scale + 1) <= options.max_pixels):
        return scale

    def cabe(pixels: int) -> float:  # maior s com (w*s + 2)(h*s + 2) <= pixels; a folga de 2 cobre o arredondamento
        a, b, c = w * h, 2 * (w + h), 4 - pixels
        return (math.sqrt(b * b - 4 * a * c) - b) / (2 * a)

    # A área de cada imagem na folha dá a escala própria dela, seja qual for a rotação.
    propria = max((math.sqrt(i["width"] * i["height"] / area) for i in page.get_image_info()
                   if (area := abs((i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1]))) > 0), default=math.inf)
    return min(scale, _MAX_SIDE / max(w, h), cabe(options.max_pixels), max(propria, cabe(_A4_300_DPI)))


def render_page(page: Any, path: Path, options: Options, clip: Any = None, *, admit=None) -> None:
    import fitz
    rect = clip or page.rect
    scale = _raster_scale(page, rect, options)
    if (rect.width * scale + 1) * (rect.height * scale + 1) > options.max_pixels:
        raise ConversionError('resource_limit', "Página excede limite de pixels; reduza o DPI")
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False)
    if pix.width * pix.height > options.max_pixels:
        raise ConversionError('resource_limit', "Renderização excede limite de pixels")
    if admit is None:
        pix.save(path)
    else:
        data = pix.tobytes("png")
        admit(len(data))  # no PNG exists on disk before count/byte admission
        path.write_bytes(data)


def render_scan_preview(page: Any, path: Path, options: Options) -> None:
    """Optional compact, lossy preview; never used as the OCR input."""
    import fitz
    rect = page.rect
    scale = min(options.dpi / 72, 1200 / max(rect.width, rect.height))
    if (rect.width * scale + 1) * (rect.height * scale + 1) > options.max_pixels:
        raise ConversionError('resource_limit', "Prévia excede limite de pixels")
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    if pix.width * pix.height > options.max_pixels:
        raise ConversionError('resource_limit', "Prévia excede limite de pixels")
    pix.save(path, jpg_quality=85)


def _within(block: Block, box: Any) -> bool:
    b = block.bbox
    return bool(b and box[0] <= (b[0]+b[2])/2 <= box[2] and box[1] <= (b[1]+b[3])/2 <= box[3])


def _contained(block: Block, box: Any) -> bool:
    b = block.bbox
    return bool(b and box[0] - .5 <= b[0] and box[1] - .5 <= b[1] and
                b[2] <= box[2] + .5 and b[3] <= box[3] + .5)


def _intersects(block: Block, box: Any) -> bool:
    b = block.bbox
    return bool(b and min(b[2], box[2]) > max(b[0], box[0]) and min(b[3], box[3]) > max(b[1], box[1]))


def _progress(workspace: Path, number: int, total: int, route: str) -> None:
    temporary = workspace / ".progress.json.tmp"
    try:
        temporary.write_text(json.dumps({"page": number, "total": total, "route": route}), encoding="utf-8")
        temporary.replace(workspace / "progress.json")
    except OSError:
        # A GUI progress reader can briefly deny Windows replacement. Progress
        # is advisory: preserve its last complete value and keep converting.
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _attach_native_lines(source: Any, raw: list, blocks: list[Block]) -> None:
    import fitz

    # The existing blocks remain the authority for text, identity and order.
    flags = fitz.TEXTFLAGS_BLOCKS & ~fitz.TEXT_PRESERVE_IMAGES
    try:
        data = source.get_text("dict", flags=flags)
    except Exception:  # line detail is optional: never let it break the page extraction
        return
    by_number = {b["number"]: b for b in data["blocks"]
                 if b.get("type") == 0 and b.get("number") is not None}
    native_raw = [b for b in raw if len(b) >= 7 and b[6] == 0 and str(b[4]).strip()]
    for block, native in zip(blocks, native_raw):
        matched = by_number.get(native[5])
        if matched is None:
            continue
        lines = [{"bbox": finite_box(line["bbox"]), "spans": [
            {"text": span["text"], "size": float(span["size"]), "flags": int(span["flags"]),
             "font": span["font"], "bbox": finite_box(span["bbox"])}
            for span in line["spans"]]} for line in matched["lines"]]
        text = "\n".join("".join(span["text"] for span in line["spans"]) for line in lines)
        if text.split() == block.text.split():
            block.lines = lines
            # Direction of each line for the v2 modules (E3, K5): an instance attribute outside the dataclass
            # fields, so document.json v1 and Block.lines keep their exact shape. Absent means all horizontal.
            # Only blocks with some non-horizontal line keep the list (memory and GC stay as in 2.x elsewhere).
            dirs = [tuple(float(x) for x in line.get("dir", (1.0, 0.0))) for line in matched["lines"]]
            if any(d != (1.0, 0.0) for d in dirs):
                block.line_dirs = dirs


def _weighted_select(values: list[tuple[float, int]], rank: int) -> float:
    """Select a character-weighted rank in deterministic linear time."""
    if len(values) <= 5:
        for size, weight in sorted(values):
            if rank < weight:
                return size
            rank -= weight
        raise ValueError("Rank fora dos pesos")
    medians = [(sorted(values[i:i + 5])[len(values[i:i + 5]) // 2][0], 1)
               for i in range(0, len(values), 5)]
    pivot = _weighted_select(medians, len(medians) // 2)
    lower, upper = [], []
    low_weight = equal_weight = 0
    for size, weight in values:
        if size < pivot:
            lower.append((size, weight))
            low_weight += weight
        elif size > pivot:
            upper.append((size, weight))
        else:
            equal_weight += weight
    if rank < low_weight:
        return _weighted_select(lower, rank)
    if rank < low_weight + equal_weight:
        return pivot
    return _weighted_select(upper, rank - low_weight - equal_weight)


def _scan_text_metrics(source: Any, images: list) -> dict[str, Any]:
    """Inspect text rendering without rasterizing; any failure keeps the old route and records nothing."""
    import fitz

    try:
        # Image and texttrace boxes are unrotated; page.rect is the displayed one (review of stage 7).
        page_box = source.rect * source.derotation_matrix
        area = max(page_box.get_area(), 1)
        single_image_ratio = max(((fitz.Rect(i["bbox"]) & page_box).get_area() / area for i in images), default=0.)
        if single_image_ratio < .50:
            # Neither class can apply; recording nothing keeps document.json of ordinary pages unchanged.
            return {}
        visible_area = 0.
        invisible_chars = 0
        visible_text = False
        for span in source.get_texttrace():
            if span["type"] == 3 or span["opacity"] == 0:
                invisible_chars += len(span["chars"])
            else:
                visible_area += fitz.Rect(span["bbox"]).get_area()
                visible_text |= any(chr(char[0]).strip() for char in span["chars"])
    except Exception:
        return {}
    visible_ratio = visible_area / area
    return {"single_image_ratio": single_image_ratio,
            "visible_glyph_area_ratio": visible_ratio,
            "invisible_text_chars": invisible_chars,
            "scan_stamp": single_image_ratio >= .50 and visible_ratio < .01 and visible_text,
            "invisible_text_layer": invisible_chars > 0 and single_image_ratio >= .50}


_ROMAN = re.compile(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")


def _isolated_number(text: str) -> bool:
    """Arabic page number or a canonical roman numeral in one case ('Id.', 'Civil', 'CdL' are words, not folios)."""
    match = re.fullmatch(r"[\W_]*(\d{1,4}|[ivxlcdmIVXLCDM]{1,8})[\W_]*", text.strip())
    if not match:
        return False
    token = match.group(1)
    return token.isdigit() or ((token.isupper() or token.islower()) and bool(_ROMAN.fullmatch(token.upper())))


def _mark_furniture(document: Document, heights: list[tuple[float, Any]]) -> None:
    """Annotate only native text; leave content, geometry and order untouched."""
    import fitz
    body_sizes = []
    candidates = []
    groups: dict[tuple[str, str], set[int]] = {}
    for sheet, (page, (height, rotation)) in enumerate(zip(document.pages, heights)):
        for block in page.blocks:
            if block.engine != "pymupdf" or block.kind != "text":
                continue
            block.role = "body"
            if block.bbox is None or block.lines is None:
                continue
            # Native boxes are unrotated; bands are visual margins of the displayed page (review of A1).
            visual = fitz.Rect(block.bbox) * rotation
            box = [visual.x0, visual.y0, visual.x1, visual.y1]
            spans = [span for line in block.lines for span in line["spans"]]
            band = "top" if box[3] <= .10 * height else "bottom" if box[1] >= .90 * height else None
            if box[1] >= .10 * height and box[3] <= .90 * height:
                body_sizes.extend((span["size"], len(span["text"])) for span in spans if span["text"])
            if band is not None and len(block.lines) <= 2 and spans:
                candidates.append((block, band, sheet, max(span["size"] for span in spans)))
    total = sum(weight for _, weight in body_sizes)
    if not total:
        return
    median = (_weighted_select(body_sizes, (total - 1) // 2) + _weighted_select(body_sizes, total // 2)) / 2
    eligible = []
    for block, band, sheet, size in candidates:
        if size > median + .5:
            continue
        normalized = " ".join(re.sub(r"\d", "", block.text.lower()).split())
        start, end = 0, len(normalized)
        while start < end and not normalized[start].isalnum():
            start += 1
        while end > start and not normalized[end - 1].isalnum():
            end -= 1
        normalized = normalized[start:end]
        key = (band, normalized)
        if normalized:
            groups.setdefault(key, set()).add(sheet)
        eligible.append((block, key))
    for block, key in eligible:
        if _isolated_number(block.text) or (key[1] and len(groups[key]) >= 3):
            block.role = "furniture"


def extract(path: Path, workspace: Path, options: Options, document: Document) -> None:
    try:
        import fitz
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.split(".")[0] not in {"fitz", "pymupdf"}:
            raise ConversionError('missing_part', "PyMuPDF instalado, mas falhou ao carregar: " + str(exc)) from exc
        raise ConversionError('unsupported', "Instale o perfil PDF: pip install .[pdf]") from exc
    except ImportError as exc:  # pacote presente, biblioteca nativa não carregou (DLL ausente no sistema, por exemplo)
        raise ConversionError('missing_part', "PyMuPDF instalado, mas falhou ao carregar: " + str(exc)) from exc
    assets = workspace / "assets"
    assets.mkdir(exist_ok=True)
    workers = min(options.ocr_workers, os.cpu_count() or 1)
    with ExitStack() as stack, fitz.open(path) as pdf, ExitStack() as executor_stack:
        pool = ThreadPoolExecutor(max_workers=workers)
        executor_stack.callback(pool.shutdown, wait=True, cancel_futures=True)
        pending = deque()
        input_directory = None
        live_bytes = 0
        completed = {}
        next_progress = 1

        def progress(number, total, route):
            nonlocal next_progress
            completed.setdefault(number, []).append(route)
            while next_progress in completed:
                routes = completed.pop(next_progress)
                for event in routes:
                    _progress(workspace, next_progress, total, event)
                if routes[-1] in {"analyzing", "ocr"}:
                    break
                next_progress += 1

        def finish():
            nonlocal live_bytes
            future, page, fallback, image, size, extras, notes = pending.popleft()
            try:
                ocr_blocks, warnings = future.result()
                for block in ocr_blocks:
                    block.details["source_page"] = page.number
                page.blocks.extend(ocr_blocks)
                page.warnings.extend(warnings)
            except (RuntimeError, TimeoutError, ValueError, OSError) as exc:
                localized(document, page, ConversionError("malformed", str(exc)) if isinstance(exc, RuntimeError) and not isinstance(exc, ConversionError) else exc)
                page.warnings.append("ocr_failed: " + str(exc))
                page.blocks.extend(fallback)
            finally:
                image.unlink(missing_ok=True)
                live_bytes -= size
            page.blocks.extend(extras)
            page.warnings.extend(notes)
            progress(page.number, len(pdf), "ocr_done")

        def admit(size):
            if size > options.max_output_bytes:
                raise ConversionError('resource_limit', "PNG OCR excede limite de saída")
            while live_bytes + size > options.max_output_bytes:
                finish()

        if pdf.needs_pass:
            raise ConversionError('encrypted', "PDF protegido por senha não é suportado")
        if len(pdf) > options.max_pages:
            raise ConversionError('resource_limit', "PDF excede limite de páginas")
        heights = []
        for index, source in enumerate(pdf, 1):
            heights.append((source.rect.height, source.rotation_matrix))
            progress(index, len(pdf), "analyzing")
            native_raw = source.get_text("blocks", flags=fitz.TEXTFLAGS_BLOCKS & ~fitz.TEXT_PRESERVE_IMAGES)
            blocks = [Block("text", str(b[4]).strip(), finite_box(b[:4]), engine="pymupdf")
                      for b in native_raw if len(b) >= 7 and b[6] == 0 and str(b[4]).strip()]
            native = "\n\n".join(b.text for b in blocks)
            metrics = text_metrics(native)
            images = source.get_image_info()
            rect = source.rect
            area = max(rect.width * rect.height, 1)
            image_boxes = [fitz.Rect(i["bbox"]) & rect for i in images]
            coverage = min(1., sum(max(0, b.width*b.height) for b in image_boxes) / area)
            metrics["image_coverage_upper_bound"] = coverage
            scan_boxes = [b for b in image_boxes if max(0, b.width*b.height) / area > .65]
            if scan_boxes:
                metrics["scan_page_image_in_source_pdf"] = True
                metrics["scan_previews_exported"] = False
                if native.strip():
                    metrics["scanned_page_with_native_text"] = True
            drawings = source.get_drawings() if options.tables or not native else []
            blank = not native.strip() and not images and not drawings
            if not blank:
                metrics.update(_scan_text_metrics(source, images))
            needs_ocr = (options.mode == "ocr" and not blank) or (options.mode == "auto" and not blank and
                         (metrics["suspect"] or not native.strip() or (coverage > .65 and metrics["chars"] < 160)
                          or metrics.get("scan_stamp", False)))
            page = Page(index, "blank" if blank else "native", metrics=metrics, native_text=native)
            page.geometry = _geometry(source)
            # Appearance text may enter native extraction, but field identity/value
            # relationships and annotation text are not covered by that contract.
            if any(True for _ in (source.widgets() or ())):
                page.warnings.append("pdf_form_field_semantics_unverified")
            if any(True for _ in (source.annots() or ())):
                page.warnings.append("pdf_annotations_not_extracted")
            document.pages.append(page)
            if needs_ocr:
                page.route = "ocr"
                progress(index, len(pdf), page.route)
                if native.strip():
                    page.metrics["native_text_retained_in_json_ocr_supersedes_markdown"] = True
                while len(pending) >= workers:
                    finish()
                # Capture all PyMuPDF geometry on the main thread. The OCR
                # transform uses plain floats, never a page or a fitz object.
                _attach_native_lines(source, native_raw, blocks)
                extras, notes = [], []
                if input_directory is None:
                    input_directory = Path(stack.enter_context(tempfile.TemporaryDirectory(
                        prefix=".freoa-ocr-page-", dir=workspace.parent)))
                image = input_directory / f"page-{index}.png"
                try:
                    render_page(source, image, options, admit=admit)
                    size = image.stat().st_size if image.is_file() else 0
                    live_bytes += size
                    scale = _raster_scale(source, source.rect, options)
                    if scale < options.dpi / 72:
                        page.metrics["ocr_dpi_reduced"] = round(scale * 72)
                    raster_rect = (source.rect * fitz.Matrix(scale, scale)).irect
                    x0, y0 = raster_rect.x0, raster_rect.y0
                    matrix = tuple(source.derotation_matrix)

                    def transform(x, y, x0=x0, y0=y0, scale=scale, matrix=matrix):
                        a, b, c, d, e, f = matrix
                        x, y = c_float((x + x0) / scale).value, c_float((y + y0) / scale).value
                        return c_float(a*x + c*y + e).value, c_float(b*x + d*y + f).value

                    def run(image=image, transform=transform):
                        try:
                            return recognize_blocks(image, workspace, options, transform)
                        finally:
                            image.unlink(missing_ok=True)

                    future = pool.submit(run)
                    pending.append((future, page, blocks, image, size, extras, notes))
                except (RuntimeError, TimeoutError, ValueError, OSError) as exc:
                    localized(document, page, ConversionError("malformed", str(exc)) if isinstance(exc, RuntimeError) and not isinstance(exc, ConversionError) else exc)
                    image.unlink(missing_ok=True)
                    page.warnings.append("ocr_failed: " + str(exc))
                    page.blocks.extend(blocks)
                # Preview and warning ordering is applied after OCR results.
                if options.images and options.scan_previews:
                    preview = assets / f"page-{index}-preview.jpg"
                    try:
                        render_scan_preview(source, preview, options)
                        extras.append(Block("image", asset=f"assets/{preview.name}", engine="pymupdf",
                                                 details={"lossy_preview": True, "long_edge_pixels": 1200}))
                        page.metrics["scan_previews_exported"] = True
                    except (ValueError, OSError, RuntimeError) as exc:
                        localized(document, page, ConversionError("malformed", str(exc)) if isinstance(exc, RuntimeError) and not isinstance(exc, ConversionError) else exc)
                        preview.unlink(missing_ok=True)
                        notes.append("scan_preview_failed: " + str(exc))
                if metrics["suspect"]:
                    notes.append("native_unicode_suspect_retained_in_json")
                if not any(item[1] is page for item in pending):
                    page.blocks.extend(extras)
                    page.warnings.extend(notes)
                    progress(index, len(pdf), "ocr_done")
                if workers == 1 and pending:
                    finish()
                continue
            if blank:
                progress(index, len(pdf), "blank")
                continue
            _attach_native_lines(source, native_raw, blocks)
            if metrics["suspect"]:
                page.warnings.append("native_unicode_suspect")
            if options.tables and (len(drawings) >= 3 or options.structure):
                try:
                    if options.structure:
                        from .structure import rotulo_partido, separar, tabelas
                        detected = tabelas(source)
                    else:
                        detected = ((table.bbox, [["" if c is None else str(c) for c in row] for row in table.extract()],
                                     "lines_strict", any(cell is None for row in table.rows for cell in row.cells))
                                    for table in source.find_tables(strategy="lines_strict").tables)
                    for table_box, rows, strategy, merged in detected:
                        if sum(len(r) for r in rows) > options.max_cells:
                            raise ConversionError('resource_limit', "Tabela excede limite de células")
                        box = finite_box(table_box)
                        separadas: set[int] = set()
                        if options.structure:
                            partes = [separar(b, box) if b.kind == "text" and _intersects(b, box) else [b] for b in blocks]
                            soltas = {id(b) for ps in partes if len(ps) > 1 for b in ps}  # a de fora só encosta na tabela
                            novos = [b for ps in partes for b in ps]
                            # Tabela deduzida só do alinhamento não vale texto repetido: sem substituição exata, fica o texto.
                            if strategy == "aligned_words" and (
                                    any(b.kind == "text" and id(b) not in soltas and _intersects(b, box) and not _contained(b, box) for b in novos)
                                    or Counter(c for b in novos if b.kind == "text" and _contained(b, box) for c in b.text if not c.isspace())
                                    != Counter(c for row in rows for cell in row for c in cell if not c.isspace())):
                                continue
                            separadas, blocks = soltas, novos
                        if any(b.kind == "text" and id(b) not in separadas and _intersects(b, box) and not _contained(b, box) for b in blocks):
                            page.warnings.append("pdf_table_overlap_text_preserved_possible_duplication")
                        if any(b.kind == "table" and _intersects(b, box) for b in blocks):
                            page.warnings.append("pdf_overlapping_table_regions_need_review")
                        # A block crossing the table may contain an outside caption.
                        # Preserve it instead of silently deleting source content.
                        contained = [b for b in blocks if b.kind == "text" and _contained(b, box)]
                        native_chars = Counter(c for b in contained for c in b.text if not c.isspace())
                        table_chars = Counter(c for row in rows for cell in row for c in cell if not c.isspace())
                        if native_chars - table_chars:
                            # This is a conservative loss check, not proof that cell
                            # relationships or ordering match the source.
                            page.warnings.append("pdf_table_cell_text_mismatch_preserved")
                        else:
                            blocks = [b for b in blocks if b.kind != "text" or not _contained(b, box)]
                        blocks.append(Block("table", bbox=box, rows=rows, engine="pymupdf",
                                            details={"header_inferred": options.structure, "strategy": strategy}))
                        if strategy == "aligned_words" and rotulo_partido(rows):
                            page.warnings.append("pdf_table_split_label_need_review")
                        if merged:
                            page.warnings.append("pdf_table_merged_cells_need_review")
                except Exception as exc:
                    localized(document, page, exc if isinstance(exc, ConversionError) else ConversionError("malformed", str(exc)))
                    page.warnings.append("table_detection_failed: " + exception_name(exc))
            blocks, columns = reading_order(blocks, rect.width)
            if columns:
                page.warnings.append("reading_order_two_column_heuristic")
            page.blocks.extend(blocks)
            for image_index, box in enumerate(image_boxes, 1):
                if box.is_empty or box.width*box.height < area * .01:
                    continue
                if max(0, box.width*box.height) / area > .65:
                    # Full-page scan images duplicate the source PDF. Ordinary
                    # illustrations still use their existing PNG export path.
                    if options.images and options.scan_previews and not page.metrics.get("scan_previews_exported"):
                        preview = assets / f"page-{index}-preview.jpg"
                        try:
                            render_scan_preview(source, preview, options)
                            page.blocks.append(Block("image", asset=f"assets/{preview.name}", engine="pymupdf",
                                                     details={"lossy_preview": True, "long_edge_pixels": 1200}))
                            page.metrics["scan_previews_exported"] = True
                        except (ValueError, OSError, RuntimeError) as exc:
                            localized(document, page, ConversionError("malformed", str(exc)) if isinstance(exc, RuntimeError) and not isinstance(exc, ConversionError) else exc)
                            preview.unlink(missing_ok=True)
                            page.warnings.append("scan_preview_failed: " + str(exc))
                    continue
                image_path = assets / f"page-{index}-image-{image_index}.png"
                # Rendering the displayed region preserves orientation and masks.
                if options.images:
                    try:
                        render_page(source, image_path, options, box)
                        page.blocks.append(Block("image", bbox=finite_box(box),
                                                 asset=f"assets/{image_path.name}", engine="pymupdf"))
                    except (ValueError, OSError, RuntimeError) as exc:
                        localized(document, page, ConversionError("malformed", str(exc)) if isinstance(exc, RuntimeError) and not isinstance(exc, ConversionError) else exc)
                        image_path.unlink(missing_ok=True)
                        page.warnings.append("image_render_failed: " + str(exc))
                region_has_native = any(_within(b, box) for b in blocks if b.kind == "text")
                if options.mode == "auto" and not region_has_native and box.width*box.height >= area * .15:
                    while pending:
                        finish()
                    try:
                        if not image_path.exists():
                            render_page(source, image_path, options, box)
                        block, warnings = recognize(image_path, workspace, options)
                        block.bbox = finite_box(box)
                        block.details["region"] = True
                        if block.text:
                            page.blocks.append(block)
                            page.route = "native+region_ocr"
                        page.warnings.extend(warnings)
                    except (RuntimeError, TimeoutError, ValueError, OSError) as exc:
                        localized(document, page, ConversionError("malformed", str(exc)) if isinstance(exc, RuntimeError) and not isinstance(exc, ConversionError) else exc)
                        page.warnings.append("region_ocr_failed: " + str(exc))
                    if not options.images:
                        image_path.unlink(missing_ok=True)
            # Image placement is approximate and explicit in the report.
            if any(max(0, box.width*box.height) / area <= .65 for box in image_boxes):
                page.warnings.append("image_semantics_unverified")
            progress(index, len(pdf), page.route)
        while pending:
            finish()
        if options.furniture == "mark":
            _mark_furniture(document, heights)
        if options.structure:
            from .structure import titulos
            titulos(document)
