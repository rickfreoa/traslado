# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Native EPUB 2/3 reader: spine order, headings, lists, tables, images and linked notes. Stdlib only, no network."""
from __future__ import annotations

from html import escape
from html.parser import HTMLParser
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
import zipfile

from .errors import ConversionError
from .formats import _note_label, decode_text_source
from .model import Block, Document, Options, Page, text_metrics
from .render import table_markdown
from .safety import check_archive

ENGINE = "epub"
MAX_DEPTH = 200
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_SKIP = {"head", "script", "style", "template", "noscript"}
_BLOCK = {"address", "article", "aside", "blockquote", "body", "center", "dd", "details", "div", "dl", "dt", "figcaption",
          "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr", "html", "li", "main",
          "nav", "ol", "p", "pre", "section", "summary", "table", "ul"}
_MEDIA = {"audio", "video", "iframe", "object", "embed", "canvas"}
_NOTE = {"footnote", "endnote", "rearnote", "doc-footnote", "doc-endnote"}
_ENDNOTE = {"endnote", "rearnote", "doc-endnote"}
_BACK = {"backlink", "doc-backlink"}
_BREAK = {"pagebreak", "doc-pagebreak"}
_IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".svg"}
_FONT_ALGORITHMS = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}


class Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag, attrs=()):
        self.tag = tag
        self.attrs = {k: v or "" for k, v in attrs}
        self.children: list[Node | str] = []

    def kinds(self) -> set[str]:
        return set((self.attrs.get("epub:type", "") + " " + self.attrs.get("role", "")).lower().split())

    def walk(self):
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(c for c in reversed(node.children) if isinstance(c, Node))


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.open = [self.root]

    def handle_starttag(self, tag, attrs):
        tag = tag.rsplit(":", 1)[-1]
        if tag == "p" and self.open[-1].tag == "p":
            self.open.pop()
        node = Node(tag, attrs)
        self.open[-1].children.append(node)
        if tag not in _VOID:
            if len(self.open) > MAX_DEPTH:
                raise ConversionError("resource_limit", "EPUB com elementos aninhados demais")
            self.open.append(node)

    def handle_startendtag(self, tag, attrs):
        size = len(self.open)
        self.handle_starttag(tag, attrs)
        # "<p/>" and "<a id=.../>" are complete elements in XHTML.
        if len(self.open) > size or self.open[-1].tag == tag.rsplit(":", 1)[-1] and tag not in _VOID:
            self.open.pop()

    def handle_endtag(self, tag):
        tag = tag.rsplit(":", 1)[-1]
        for index in range(len(self.open) - 1, 0, -1):
            if self.open[index].tag == tag:
                del self.open[index:]
                return

    def handle_data(self, data):
        self.open[-1].children.append(data)


def _xml(data: bytes):
    if b"<!entity" in data.lower():
        raise ConversionError("malformed", "Entidade XML não permitida no EPUB")
    try:
        return ElementTree.fromstring(data)
    except (ElementTree.ParseError, LookupError, ValueError) as exc:
        raise ConversionError("malformed", str(exc)) from exc


def _named(root, name):
    return [e for e in root.iter() if isinstance(e.tag, str) and e.tag.rsplit("}", 1)[-1] == name]


def _resolve(base: str, href: str) -> tuple[str, str] | None:
    """(package member, fragment) for a local reference; None for an external one."""
    try:
        parts = urlsplit(href.strip())
    except ValueError:
        return None
    if parts.scheme or parts.netloc:
        return None
    name = unquote(parts.path)
    target = posixpath.normpath(posixpath.join(posixpath.dirname(base), name)) if name else base
    return target.lstrip("/"), unquote(parts.fragment)


