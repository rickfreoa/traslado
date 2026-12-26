# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E2 (3.0.0): modelo v2 sobre o classic e projeção --schema 1 a partir dele.

Contrato: docs/contratos/modelo-v2.schema.json e scripts/validar_modelo_v2.py (congelados); projeção em
docs/contratos/projecao-schema1.md. Fixtures sintéticas públicas, construídas no próprio teste."""
from dataclasses import asdict
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from traslado import model_v2, worker
from traslado.formats import extract
from traslado.model import Document, Options
from traslado.render import layout

RAIZ = Path(__file__).resolve().parents[1]
TEM_PDF = importlib.util.find_spec("fitz") is not None and importlib.util.find_spec("PIL") is not None
TEM_OFFICE = all(importlib.util.find_spec(m) is not None for m in ("docx", "openpyxl", "pptx", "PIL"))
# No pacote de release (job do CI) não há scripts/: sem o validador e o gerador de fixtures, os testes que dependem
# deles são pulados; os de projeção e do worker rodam sempre.
VALIDADOR = RAIZ / "scripts" / "validar_modelo_v2.py"
GERADOR = RAIZ / "scripts" / "gerar_fixtures_derivacao.py"


def _validador():
    if not VALIDADOR.exists():
        return None
    spec = importlib.util.spec_from_file_location("validar_modelo_v2", VALIDADOR)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fixtures(destino: Path) -> list[Path]:
    """Fixtures públicas da E0 (gerar_fixtures_derivacao.py) mais texto, CSV e imagem."""
    arquivos = []
    fx = None
    if GERADOR.exists():
        spec = importlib.util.spec_from_file_location("fx", GERADOR)
        fx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fx)
    if fx and TEM_PDF:
        fx.pdf(destino)
        arquivos.append(destino / "deriv-pdf-tabela-imagem.pdf")
    if fx and TEM_OFFICE:
        fx.docx(destino), fx.xlsx(destino), fx.pptx(destino)
        arquivos += [destino / "deriv-docx-tabela-imagem.docx", destino / "deriv-xlsx-celulas.xlsx",
                     destino / "deriv-pptx-tabela.pptx"]
    (destino / "texto.txt").write_text("Primeira linha do texto.\n\nSegundo parágrafo, com acento.\n", encoding="utf-8")
    (destino / "tabela.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    arquivos += [destino / "texto.txt", destino / "tabela.csv"]
    if TEM_PDF:
        from PIL import Image
        Image.new("RGB", (64, 48), (200, 200, 200)).save(destino / "imagem.png")
        arquivos.append(destino / "imagem.png")
    return arquivos


def _converter(fonte: Path, work: Path, **opts) -> Document:
    options = Options(mode="native", **opts)
    doc = Document(fonte.name, hashlib.sha256(fonte.read_bytes()).hexdigest(),
                   options={k: v for k, v in asdict(options).items() if k not in ("legacy", "structure") or v})
    extract(fonte, work, options, doc)
    if any(p.warnings for p in doc.pages) or doc.warnings:
        doc.status = "partial"
    return doc


class ModeloV2E2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.V = _validador()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fontes = _fixtures(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _cada(self):
        for fonte in self.fontes:
            with self.subTest(fonte=fonte.name), tempfile.TemporaryDirectory() as w:
                doc = _converter(fonte, Path(w))
                yield fonte, doc, layout(doc)

    @unittest.skipUnless(VALIDADOR.exists(), "scripts/ ausente (pacote de release)")
    def test_v2_satisfaz_invariantes_e_estrutura(self):
        for fonte, doc, rend in self._cada():
            v2 = model_v2.para_v2(doc, rend)
            self.assertEqual(self.V.invariantes(v2), [])
            estrutura = self.V.estrutura(v2)
            if estrutura is not None:
                self.assertEqual(estrutura, [])

    def test_projecao_schema1_reproduz_o_classic(self):
        for fonte, doc, rend in self._cada():
            proj = model_v2.para_documento_v1(model_v2.para_v2(doc, rend), doc)
            outro = layout(proj)
            self.assertEqual(outro.markdown, rend.markdown)
            self.assertEqual(outro.refs, rend.refs)
            self.assertEqual(outro.atomic, rend.atomic)

    def test_render_map_literal_reproduz_o_markdown(self):
        for fonte, doc, rend in self._cada():
            v2 = model_v2.para_v2(doc, rend)
            blocos = {b["id"]: b for p in v2["pages"] for b in p["blocks"]}
            for ri in v2["render_map"]:
                if ri["transform"] not in ("literal", "soft_hyphen_join"):
                    continue
                texto, partes, pos = blocos[ri["block_id"]]["text"], [], ri["source_start"]
                for x in ri.get("removed", []):
                    partes.append(texto[pos:x["text_start"]])
                    pos = x["text_end"]
                partes.append(texto[pos:ri["source_end"]])
                self.assertEqual(rend.markdown[ri["char_start"]:ri["char_end"]], "".join(partes))

    def test_ids_deterministicos_e_independentes_de_opcoes_operacionais(self):
        fonte = self.fontes[0]
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            d1, d2 = _converter(fonte, Path(a)), _converter(fonte, Path(b), job_timeout=999)
            v1, v2 = model_v2.para_v2(d1, layout(d1)), model_v2.para_v2(d2, layout(d2))
        ids = lambda v: [x["id"] for p in v["pages"] for x in p["blocks"]]
        self.assertEqual(ids(v1), ids(v2))
        self.assertEqual(v1["config"]["config_sha256"], v2["config"]["config_sha256"])

    @unittest.skipUnless(TEM_PDF and GERADOR.exists(), "PyMuPDF ou scripts/ ausente")
    def test_pdf_traz_geometria_e_document_json_v1_nao(self):
        fonte = next(f for f in self.fontes if f.suffix == ".pdf")
        with tempfile.TemporaryDirectory() as w:
            doc = _converter(fonte, Path(w))
        v2 = model_v2.para_v2(doc, layout(doc))
        self.assertEqual((v2["pages"][0]["width"], v2["pages"][0]["height"]), (595.0, 842.0))
        self.assertTrue(all("geometry" not in p for p in doc.to_dict()["pages"]))

    def test_render_map_cobre_todo_o_texto_observado(self):
        """Todo caractere não branco de bloco de texto renderizado está num intervalo do render_map (revisão E2 t1)."""
        for fonte, doc, rend in self._cada():
            v2 = model_v2.para_v2(doc, rend)
            renderizados = {r["block_id"] for r in v2["render_map"]}
            ids = {(p["index"], b["ordinal"] + 1): b for p in v2["pages"] for b in p["blocks"]}
            for ref in rend.refs:
                b = ids[(ref["page"], ref["block"])]
                self.assertIn(b["id"], renderizados)
            for b in (b for p in v2["pages"] for b in p["blocks"] if b["id"] in renderizados and b["role"] not in ("table", "figure")):
                cobertos = set()
                for r in (r for r in v2["render_map"] if r["block_id"] == b["id"]):
                    cobertos |= set(range(r["source_start"], r["source_end"]))
                faltam = [i for i, c in enumerate(b["text"]) if i not in cobertos and not (c.isspace() or c == "\u00ad")]
                self.assertEqual(faltam, [])

    def test_brancos_unicode_removidos_pelo_render_ficam_no_render_map(self):
        from traslado.model import Block, Page
        for texto in ("observado\u00a0", "\u2003recuo e fim\u00a0\u00a0", "a\u00a0b"):
            with self.subTest(texto=repr(texto)):
                doc = Document("n.txt", "0" * 64, pages=[Page(1, "native", [Block("text", texto, engine="txt")])])
                rend = layout(doc)
                v2 = model_v2.para_v2(doc, rend)
                self.assertTrue(v2["render_map"])
                proj = model_v2.para_documento_v1(v2, doc)
                self.assertEqual(layout(proj).markdown, rend.markdown)

    def test_renderizacao_inexplicavel_e_erro_de_integridade(self):
        from traslado.model import Block, Page
        from traslado.render import MarkdownLayout
        doc = Document("x.txt", "0" * 64, pages=[Page(1, "native", [Block("text", "abc", engine="txt")])])
        rend = layout(doc)
        falso = MarkdownLayout(rend.markdown.replace("abc", "abd"), rend.refs, rend.atomic, rend.review_notice)
        with self.assertRaises(model_v2.ProjecaoDivergente) as ctx:
            model_v2.para_v2(doc, falso)
        self.assertEqual(ctx.exception.code, "internal")

    def test_alinhamento_por_fatias_equivale_ao_guloso_caractere_a_caractere(self):
        import random

        def guloso(fonte, saida):
            i = j = 0
            c = []
            while j < len(saida):
                if i < len(fonte) and fonte[i] == saida[j]:
                    if c and c[-1][1] == i and c[-1][3] == j:
                        c[-1][1] += 1
                        c[-1][3] += 1
                    else:
                        c.append([i, i + 1, j, j + 1])
                    i += 1
                    j += 1
                elif i < len(fonte) and model_v2._removivel(fonte[i]):
                    i += 1
                elif saida[j] == " ":
                    j += 1
                else:
                    return None
            return [tuple(x) for x in c] if all(model_v2._removivel(x) for x in fonte[i:]) else None
        rnd = random.Random(20261212)
        alfabeto = "ab \n\u00ad\u00a0c-"
        for _ in range(20000):
            fonte = "".join(rnd.choice(alfabeto) for _ in range(rnd.randint(0, 14)))
            saida = []
            for ch in fonte:
                if model_v2._removivel(ch) and rnd.random() < 0.4:
                    continue
                saida.append(ch)
                if rnd.random() < 0.15:
                    saida.append(" ")
            saida = "".join(saida) + ("x" if rnd.random() < 0.1 else "")
            self.assertEqual(model_v2._alinhar(fonte, saida), guloso(fonte, saida), (fonte, saida))
        # Fronteiras determinísticas (revisão E2 t3): prefixos de 1, 2^k - 1, 2^k, 2^k + 1 e igual ao limite;
        # todos os brancos Unicode; divergência interna; fonte e saída vazias.
        brancos = "".join(chr(c) for c in range(0x110000) if chr(c).isspace())
        casos = [("", ""), ("", " "), ("a", ""), ("\u00ad", ""), ("ab", "ax"), ("a" * 70 + "b", "a" * 70 + "c")]
        for n in (1, 2, 3, 7, 8, 9, 15, 16, 17, 31, 32, 33, 1023, 1024, 1025, 65536):
            t = "".join(chr(97 + (i * 7) % 26) for i in range(n))
            casos += [(t, t), (t + "\n" + t, t + " " + t), (t + "\u00ad\n" + t, t + t), (t + "z", t), (t, t + "z"),
                      (t + "q" + t, t + "r" + t)]
        for b in brancos:
            casos += [("x" + b + "y", "x y"), ("x" + b + "y", "xy"), ("x" + b, "x")]
        for fonte, saida in casos:
            self.assertEqual(model_v2._alinhar(fonte, saida), guloso(fonte, saida), (len(fonte), len(saida)))

    def test_projecao_usa_as_opcoes_do_v2(self):
        from traslado.model import Block, Page
        doc = Document("t.csv", "0" * 64, pages=[Page(1, "native", [Block("table", rows=[["a", "b"]])])],
                       options={"max_cells": 10, "tesseract": "C:/ocr/tesseract.exe"})
        v2 = model_v2.para_v2(doc, layout(doc))
        outro = Document("t.csv", "0" * 64, options={"max_cells": 1, "tesseract": "C:/ocr/tesseract.exe"})
        proj = model_v2.para_documento_v1(v2, outro)
        self.assertEqual(proj.options, {"max_cells": 10, "tesseract": "C:/ocr/tesseract.exe"})
        self.assertEqual(layout(proj).markdown, layout(doc).markdown)

    @unittest.skipUnless(VALIDADOR.exists(), "scripts/ ausente (pacote de release)")
    def test_hifen_discricionario_declarado_em_removed(self):
        from traslado.model import Block, Page
        texto = "A palavra inter\u00ad\nnacional segue no texto."
        pagina = Page(1, "native", [Block("text", texto, bbox=[72.0, 90.0, 500.0, 120.0], engine="pymupdf")])
        pagina.geometry = {"width": 595.0, "height": 842.0, "rotation": 0}
        doc = Document("h.pdf", "0" * 64, pages=[pagina])
        rend = layout(doc)
        self.assertIn("internacional", rend.markdown)
        v2 = model_v2.para_v2(doc, rend)
        juncoes = [r for r in v2["render_map"] if r["transform"] == "soft_hyphen_join"]
        self.assertEqual(len(juncoes), 1)
        self.assertEqual(texto[juncoes[0]["removed"][0]["text_start"]:juncoes[0]["removed"][0]["text_end"]], "\u00ad\n")
        self.assertEqual(self.V.invariantes(v2), [])
        if self.V.estrutura(v2) is not None:
            self.assertEqual(self.V.estrutura(v2), [])

    def test_tabela_sem_linhas_e_html_preservam_o_tipo(self):
        from traslado.model import Block, Page
        doc = Document("t.docx", "0" * 64, pages=[Page(1, "native", [Block("table", rows=None), Block("html_table", "<table></table>")])])
        proj = model_v2.para_documento_v1(model_v2.para_v2(doc, layout(doc)), doc)
        self.assertEqual([b.kind for b in proj.pages[0].blocks], ["table", "html_table"])
        self.assertEqual(layout(proj).markdown, layout(doc).markdown)


class WorkerProjecaoE2(unittest.TestCase):
    def _pedido(self, root: Path, texto: str) -> Path:
        fonte = root / "fonte.txt"
        fonte.write_text(texto, encoding="utf-8")
        pacote = root / "pacote"
        pacote.mkdir()
        pedido = root / "request.json"
        pedido.write_text(json.dumps({"source_name": "fonte.txt", "sha256": hashlib.sha256(fonte.read_bytes()).hexdigest(),
                                      "snapshot": str(fonte), "workspace": str(pacote),
                                      "options": asdict(Options(chunks=True))}), encoding="utf-8")
        return pedido

    def test_divergencia_da_projecao_aborta_sem_saida(self):
        with tempfile.TemporaryDirectory() as raw:
            pedido = self._pedido(Path(raw), "Texto de teste.\n")
            real = model_v2.para_documento_v1

            def perde_bloco(v2, original):
                d = real(v2, original)
                d.pages[0].blocks = d.pages[0].blocks[1:]
                return d
            with patch.object(worker, "para_documento_v1", perde_bloco), patch.object(sys, "argv", ["worker", str(pedido)]):
                self.assertEqual(worker.main(), 2)
            pacote = Path(raw) / "pacote"
            self.assertFalse((pacote / "document.md").exists())
            self.assertEqual(json.loads((pacote / "error.json").read_text(encoding="utf-8"))["code"], "internal")

    def test_v2_out_grava_fora_do_pacote_so_quando_pedido(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            pedido = self._pedido(root, "Um.\n")
            dados = json.loads(pedido.read_text(encoding="utf-8"))
            dados["v2_out"] = str(root / "fora" / "v2.json")
            (root / "fora").mkdir()
            pedido.write_text(json.dumps(dados), encoding="utf-8")
            with patch.object(sys, "argv", ["worker", str(pedido)]):
                self.assertEqual(worker.main(), 0)
            v2 = json.loads((root / "fora" / "v2.json").read_text(encoding="utf-8"))
            self.assertEqual(v2["schema_version"], 2)
            self.assertFalse(any(p.name.endswith("v2.json") for p in (root / "pacote").rglob("*")))
        with tempfile.TemporaryDirectory() as raw:
            pedido = self._pedido(Path(raw), "Um.\n")
            with patch.object(sys, "argv", ["worker", str(pedido)]):
                self.assertEqual(worker.main(), 0)
            self.assertEqual(sorted(p.name for p in Path(raw).iterdir()), ["fonte.txt", "pacote", "request.json"])

    def test_saida_igual_com_e_sem_a_camada(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            ped_a, ped_b = self._pedido(Path(a), "Um.\n\nDois, três.\n"), self._pedido(Path(b), "Um.\n\nDois, três.\n")
            with patch.object(sys, "argv", ["worker", str(ped_a)]):
                self.assertEqual(worker.main(), 0)
            identidade = lambda v2, original: original  # sem a camada: o próprio Document do classic
            with patch.object(worker, "para_documento_v1", identidade), patch.object(sys, "argv", ["worker", str(ped_b)]):
                self.assertEqual(worker.main(), 0)
            for nome in ("document.md", "chunks/chunks.jsonl", "document-layout.json", "LEIA-AVISOS.txt"):
                self.assertEqual((Path(a) / "pacote" / nome).read_bytes(), (Path(b) / "pacote" / nome).read_bytes(), nome)


if __name__ == "__main__":
    unittest.main()
