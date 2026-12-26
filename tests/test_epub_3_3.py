# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""3.3.0: native EPUB reader, without the legacy engine or any optional module."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from traslado.errors import ConversionError
from traslado.formats import extract
from traslado.model import Document, Options
from traslado.render import layout
from traslado.runner import execute

NS = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
CONTAINER = ('<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
             '<rootfile full-path="OPS/livro.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')


def page(body):
    return f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html {NS}><head><title>t</title></head><body>{body}</body></html>'


def book(target, chapters, extra=None, order=None, manifest=""):
    items = "".join(f'<item id="c{i}" href="{n.replace(" ", "%20")}" media-type="application/xhtml+xml"/>' for i, n in enumerate(chapters))
    spine = "".join(f'<itemref idref="{i}"/>' for i in (order or [f"c{i}" for i in range(len(chapters))]))
    with zipfile.ZipFile(target, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OPS/livro.opf", f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><manifest>{items}{manifest}</manifest><spine>{spine}</spine></package>')
        for name, body in chapters.items():
            z.writestr("OPS/" + name, body if isinstance(body, bytes) else page(body))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return target


class EpubNativo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def convert(self, chapters, **kw):
        options = Options(**kw.pop("options", {}))
        source = book(self.dir / "livro.epub", chapters, **kw)
        document = Document("livro.epub", "0" * 64)
        extract(source, self.dir, options, document)
        return document, layout(document).markdown

    def codes(self, document):
        return {w for p in document.pages for w in p.warnings}

    def test_ordem_do_spine_titulos_e_texto(self):
        doc, md = self.convert({"b.xhtml": "<h2>Segundo</h2><p>fim</p>", "a.xhtml": "<h1>Primeiro  <i>título</i></h1><p>Ação&nbsp;civil\n de <b>classe</b>.<br/>Linha</p>"},
                               order=["c1", "c0"])
        self.assertLess(md.index("# Primeiro título"), md.index("## Segundo"))
        self.assertIn("Ação\u00a0civil de classe.\nLinha", md)
        self.assertEqual([p.number for p in doc.pages], [1, 2])
        self.assertEqual(self.codes(doc), set())

    def test_nota_ligada_entre_capitulos_e_chamada_unica(self):
        doc, md = self.convert({
            "um.xhtml": '<p>Texto<sup><a epub:type="noteref" href="notas.xhtml#n1">7</a></sup> segue<a href="#r1">*</a>.</p>'
                        '<aside epub:type="footnote" id="r1"><p>Rodapé.</p><p>Outro.</p></aside>',
            "notas.xhtml": '<ol><li id="n1" epub:type="endnote"><p>Nota final. <a role="doc-backlink" href="um.xhtml">volta</a></p></li></ol>'
                           '<aside epub:type="footnote" id="solta"><p>Sem chamada.</p></aside>'})
        self.assertIn("Texto[^e1] segue[^2].", md)
        self.assertIn("[^2]: Rodapé.\n\n    Outro.", md)
        self.assertIn("[^e1]: Nota final.\n", md)
        self.assertNotIn("volta", md)
        self.assertIn("Sem chamada.", md)
        self.assertEqual(self.codes(doc), {"epub_note_definition_unreferenced"})

    def test_lista_aninhada_citacao_codigo_e_link(self):
        _, md = self.convert({"a.xhtml": '<ol start="3"><li>três<ul><li>sub</li></ul></li><li><p>quatro</p></li></ol>'
                                         '<blockquote><p>um</p><p>dois</p></blockquote><pre>a\n  b</pre>'
                                         '<p>ver <a href="https://ex.org/a b">sítio</a> e <a href="b.xhtml">interno</a></p>'})
        self.assertIn("3. três\n   - sub\n\n4. quatro", md)
        self.assertIn("> um\n>\n> dois", md)
        self.assertIn("```\na\n  b\n```", md)
        self.assertIn("[sítio](<https://ex.org/a%20b>) e interno", md)

    def test_tabela_com_mesclagem(self):
        doc, _ = self.convert({"a.xhtml": '<table><caption>Quadro</caption><tr><th colspan="2">T</th></tr><tr><td rowspan="2">a</td><td>b</td></tr><tr><td>c</td></tr></table>'})
        caption, table = doc.pages[0].blocks
        self.assertEqual(caption.text, "Quadro")
        self.assertEqual(table.rows, [["T", ""], ["a", "b"], ["", "c"]])
        self.assertEqual(self.codes(doc), {"epub_table_merged_cells_need_review"})

    def test_imagem_uma_vez_em_disco_e_externa_nao_baixada(self):
        doc, md = self.convert({"cap 1.xhtml": '<p>x <img src="img/a%20b.png" alt="Selo"/></p><ul><li>i<img src="img/a%20b.png"/></li></ul><img src="https://ex.org/z.png"/>'},
                               extra={"OPS/img/a b.png": b"\x89PNG"})
        self.assertEqual(md.count("](assets/epub-1.png)"), 2)
        self.assertEqual((self.dir / "assets/epub-1.png").read_bytes(), b"\x89PNG")
        self.assertEqual(self.codes(doc), {"image_semantics_unverified", "epub_image_unavailable"})

    def test_pagina_impressa_fica_na_proveniencia_e_fora_do_texto(self):
        doc, md = self.convert({"a.xhtml": '<p>antes</p><span epub:type="pagebreak" title="12"></span><p>depois</p>'})
        self.assertNotIn("12", md)
        self.assertEqual([b.details.get("print_page") for b in doc.pages[0].blocks], [None, "12"])
        self.assertEqual(doc.pages[0].metrics["print_pages"], ["12"])

    def test_oculto_ausente_e_vazio(self):
        doc, md = self.convert({"a.xhtml": '<nav hidden=""><p>índice</p></nav><p/><a id="x"/><p>visível</p>'}, order=["c0", "c9"])
        self.assertNotIn("índice", md)
        self.assertIn("visível", md)
        self.assertEqual(self.codes(doc), {"epub_hidden_content_omitted", "epub_spine_item_missing"})

    def test_nada_some_em_marcacao_irregular(self):
        for body, wanted in (
                ("<table>SOLTO<tr>LINHA<td>a</td></tr><td>SEMTR</td></table>", ("SOLTO", "LINHA", "SEMTR")),
                ("<p><![CDATA[a < DENTRO]]></p>", ("a < DENTRO",)),
                ('<p>x<a href="#n">1</a></p><aside hidden="" epub:type="footnote" id="n">OCULTA</aside>', ("x[^1]", "[^1]: OCULTA")),
                ('<p>x<a href="#n">1</a></p><aside epub:type="footnote" id="n"/>', ("[^1]:",)),
                ('<table><tr><td>c<a href="#n">1</a><aside epub:type="footnote" id="n">NOTA</aside></td></tr></table>', ("| c[^1] |\n\n[^1]: NOTA",)),
                ('<script src="x"/><style/><p>DEPOIS</p>', ("DEPOIS",))):
            md = self.convert({"a.xhtml": body})[1]
            for text in wanted:
                self.assertIn(text, md, body)
        doc, md = self.convert({"a.xhtml": '<div epub:type="pagebreak">5</div><pre>c<img src="i.png"/></pre>'}, extra={"OPS/i.png": b"x"})
        self.assertIn("](assets/epub-1.png)", md)
        self.assertEqual(doc.pages[0].blocks[0].details["print_page"], "5")

    def test_marcacao_defeituosa_nao_apaga_o_capitulo(self):
        raw = b"<html><head><title>T</title><body><p>DEPOIS</p><noscript><p>ALT</p></noscript></body></html>"
        for body, wanted in ((raw, "DEPOIS\n\nALT"), (b"<html><head><title>T</title><span>DEPOIS</span></html>", "DEPOIS"),
                             (b"<html><head>DEPOIS</html>", "DEPOIS"), (b"<html><body><!-- <![CDATA[ --><p>DEPOIS<!-- ]]> --></body></html>", "DEPOIS")):
            doc, md = self.convert({"a.xhtml": body})
            self.assertIn(wanted, md)
            self.assertEqual(self.codes(doc), {"epub_markup_recovered"})
        doc, md = self.convert({"a.xhtml": "<!-- <![CDATA[ --><p>DEPOIS&eacute;&nbsp;</p><!-- ]]> -->"})
        self.assertIn("DEPOISé", md)
        self.assertEqual(self.codes(doc), set())
        with self.assertRaises(ConversionError) as caught:
            self.convert({"a.xhtml": "<p>&#" + "9" * 4301 + ";</p>"})
        self.assertEqual(caught.exception.code, "malformed")
        with self.assertRaises(ConversionError) as caught:
            self.convert({"a.xhtml": b'<!DOCTYPE html [<!ENTITY a "x">]><html><body>&a;</body></html>'})
        self.assertEqual(caught.exception.code, "malformed")
        with self.assertRaises(ConversionError) as caught:
            self.convert({"a.xhtml": "<style>p{}<p>SUMIRIA</p>"})
        self.assertEqual(caught.exception.code, "malformed")

    def test_notas_saem_como_definicao_propria(self):
        note = '<aside role="doc-footnote" id="n">NOTA</aside>'
        call = '<p>A<a href="#n">1</a></p>'
        for body, wanted in ((f"{call}<h2>T{note}</h2>", "## T\n\n[^1]: NOTA"), (f"{call}<pre>c{note}</pre>", "```\n\n[^1]: NOTA"),
                             (f"{call}<ul><li>i{note}</li></ul>", "- i\n\n[^1]: NOTA"),
                             (f"{call}<blockquote>q{note}</blockquote>", "> q\n\n[^1]: NOTA"),
                             ('<p>x<a href="#a">1</a><a href="#n">2</a></p><aside role="doc-footnote" id="a">UM' + note + "</aside>",
                              "[^1]: UM\n\n[^2]: NOTA"),
                             ('<p>x<a href="#n">1</a> <span epub:type="footnote" id="n">NOTA</span> fim</p>', "x[^1] fim\n\n[^1]: NOTA"),
                             ('<p>A<a xmlns:o="http://www.idpf.org/2007/ops" o:type="noteref" href="#n">1</a></p><p id="n">NOTA</p>',
                              "A[^1]\n\n[^1]: NOTA"),
                             ('<p>A<a epub:type="noteref" href="#n">1</a></p><span id="n">NOTA</span>', "A[^1]\n\n[^1]: NOTA"),
                             ('<p>A<a epub:type="noteref" href="#n">1</a></p><p><a id="n" href="#r">1</a> NOTA</p>', "A[^1]\n\n[^1]: 1 NOTA"),
                             (f'<a epub:type="noteref" href="#n"><p>1</p></a>{note}', "[^1]\n\n[^1]: NOTA"),
                             ('<div xmlns:o="http://www.idpf.org/2007/ops"/><p>A<a href="#n">1</a></p>'
                              '<aside xmlns:o="urn:x" o:type="footnote" id="n">CORPO</aside>', "A1\n\nCORPO")):
            doc, md = self.convert({"a.xhtml": body})
            self.assertIn(wanted, md)
            self.assertEqual(self.codes(doc), set(), body)

    def test_nota_fora_do_spine_e_chamada_sem_definicao(self):
        call = '<p>A<a epub:type="noteref" href="notas.xhtml#n">1</a><a epub:type="noteref" href="#nada">2</a></p>'
        doc, md = self.convert({"a.xhtml": call, "notas.xhtml": '<aside role="doc-footnote" id="n">NOTA</aside>'}, order=["c0"])
        self.assertIn("A[^1]2\n\n[^1]: NOTA", md)
        self.assertEqual(self.codes(doc), {"epub_note_outside_reading_order", "epub_note_reference_unresolved"})

        doc, md = self.convert({"a.xhtml": '<p>A<a href="notas.xhtml#n">1</a> <a href="b.xhtml#x">2</a></p>', "b.xhtml": '<p id="x">B</p>',
                                "notas.xhtml": '<aside role="doc-footnote" id="n">NOTA</aside>'}, order=["c0"])
        self.assertIn("A[^1] 2\n\n[^1]: NOTA", md)
        self.assertEqual(self.codes(doc), {"epub_note_outside_reading_order"})
        self.assertEqual(len(doc.pages), 2)

        doc, md = self.convert({"a.xhtml": '<p>A<a href="notas.xhtml#n">1</a><a epub:type="noteref" href="notas.xhtml">2</a></p>',
                                "notas.xhtml": '<aside role="doc-footnote"><span id="n">NOTA</span></aside>'}, order=["c0"])
        self.assertIn("A[^1]2\n\n[^1]: NOTA", md)
        self.assertEqual(self.codes(doc), {"epub_note_outside_reading_order", "epub_note_reference_unresolved"})

    def test_entidade_em_atributo_e_conteudo_em_elemento_vazio(self):
        body = ('<p>A<a href="#n&eacute;">1</a></p><aside role="doc-footnote" id="n">ERRADA</aside>'
                '<aside role="doc-footnote" id="n&#233;">CERTA</aside><p>X<br>Y</br>Z</p><hr>W</hr><p>&naoexiste;</p>')
        doc, md = self.convert({"a.xhtml": body.replace("<p>&naoexiste;</p>", "")})
        self.assertIn("[^1]: CERTA", md)
        self.assertIn("X\nYZ\n\n---\n\nW", md)
        self.assertEqual(self.codes(doc), {"epub_note_definition_unreferenced"})
        self.assertIn("epub_markup_recovered", self.codes(self.convert({"a.xhtml": body})[0]))

    def test_quarta_revisao(self):
        doc, _ = self.convert({"a.xhtml": '<p>A<a href="notas.xhtml#n">1</a></p>', "notas.xhtml": b'<aside role="doc-footnote" id="n">NOTA<style>'}, order=["c0"])
        self.assertEqual(self.codes(doc), {"epub_note_reference_unresolved"})
        doc, md = self.convert({"a.xhtml": "<p>ANTES</p><head><p>MEIO</p></head><p>DEPOIS</p>"})
        self.assertIn("ANTES\n\nMEIO\n\nDEPOIS", md)
        self.assertEqual(self.codes(doc), {"epub_markup_recovered"})
        doc, md = self.convert({"a.xhtml": '<p>A<a href="notas.xht#n">1</a></p>', "notas.xht": '<aside role="doc-footnote" id="n">NOTA</aside>'}, order=["c0"])
        self.assertIn("A[^1]\n\n[^1]: NOTA", md)
        import time
        for bomb in ("<!--", "<![CDATA[", "<?a ", "&a", "<a b='", "<", "</", "<!a", "&#x"):
            start = time.perf_counter()
            try:
                self.convert({"a.xhtml": bomb * 60000 + "<p>FINAL</p>"})
            except ConversionError as exc:
                self.assertIn(exc.code, {"malformed", "resource_limit"}, bomb)
            self.assertLess(time.perf_counter() - start, 10, bomb)

    def test_imagem_no_inicio_da_nota_e_do_item(self):
        _, md = self.convert({"a.xhtml": '<p>A<a href="#n">1</a></p><aside role="doc-footnote" id="n"><img src="i.png"/><p>NOTA</p></aside>'
                                         '<ul><li><img src="i.png"/>item</li></ul>'}, extra={"OPS/i.png": b"x"})
        self.assertRegex(md, r"\[\^1\]:\n\n!\[[^]]+\]\(assets/epub-1.png\)\n\n    NOTA\n\n- item\n\n!")

    def test_muitas_chamadas_para_a_mesma_nota(self):
        import time
        n, start = 8000, time.perf_counter()
        md = self.convert({"a.xhtml": "<p>" + '<a epub:type="noteref" href="#n">1</a>' * n + '</p><p id="n">' + "<span>T</span>" * n + "</p>"})[1]
        self.assertEqual(md.count("[^1]"), n + 1)
        self.assertLess(time.perf_counter() - start, 20)    # quadratic cost took over a minute

    def test_item_repetido_no_spine(self):
        doc, md = self.convert({"a.xhtml": '<p>A<a href="#n">1</a></p><aside role="doc-footnote" id="n">N</aside>'}, order=["c0", "c0"])
        self.assertIn("A[^1]\n\n[^1]: N\n\nA[^2]\n\n[^2]: N", md)
        self.assertEqual(self.codes(doc), set())

    def test_tabela_aninhada_mesclagem_extrema_e_orcamento(self):
        doc, md = self.convert({"a.xhtml": "<table><tr><td><table><tr><td>A&amp;B</td><td>C</td></tr></table></td></tr></table>"})
        self.assertIn("| A&amp;B \\| C |", md)
        self.assertEqual(self.codes(doc), {"epub_nested_table_flattened"})
        for span in ("1000000", "900"):
            with self.assertRaises(ConversionError) as caught:
                self.convert({"a.xhtml": f'<table><tr><td colspan="{span}">X</td></tr></table>'}, options={"max_cells": 2})
            self.assertEqual(caught.exception.code, "resource_limit")
        nested = "<ul><li>" * 40 + "texto " * 60 + "</li></ul>" * 40
        self.assertIn("texto texto", self.convert({"a.xhtml": nested}, options={"max_output_bytes": 1000})[1])

    def test_codificacao_declarada(self):
        raw = f'<?xml version="1.0" encoding="iso-8859-1"?><html {NS}><body><p>Ação</p></body></html>'.encode("latin-1")
        self.assertIn("Ação", self.convert({"a.xhtml": raw})[1])

    def test_recusas(self):
        drm = ('<encryption><EncryptedData><EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/></EncryptedData></encryption>')
        font = '<encryption><EncryptedData><EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/></EncryptedData></encryption>'
        for extra, options, code in (({"META-INF/encryption.xml": drm}, {}, "encrypted"), (None, {"max_output_bytes": 100}, "resource_limit")):
            with self.assertRaises(ConversionError) as caught:
                self.convert({"a.xhtml": "<p>" + "x" * 200 + "</p>"}, extra=extra, options=options)
            self.assertEqual(caught.exception.code, code)
        self.assertIn("ok", self.convert({"a.xhtml": "<p>ok</p>"}, extra={"META-INF/encryption.xml": font})[1])
        with self.assertRaises(ConversionError) as caught:
            self.convert({"a.xhtml": "<div>" * 300 + "x"})
        self.assertEqual(caught.exception.code, "resource_limit")

    def test_ponta_a_ponta_nos_dois_esquemas(self):
        source = book(self.dir / "livro.epub", {"a.xhtml": '<h1>T</h1><p>Corpo<a epub:type="noteref" href="#n">1</a></p>'
                                                           '<table><tr><td>a|b</td></tr></table><aside epub:type="footnote" id="n">Nota</aside>'})
        for schema in (1, 2):
            result = execute(source, self.dir / f"s{schema}", Options(chunks=True), schema=schema)
            target = Path(result["output"])
            md = (target / "document.md").read_bytes().decode("utf-8")
            data = json.loads((target / "document.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "complete", data)
            self.assertIn("Corpo[^1]", md)
            self.assertIn("[^1]: Nota", md)
            for line in next(target.rglob("*.jsonl")).read_text(encoding="utf-8").splitlines():
                self.assertIn("chunk_id", json.loads(line))


if __name__ == "__main__":
    unittest.main()