class _Reader:
    def __init__(self, archive, workspace, options, document):
        self.archive, self.workspace, self.options, self.document = archive, workspace, options, document
        self.members = set(archive.namelist())
        self.assets: dict[str, str] = {}
        self.labels: dict[int, str] = {}       # id(note element) -> Markdown label
        self.refs: dict[int, str] = {}         # id(calling anchor) -> Markdown label
        self.cells = self.budget = 0
        self.print_page: str | None = None
        self.page: Page

    def warn(self, code):
        if code not in self.page.warnings:
            self.page.warnings.append(code)

    def read(self, name) -> bytes:
        try:
            return self.archive.read(name)
        except KeyError as exc:
            raise ConversionError("missing_part", "Parte obrigatória do EPUB ausente: " + name) from exc
        except NotImplementedError as exc:
            raise ConversionError("unsupported", str(exc)) from exc
        except RuntimeError as exc:
            if "password" in str(exc).lower() or "encrypted" in str(exc).lower():
                raise ConversionError("encrypted", str(exc)) from exc
            raise

    def charge(self, text):
        self.budget += len(text.encode("utf-8", "surrogatepass")) + 1
        if self.budget > self.options.max_output_bytes:
            raise ConversionError("resource_limit", "EPUB excede limite de saída")

    # -- package ---------------------------------------------------------------------------------------------------

    def spine(self) -> list[tuple[str | None, str]]:
        roots = [e.get("full-path") for e in _named(_xml(self.read("META-INF/container.xml")), "rootfile")]
        if not roots or not roots[0]:
            raise ConversionError("missing_part", "EPUB sem pacote declarado")
        opf = unquote(roots[0])
        package = _xml(self.read(opf))
        manifest = {}
        for item in _named(package, "item"):
            target = _resolve(opf, item.get("href") or "")
            manifest[item.get("id")] = (target[0] if target else None, (item.get("media-type") or "").lower())
        items = [manifest.get(e.get("idref"), (None, "")) for e in _named(package, "itemref")]
        if not items:
            raise ConversionError("missing_part", "EPUB sem ordem de leitura")
        if len(items) > self.options.max_pages:
            raise ConversionError("resource_limit", "EPUB excede limite de páginas")
        if "META-INF/encryption.xml" in self.members:
            for entry in _named(_xml(self.read("META-INF/encryption.xml")), "EncryptedData"):
                methods = {e.get("Algorithm") for e in _named(entry, "EncryptionMethod")}
                if not methods or not methods <= _FONT_ALGORITHMS:
                    raise ConversionError("encrypted", "EPUB protegido (DRM); conteúdo cifrado")
        return items

    def load(self, name) -> Node:
        text, encoding = decode_text_source(self.read(name), ".xml")
        self.page.source_encoding = encoding
        if encoding["method"] == "fallback":
            self.warn("source_encoding_inferred")
        tree = _Tree()
        # HTMLParser drops XHTML CDATA sections, whose content is plain text.
        text = re.sub(r"<!\[CDATA\[(.*?)\]\]>", lambda m: escape(m[1], quote=False), text, flags=re.S)
        tree.feed(text.replace("\r\n", "\n").replace("\r", "\n"))
        tree.close()
        return tree.root

    def link_notes(self, trees):
        """Number the notes in calling order. A note is one the book itself marks, never one guessed from its look."""
        where = {(name, node.attrs["id"]): node for name, root in trees for node in root.walk() if node.attrs.get("id")}
        for name, root in trees:
            for node in root.walk():
                if node.tag != "a" or node.kinds() & _BACK:
                    continue
                target = _resolve(name, node.attrs.get("href", ""))
                note = where.get(target) if target else None
                if note is None or not note.kinds() & _NOTE:
                    continue
                if id(note) not in self.labels:
                    self.labels[id(note)] = _note_label("endnote" if note.kinds() & _ENDNOTE else "footnote",
                                                        str(len(self.labels) + 1))
                self.refs[id(node)] = self.labels[id(note)]

    # -- content ---------------------------------------------------------------------------------------------------

    def hidden(self, node) -> bool:
        if "hidden" in node.attrs:
            self.warn("epub_hidden_content_omitted")
            return True
        return node.tag in _SKIP

    def inline(self, node, name, images) -> str:
        """Text of phrasing content, whitespace still raw; ``\\x00`` marks an explicit line break."""
        out = []
        for child in node.children:
            if isinstance(child, str):
                out.append(child.replace("\x00", "\ufffd"))
                continue
            if self.hidden(child):
                continue
            kinds = child.kinds()
            if kinds & _BREAK:
                label = child.attrs.get("title") or child.attrs.get("aria-label") or self.inline(child, name, [])
                self.print_page = " ".join(label.split()) or self.print_page
                if self.print_page:
                    self.page.metrics.setdefault("print_pages", []).append(self.print_page)
            elif id(child) in self.refs:
                out.append(self.refs[id(child)])
            elif kinds & _BACK:
                continue
            elif child.tag == "br":
                out.append("\x00")
            elif child.tag in {"img", "image"}:
                images.append(child)
            elif child.tag == "math":
                self.warn("epub_math_flattened")
                out.append(child.attrs.get("alttext") or self.inline(child, name, images))
            elif child.tag in _MEDIA:
                self.warn("epub_media_not_extracted")
                out.append(self.inline(child, name, images))
            else:
                text = self.inline(child, name, images)
                href = child.attrs.get("href", "").strip() if child.tag == "a" else ""
                if text.strip() and re.match(r"(?:https?|mailto):", href, re.I) and " ".join(text.split()) != href:
                    href = re.sub(r"\s", "%20", href).replace("<", "%3C").replace(">", "%3E")
                    text = "[" + text.replace("[", "\\[").replace("]", "\\]") + "](<" + href + ">)"
                # A block inside phrasing content still separates words.
                out.append("\x00" + text + "\x00" if child.tag in _BLOCK else text)
        return "".join(out)

    @staticmethod
    def tidy(raw) -> str:
        lines = (re.sub(r"[ \t\n\r\f]+", " ", line).strip(" ") for line in raw.split("\x00"))
        return re.sub(r"\n{2,}", "\n", "\n".join(lines)).strip("\n")

    def block(self, kind, text="", **extra) -> Block:
        self.charge(text)
        details = {"epub_kind": kind}
        if self.print_page:
            details["print_page"] = self.print_page
        return Block(extra.pop("block_kind", "text"), text, engine=ENGINE, details=details, **extra)

    def image(self, node, name) -> Block | None:
        if not self.options.images:
            return None
        target = _resolve(name, node.attrs.get("src") or node.attrs.get("xlink:href") or node.attrs.get("href") or "")
        member = target[0] if target else None
        suffix = posixpath.splitext(member or "")[1].lower()
        if member not in self.members or suffix not in _IMAGES:
            self.warn("epub_image_unavailable")
            return None
        if member not in self.assets:
            data = self.read(member)
            self.budget += len(data)
            self.charge("")
            path = self.workspace / "assets" / f"epub-{len(self.assets) + 1}{suffix}"
            # Bytes are kept as they are: no decoding, so Core needs no Pillow.
            path.write_bytes(data)
            self.assets[member] = "assets/" + path.name
        block = self.block("image", " ".join(node.attrs.get("alt", "").split()), block_kind="image", asset=self.assets[member])
        block.details["origin_part"] = member
        return block

    def blocks(self, node, name) -> list[Block]:
        out: list[Block] = []
        run = Node("#run")

        def flush():
            if run.children:
                images: list[Node] = []
                text = self.tidy(self.inline(run, name, images))
                if text:
                    out.append(self.block("paragraph", text))
                out.extend(b for b in (self.image(i, name) for i in images) if b)
                run.children.clear()

        for child in node.children:
            if isinstance(child, str) or not self.is_block(child):
                run.children.append(child)
                continue
            flush()
            # A called note is content even when hidden: readers open it as a pop-up.
            if id(child) in self.labels:
                out.extend(self.note(child, name))
                continue
            if self.hidden(child):
                continue
            if child.kinds() & _NOTE:
                self.warn("epub_note_definition_unreferenced")
            out.extend(self.element(child, name))
        flush()
        return out

    def is_block(self, node) -> bool:
        if id(node) in self.labels:
            return True
        if node.kinds() & _BREAK:
            return False
        if node.tag in _BLOCK:
            return True
        return any(isinstance(c, Node) and self.is_block(c) for c in node.children) and node.tag not in _SKIP

    def element(self, node, name) -> list[Block]:
        tag = node.tag
        if re.fullmatch(r"h[1-6]", tag):
            images: list[Node] = []
            text = " ".join(self.tidy(self.inline(node, name, images)).split())
            out = [self.block("heading", text, level=int(tag[1]), role="body")] if text else []
            return out + [b for b in (self.image(i, name) for i in images) if b]
        if tag in {"ol", "ul"}:
            return self.list(node, name)
        if tag == "table":
            return self.table(node, name)
        if tag == "hr":
            return [self.block("rule", "---")]
        if tag == "pre":
            images = []
            text = self.inline(node, name, images).replace("\x00", "\n").strip("\n")
            fence = "`" * max(3, 1 + max((len(run) for run in re.findall("`+", text)), default=0))
            out = [self.block("code", f"{fence}\n{text}\n{fence}")] if text.strip() else []
            return out + [b for b in (self.image(i, name) for i in images) if b]
        inner = self.blocks(node, name)
        return self.prefixed("quote", inner, "> ", "> ") if tag == "blockquote" else inner

    def prefixed(self, kind, blocks, first, rest) -> list[Block]:
        """One text block per run of text; images stay blocks of their own, since only they carry the asset."""
        out, run = [], []

        def flush():
            if run:
                text = ("\n" if kind == "list_item" else "\n\n").join(run)
                mark = first if not out else rest
                out.append(self.block(kind, mark + re.sub(r"\n(?=(\n)?)", lambda m: "\n" + (rest.rstrip() if m[1] else rest), text)))
                run.clear()

        for item in blocks:
            if item.kind == "image":
                flush()
                out.append(item)
            else:
                run.append(self.flat(item))
        flush()
        return out

    def flat(self, block) -> str:
        if block.kind == "table":
            return table_markdown(block.rows, max_cells=self.options.max_cells)
        return "#" * block.level + " " + block.text if block.level else block.text

    def list(self, node, name) -> list[Block]:
        out: list[Block] = []
        start = node.attrs.get("start", "")
        number = int(start) if re.fullmatch(r"-?\d{1,9}", start) else 1
        for child in node.children:
            if isinstance(child, str) and not child.strip():
                continue
            if not isinstance(child, Node) or child.tag != "li" or id(child) in self.labels:
                holder = Node("#run")
                holder.children.append(child)
                out.extend(self.blocks(holder, name))
                number += isinstance(child, Node) and child.tag == "li"
                continue
            if self.hidden(child):
                continue
            if child.kinds() & _NOTE:
                self.warn("epub_note_definition_unreferenced")
            value = child.attrs.get("value", "")
            if re.fullmatch(r"-?\d{1,9}", value):
                number = int(value)
            marker = f"{number}. " if node.tag == "ol" else "- "
            out.extend(self.prefixed("list_item", self.blocks(child, name), marker, " " * len(marker)))
            number += 1
        return out

    def table(self, node, name) -> list[Block]:
        rows: list[list[str]] = []
        covered: dict[tuple[int, int], bool] = {}
        after: list[Block] = []    # images and notes found in cells
        before: list[Block] = []   # caption and stray content

        def stray(child):
            """Content outside any cell is invalid, but it is still the book's text."""
            holder = Node("#run")
            holder.children.append(child)
            before.extend(self.blocks(holder, name))

        def lines(parent):
            for child in parent.children:
                if isinstance(child, str) or child.tag not in {"tr", "thead", "tbody", "tfoot", "td", "th", "caption"}:
                    stray(child)
                elif not self.hidden(child):
                    if child.tag == "tr":
                        yield child
                    elif child.tag == "caption":
                        before.extend(self.blocks(child, name))
                    elif child.tag in {"td", "th"}:
                        line = Node("tr")
                        line.children.append(child)
                        yield line
                    else:
                        yield from lines(child)

        for y, line in enumerate(lines(node)):
            row: list[str] = []
            for cell in line.children:
                if not isinstance(cell, Node) or cell.tag not in {"td", "th"}:
                    stray(cell)
                    continue
                if self.hidden(cell):
                    continue
                while (y, len(row)) in covered:
                    row.append("")
                wide, tall = (min(int(v), 1000) if re.fullmatch(r"[1-9]\d{0,5}", v) else 1
                              for v in (cell.attrs.get("colspan", ""), cell.attrs.get("rowspan", "")))
                if wide > 1 or tall > 1:
                    self.warn("epub_table_merged_cells_need_review")
                self.cells += wide * tall
                if self.cells > self.options.max_cells:
                    raise ConversionError("resource_limit", "Tabela do EPUB excede limite de células")
                for below in range(1, tall):
                    for side in range(wide):
                        covered[(y + below, len(row) + side)] = True
                inner = self.blocks(cell, name)
                apart = [b for b in inner if b.kind == "image" or "note_family" in b.details]
                after.extend(apart)
                row.append("\n".join(self.flat(b) for b in inner if b not in apart))
                row.extend([""] * (wide - 1))
            rows.append(row)
        rows = [row for row in rows if row]
        grid = [self.block("table", block_kind="table", rows=rows)] if any(any(r) for r in rows) else []
        return before + grid + after

    def note(self, node, name) -> list[Block]:
        label = self.labels[id(node)]
        # The marker element itself ("li", "aside", "p") only contributes its content.
        out = self.prefixed("note", self.blocks(node, name), label + ": ", "    ")
        if not out:
            out = [self.block("note", label + ":")]
        for block in out:
            block.details["note_family"] = "endnote" if node.kinds() & _ENDNOTE else "footnote"
            block.details["note_id"] = node.attrs.get("id", "")
        return out


def extract(path: Path, workspace: Path, options: Options, document: Document) -> None:
    if options.legacy:
        from .legacy import extract as legacy
        return legacy(path, workspace, options, document)
    check_archive(path, options)
    with zipfile.ZipFile(path) as archive:
        reader = _Reader(archive, workspace, options, document)
        trees: list[tuple[str, Node] | None] = []
        for number, (name, media) in enumerate(reader.spine(), 1):
            page = reader.page = Page(number, "native")
            document.pages.append(page)
            if name not in reader.members:
                page.warnings.append("epub_spine_item_missing")
                trees.append(None)
            elif media.startswith("image/"):
                root = Node("#root")
                root.children.append(Node("img", [("src", posixpath.basename(name))]))
                trees.append((name, root))
            else:
                trees.append((name, reader.load(name)))
        reader.link_notes([t for t in trees if t])
        for page, tree in zip(document.pages, trees):
            reader.page = page
            if tree is None:
                continue
            page.blocks = reader.blocks(tree[1], tree[0])
            text = "\n".join(reader.flat(b) for b in page.blocks if b.kind != "image")
            page.metrics.update(text_metrics(text))
            if page.metrics["suspect"]:
                page.warnings.append("unicode_suspect")
