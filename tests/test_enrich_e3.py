# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E3 (3.0.0): módulos próprios em src/traslado/enrich/ e emenda mkd (K2 a K6).

Unitários por módulo, com casos construídos no próprio teste; integração sobre as fixtures da Camada A
(benchmarks/corpus-a/gerar.py): emissão pelo worker (scripts/emitir_v2.py), validação pelo validador do contrato,
oráculo avaliar.py quando existe e não interferência frente à base t30/e2 (24c20aa)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import codecs
import copy
from dataclasses import asdict
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from traslado import enrich, worker
from traslado.enrich import blocos, fatos, footnotes, motores, pagination, sinais
from traslado.errors import ConversionError
from traslado.formats import decode_text_source
from traslado.model import Block, Document, Options, Page
from traslado.model_v2 import para_v2
from traslado.render import layout

RAIZ = Path(__file__).resolve().parents[1]
SRC = Path(enrich.__file__).resolve().parents[2]
CORPUS = RAIZ / "benchmarks" / "corpus-a"
EMISSOR = RAIZ / "scripts" / "emitir_v2.py"
VALIDADOR = RAIZ / "scripts" / "validar_modelo_v2.py"
VALIDADOR_CK = RAIZ / "scripts" / "validar_chunks_v2.py"
TEM_PDF = importlib.util.find_spec("fitz") is not None and importlib.util.find_spec("PIL") is not None
TEM_JSONSCHEMA = importlib.util.find_spec("jsonschema") is not None
BASE_E2 = "24c20aa"
# Limites do caminho padrão declarados pela coordenação (14/12/2026; mesmo fundamento do pré-registro 13.1): o
# gabarito exige mudança do document.md, vedada pela identidade --schema 1 com a 2.x; e falhas de ambiente/motor
# fora do escopo da E3 (OCR do C8, delimitador de CSV do classic no C27). Ficam reprovados e listados no relatório.
REPROVADOS_DECLARADOS = {
    "c04-cabecalho-igual-titulo:T1", "c07-hifen-composto:W1", "c07-hifen-composto:W2", "c07-hifen-composto:W3",
    "c07-hifen-composto:W4", "c20-entre-paginas:J1", "c20-entre-colunas:J1", "c20-entre-colunas:W1",
    "c26-repeticao-ocr:D1", "c08-scan-degradado:E1", "c27-cp1252-csv:D1"}


