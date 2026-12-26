# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Native EPUB 2/3 reader: spine order, headings, lists, tables, images and linked notes. Stdlib only, no network."""
from __future__ import annotations

from html import escape
from html.entities import html5
from html.parser import HTMLParser
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
from xml.parsers import expat
import zipfile

from .errors import ConversionError
from .formats import _note_label, decode_text_source
from .model import Block, Document, Options, Page, text_metrics
from .render import table_markdown
from .safety import check_archive

ENGINE = "epub"
MAX_DEPTH = 200
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_SKIP = {"head", "script", "style", "template"}
_BLOCK = {"address", "article", "aside", "blockquote", "body", "center", "dd", "details", "div", "dl", "dt", "figcaption",
          "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr", "html", "li", "main",
          "nav", "ol", "p", "pre", "section", "summary", "table", "ul"}
# A note found inside one of these (or inside phrasing content) is printed after it, as a definition of its own.
_WHOLE = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "pre", "table", "li", "dt", "dd", "blockquote", "figcaption", "summary"}
_NOTE_TARGET = {"aside", "dd", "div", "li", "p", "section"}
_OPS = "http://www.idpf.org/2007/ops"
_CHAPTER = {"application/xhtml+xml", "text/html", "application/xml", "text/x-oeb1-document"}
_MEDIA = {"audio", "video", "iframe", "object", "embed", "canvas"}
_NOTE = {"footnote", "endnote", "rearnote", "doc-footnote", "doc-endnote"}
_ENDNOTE = {"endnote", "rearnote", "doc-endnote"}
_CALL = {"noteref", "doc-noteref"}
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


def _strict(text: str) -> Node:
    """Well-formed XHTML, read as XML: namespaces, comments and CDATA have their exact meaning."""
    root = Node("#root")
    opened = [root]
    unknown: list[str] = []

    def start(tag, attrs):
        if len(opened) > MAX_DEPTH:
            raise ConversionError("resource_limit", "EPUB com elementos aninhados demais")
        names = {f"{_OPS} type": "epub:type", "http://www.w3.org/1999/xlink href": "xlink:href"}
        node = Node(tag.rsplit(" ", 1)[-1].lower(), [(names.get(k, k if " " not in k else ""), v) for k, v in attrs.items()])
        opened[-1].children.append(node)
        opened.append(node)

    def end(tag):
        node = opened.pop()
        if node.tag in _VOID:    # "<br>text</br>" is well-formed: the text belongs to what surrounds it
            opened[-1].children.extend(node.children)
            node.children = []

    def named(match):
        """No DTD is ever opened, so names such as &nbsp; become references before parsing, in attributes too."""
        name = match[1]
        if name is None or name in {"amp", "lt", "gt", "quot", "apos"}:
            return match[0]
        if name + ";" not in html5:
            unknown.append(name)
            return match[0]
        return "".join(f"&#{ord(c)};" for c in html5[name + ";"])

    def declared(*_):
        raise ConversionError("malformed", "Entidade XML não permitida no EPUB")

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = lambda data: opened[-1].children.append(data)
    parser.EntityDeclHandler = declared
    parser.Parse(_ENTITY.sub(named, text), True)
    if unknown:
        raise expat.ExpatError("Entidade desconhecida: " + unknown[0][:40])
    for head in (node for node in root.walk() if node.tag == "head"):
        def text_in(node):
            return any(isinstance(c, str) and c.strip() for c in node.children)
        if text_in(head) or any(n.tag in _BLOCK or n.tag not in _SKIP | {"title"} and text_in(n) for n in head.walk() if n is not head):
            raise expat.ExpatError("Texto do livro dentro de head")
    return root


# "\\Z": an unclosed section is read once to the end, not once for each opening.
_ENTITY = re.compile(r"<!--.*?(?:-->|\Z)|<!\[CDATA\[.*?(?:\]\]>|\Z)|<\?.*?(?:\?>|\Z)|&([A-Za-z][A-Za-z0-9]*);", re.S)


