# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Medição do orçamento de saída enquanto o worker apaga a pasta temporária do OCR."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from traslado.safety import _directory_bytes


class CorridaDoOrcamento(unittest.TestCase):
    def test_pasta_que_some_durante_a_varredura_nao_derruba_a_medicao(self):
        with tempfile.TemporaryDirectory() as raw:
            raiz = Path(raw)
            (raiz / "ocr-some").mkdir()
            (raiz / "assets").mkdir()
            (raiz / "assets" / "a.bin").write_bytes(b"x" * 7)
            (raiz / "b.bin").write_bytes(b"x" * 5)
            real = os.scandir

            def scandir(caminho="."):
                if Path(os.fspath(caminho)).name == "ocr-some":
                    os.rmdir(caminho)
                return real(caminho)

            with patch("os.scandir", scandir):
                self.assertEqual(_directory_bytes(raiz), 12)
            self.assertFalse((raiz / "ocr-some").exists())


if __name__ == "__main__":
    unittest.main()