def _carregar(caminho: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------------------------- cópias empacotadas
class CopiasDoContrato(unittest.TestCase):
    @unittest.skipUnless(VALIDADOR.exists(), "scripts/ ausente (pacote de release)")
    def test_validador_e_esquema_empacotados_sao_identicos_aos_do_contrato(self):
        pacote = Path(enrich.__file__).resolve().parent / "contrato"
        self.assertEqual((pacote / "scripts" / "validar_modelo_v2.py").read_bytes(), VALIDADOR.read_bytes())
        self.assertEqual((pacote / "docs" / "contratos" / "modelo-v2.schema.json").read_bytes(),
                         (RAIZ / "docs" / "contratos" / "modelo-v2.schema.json").read_bytes())

    @unittest.skipUnless((RAIZ / "docs" / "pre-registro" / "lexico-comum.txt").exists(), "docs/ ausente")
    def test_lexico_empacotado_e_o_congelado(self):
        self.assertEqual((Path(enrich.__file__).resolve().parent / "lexico-comum.txt").read_bytes(),
                         (RAIZ / "docs" / "pre-registro" / "lexico-comum.txt").read_bytes())
        self.assertIn("não", sinais.lexico())


# --------------------------------------------------------------------------------------------- K2 (formats)
class CodificacaoDeEntradaK2(unittest.TestCase):
    def test_ordem_bom_declarado_utf8_recuo(self):
        t = "Ação “citação” — nº 1ª"
        self.assertEqual(decode_text_source(b"\xef\xbb\xbf" + t.encode(), ".txt"), (t, {"name": "utf-8", "method": "bom"}))
        self.assertEqual(decode_text_source(codecs.BOM_UTF16_LE + t.encode("utf-16-le"), ".txt")[1]["name"], "utf-16-le")
        self.assertEqual(decode_text_source(codecs.BOM_UTF16_BE + t.encode("utf-16-be"), ".csv")[1]["method"], "bom")
        self.assertEqual(decode_text_source(t.encode(), ".txt"), (t, {"name": "utf-8", "method": "utf8_valid"}))
        self.assertEqual(decode_text_source(t.encode("cp1252"), ".txt"), (t, {"name": "windows-1252", "method": "fallback"}))

    def test_declarado_so_para_bytes_que_nao_sao_utf8(self):
        html = '<meta charset="windows-1252"><p>Ação</p>'.encode("cp1252")
        self.assertEqual(decode_text_source(html, ".html")[1], {"name": "windows-1252", "method": "declared"})
        equiv = '<meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1"><p>sessão</p>'.encode("latin-1")
        self.assertEqual(decode_text_source(equiv, ".htm")[1]["method"], "declared")
        # UTF-8 válido prevalece sobre a declaração (decisão do titular de 15/12/2026): lê-se como UTF-8 e a
        # declaração diferente fica registrada para o aviso `declared_encoding_ignored` do v2.
        valido = '<meta charset="windows-1252"><p>Ação</p>'.encode("utf-8")
        self.assertEqual(decode_text_source(valido, ".html"),
                         (valido.decode(), {"name": "utf-8", "method": "utf8_valid", "declared_ignored": "windows-1252"}))
        xml = '<?xml version="1.0" encoding="ISO-8859-1"?><a>ção</a>'.encode("latin-1")
        self.assertEqual(decode_text_source(xml, ".xml")[1], {"name": "iso8859-1", "method": "declared"})
        self.assertEqual(decode_text_source('<meta charset="utf-8">é'.encode(), ".txt")[1]["method"], "utf8_valid")

    def test_byte_sem_caractere_atribuido_e_malformed(self):
        for byte in (b"\x81", b"\x8d", b"\x8f", b"\x90", b"\x9d"):
            with self.assertRaises(ConversionError) as cm:
                decode_text_source(b"texto " + byte + b" fim \xe7", ".txt")
            self.assertEqual(cm.exception.code, "malformed")

    def test_declaracao_que_nao_decodifica_e_saltada(self):
        # HTML UTF-8 com meta iso-8859-1 (windows-1252 pela WHATWG) e "ÍNDICE": 0x8D não tem caractere.
        h1 = '<html><head><meta charset="iso-8859-1"></head><body><p>ÍNDICE e Ação</p></body></html>'.encode()
        texto, info = decode_text_source(h1, ".html")
        self.assertEqual(texto, h1.decode())
        self.assertEqual(info, {"name": "utf-8", "method": "utf8_valid", "declared_ignored": "windows-1252"})
        x1 = '<?xml version="1.0" encoding="us-ascii"?><a>Ação</a>'.encode()
        self.assertEqual(decode_text_source(x1, ".xml")[1]["method"], "utf8_valid")
        # Bytes que não são UTF-8 e declaração que não os decodifica: declaração ignorada, recuo a Windows-1252.
        ruim = b'<?xml version="1.0" encoding="us-ascii"?><a>a\xe7\xe3o</a>'
        self.assertEqual(decode_text_source(ruim, ".xml"),
                         ('<?xml version="1.0" encoding="us-ascii"?><a>ação</a>',
                          {"name": "windows-1252", "method": "fallback", "declared_invalid": "ascii"}))
        with self.assertRaises(ConversionError):  # passo 4 ainda recusa byte indefinido
            decode_text_source(b'<?xml version="1.0" encoding="us-ascii"?><a>\xe7\x81</a>', ".xml")

    def test_declaracao_que_nao_le_os_proprios_bytes_e_saltada(self):
        # Transformações, `undefined`, escapes e EBCDIC constam do registro do Python, mas não leem a declaração ASCII.
        for rotulo in ("uu", "hex", "rot13", "undefined", "unicode_escape", "raw_unicode_escape", "cp037", "cp500"):
            for modelo, sufixo in (('<?xml version="1.0" encoding="%s"?>', ".xml"), ('<meta charset="%s">', ".html")):
                with self.subTest(rotulo=rotulo, sufixo=sufixo):
                    fonte = modelo % rotulo + "<a>Ação C:\\teste \\u0041</a>"
                    texto, info = decode_text_source(fonte.encode("cp1252"), sufixo)
                    self.assertEqual(texto, fonte)
                    self.assertEqual((info["name"], info["method"]), ("windows-1252", "fallback"))
                    self.assertEqual(info["declared_invalid"], codecs.lookup(rotulo).name)
        with self.assertRaises(ConversionError) as cm:  # o recuo continua estrito
            decode_text_source(b'<?xml version="1.0" encoding="uu"?><a>\xe7\x81</a>', ".xml")
        self.assertEqual(cm.exception.code, "malformed")

    @unittest.skipUnless(sys.platform == "win32", "páginas de código da máquina só existem no Windows")
    def test_pagina_de_codigo_da_maquina_nao_decide(self):
        for rotulo in ("mbcs", "oem"):
            with self.subTest(rotulo=rotulo), self.assertRaises(ConversionError):
                decode_text_source(b'<?xml version="1.0" encoding="%s"?><a>\xe7\x81</a>' % rotulo.encode(), ".xml")

    def test_achados_do_fuzz_xml_de_dezembro(self):
        for achado in (b'<?xml\xdcencoding="UU"TF"', b'<?xml encoding="Uu"\xff', b'<?xml\xc7encoding="UU\'F"'):
            with self.subTest(achado=achado):
                self.assertEqual(decode_text_source(achado, ".xml"),
                                 (achado.decode("cp1252"),
                                  {"name": "windows-1252", "method": "fallback", "declared_invalid": "uu"}))

    def test_prescan_ignora_comentario_e_le_so_1024_bytes(self):
        h3 = '<html><head><!-- <meta charset="windows-1252"> --><meta charset="utf-8"></head><body>Ação</body></html>'
        self.assertEqual(decode_text_source(h3.encode(), ".html"), (h3, {"name": "utf-8", "method": "utf8_valid"}))
        latin = '<html><!-- <meta charset="utf-8"> --><meta charset="windows-1252"><p>Ação</p>'
        self.assertEqual(decode_text_source(latin.encode("cp1252"), ".html"),
                         (latin, {"name": "windows-1252", "method": "declared"}))
        longe = ("<p>" + "x" * 1100 + '</p><meta charset="windows-1252"><p>Ação</p>').encode()
        self.assertEqual(decode_text_source(longe, ".html")[1]["method"], "utf8_valid")

    def test_aviso_de_declaracao_ignorada_so_no_v2(self):
        from traslado.formats import extract
        with tempfile.TemporaryDirectory() as raw:
            fonte = Path(raw) / "d.html"
            fonte.write_bytes('<html><head><meta charset="iso-8859-1"></head><body><p>Ação</p></body></html>'.encode())
            doc = Document(fonte.name, hashlib.sha256(fonte.read_bytes()).hexdigest())
            extract(fonte, Path(raw), Options(), doc)
            self.assertNotIn("declared_encoding_ignored", doc.pages[0].warnings)  # o Document do classic não muda
            v2 = enrich.enriquecer_e_validar(para_v2(doc, layout(doc)), doc, fonte)
            pg = v2["pages"][0]
            self.assertEqual(pg["quality_signals"]["source_encoding"], {"name": "utf-8", "method": "utf8_valid"})
            self.assertIn("declared_encoding_ignored", pg["warnings"])
            self.assertIn("Ação", pg["blocks"][0]["text"])

    def test_utf8_valido_sem_bom_nao_e_reinterpretado(self):
        dados = "Ação e decisão".encode()
        self.assertEqual(decode_text_source(dados, ".txt")[0], "Ação e decisão")


# --------------------------------------------------------------------------------------------- K3 (formats)
@unittest.skipUnless(TEM_PDF, "Pillow ausente")
class OrientacaoExifK3(unittest.TestCase):
    def _jpeg(self, root: Path, marca: int | None) -> Path:
        from PIL import Image
        im = Image.new("RGB", (40, 20), (255, 255, 255))
        im.putpixel((0, 0), (255, 0, 0))
        exif = Image.Exif()
        if marca is not None:
            exif[0x0112] = marca
        caminho = root / f"m{marca}.jpg"
        im.save(caminho, "JPEG", exif=exif.tobytes(), quality=100)
        return caminho

    def test_marca_aplicada_e_registrada(self):
        from traslado.formats import extract
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for marca, dims, aplicada in ((None, (40, 20), False), (1, (40, 20), False), (3, (40, 20), True),
                                          (6, (20, 40), True), (8, (20, 40), True), (5, (20, 40), True)):
                fonte = self._jpeg(root, marca)
                work = root / f"w{marca}"
                work.mkdir()
                doc = Document(fonte.name, "0" * 64)
                extract(fonte, work, Options(mode="native"), doc)
                page = doc.pages[0]
                self.assertEqual(page.image_orientation, {"exif": marca, "applied": aplicada})
                self.assertEqual((page.geometry["width"], page.geometry["height"]), dims)
                self.assertEqual("exif_orientation_applied" in page.warnings, aplicada)
                from PIL import Image
                with Image.open(work / "assets" / "image-1.png") as png:
                    self.assertEqual(png.size, dims)


# --------------------------------------------------------------------------------------------- K4 e K6 (sinais)
class SinaisK4K6(unittest.TestCase):
    LEGIVEL = ("A Lei Das Sociedades Por Acoes Trata Da Companhia E Do Acionista Que Tem Direito De Voto Para Eleger "
               "Os Membros Do Conselho Com Mandato De Tres Anos Sem Perda Da Reeleicao Como Previsto No Estatuto")

    def test_deslocamento_de_ponto_de_codigo_e_de_letra(self):
        k29 = "".join(chr(ord(c) - 29) if c != " " else c for c in self.LEGIVEL)
        cesar = "".join(chr((ord(c) - 97 + 3) % 26 + 97) if c.islower() else
                        (chr((ord(c) - 65 + 3) % 26 + 65) if c.isupper() else c) for c in self.LEGIVEL)
        a = sinais.legibilidade(k29)
        self.assertEqual(a["shifted_alphabet"]["k"], 29)
        self.assertLess(a["common_word_ratio"], 0.02)
        # Palavra pelo 14.7, item 1: o "A" deslocado vira "$", que some ao aparar as bordas.
        self.assertEqual(a["word_count"], len(self.LEGIVEL.split()) - self.LEGIVEL.split().count("A") - self.LEGIVEL.split().count("E"))
        self.assertEqual(sinais.legibilidade(cesar)["shifted_alphabet"]["k"], -3)
        self.assertIsNone(sinais.legibilidade(self.LEGIVEL)["shifted_alphabet"])

    def test_teste_de_deslocamento_rapido_equivale_ao_exato(self):
        import random
        rnd = random.Random(14)
        alfabeto = [chr(c) for c in range(0x01, 0x7F) if not chr(c).isspace()] + list("çãé“”—\uf0b7")
        lex = sinais.lexico()
        for _ in range(40):
            tokens = ["".join(rnd.choice(alfabeto) for _ in range(rnd.randint(1, 7))) for _ in range(rnd.randint(25, 60))]
            tokens += [sinais._deslocar(w.capitalize(), -29) for w in rnd.sample(sorted(lex), 12)]
            crus = [t for t in tokens if sinais._bordas(t)]  # palavras do texto original (14.7, item 1)
            n = len(crus)
            melhor = None
            for k in sorted((k for k in range(-64, 65) if k), key=lambda k: (abs(k), k < 0)):
                r = sum(1 for t in crus if sinais._bordas(sinais._deslocar(t, k)) in lex)
                if melhor is None or r > melhor[1]:
                    melhor = (k, r)
            rapido = sinais._deslocamento(tokens, n, lex)
            if rapido is not None:
                self.assertEqual((rapido["k"], rapido["ratio_after"]), (melhor[0], melhor[1] / n))
            else:
                exato_passa = melhor[1] / n >= 0.10 and (lambda d: len(d) >= 4 and sum(len(w) >= 3 for w in d) >= 2)(
                    {w for w in (sinais._bordas(sinais._deslocar(t, melhor[0])) for t in crus) if w in lex})
                self.assertFalse(exato_passa)

    def test_negativos_e_guarda_de_tokens_curtos(self):
        for texto in (" ".join(str(i) for i in range(100)), "0 1 " * 40, "I II III IV V VI VII VIII IX X " * 4,
                      " ".join(f"{i} {'ABCDE'[i % 5]}" for i in range(1, 60)), "CG EJ WH PA XB DK QK BQ WP LT " * 5,
                      "Hauptversammlungsbeschluss Aufsichtsratsvorsitzender Tochtergesellschaftsbeteiligung " * 10,
                      "Pacta sunt servanda et rebus sic stantibus " * 6, "Tag along, 150, 152 Índice, 33 " * 10):
            with self.subTest(texto=texto[:30]):
                self.assertIsNone(sinais.legibilidade(texto)["shifted_alphabet"])
        self.assertIsNone(sinais.legibilidade("Ab " * 30)["shifted_alphabet"])  # menos de 25 palavras distintas úteis

    def test_pua_razao_sobre_nao_brancos(self):
        s = sinais.legibilidade(" item um  item dois")
        self.assertAlmostEqual(s["private_use_ratio"], 2 / s["nonspace_chars"])
        self.assertEqual(s["nonspace_chars"], len("itemumitemdois"))

    def test_codificacao_so_detecta(self):
        self.assertGreater(sinais.codificacao("A aÃ§Ã£o foi proposta.")["utf8_as_1252"], 0)
        pos = sinais.codificacao("A aÁ„o e a deliberaÁ„o sobre a cess„o de marÁo.")
        self.assertGreater(pos["mac_roman_for"], 0)
        for neg in ("IRMÃ", "AMANHÃ", "SIMÕES", "São", "Yalçıner", "the company´s board", "shareholders´ equity",
                    "dell´impresa", "Ação e sessão de março"):
            with self.subTest(neg=neg):
                self.assertEqual(sinais.codificacao(f"O parecer citado por {neg} foi juntado."),
                                 {"mac_roman_for": 0, "mac_roman_against": 0, "utf8_as_1252": 0, "detached_diacritics": 0}
                                 if "´" not in neg else sinais.codificacao(f"O parecer citado por {neg} foi juntado.")
                                 | {"utf8_as_1252": 0, "detached_diacritics": 0})
        self.assertGreater(sinais.codificacao("Presta c¸ ˜ao de contas")["detached_diacritics"], 0)

    def test_sinais_lineares_em_texto_sem_espaco(self):
        import time
        cjk = "".join(chr(0x4E00 + (i * 7919) % 20000) for i in range(60000))
        t0 = time.perf_counter()
        sinais.codificacao(cjk)
        sinais.legibilidade(cjk)
        self.assertLess(time.perf_counter() - t0, 1.0)

    def test_repeticao_degenerada(self):
        linha = "Os administradores tomaram posse mediante termo lavrado no livro próprio."
        ruido = [linha, linha.replace("o l", "o-l"), linha.upper(), linha + " e", "x " + linha, linha]
        self.assertGreater(sinais._repeticao("\n".join(ruido)), 0.5)
        distintas = ["A assembleia aprovou as contas do exercício social encerrado",
                     "O conselho fiscal emitiu parecer favorável sem ressalvas relevantes",
                     "Os acionistas dissidentes exerceram o direito de recesso no prazo",
                     "A diretoria apresentou o relatório anual da administração ontem",
                     "Foi eleito novo membro para o conselho com mandato de dois anos",
                     "O dividendo mínimo obrigatório será pago até o fim do mês"]
        self.assertFalse(sinais._repeticao("\n".join(distintas)))


# --------------------------------------------------------------------------------------------- pagination
class PaginaImpressa(unittest.TestCase):
    def test_folio_e_decoracoes(self):
        for t, esperado in (("12", "12"), ("p. 12", "12"), ("Página 13", "13"), ("— 14 —", "14"), ("xiv", "xiv"),
                            ("pág. 7", "7"), ("Id.", None), ("Civil", None), ("12 de 30", None), ("CdL", None)):
            with self.subTest(t=t):
                self.assertEqual(pagination.folio(t), esperado)

    def _ctx(self, declarados, observados, escaneada=False):
        paginas = []
        for i, (d, o) in enumerate(zip(declarados, observados), 1):
            blocos_ = [] if o is None else [fatos.BlocoF({"text": o, "bbox": [290, 800, 300, 810], "role": "furniture"})]
            pv = {"index": i, "route": "ocr" if escaneada else "native", "quality_signals": {}}
            paginas.append(fatos.PaginaF(pv, None, blocos_, escaneada, 595.0, 842.0, d))
        return fatos.Contexto({}, Document("x.pdf", "0" * 64), None, "pdf", paginas, 11.0, "c", "s")

    def test_estados(self):
        ctx = self._ctx(["1", "1", "5", None, None], ["1", "2", None, "8", None])
        pagination.aplicar(ctx)
        est = [p.v2["labels"]["state"] for p in ctx.paginas]
        self.assertEqual(est[:2], ["confirmed", "divergent"])
        self.assertTrue(ctx.paginas[1].v2["labels"]["divergence"])
        # Só declarado, sem fólio: nunca confirmed (C10); a sequência do vizinho dá inferred.
        self.assertEqual((est[2], ctx.paginas[2].v2["labels"]["inferred"]), ("inferred", "3"))
        self.assertEqual(ctx.paginas[4].v2["labels"]["inferred"], "9")
        ctx = self._ctx(["7"], [None])
        pagination.aplicar(ctx)
        self.assertEqual(ctx.paginas[0].v2["labels"]["state"], "unknown")
        self.assertEqual(est[4], "inferred")

    def test_romano_isolado_so_com_sequencia_ou_decoracao(self):
        from traslado.enrich import furniture
        ctx = self._ctx([None], ["mix"])
        ctx.paginas[0].blocos[0].v2["role"] = "body"
        pagination.aplicar(ctx)
        furniture._faixas(ctx)
        self.assertIsNone(ctx.paginas[0].v2["labels"]["observed"])
        self.assertEqual(ctx.paginas[0].blocos[0].v2["role"], "body")
        ctx = self._ctx([None], ["p. xii"])
        pagination.aplicar(ctx)
        self.assertEqual(ctx.paginas[0].v2["labels"]["observed"], "xii")
        ctx = self._ctx([None, None, None], ["i", "ii", "iii"])
        pagination.aplicar(ctx)
        self.assertEqual([p.v2["labels"]["observed"] for p in ctx.paginas], ["i", "ii", "iii"])
        # Romano isolado igual ao declarado da própria página (mesmo valor): basta, sem vizinho, para observed e
        # confirmed. Declarado de outro valor, ou de outra caixa, não basta.
        ctx = self._ctx(["xiv"], ["xiv"])
        pagination.aplicar(ctx)
        self.assertEqual((ctx.paginas[0].v2["labels"]["observed"], ctx.paginas[0].v2["labels"]["state"]),
                         ("xiv", "confirmed"))
        for declarado in ("xv", "XIV", "14", ""):
            with self.subTest(declarado=declarado):
                ctx = self._ctx([declarado], ["xiv"])
                pagination.aplicar(ctx)
                self.assertIsNone(ctx.paginas[0].v2["labels"]["observed"])
        ctx = self._ctx([None, "v"], ["iv", None])  # vizinho declarado em sequência
        pagination.aplicar(ctx)
        self.assertEqual(ctx.paginas[0].v2["labels"]["observed"], "iv")

    def test_texto_girado_usa_a_direcao_do_extrator_sem_reabrir_o_pdf(self):
        from traslado.enrich import furniture
        paginas = []
        for i, texto in ((1, "Documento assinado pag 1"), (2, "Documento assinado pag 2"), (3, "Texto só aqui")):
            linha = {"bbox": [557.5, 353.7, 567.1, 772.0], "spans": [{"text": texto, "size": 7.0,
                                                                       "flags": 0, "bbox": [557.5, 353.7, 567.1, 772.0]}]}
            bf = fatos.BlocoF({"text": texto, "bbox": [557.5, 353.7, 567.1, 772.0], "role": "body"}, [linha],
                              None, [(0.0, -1.0)])
            paginas.append(fatos.PaginaF({"index": i, "rotation": 0}, None, [bf], False, 595.0, 842.0))
        ctx = fatos.Contexto({}, Document("x.pdf", "0" * 64), None, "pdf", paginas, 11.0, "c", "s")
        with patch.object(fatos.Contexto, "pdf", side_effect=AssertionError("PDF reaberto")):
            furniture._girados(ctx)
        self.assertEqual([(b.v2["direction"], b.v2["role"]) for p in paginas for b in p.blocos],
                         [(90, "furniture"), (90, "furniture"), (90, "body")])

    @unittest.skipUnless(TEM_PDF, "PyMuPDF ausente")
    def test_extrator_registra_direcao_fora_dos_campos(self):
        import fitz
        from traslado.formats import extract
        with tempfile.TemporaryDirectory() as raw:
            doc = fitz.open()
            pg = doc.new_page()
            pg.insert_text((72, 100), "Texto horizontal do corpo.", fontsize=11)
            pg.insert_text((560, 700), "Carimbo girado", fontsize=7, rotate=90)
            fonte = Path(raw) / "g.pdf"
            doc.save(fonte)
            d = Document("g.pdf", "0" * 64)
            extract(fonte, Path(raw), Options(mode="native"), d)
            dirs = {b.text: getattr(b, "line_dirs", None) for b in d.pages[0].blocks}
            self.assertEqual(dirs["Carimbo girado"], [(0.0, -1.0)])
            self.assertIsNone(dirs["Texto horizontal do corpo."])  # só bloco com linha não horizontal guarda a lista
            self.assertNotIn("line_dirs", json.dumps(d.to_dict()))

    def test_declarado_vazio_nao_se_compara_com_folio(self):
        """Rótulo declarado "" (estilo "Nenhum" do Acrobat: capa e pré-textuais) é "declarado sem numeração": não se
        compara com o fólio, não dá divergent nem confirmed por si; a página segue a regra de observed/inferred como se
        o declarado fosse nulo, e `declared: ""` fica no v2. Ano isolado de 4 dígitos (1500 a 2100) em página de
        declarado "" não é fólio sem sequência vizinha (correção da E5 à regressão da E4)."""
        ctx = self._ctx(["", "", "1", "2"], ["2024", None, "1", "2"])
        pagination.aplicar(ctx)
        capa = ctx.paginas[0].v2["labels"]
        self.assertEqual((capa["declared"], capa["observed"]), ("", None))
        self.assertNotIn(capa["state"], ("divergent", "confirmed"))
        self.assertNotIn("divergence", capa)
        self.assertEqual(ctx.paginas[0].folios, [])
        self.assertEqual(ctx.paginas[1].v2["labels"]["declared"], "")
        self.assertEqual([p.v2["labels"]["state"] for p in ctx.paginas[2:]], ["confirmed", "confirmed"])
        # Fólio comum sob declarado "": a regra do observado, como sem declarado (isolado inferred; em sequência confirmed).
        ctx = self._ctx([""], ["7"])
        pagination.aplicar(ctx)
        self.assertEqual({k: ctx.paginas[0].v2["labels"][k] for k in ("declared", "observed", "inferred", "state")},
                         {"declared": "", "observed": "7", "inferred": "7", "state": "inferred"})
        ctx = self._ctx(["", ""], ["7", "8"])
        pagination.aplicar(ctx)
        self.assertEqual([p.v2["labels"]["state"] for p in ctx.paginas], ["confirmed", "confirmed"])
        # Ano em sequência vizinha, ano decorado e ano sem declarado "" continuam fólio.
        for declarados, observados, esperado in ((["", ""], ["2024", "2025"], ["2024", "2025"]),
                                                 ([""], ["p. 2024"], ["2024"]), ([None], ["2024"], ["2024"]),
                                                 ([""], ["1499"], ["1499"]), ([""], ["2101"], ["2101"])):
            with self.subTest(observados=observados, declarados=declarados):
                ctx = self._ctx(declarados, observados)
                pagination.aplicar(ctx)
                self.assertEqual([p.v2["labels"]["observed"] for p in ctx.paginas], esperado)
        for ano in ("1500", "2100", "1988"):
            with self.subTest(ano=ano):
                ctx = self._ctx([""], [ano])
                pagination.aplicar(ctx)
                self.assertEqual((ctx.paginas[0].v2["labels"]["observed"], ctx.paginas[0].v2["labels"]["state"]),
                                 (None, "unknown"))

    @unittest.skipUnless(TEM_PDF, "PyMuPDF ausente")
    def test_capa_com_ano_e_declarado_vazio_no_worker(self):
        import fitz
        with tempfile.TemporaryDirectory() as raw:
            doc = fitz.open()
            for i in range(4):
                pg = doc.new_page(width=595, height=842)
                pg.insert_text((72, 120), f"Texto da folha {i + 1} da obra sintetica.", fontsize=11)
                pg.insert_text((290, 820), "2024" if i == 0 else str(i - 1), fontsize=9) if i != 1 else None
            doc.xref_set_key(doc.pdf_catalog(), "PageLabels", "<</Nums[0<<>>2<</S/D>>]>>")
            fonte = Path(raw) / "capa.pdf"
            doc.save(fonte)
            rc, saida = _worker(SRC, fonte, Path(raw) / "out")
            self.assertEqual(rc, 0)
            rotulos = [p["labels"] for p in saida["v2"]["pages"]]
            self.assertEqual([r["declared"] for r in rotulos], ["", "", "1", "2"])
            self.assertIsNone(rotulos[0]["observed"])
            self.assertNotIn(rotulos[0]["state"], ("divergent", "confirmed"))
            self.assertEqual([r["state"] for r in rotulos[2:]], ["confirmed", "confirmed"])

    def test_escaneado_nunca_confirmed(self):
        ctx = self._ctx(["1", "2"], ["1", "2"], escaneada=True)
        pagination.aplicar(ctx)
        self.assertEqual({p.v2["labels"]["state"] for p in ctx.paginas}, {"inferred"})


@unittest.skipUnless(TEM_PDF, "PyMuPDF ausente")
class RotulosDoCatalogo(unittest.TestCase):
    def _pdf(self, n: int, nums: str | None):
        import fitz
        doc = fitz.open()
        for _ in range(n):
            doc.new_page()
        if nums is not None:
            doc.xref_set_key(doc.pdf_catalog(), "PageLabels", nums)
        return doc

    def test_arvore_de_numeros_estilos_prefixo_e_letras_iso(self):
        from traslado.enrich import rotulos
        doc = self._pdf(7, "<</Nums[0<</S/a/St 26>>3<</P(X)>>4<</S/R/St 3999>>5<</S/D/P(A-)/St 7>>]>>")
        self.assertEqual(rotulos.ler(doc), (["z", "aa", "bb", "X", "MMMCMXCIX", "A-7", "A-8"], True))

    def test_inicio_depois_de_zero_e_intervalo_invalido_so_anulam_as_suas_paginas(self):
        from traslado.enrich import rotulos
        doc = self._pdf(5, "<</Nums[2<</S/D>>3 7 4<</S/r/St 4>>]>>")
        self.assertEqual(rotulos.ler(doc), ([None, None, "1", None, "iv"], True))

    def test_kids_e_ilegivel(self):
        from traslado.enrich import rotulos
        doc = self._pdf(3, "<</Kids[<</Nums[0<</S/D/St 10>>]>>]>>")
        self.assertEqual(rotulos.ler(doc), (["10", "11", "12"], True))
        self.assertEqual(rotulos.ler(self._pdf(2, "<</Nums[0]>>")), (None, False))
        self.assertEqual(rotulos.ler(self._pdf(2, None)), (None, True))

    def test_string_de_texto_pdfdocencoding_e_boms(self):
        from traslado.enrich import rotulos
        # Sem BOM: PDFDocEncoding (ISO 32000-1, Anexo D): 0x84 travessão, 0x85 meia-risca, 0x8D e 0x8E aspas
        # duplas, 0x8F e 0x90 aspas simples, 0x93 ligadura fi, 0xA0 euro, 0xE7 ç; 0x9F não tem caractere atribuído
        # e invalida só o seu intervalo. BOM UTF-16BE e BOM UTF-8 (PDF 2.0); UTF-8 inválido após o BOM também.
        doc = self._pdf(6, "<</Nums[0<</P<41848520>>>1<</P<8D788E8F7990>>>2<</P<93A0E7>>>3<</P<9F>>>"
                           "4<</P<FEFF00C700E3>>>5<</P<EFBBBFC3A7C3A3>>>]>>")
        self.assertEqual(rotulos.ler(doc), (["A\u2014\u2013 ", "\u201cx\u201d\u2018y\u2019", "\ufb01\u20ac\u00e7", None,
                                             "\u00c7\u00e3", "\u00e7\u00e3"], True))
        doc = self._pdf(2, "<</Nums[0<</P<EFBBBFC3>>>1<</P<FEFF00>>>]>>")
        self.assertEqual(rotulos.ler(doc), ([None, None], True))

    def test_intervalo_sem_estilo_e_sem_prefixo_da_rotulo_vazio(self):
        from traslado.enrich import rotulos
        # ISO 32000-1, 12.4.2: sem /S não há parte numérica; sem /P e sem /S o rótulo é a cadeia vazia, não ausente.
        doc = self._pdf(4, "<</Nums[0<<>>1<</St 5>>2<</P(Capa)>>3<</S/D>>]>>")
        self.assertEqual(rotulos.ler(doc), (["", "", "Capa", "1"], True))

    def test_estilo_prefixo_e_inicio_por_referencia_indireta(self):
        from traslado.enrich import rotulos
        doc = self._pdf(4, None)
        refs = []
        for valor in ("/r", "(A-)", "3", "/D"):
            x = doc.get_new_xref()
            doc.update_object(x, valor)
            refs.append(x)
        doc.xref_set_key(doc.pdf_catalog(), "PageLabels",
                         "<</Nums[0<</S %d 0 R/P %d 0 R/St %d 0 R>>2<</S %d 0 R>>3<</S %d 0 R>>]>>" % (*refs, 9999))
        self.assertEqual(rotulos.ler(doc), (["A-iii", "A-iv", "1", None], True))


# --------------------------------------------------------------------------------------------- blocos (divisão)
class DivisaoDeBloco(unittest.TestCase):
    def _doc(self):
        texto = "1 Primeira nota do rodapé.\n2 Segunda nota do rodapé."
        linhas = [{"bbox": [72, 760, 300, 770], "spans": [{"text": "1 Primeira nota do rodapé.", "size": 8.0, "flags": 4,
                                                           "font": "T", "bbox": [72, 760, 300, 770]}]},
                  {"bbox": [72, 771, 300, 781], "spans": [{"text": "2 Segunda nota do rodapé.", "size": 8.0, "flags": 4,
                                                           "font": "T", "bbox": [72, 771, 300, 781]}]}]
        b = Block("text", texto, [72, 760, 300, 781], engine="pymupdf", role="body", lines=linhas)
        page = Page(1, "native", [Block("text", "Corpo.", [72, 100, 300, 110], engine="pymupdf", role="body"), b])
        page.geometry = {"width": 595.0, "height": 842.0, "rotation": 0}
        doc = Document("x.pdf", "a" * 64, [page], options={"mode": "auto"})
        return doc, para_v2(doc, layout(doc))

    def test_substrings_exatas_e_render_map_com_os_mesmos_intervalos(self):
        doc, v2 = self._doc()
        base = copy.deepcopy(v2)
        ctx = fatos.coletar(v2, doc, None)
        pag = ctx.paginas[0]
        novos = blocos.dividir(ctx, pag, pag.blocos[1], [0, 1])
        self.assertEqual(len(novos), 2)
        blocos.reidentificar(ctx)
        textos = [b["text"] for b in v2["pages"][0]["blocks"]]
        self.assertEqual("".join(textos), "".join(b["text"] for b in base["pages"][0]["blocks"]))
        self.assertEqual(textos[1:], ["1 Primeira nota do rodapé.\n", "2 Segunda nota do rodapé."])
        self.assertEqual([b["ordinal"] for b in v2["pages"][0]["blocks"]], [0, 1, 2])
        cobre = lambda m: sorted((r["char_start"], r["char_end"]) for r in m)
        uniao = lambda ivs: [(a, b) for a, b in ivs]
        self.assertEqual(sum(b - a for a, b in cobre(v2["render_map"])), sum(b - a for a, b in cobre(base["render_map"])))
        md = layout(doc).markdown
        for r in v2["render_map"]:
            b = next(x for x in v2["pages"][0]["blocks"] if x["id"] == r["block_id"])
            self.assertEqual(md[r["char_start"]:r["char_end"]], b["text"][r["source_start"]:r["source_end"]])
        self.assertEqual(enrich.validar(v2), [])
        if importlib.util.find_spec("jsonschema") is not None:
            self.assertEqual(enrich.validar(v2, estrutura=True), [])

    def test_divisao_insegura_nao_muda_nada(self):
        doc, v2 = self._doc()
        ctx = fatos.coletar(v2, doc, None)
        bf = ctx.paginas[0].blocos[1]
        bf.offs = None
        self.assertIsNone(blocos.dividir(ctx, ctx.paginas[0], bf, [0, 1]))


# --------------------------------------------------------------------------------------------- footnotes
class Secoes(unittest.TestCase):
    def test_aninhamento_profundo_e_achatado_e_medido_sem_recursao(self):
        from traslado.enrich import structure
        n = 1200
        pv = {"index": 1, "blocks": [], "quality_signals": {}}
        blocos_ = []
        for k in range(n):
            bid = f"b-{k:032x}"
            blocos_.append(fatos.BlocoF({"id": bid, "role": "heading", "level": k + 1, "text": "A", "page": 1}))
        v2 = {"render_map": [{"char_start": k, "char_end": k + 1, "block_id": f"b-{k:032x}"} for k in range(n)],
              "warnings": [], "sections": []}
        ctx = fatos.Contexto(v2, Document("x.pdf", "0" * 64), None, "pdf",
                             [fatos.PaginaF(pv, None, blocos_, False, 595.0, 842.0)], 11.0, "c", "s")
        structure._secoes(ctx)
        prof, nivel, pilha = 0, 0, [(s, 1) for s in v2["sections"]]
        while pilha:
            sec, d = pilha.pop()
            prof = max(prof, d)
            pilha.extend((f, d + 1) for f in sec["children"])
        self.assertEqual(prof, structure.PROFUNDIDADE_MAXIMA)
        self.assertIn("sections_depth_capped", v2["warnings"])
        self.assertEqual((v2["sections"][0]["char_start"], v2["sections"][0]["char_end"]), (0, n))


class Notas(unittest.TestCase):
    def test_formas_de_marca(self):
        self.assertEqual(footnotes.forma("12"), ("digits", 12))
        self.assertEqual(footnotes.forma("*"), ("asterisk", None))
        self.assertEqual(footnotes.forma("†"), ("dagger", None))
        self.assertEqual(footnotes.forma("iv"), ("roman", 4))

    def test_achatada_e_lista_negativa(self):
        achados = lambda t: [m.group(1) for m in footnotes._ACHATADA.finditer(t)
                             if m.group(1).lower() not in footnotes.NEGATIVOS]
        self.assertEqual(achados("segue a orientação majoritária.12 Em seguida"), ["majoritária"])
        for neg in ("art.12 da lei", "arts.12 e 13", "fls.12 dos autos", "cf.12 do", "v.12 ao", "vol.12 da",
                    "p.12 do", "pp.12-15 e", "n.12 disciplina", "par.12 da", "al.12 do", "inc.4 da", "taxa de 1.5 ao"):
            with self.subTest(neg=neg):
                self.assertEqual(achados(neg), [])


@unittest.skipUnless(TEM_PDF, "PyMuPDF ausente")
class NotasEmPdfConstruido(unittest.TestCase):
    def _pdf(self, root: Path) -> Path:
        import fitz
        doc = fitz.open()
        for n in (1, 2):
            pg = doc.new_page(width=595, height=842)
            y = 120
            for frase in ("O edital indica local e data da assembleia", "e a ordem do dia, sem rubrica genérica"):
                pg.insert_text((72, y), frase, fontsize=11, fontname="Times-Roman")
                largura = fitz.get_text_length(frase, fontname="Times-Roman", fontsize=11)
                pg.insert_text((72 + largura, y - 4), "1" if "edital" in frase else "2", fontsize=6.5, fontname="Times-Roman")
                y += 14
            pg.insert_text((72, 770), f"1 Primeira nota da folha {n}.", fontsize=8, fontname="Times-Roman")
            pg.insert_text((72, 780), f"2 Segunda nota da folha {n}.", fontsize=8, fontname="Times-Roman")
        caminho = root / "notas.pdf"
        doc.save(caminho)
        return caminho

    def test_sobrescrito_colado_a_numero_nao_vira_chamada_achatada(self):
        import fitz
        from traslado.formats import extract
        with tempfile.TemporaryDirectory() as raw:
            doc = fitz.open()
            pg = doc.new_page(width=595, height=842)
            frase = "Linha do corpo com chamada e texto da lei.1"
            pg.insert_text((72, 100), frase, fontsize=10, fontname="Times-Roman")
            pg.insert_text((72 + fitz.get_text_length(frase, fontname="Times-Roman", fontsize=10) + 1, 96.5), "1",
                           fontsize=6, fontname="Times-Roman")
            pg.insert_text((72, 120), "Outra linha do corpo sem chamada alguma e com texto suficiente.", fontsize=10,
                           fontname="Times-Roman")
            for k in (1, 11):
                pg.insert_text((72, 760 + k), f"{k} Nota {k} do rodapé.", fontsize=7, fontname="Times-Roman")
            fonte = Path(raw) / "colado.pdf"
            doc.save(fonte)
            d = Document(fonte.name, hashlib.sha256(fonte.read_bytes()).hexdigest(), options={"mode": "native"})
            extract(fonte, Path(raw), Options(mode="native"), d)
            v2 = enrich.enriquecer_e_validar(para_v2(d, layout(d)), d, fonte)
            marcas = sorted((a["mark"]["printed"], a["mark"]["presentation"]) for p in v2["pages"] for b in p["blocks"]
                            for a in b.get("anchors", []))
            self.assertEqual(marcas, [("1", "superscript")])

    def test_reinicio_por_pagina_divide_rodape_e_liga_na_propria_folha(self):
        from traslado.formats import extract
        with tempfile.TemporaryDirectory() as raw:
            fonte = self._pdf(Path(raw))
            doc = Document(fonte.name, hashlib.sha256(fonte.read_bytes()).hexdigest(), options={"mode": "native"})
            extract(fonte, Path(raw), Options(mode="native"), doc)
            rend = layout(doc)
            v2 = enrich.enriquecer_e_validar(para_v2(doc, rend), doc, fonte)
            por_id = {b["id"]: b for p in v2["pages"] for b in p["blocks"]}
            ligacoes = [(por_id[r["from"]]["page"], por_id[r["to"]]["page"], por_id[r["to"]]["text"][:1])
                        for r in v2["relations"] if r["type"] == "footnote_link"]
            self.assertEqual(sorted(ligacoes), [(1, 1, "1"), (1, 1, "2"), (2, 2, "1"), (2, 2, "2")])
            self.assertTrue(all(r["state"] == "confirmed" for r in v2["relations"] if r["type"] == "footnote_link"))
            self.assertEqual(len(v2["notes"]), 4)
            self.assertEqual(layout(doc).markdown, rend.markdown)  # o Document do classic não muda


# --------------------------------------------------------------------------------------------- motores e worker
class MotoresEWorker(unittest.TestCase):
    def test_classic_padrao_e_fallback_com_aviso(self):
        self.assertEqual(motores.escolher(None)[0].nome, "classic")
        motor, avisos = motores.escolher("pymupdf2")
        self.assertEqual(motor.nome, "classic")
        self.assertTrue(avisos and avisos[0].startswith("layout_engine_fallback"))

    def _pedido(self, root: Path, texto: str) -> Path:
        fonte = root / "fonte.txt"
        fonte.write_bytes(texto.encode("utf-8"))  # bytes exatos: write_text traduziria "\n" em CRLF no Windows
        (root / "pacote").mkdir()
        pedido = root / "request.json"
        pedido.write_text(json.dumps({"source_name": "fonte.txt", "sha256": hashlib.sha256(fonte.read_bytes()).hexdigest(),
                                      "snapshot": str(fonte), "workspace": str(root / "pacote"),
                                      "options": asdict(Options(chunks=True))}), encoding="utf-8")
        return pedido

    def _rodar_worker(self, root: Path, texto: str) -> tuple[int, dict | None]:
        pedido = self._pedido(root, texto)
        dados = json.loads(pedido.read_text(encoding="utf-8"))
        dados["v2_out"] = str(root / "v2.json")
        pedido.write_text(json.dumps(dados), encoding="utf-8")
        with patch.object(sys, "argv", ["worker", str(pedido)]):
            rc = worker.main()
        v2 = json.loads((root / "v2.json").read_text(encoding="utf-8")) if (root / "v2.json").is_file() else None
        return rc, v2

    def test_excecao_de_modulo_devolve_v2_de_base_com_aviso(self):
        from traslado.enrich import sinais as mod
        with tempfile.TemporaryDirectory() as raw, \
                patch.object(mod, "aplicar", side_effect=RecursionError("fundo")):
            rc, v2 = self._rodar_worker(Path(raw), "Texto.\n")
            self.assertEqual(rc, 0)
            self.assertIn("enrich_failed: sinais", v2["warnings"])
            self.assertNotIn("source_encoding", v2["pages"][0]["quality_signals"])
            self.assertTrue((Path(raw) / "pacote" / "document.md").is_file())

    def test_violacao_do_contrato_no_enriquecido_devolve_v2_de_base(self):
        with tempfile.TemporaryDirectory() as raw:
            real = enrich.enriquecer

            def quebra(v2, documento, snapshot=None):
                real(v2, documento, snapshot)
                v2["pages"][0]["quality_signals"]["text"] = {"common_word_ratio": 0, "private_use_ratio": 0,
                                                             "control_ratio": 0, "shifted_alphabet": None,
                                                             "word_count": 0, "nonspace_chars": 0}
                return v2
            with patch.object(enrich, "enriquecer", quebra):
                rc, v2 = self._rodar_worker(Path(raw), "Texto.\n")
            self.assertEqual(rc, 0)
            self.assertIn("enrich_failed: contrato", v2["warnings"])
            self.assertNotIn("text", v2["pages"][0]["quality_signals"])

    def test_v2_de_base_invalido_continua_internal_sem_saida(self):
        from traslado import model_v2
        real = model_v2.para_v2

        def base_ruim(document, rendered):
            v2 = real(document, rendered)
            v2["pages"][0]["labels"]["state"] = "confirmed"  # rotulo_confirmado_sem_valor
            return v2
        with tempfile.TemporaryDirectory() as raw, patch.object(worker, "para_v2", base_ruim):
            rc, _ = self._rodar_worker(Path(raw), "Texto.\n")
            self.assertEqual(rc, 2)
            self.assertFalse((Path(raw) / "pacote" / "document.md").exists())
            self.assertEqual(json.loads((Path(raw) / "worker-error.json").read_text(encoding="utf-8"))["code"], "internal")

    def test_worker_nao_chama_jsonschema_mesmo_instalado(self):
        validador = enrich.validador()
        with tempfile.TemporaryDirectory() as raw:
            pedido = self._pedido(Path(raw), "Texto.\n")
            with patch.object(validador, "estrutura", side_effect=AssertionError("estrutura no worker")) as est, \
                    patch.object(sys, "argv", ["worker", str(pedido)]):
                self.assertEqual(worker.main(), 0)
            est.assert_not_called()

    @unittest.skipUnless(EMISSOR.is_file() and VALIDADOR.is_file(), "scripts/ ausente")
    def test_emitir_validar_estrutura_chama_o_validador_completo(self):
        emissor = _carregar(EMISSOR, "emitir_v2_teste")
        with tempfile.TemporaryDirectory() as raw:
            fonte = Path(raw) / "fonte.txt"
            fonte.write_text("Ação.\n", encoding="utf-8")
            with patch.object(emissor, "validar_estrutura", return_value=[("schema", "x")]) as val:
                self.assertEqual(emissor.emitir(fonte, Path(raw) / "a", estrutura=True), 1)
            val.assert_called_once()
            self.assertEqual(json.loads((Path(raw) / "a" / "erro.json").read_text()), {"codigo": "internal"})
            self.assertFalse((Path(raw) / "a" / "document.json").exists())
            with patch.object(emissor, "validar_estrutura", side_effect=AssertionError("sem a flag")) as val:
                self.assertEqual(emissor.emitir(fonte, Path(raw) / "b"), 0)
            val.assert_not_called()
            if importlib.util.find_spec("jsonschema") is not None:
                self.assertEqual(emissor.emitir(fonte, Path(raw) / "c", estrutura=True), 0)
                self.assertTrue((Path(raw) / "c" / "document.json").is_file())

    @unittest.skipUnless(EMISSOR.is_file(), "scripts/ ausente")
    def test_emitir_enrich_failed_sai_4_com_erro_e_mantem_os_arquivos(self):
        emissor = _carregar(EMISSOR, "emitir_v2_enrich_failed")
        real = subprocess.run

        def worker_falso(cmd, **kw):
            pedido = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
            Path(pedido["v2_out"]).write_text(json.dumps({"warnings": ["page_labels_unreadable",
                                                                       "enrich_failed: footnotes"]}), encoding="utf-8")
            (Path(pedido["workspace"]) / "document.md").write_bytes(b"# x\n")
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        with tempfile.TemporaryDirectory() as raw:
            fonte = Path(raw) / "fonte.txt"
            fonte.write_text("Texto.\n", encoding="utf-8")
            with patch.object(emissor.subprocess, "run", worker_falso):
                self.assertEqual(emissor.emitir(fonte, Path(raw) / "a"), 4)
            self.assertEqual(json.loads((Path(raw) / "a" / "erro.json").read_text(encoding="utf-8")),
                             {"codigo": "enrich_failed", "modulo": "footnotes"})
            self.assertTrue((Path(raw) / "a" / "document.json").is_file())
            self.assertEqual((Path(raw) / "a" / "document.md").read_bytes(), b"# x\n")
            # Sem enrich_failed: sai 0 e sem erro.json, ainda que a saída anterior tenha deixado um.
            self.assertEqual(emissor.emitir(fonte, Path(raw) / "a"), 0)
            self.assertFalse((Path(raw) / "a" / "erro.json").exists())
        self.assertIs(subprocess.run, real)

    def test_texto_utf8_sai_com_sinal_e_sem_aviso(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            pedido = self._pedido(root, "Ação.\r\n")
            dados = json.loads(pedido.read_text(encoding="utf-8"))
            dados["v2_out"] = str(root / "v2.json")
            pedido.write_text(json.dumps(dados), encoding="utf-8")
            with patch.object(sys, "argv", ["worker", str(pedido)]):
                self.assertEqual(worker.main(), 0)
            v2 = json.loads((root / "v2.json").read_text(encoding="utf-8"))
            pg = v2["pages"][0]
            self.assertEqual(pg["quality_signals"]["source_encoding"], {"name": "utf-8", "method": "utf8_valid"})
            self.assertEqual(pg["warnings"], [])
            self.assertEqual(pg["blocks"][0]["text"], "Ação.\n")


# --------------------------------------------------------------------------------------------- integração
def _rodar(cmd, env=None, cwd=None, timeout=900):
    return subprocess.run(cmd, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)


def _worker(src: Path, fonte: Path, destino: Path, chunks_v2: dict | None = None, **opcoes_v1) -> tuple[int, dict]:
    """Roda o worker de `src` com chunks; devolve código e {md, chunks (todo o diretório chunks/ v1), json (v1 sem
    duração), avisos, v2, chunks_v2 (bytes de chunks-v2.jsonl, pedido sempre; o worker da base E2 o ignora)}."""
    destino.mkdir(parents=True)
    snapshot = destino / ("input" + fonte.suffix.lower())
    shutil.copyfile(fonte, snapshot)
    (destino / "pacote").mkdir()
    opcoes = {k: v for k, v in asdict(Options(chunks=True, **opcoes_v1)).items() if k not in ("legacy", "structure") or v}
    pedido = destino / "request.json"
    pedido.write_text(json.dumps({"source_name": fonte.name, "sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                                  "snapshot": str(snapshot), "workspace": str(destino / "pacote"), "options": opcoes,
                                  "v2_out": str(destino / "v2.json"), "chunks_v2_out": str(destino / "chunks-v2.jsonl"),
                                  "chunks_v2": chunks_v2 or {}}), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(src))
    rc = _rodar([sys.executable, "-P", "-m", "traslado.worker", str(pedido)], env=env, cwd=destino).returncode
    pacote = destino / "pacote"
    leia = lambda p: p.read_bytes() if p.is_file() else None
    v1 = None
    if (pacote / "document.json").is_file():
        v1 = json.loads((pacote / "document.json").read_text(encoding="utf-8"))
        v1.pop("duration_seconds", None)
        # Campo neutralizado pelo contrato da projeção (projecao-schema1.md, §2): a base é de outra versão.
        v1.pop("converter_version", None)
    v2 = json.loads((destino / "v2.json").read_text(encoding="utf-8")) if (destino / "v2.json").is_file() else None
    pasta = pacote / "chunks"
    chunks = {p.name: p.read_bytes() for p in sorted(pasta.iterdir())} if pasta.is_dir() else None
    return rc, {"md": leia(pacote / "document.md"), "chunks": chunks, "json": v1,
                "avisos": leia(pacote / "LEIA-AVISOS.txt"), "v2": v2, "chunks_v2": leia(destino / "chunks-v2.jsonl")}


def _validar_chunks_v2(chunks: Path, md: Path, doc: Path) -> tuple[int, str]:
    """scripts/validar_chunks_v2.py (estrutura, se houver jsonschema, e invariantes); devolve (código, relatório)."""
    r = _rodar([sys.executable, str(VALIDADOR_CK), str(chunks), str(md), str(doc)])
    return r.returncode, r.stdout.decode("utf-8", "replace")


def _entradas_extras(destino: Path) -> dict[str, Path]:
    """PDFs sintéticos (notas, rótulos, mobiliário, girado, hífen, divisão, símbolos), entradas hostis (títulos
    aninhados em profundidade, rótulos com letras e romanos longos, carimbo girado em todas as páginas, rodapé de
    vinte notas por página, CJK sem espaço) e as entradas de declaração de codificação do K2. Construídas aqui."""
    import fitz
    destino.mkdir(parents=True, exist_ok=True)
    W, H = 595, 842
    saida: dict[str, Path] = {}

    def salvar(doc, nome):
        doc.save(destino / nome)
        saida[nome] = destino / nome

    def sup(pg, x, y, m, size=11):
        pg.insert_text((x, y - size * 0.35), m, fontsize=size * 0.6, fontname="tiro")

    d = fitz.open()
    for n in range(4):
        pg = d.new_page(width=W, height=H)
        y = 90
        for i in range(6):
            t = f"Paragrafo {n}.{i}: a sociedade anonima tem o capital dividido em acoes"
            pg.insert_text((72, y), t, fontsize=11, fontname="tiro")
            if i in (1, 3):
                sup(pg, 72 + fitz.get_text_length(t, "tiro", 11) + 1, y, str(i))
            y += 15
            pg.insert_text((72, y), f"dos socios limitada ao preco de emissao.{i + 1} e art.5 do estatuto", fontsize=11, fontname="tiro")
            y += 22
        for k, linha in enumerate(("1 Nota um da pagina com texto suficiente para ser nota.", "continua a nota um sem marca.",
                                   "3 Nota tres no mesmo bloco.", "2 Nota dois fora de ordem.")):
            pg.insert_text((72, 720 + 10 * k), linha, fontsize=8, fontname="tiro")
        pg.insert_text((290, 820), str(n + 1), fontsize=9, fontname="helv")
    salvar(d, "s1-notas.pdf")
    d = fitz.open()
    for n, fol in enumerate(["i", "ii", "iii", "1", "2", "3", "9", "5"]):
        pg = d.new_page(width=W, height=H)
        pg.insert_text((72, 100), f"Texto da pagina fisica {n + 1} com conteudo substantivo.", fontsize=11, fontname="tiro")
        pg.insert_text((290, 820), fol, fontsize=9, fontname="helv")
    d.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
                       {"startpage": 3, "prefix": "", "style": "D", "firstpagenum": 1},
                       {"startpage": 7, "prefix": "A-", "style": "D", "firstpagenum": 1}])
    salvar(d, "s2-rotulos.pdf")
    d = fitz.open()
    for n in range(5):
        pg = d.new_page(width=W, height=H)
        pg.insert_text((200, 40), "Revista de Direito Societario - vol. 12", fontsize=8, fontname="helv")
        if n == 0:
            pg.insert_text((72, 100), "Da Assembleia Geral", fontsize=16, fontname="hebo")
        for i in range(10):
            pg.insert_text((72, 130 + 14 * i), f"Linha {i} do corpo, pagina {n}, texto repetido de assembleia geral", fontsize=11, fontname="tiro")
        pg.insert_text((72, 810), f"Autor Fulano | {n + 1}", fontsize=8, fontname="helv")
        pg.insert_text((480, 810), f"— {n + 1} —", fontsize=8, fontname="tiro")
    salvar(d, "s3-mobiliario.pdf")
    d = fitz.open()
    for n in range(4):
        pg = d.new_page(width=W, height=H)
        for i in range(8):
            pg.insert_text((72, 100 + 14 * i), f"Corpo do despacho, linha {i}, pagina {n}.", fontsize=11, fontname="tiro")
        pg.insert_text((560, 700), f"Documento assinado eletronicamente pag {n + 1} codigo 0012345", fontsize=7,
                       fontname="helv", rotate=90)
        if n == 2:
            pg.insert_text((40, 400), "Texto girado em pagina unica", fontsize=7, fontname="helv", rotate=270)
        if n == 3:
            pg.set_rotation(90)
    salvar(d, "s4-girado.pdf")
    d = fitz.open()
    pg = d.new_page(width=W, height=H)
    for i, linha in enumerate(["A administracao compete ao conselho e a direto-", "ria, na forma do estatuto; o socio-",
                               "gerente responde pelos atos pratica\u00ad", "dos no exercicio. Termina com hifen admi-"]):
        pg.insert_text((72, 100 + 14 * i), linha, fontsize=11, fontname="tiro")
    d.new_page(width=W, height=H).insert_text((72, 100), "nistracao e segue na pagina seguinte.", fontsize=11, fontname="tiro")
    salvar(d, "s5-hifen.pdf")
    d = fitz.open()
    for n in range(3):
        pg = d.new_page(width=W, height=H)
        y = 600
        for i in range(3):
            t = f"Ultimo paragrafo do corpo {i} com chamada"
            pg.insert_text((72, y), t, fontsize=11, fontname="tiro")
            sup(pg, 72 + fitz.get_text_length(t, "tiro", 11) + 1, y, str(i + 1))
            y += 13
        for i in range(3):
            pg.insert_text((72, y), f"{i + 1} Nota {i + 1} em fonte menor logo apos o corpo.", fontsize=8, fontname="tiro")
            y += 9.5
    salvar(d, "s6-divisao.pdf")
    d = fitz.open()
    for n in range(3):
        pg = d.new_page(width=W, height=H)
        pg.insert_text((72, 80), f"Capitulo {n + 1}", fontsize=18, fontname="hebo")
        for i in range(5):
            t = f"Texto com chamada repetida da mesma nota numero {i}"
            pg.insert_text((72, 110 + 16 * i), t, fontsize=11, fontname="tiro")
            sup(pg, 72 + fitz.get_text_length(t, "tiro", 11) + 1, 110 + 16 * i, "*" if i % 2 else "a")
        pg.insert_text((72, 760), "* Nota de asterisco do capitulo.", fontsize=8, fontname="tiro")
        pg.insert_text((72, 770), "a Nota de letra minuscula.", fontsize=8, fontname="tiro")
        pg.insert_text((290, 30), "xiv", fontsize=8, fontname="helv")
    salvar(d, "s7-simbolos.pdf")
    # Hostis.
    d = fitz.open()
    for i in range(160):
        pg = d.new_page(width=1000, height=1500)
        pg.insert_text((100, 900), "A", fontsize=600 - 0.5 * i, fontname="hebo")
        pg.insert_text((100, 1200), "corpo de texto comum da pagina com algumas palavras", fontsize=10, fontname="tiro")
    salvar(d, "h-profundo.pdf")
    d = fitz.open()
    for i in range(6):
        d.new_page().insert_text((72, 100), f"Pagina {i} com rotulos hostis.", fontsize=11)
    d.xref_set_key(d.pdf_catalog(), "PageLabels", "<</Nums[0<</S/a/St 26>>3<</P(X)>>4<</S/R/St 3999>>]>>")
    salvar(d, "h-rotulos.pdf")
    d = fitz.open()
    for n in range(40):
        pg = d.new_page(width=W, height=H)
        pg.insert_text((200, 40), "Tratado de Direito Societario - Tomo II", fontsize=8, fontname="helv")
        y = 75
        for i in range(20):
            t = f"Linha {i} do corpo com chamada de nota e texto da lei.{i + 1}"
            pg.insert_text((72, y), t, fontsize=10, fontname="tiro")
            sup(pg, 72 + fitz.get_text_length(t, "tiro", 10) + 1, y, str(i + 1), size=10)
            y += 12.5
        y += 4
        for i in range(20):
            pg.insert_text((72, y), f"{i + 1} Nota {i + 1} pag {n} cf. art. 5 e p. 12.", fontsize=7, fontname="tiro")
            y += 8.2
        pg.insert_text((290, 825), str(n + 1), fontsize=8, fontname="helv")
        pg.insert_text((570, 600), f"Documento assinado eletronicamente pag {n + 1}", fontsize=6, fontname="helv", rotate=90)
    salvar(d, "h-notas-girado.pdf")
    (destino / "h-cjk.txt").write_text("".join(chr(0x4E00 + (i * 7919) % 20000) for i in range(12000)), encoding="utf-8")
    saida["h-cjk.txt"] = destino / "h-cjk.txt"
    k2 = {"k2-h1.html": '<html><head><meta charset="iso-8859-1"></head><body><p>ÍNDICE e Ação</p></body></html>',
          "k2-h2.html": '<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1"></head>'
                        '<body><p>Ação societária</p></body></html>',
          "k2-h3.html": '<html><head><!-- <meta charset="windows-1252"> --><meta charset="utf-8"></head><body>Ação</body></html>',
          "k2-x1.xml": '<?xml version="1.0" encoding="us-ascii"?><a>Ação</a>'}
    for nome, texto in k2.items():
        (destino / nome).write_bytes(texto.encode("utf-8"))
        saida[nome] = destino / nome
    return saida