class _Tree(HTMLParser):
    """Recovery of a chapter that is not well-formed XML."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.open = [self.root]

    def leave_head(self):
        # Content ends an unclosed <head>, as in any reader.
        head = next((i for i, node in enumerate(self.open) if node.tag == "head"), None)
        if head is not None:
            del self.open[head:]

    def handle_starttag(self, tag, attrs):
        tag = tag.rsplit(":", 1)[-1]
        if tag not in {"title", "meta", "link", "base", "style", "script", "template"}:
            self.leave_head()
        if tag == "p" and self.open[-1].tag == "p":
            self.open.pop()
        node = Node(tag, attrs)
        self.open[-1].children.append(node)
        if tag not in _VOID:
            if len(self.open) > MAX_DEPTH:
                raise ConversionError("resource_limit", "EPUB com elementos aninhados demais")
            self.open.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        # "<p/>" and "<a id=.../>" are complete elements in XHTML.
        if tag.rsplit(":", 1)[-1] not in _VOID:
            self.open.pop()

    def handle_endtag(self, tag):
        tag = tag.rsplit(":", 1)[-1]
        for index in range(len(self.open) - 1, 0, -1):
            if self.open[index].tag == tag:
                self.unclosed(self.open[index + 1:])
                del self.open[index:]
                return

    def handle_data(self, data):
        if self.open[-1].tag == "head" and data.strip():
            self.leave_head()
        self.open[-1].children.append(data)

    @staticmethod
    def unclosed(nodes):
        """What an unclosed skipped element swallowed cannot be told from its own content."""
        if any(node.tag in _SKIP - {"head"} or node.tag == "title" for node in nodes):
            raise ConversionError("malformed", "Capítulo do EPUB com marcação não encerrada")

    @classmethod
    def read(cls, text: str) -> Node:
        tree = cls()
        # HTMLParser drops CDATA sections, whose content is plain text; those inside comments stay comments.
        def section(match):
            if match[1] is not None:
                return escape(match[1], quote=False)
            if not match[0].endswith("-->"):
                raise ConversionError("malformed", "Capítulo do EPUB com comentário não encerrado")
            return ""

        text = re.sub(r"<!--.*?(?:-->|\Z)|<!\[CDATA\[(.*?)(?:\]\]>|\Z)", section, text, flags=re.S)
        try:
            tree.feed(text)
            tree.close()
        except ValueError as exc:    # e.g. a numeric reference with thousands of digits
            raise exc if isinstance(exc, ConversionError) else ConversionError("malformed", str(exc)[:200]) from exc
        tree.unclosed(tree.open)
        return tree.root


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
        self.cells = self.budget = self.in_cell = 0
        self.aside: dict[str, tuple[Page, Node] | None] = {}
        self.parents: dict[int, dict[int, Node]] = {}
        self.media: dict[str, str] = {}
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

    def charge(self, size):
        self.budget += size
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
            manifest[item.get("id")] = (target[0] if target else None, (item.get("media-type") or "").strip().lower())
        self.media = {name: media for name, media in manifest.values() if name}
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
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        try:
            return _strict(text)
        except expat.ExpatError:
            self.warn("epub_markup_recovered")
            return _Tree.read(text)

    def outside(self, name) -> tuple[Page, Node] | None:
        """A chapter left out of the reading order, read once and only because a link points into it."""
        if name not in self.aside:
            calling, self.page = self.page, Page(0, "native")
            try:
                self.aside[name] = (self.page, self.load(name))
            except ConversionError as exc:
                if exc.code == "resource_limit":
                    raise
                self.aside[name] = None
            finally:
                self.page = calling
        return self.aside[name]

    def above(self, node, root):
        """The node and its ancestors, from the inside out."""
        if id(root) not in self.parents:
            self.parents[id(root)] = {id(child): up for up in root.walk() for child in up.children if isinstance(child, Node)}
        while node is not None:
            yield node
            node = self.parents[id(root)].get(id(node))

    def note_of(self, target, root, marked, call, call_root) -> Node | None:
        """The note at a target: the marked note that holds it or, for a marked call, the paragraph or item around it."""
        chain = list(self.above(target, root))
        note = next((node for node in chain if node.kinds() & _NOTE), None)
        if note is None and marked:
            note = next((node for node in chain if node.tag in _NOTE_TARGET), None)
            if note is None or note is not target and note.tag in {"div", "section"}:
                note = target if target.tag not in _BLOCK and target.tag != "a" else None
            if root is call_root and any(node is note for node in self.above(call, call_root)):
                return None
        return note

    def link_notes(self, trees):
        """Number the notes in calling order. A note is one the book itself marks, on the call or on the note."""
        first: dict[tuple[str, str], Node] = {}

        def index(name, root):
            own = {node.attrs["id"]: node for node in root.walk() if node.attrs.get("id")}
            for key, node in own.items():
                first.setdefault((name, key), node)
            return own

        local = [index(*tree) if tree else {} for tree in trees]
        loaded = {tree[0] for tree in trees if tree}
        outer: dict[tuple[str, str], Node] = {}
        opened: set[str] = set()
        roots: dict[str, Node] = {}
        for tree in trees:
            if tree:
                roots.setdefault(*tree)
        for number, tree in enumerate(trees):    # grows: a note may live in a file left out of the reading order
            if tree is None:
                continue
            name, root = tree
            self.page = self.document.pages[number]
            for node in root.walk():
                if node.tag != "a" or node.kinds() & _BACK:
                    continue
                marked = bool(node.kinds() & _CALL)
                target = _resolve(name, node.attrs.get("href", ""))
                if target is None or not target[1]:
                    if marked:
                        self.warn("epub_note_reference_unresolved")
                    continue
                other = None
                if target[0] not in loaded and target[0] in self.members and self.media.get(target[0]) in _CHAPTER:
                    other = self.outside(target[0])
                    if other is None and not marked:
                        self.warn("epub_note_reference_unresolved")    # it may hold a note, and cannot be read
                    if other and target[0] not in opened:
                        opened.add(target[0])
                        outer.update({(target[0], n.attrs["id"]): n for n in other[1].walk() if n.attrs.get("id")})
                note = (local[number].get(target[1]) if target[0] == name else first.get(target)) or outer.get(target)
                if note is not None:
                    where = root if target[0] == name else other[1] if other else roots[target[0]]
                    note = self.note_of(note, where, marked, node, root)
                if note is None:
                    if marked:
                        self.warn("epub_note_reference_unresolved")
                    continue
                if other:
                    if len(trees) >= self.options.max_pages:
                        raise ConversionError("resource_limit", "EPUB excede limite de páginas")
                    page, tree_root = other
                    page.number = len(trees) + 1
                    page.warnings.append("epub_note_outside_reading_order")
                    self.document.pages.append(page)
                    trees.append((target[0], tree_root))
                    local.append(index(*trees[-1]))
                    loaded.add(target[0])
                    roots[target[0]] = tree_root
                if id(note) not in self.labels:
                    self.labels[id(note)] = _note_label("endnote" if note.kinds() & _ENDNOTE else "footnote",
                                                        str(len(self.labels) + 1))
                self.refs[id(node)] = self.labels[id(note)]
        for tree in trees:
            if tree:
                self.hoist(tree[1], None)

    def hoist(self, node, queue):
        """Move notes out of titles, paragraphs, lists, tables and other notes, to right after them."""
        kept = []
        for child in node.children:
            if isinstance(child, str):
                kept.append(child)
                continue
            note = id(child) in self.labels
            if queue is not None:
                (queue if note else kept).append(child)
                self.hoist(child, queue)
                continue
            kept.append(child)
            found = [] if note or child.tag in _WHOLE or child.tag not in _BLOCK and child.tag not in {"#root", "head"} else None
            self.hoist(child, found)
            kept.extend(found or [])
        node.children = kept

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
            self.charge(len(data))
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
        if node.kinds() & _BREAK or id(node) in self.refs:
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
        started = False

        def flush():
            nonlocal started
            if run:
                text = ("\n" if kind == "list_item" else "\n\n").join(run)
                mark = rest if started else first
                started = True
                out.append(self.block(kind, mark + re.sub(r"\n(?=(\n)?)", lambda m: "\n" + (rest.rstrip() if m[1] else rest), text)))
                run.clear()

        for item in blocks:
            if item.kind == "image":
                flush()
                if not started:
                    out.append(self.block(kind, first.rstrip()))
                    started = True
                out.append(item)
            else:
                run.append(self.flat(item))
        flush()
        return out

    def flat(self, block) -> str:
        if block.kind == "table" and self.in_cell:
            # Markdown has no table inside a cell, and the outer table escapes the text once.
            self.warn("epub_nested_table_flattened")
            return "\n".join(" | ".join(row) for row in block.rows)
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
        after: list[Block] = []    # images found in cells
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
                spans = [cell.attrs.get(k, "").strip() for k in ("colspan", "rowspan")]
                if any(re.fullmatch(r"\d{7,}", v) for v in spans):
                    raise ConversionError("resource_limit", "Tabela do EPUB com mesclagem excessiva")
                # HTML itself caps colspan at 1000; the row cap only bounds rows that do not exist.
                wide, tall = (min(int(v), 1000) if re.fullmatch(r"[0-9]+", v) and int(v) else 1 for v in spans)
                if wide > 1 or tall > 1:
                    self.warn("epub_table_merged_cells_need_review")
                self.cells += wide * tall
                if self.cells > self.options.max_cells:
                    raise ConversionError("resource_limit", "Tabela do EPUB excede limite de células")
                for below in range(1, tall):
                    for side in range(wide):
                        covered[(y + below, len(row) + side)] = True
                self.in_cell += 1
                inner = self.blocks(cell, name)
                after.extend(b for b in inner if b.kind == "image")
                row.append("\n".join(self.flat(b) for b in inner if b.kind != "image"))
                self.in_cell -= 1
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
        reader.link_notes(trees)
        for page, tree in zip(document.pages, trees):
            reader.page = page
            if tree is None:
                continue
            page.blocks = reader.blocks(tree[1], tree[0])
            text = "\n".join(reader.flat(b) for b in page.blocks if b.kind != "image")
            reader.charge(len(text.encode("utf-8", "surrogatepass")))
            page.metrics.update(text_metrics(text))
            if page.metrics["suspect"]:
                page.warnings.append("unicode_suspect")
