# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
import hashlib
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

from traslado.errors import CODES, classify, partial_error
from traslado.formats import extract
from traslado.model import Document, Options
from traslado.runner import execute
from scripts.fuzz_atheris import run_single_input


FIXTURES = Path(__file__).parent / 'fixtures' / 'fuzz'
EXPECTED = {
    'finding-docx-0d70b5901ed1b479.docx': 'unsupported',
    'finding-pptx-b5d00d8b70d17015.pptx': 'unsupported',
    'finding-xlsx-af733d34dfd38931.xlsx': 'unsupported',
    'finding-pdf-f3b5d54b09d31a3e.pdf': 'malformed',
    'finding-png-7bdc039f981feb7b.png': 'malformed',
    'finding-pdf-27bc3363e41cc926.pdf': 'malformed',
    'finding-png-ac2c070dc5b61c1b.png': 'malformed',
    'finding-xlsx-afb4ad0fc2d67364.xlsx': 'malformed',
    'finding-pptx-5f1fcbf8955e6394.pptx': 'encrypted',
    'finding-xlsx-4fbf02423d1dba64.xlsx': 'malformed',
    'finding-pdf-3ac1828aca2e29e9.pdf': 'malformed',
    'finding-pdf-6bb47c4e2dbde77f.pdf': 'malformed',
    'finding-pdf-b12a4cccff06bf80.pdf': 'malformed',
    'finding-png-10b7e0fd3c1a2b10.png': 'malformed',
    'finding-png-5b65c6a1651c0e94.png': 'malformed',
    'finding-png-7cc136338409d516.png': 'malformed',
    'finding-png-b6c720ade82e8219.png': 'malformed',
    'finding-png-f8c6de73c820a06b.png': 'malformed',
}


def finding_test(path, route):
    def test(self):
        if path.suffix == '.pdf' and importlib.util.find_spec('fitz') is None:
            self.skipTest('Achado PDF requer PyMuPDF (perfil Full)')
        # Sem Pillow (perfil Core), imagem não é suportada: o código estável esperado é `unsupported`.
        esperado = EXPECTED.get(path.name)
        if path.suffix == '.png' and importlib.util.find_spec('PIL') is None:
            esperado = 'unsupported'
        # Sem python-pptx (perfil Core), o membro criptografado não chega a ser lido: `unsupported`.
        if path.name == 'finding-pptx-5f1fcbf8955e6394.pptx' and importlib.util.find_spec('pptx') is None:
            esperado = 'unsupported'
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            if route == 'execute':
                result = execute(path, root / 'out', Options(mode='native'))
                self.assertEqual(result['status'], 'failed', result)
                code = result.get('error_code')
            elif route == 'extract':
                out = root / 'out'
                out.mkdir()
                document = Document(path.name, hashlib.sha256(path.read_bytes()).hexdigest())
                try:
                    extract(path, out, Options(mode='native', images=False, tables=False, chunks=False), document)
                    issue = partial_error(document)
                except Exception as exc:
                    issue = classify(exc)
                code = issue.code if issue else None
            else:
                run_single_input(path.suffix[1:], path.read_bytes(), root, root / 'artifacts')
                self.assertFalse((root / 'artifacts').exists())
                return
            self.assertIn(code, CODES - {'internal'})
            # O zipfile do Python 3.14.11 acusa antes a divergência entre diretório central e cabeçalho local.
            if (path.name == 'finding-pptx-5f1fcbf8955e6394.pptx' and code == 'malformed'
                    and sys.version_info >= (3, 14, 11)):
                return
            if esperado is not None:
                self.assertEqual(code, esperado)
    return test


class FuzzFindingsC1(unittest.TestCase):
    def test_corpus_present(self):
        self.assertTrue(list(FIXTURES.iterdir()), 'Corpus de fuzz ausente')


# Discover each new payload automatically, including its independent in-process path.
for fixture in sorted(FIXTURES.iterdir()):
    if fixture.is_file():
        for route in ('execute', 'extract', 'harness'):
            setattr(FuzzFindingsC1, f'test_{route}_{fixture.stem.replace("-", "_")}', finding_test(fixture, route))