def _utf8_valido(caminho: Path) -> bool:
    try:
        caminho.read_bytes().decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _declarado_nao_utf8(caminho: Path) -> bool:
    """Declaração de codificação diferente de UTF-8, lida por expressão própria do teste (independente do src)."""
    import re
    achado = re.search(rb"(?:charset|encoding)\s*=\s*[\"']?([A-Za-z0-9_.:-]+)", caminho.read_bytes()[:1024], re.I)
    return bool(achado) and achado.group(1).lower().replace(b"_", b"-") not in (b"utf-8", b"utf8")


def _exif(caminho: Path) -> int | None:
    from PIL import Image
    with Image.open(caminho) as im:
        return im.getexif().get(0x0112)


@unittest.skipUnless(TEM_PDF and (CORPUS / "gerar.py").is_file() and EMISSOR.is_file(), "Camada A ou PyMuPDF ausente")
class CamadaAE3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="e3-")
        cls.dir = Path(cls.tmp.name)
        cls.fx = cls.dir / "fx"
        r = _rodar([sys.executable, str(CORPUS / "gerar.py"), "--saida", str(cls.fx)])
        if r.returncode != 0:
            raise unittest.SkipTest("gerar.py falhou: " + r.stderr.decode(errors="replace")[-300:])
        cls.fixtures = sorted(p for p in cls.fx.iterdir() if p.suffix != ".json")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _emitir_todas(self) -> Path:
        saidas = self.dir / "saidas"
        if saidas.is_dir():
            return saidas
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as pool:
            # --validar-estrutura exige jsonschema (sem ele a emissão sai "internal", por desenho): só com o pacote.
            flag = ["--validar-estrutura"] if TEM_JSONSCHEMA else []
            list(pool.map(lambda f: _rodar([sys.executable, str(EMISSOR), str(f), str(saidas / f.stem), *flag]),
                          self.fixtures))
        return saidas

    @unittest.skipUnless(VALIDADOR.exists(), "scripts/ ausente")
    def test_emissao_valida_em_todas_as_fixtures(self):
        saidas = self._emitir_todas()
        docs = sorted(saidas.glob("*/document.json"))
        falhas = {p.parent.name: json.loads(p.read_text())["codigo"] for p in saidas.glob("*/erro.json")}
        self.assertEqual(falhas, {"c28-byte-0x81": "malformed"})
        self.assertEqual(len(docs) + len(falhas), len(self.fixtures))
        r = _rodar([sys.executable, str(VALIDADOR), *map(str, docs)])
        self.assertEqual(r.returncode, 0, r.stdout.decode(errors="replace")[-2000:])
        if TEM_JSONSCHEMA:
            self.assertNotIn(b"jsonschema ausente", r.stdout)
        # E4: toda fixture que converte tem chunks-v2.jsonl ao lado do document.json, válido pelo validador do contrato
        # (estrutura e invariantes cruzadas com o document.md e o v2).
        for doc in docs:
            with self.subTest(fixture=doc.parent.name):
                ck = doc.parent / "chunks-v2.jsonl"
                self.assertTrue(ck.is_file())
                rc, rel = _validar_chunks_v2(ck, doc.parent / "document.md", doc)
                self.assertEqual(rc, 0, rel[-2000:])
                if TEM_JSONSCHEMA:
                    self.assertNotIn("jsonschema ausente", rel)

    def test_chunks_v2_compostos_e_embed_em_pdf_com_notas(self):
        """Chunk pequeno (256) e capacidades opcionais ligadas: compostos com a nota ligada e todos válidos."""
        compostos = 0
        for nome in ("c11-reinicio-por-pagina", "c12-mesma-marca-notas-distintas", "c13-notas-por-capitulo",
                     "c16-chamada-repetida", "c17-nota-varios-paragrafos", "c03-romano-arabico"):
            f = self.fx / f"{nome}.pdf"
            destino = self.dir / "e4-compostos" / nome
            rc, saida = _worker(SRC, f, destino, {"embed_text": True, "compostos": True},
                                chunk_size_chars=256, chunk_overlap_chars=0)
            with self.subTest(fixture=nome):
                self.assertEqual(rc, 0)
                linhas = [json.loads(x) for x in saida["chunks_v2"].decode("utf-8").splitlines()]
                v1 = [json.loads(x) for x in saida["chunks"]["chunks.jsonl"].decode("utf-8").splitlines()]
                contiguos = [c for c in linhas if "spans" not in c]
                self.assertEqual([(c["chunk_id"], c["char_start"], c["char_end"]) for c in contiguos],
                                 [(c["chunk_id"], c["char_start"], c["char_end"]) for c in v1])
                self.assertTrue(all("embed_text" in c for c in linhas))
                compostos += sum(1 for c in linhas if "spans" in c)
                rc, rel = _validar_chunks_v2(destino / "chunks-v2.jsonl", destino / "pacote" / "document.md",
                                             destino / "v2.json")
                self.assertEqual(rc, 0, rel[-2000:])
                if nome == "c03-romano-arabico":
                    self.assertTrue(any(c["printed_pages"] for c in linhas))
        self.assertGreater(compostos, 0)

    @unittest.skipUnless((CORPUS / "avaliar.py").is_file(), "avaliar.py ausente")
    def test_oraculo_avaliar_com_executar(self):
        saidas = self.dir / "aval"
        rel = self.dir / "aval.json"
        r = _rodar([sys.executable, str(CORPUS / "avaliar.py"), "--fixtures", str(self.fx), "--saidas", str(saidas),
                    "--executar", f"{sys.executable} {EMISSOR}", "--json", str(rel)], cwd=RAIZ, timeout=1800)
        dados = json.loads(rel.read_text(encoding="utf-8"))
        reprovados = {it["id"] for f in dados["fixtures"] for it in f["itens"] if it["gate"] and not it["aprovado"]}
        # Itens que dependem da instalação do Tesseract (versão, dados de idioma): podem reprovar em outro ambiente
        # sem defeito da E3; os demais limites declarados têm de continuar reprovando, e nada mais pode reprovar.
        dependentes_de_ocr = {i for i in reprovados if re.fullmatch(r"c34-[a-z0-9-]+:T1|c08-scan-degradado:E\d", i)}
        self.assertEqual(reprovados - dependentes_de_ocr, REPROVADOS_DECLARADOS - {"c08-scan-degradado:E1"},
                         "reprovados fora da lista declarada")
        # Com os limites declarados, o oráculo sai 1; nos casos sem limite declarado, sai 0.
        self.assertEqual(r.returncode, 1 if reprovados else 0)
        fora = sorted({it["caso"] for f in dados["fixtures"] for it in f["itens"] if it["id"] in REPROVADOS_DECLARADOS})
        casos = sorted(set(dados["casos_selecionados"]) - set(fora), key=lambda c: int(c[1:]))
        r2 = _rodar([sys.executable, str(CORPUS / "avaliar.py"), "--fixtures", str(self.fx), "--saidas", str(saidas),
                     "--casos", ",".join(casos)], cwd=RAIZ)
        self.assertEqual(r2.returncode, 0, r2.stdout.decode(errors="replace")[-2000:])

    def test_nao_interferencia_frente_a_base_e2(self):
        if shutil.which("git") is None or _rodar(["git", "-C", str(RAIZ), "cat-file", "-e", BASE_E2 + "^{commit}"]).returncode:
            self.skipTest("git ou a base 24c20aa ausente")
        base_src = self.dir / "base-e2"
        base_src.mkdir()
        arq = _rodar(["git", "-C", str(RAIZ), "archive", BASE_E2, "src"]).stdout
        subprocess.run(["tar", "-x", "-C", str(base_src)], input=arq, check=True)

        def par(f):
            return f, _worker(base_src / "src", f, self.dir / "ni" / "base" / f.stem), _worker(SRC, f, self.dir / "ni" / "e3" / f.stem)
        extras = _entradas_extras(self.dir / "extras")
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as pool:
            resultados = list(pool.map(par, [*self.fixtures, *extras.values()]))
        diferentes = []
        for f, (rcb, b), (rce, e) in resultados:
            with self.subTest(fixture=f.name):
                if e["v2"] is not None:
                    self.assertFalse([w for w in e["v2"]["warnings"] if w.startswith("enrich_failed")], f.name)
                saida = lambda r, x: (r, x["md"], x["chunks"], x["json"], x["avisos"])
                # E4: chunks v2 pedidos ao worker não mudam nada do --schema 1 (comparado acima, com todo o diretório
                # chunks/ v1); o worker da base ignora o pedido. Os chunks v2 emitidos são válidos e os contíguos
                # correspondem um a um aos chunks v1.
                if rce == 0 and e["v2"] is not None:
                    self.assertIsNotNone(e["chunks_v2"], f.name)
                    destino = self.dir / "ni" / "e3" / f.stem
                    rc, rel = _validar_chunks_v2(destino / "chunks-v2.jsonl", destino / "pacote" / "document.md",
                                                 destino / "v2.json")
                    self.assertEqual(rc, 0, rel[-2000:])
                    v1 = [json.loads(x) for x in e["chunks"]["chunks.jsonl"].decode("utf-8").splitlines()]
                    v2c = [json.loads(x) for x in e["chunks_v2"].decode("utf-8").splitlines()]
                    self.assertEqual([(c["chunk_id"], c["index"], c["char_start"], c["char_end"], c["text"]) for c in v2c],
                                     [(c["chunk_id"], c["index"], c["char_start"], c["char_end"], c["text"]) for c in v1])
                self.assertIsNone(b["chunks_v2"])
                if saida(rcb, b) != saida(rce, e):
                    diferentes.append(f.name)
                    metodo = (e["v2"]["pages"][0]["quality_signals"].get("source_encoding") or {}).get("method") if e["v2"] else None
                    classe_a = f.suffix in fatos.FONTES_DE_TEXTO and (
                        (rcb != 0 and metodo in ("fallback", "declared", "bom"))
                        or (metodo == "declared" and _utf8_valido(f) and _declarado_nao_utf8(f)))
                    classe_b = (f.suffix in fatos.FONTES_DE_IMAGEM and (_exif(f) or 1) in range(2, 9) and e["v2"] is not None
                                and e["v2"]["pages"][0]["quality_signals"]["image_orientation"]["applied"])
                    self.assertTrue(classe_a or classe_b, "difere da base fora das classes A e B")
                    continue
                if b["v2"] is None:
                    continue
                for pb, pe in zip(b["v2"]["pages"], e["v2"]["pages"]):
                    self.assertEqual("".join(x["text"] for x in pe["blocks"]), "".join(x["text"] for x in pb["blocks"]))
                def cobre(v):
                    """União dos intervalos do Markdown cobertos (a divisão parte um intervalo em pedaços contíguos)."""
                    uniao: list[list[int]] = []
                    for a, z in sorted((r["char_start"], r["char_end"]) for r in v["render_map"]):
                        if uniao and a <= uniao[-1][1]:
                            uniao[-1][1] = max(uniao[-1][1], z)
                        else:
                            uniao.append([a, z])
                    return uniao
                self.assertEqual(cobre(e["v2"]), cobre(b["v2"]))
                self.assertEqual(e["v2"]["representation"], b["v2"]["representation"])
        self.__class__.diferentes = diferentes
        # k2-h2.html (UTF-8 válido declarado ISO-8859-1) sai idêntico à base: UTF-8 válido prevalece (titular, 15/12/2026).
        esperado = {"c27-cp1252-csv.csv", "c27-cp1252-txt.txt", "c29-utf16le-bom.txt", "c29-utf16be-bom.txt",
                    "c30-html-meta-charset.html", "c30-html-http-equiv.html",
                    *(f"c34-exif-{n}.jpg" for n in range(2, 9))}
        self.assertEqual(set(diferentes), esperado)


if __name__ == "__main__":
    unittest.main()
