# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Digitalização cuja folha declarada (1 px = 1 pt) estoura max_pixels no DPI pedido: o OCR roda em escala menor."""
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from traslado.model import Block, Document, Options

TEM_PDF = all(importlib.util.find_spec(m) for m in ("fitz", "PIL"))


@unittest.skipUnless(TEM_PDF, "PyMuPDF/Pillow ausente (perfil Core)")
class FolhaEnorme(unittest.TestCase):
    def extrair(self, largura, altura, rotacao=0, imagem=(300, 500), **opcoes):
        import fitz
        from PIL import Image
        from traslado import pdf
        vistos = []

        def recognize_blocks(image, workspace, options, transform):
            with Image.open(image) as im:
                w, h = im.size
            vistos.append((w, h, transform(0, 0), transform(w, h)))
            return [Block("text", "FOLHA", engine="tesseract")], []

        with tempfile.TemporaryDirectory() as raw:
            raiz = Path(raw)
            figura = io.BytesIO()
            Image.new("L", imagem, 200).save(figura, "PNG")
            with fitz.open() as doc:
                pagina = doc.new_page(width=largura, height=altura)
                pagina.insert_image(pagina.rect, stream=figura.getvalue())
                pagina.set_rotation(rotacao)
                doc.save(raiz / "scan.pdf")
            documento = Document("scan.pdf", "0" * 64)
            (raiz / "w").mkdir()
            with patch.object(pdf, "recognize_blocks", side_effect=recognize_blocks):
                pdf.extract(raiz / "scan.pdf", raiz / "w", Options(images=False, **opcoes), documento)
        return documento.pages[0], vistos

    def test_folha_enorme_e_reconhecida_dentro_do_limite_e_com_geometria_certa(self):
        for largura, altura, rotacao in ((2095, 3568, 0), (2095, 3568, 90), (14000, 900, 0), (14000, 200, 0)):
            with self.subTest(largura=largura, altura=altura, rotacao=rotacao):
                pagina, vistos = self.extrair(largura, altura, rotacao)
                self.assertEqual(pagina.route, "ocr")
                self.assertEqual([a for a in pagina.warnings if "ocr_failed" in a], [])
                (w, h, origem, fim), = vistos
                self.assertLessEqual(w * h, 20_000_000)
                self.assertLessEqual(max(w, h), 32_767)  # lado máximo aceito pelo Tesseract
                self.assertTrue(8_500_000 < w * h <= 9_000_000 or max(w, h) > 32_700)  # A4 a 300 DPI
                self.assertLess(pagina.metrics["ocr_dpi_reduced"], 250)
                cantos = sorted([origem[0], fim[0]]) + sorted([origem[1], fim[1]])
                for obtido, esperado in zip(cantos, (0, largura, 0, altura)):
                    self.assertAlmostEqual(obtido, esperado, delta=2)

    def test_imagem_de_resolucao_maior_conserva_a_propria_resolucao_ate_o_teto(self):
        for imagem, minimo, maximo in (((3000, 5000), 14_500_000, 15_500_000), ((6000, 10000), 19_500_000, 20_000_000)):
            for rotacao in (0, 90):
                with self.subTest(imagem=imagem, rotacao=rotacao):
                    (w, h, _, _), = self.extrair(2100, 3500, rotacao, imagem=imagem)[1]
                    self.assertTrue(minimo <= w * h <= maximo, (w, h))

    def test_folha_comum_conserva_o_dpi_pedido(self):
        pagina, vistos = self.extrair(595, 842)
        self.assertEqual(vistos[0][:2], (2066, 2924))
        self.assertNotIn("ocr_dpi_reduced", pagina.metrics)

    def test_limite_pequeno_demais_para_ler_texto_continua_recusado(self):
        pagina, vistos = self.extrair(2095, 3568, max_pixels=1_000_000)
        self.assertEqual(vistos, [])
        self.assertTrue(any("excede limite de pixels" in a for a in pagina.warnings))


if __name__ == "__main__":
    unittest.main()
