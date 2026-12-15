# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Integração da 3.0.0: `traslado convert --schema {1,2}`.

`--schema 1` (padrão) não muda nada: em fixtures de cada formato, a saída de `--schema 1` é idêntica byte a byte à
do comando sem a opção, salvo os campos neutralizados pelo contrato da projeção (docs/contratos/projecao-schema1.md,
§2: `document.json.duration_seconds` e os `sha256`/`bytes` decorrentes no `manifest.json`).
`--schema 2` (experimental) grava o v2 enriquecido, o mesmo `document.md`, `chunks-v2.jsonl` com `--chunks` e
`LEIA-AVISOS.txt`, com `manifest.json` em `schema_version` 2; o v2 e os chunks passam pelos validadores do contrato
(estrutura com `jsonschema`, quando instalado, e invariantes)."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from traslado import cli

try:
    from tests.test_model_v2_e2 import _fixtures
except ImportError:  # execução a partir de tests/
    from test_model_v2_e2 import _fixtures

RAIZ = Path(__file__).resolve().parents[1]
TEM_JSONSCHEMA = importlib.util.find_spec("jsonschema") is not None


def _modulo(nome: str):
    caminho = RAIZ / "scripts" / f"{nome}.py"
    if not caminho.exists():
        return None
    spec = importlib.util.spec_from_file_location(nome + "_int", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _converter(fonte: Path, saida: Path, *extra: str) -> tuple[int, list[dict]]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        codigo = cli.main(["convert", str(fonte), "-o", str(saida), "--chunks", *extra])
    return codigo, [json.loads(linha) for linha in buffer.getvalue().splitlines() if linha.strip()]


def _arquivos(pasta: Path) -> dict[str, bytes]:
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


def _neutro(arquivos: dict[str, bytes]) -> dict[str, object]:
    """Neutraliza só o que o contrato declara variável entre execuções: duração e os hashes que dela decorrem."""
    neutro: dict[str, object] = dict(arquivos)
    doc = json.loads(arquivos["document.json"])
    doc.pop("duration_seconds")
    neutro["document.json"] = doc
    manifesto = json.loads(arquivos["manifest.json"])
    for entrada in manifesto["files"]:
        if entrada["path"] == "document.json":
            entrada["sha256"] = entrada["bytes"] = None
    neutro["manifest.json"] = manifesto
    return neutro


class ConvertSchemaInt(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        raiz = Path(cls.tmp.name)
        (raiz / "fontes").mkdir()
        cls.fontes = _fixtures(raiz / "fontes")
        cls.saidas = {}
        for rotulo, extra in (("padrao", ()), ("s1", ("--schema", "1")), ("s2", ("--schema", "2"))):
            for fonte in cls.fontes:
                destino = raiz / rotulo / fonte.suffix.lstrip(".")
                codigo, resultados = _converter(fonte, destino, *extra)
                cls.saidas[rotulo, fonte.name] = (codigo, resultados, destino)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _pacote(self, rotulo: str, nome: str) -> tuple[int, dict, Path]:
        codigo, resultados, destino = self.saidas[rotulo, nome]
        self.assertEqual(len(resultados), 1)
        return codigo, resultados[0], Path(resultados[0]["output"]) if resultados[0].get("output") else destino

    def test_formatos_cobertos(self):
        sufixos = {f.suffix for f in self.fontes}
        self.assertTrue({".txt", ".csv"} <= sufixos)
        for fonte in self.fontes:  # nenhuma fixture escapa da comparação por falha de conversão
            with self.subTest(fonte=fonte.name):
                self.assertIn(self._pacote("padrao", fonte.name)[1]["status"], {"complete", "partial"})

    def test_schema_1_identico_ao_padrao(self):
        for fonte in self.fontes:
            with self.subTest(fonte=fonte.name):
                c0, r0, p0 = self._pacote("padrao", fonte.name)
                c1, r1, p1 = self._pacote("s1", fonte.name)
                self.assertEqual(c0, c1)
                self.assertEqual(r0["status"], r1["status"])
                self.assertNotIn("schema_version", r1)
                if r0["status"] not in {"complete", "partial"}:
                    continue
                a0, a1 = _arquivos(p0), _arquivos(p1)
                self.assertEqual(sorted(a0), sorted(a1))
                for nome in a0:
                    if nome not in {"document.json", "manifest.json"}:
                        self.assertEqual(a0[nome], a1[nome], nome)  # byte a byte
                self.assertEqual(_neutro(a0), _neutro(a1))
                self.assertEqual(json.loads(a1["manifest.json"])["schema_version"], 1)
                self.assertEqual(json.loads(a1["document.json"])["schema_version"], 1)

    def test_schema_2_pacote_e_manifesto(self):
        for fonte in self.fontes:
            with self.subTest(fonte=fonte.name):
                c1, r1, p1 = self._pacote("s1", fonte.name)
                c2, r2, p2 = self._pacote("s2", fonte.name)
                self.assertEqual(c1, c2)
                self.assertEqual(r1["status"], r2["status"])
                if r2["status"] not in {"complete", "partial"}:
                    continue
                self.assertEqual(r2["schema_version"], 2)
                self.assertNotIn("enrich_failed", r2)
                a1, a2 = _arquivos(p1), _arquivos(p2)
                proprios = {n for n in a2 if not n.startswith("assets/")}
                self.assertEqual(proprios, {"document.json", "document.md", "chunks-v2.jsonl", "LEIA-AVISOS.txt",
                                            "manifest.json"})
                self.assertEqual({n for n in a2 if n.startswith("assets/")}, {n for n in a1 if n.startswith("assets/")})
                for nome in ("document.md", "LEIA-AVISOS.txt"):
                    self.assertEqual(a2[nome], a1[nome], nome)
                manifesto = json.loads(a2["manifest.json"])
                self.assertEqual(manifesto["schema_version"], 2)
                self.assertEqual(sorted(e["path"] for e in manifesto["files"]), sorted(n for n in a2 if n != "manifest.json"))
                for entrada in manifesto["files"]:  # hashes e tamanhos recalculados sobre os bytes publicados
                    dados = a2[entrada["path"]]
                    self.assertEqual((entrada["sha256"], entrada["bytes"]), (hashlib.sha256(dados).hexdigest(), len(dados)))
                doc = json.loads(a2["document.json"])
                self.assertEqual(doc["schema_version"], 2)
                self.assertEqual(doc["status"], manifesto["status"])
                self.assertEqual(doc["source_sha256"], manifesto["source_sha256"])
                for linha in a2["chunks-v2.jsonl"].decode("utf-8").splitlines():
                    self.assertEqual(json.loads(linha)["schema_version"], 2)

    def test_schema_2_valido_pelos_validadores_do_contrato(self):
        modelo, chunks = _modulo("validar_modelo_v2"), _modulo("validar_chunks_v2")
        if modelo is None or chunks is None:
            self.skipTest("scripts/ ausente (pacote de release)")
        for fonte in self.fontes:
            with self.subTest(fonte=fonte.name):
                _, r2, p2 = self._pacote("s2", fonte.name)
                if r2["status"] not in {"complete", "partial"}:
                    continue
                doc = json.loads((p2 / "document.json").read_text(encoding="utf-8"))
                md = (p2 / "document.md").read_bytes().decode("utf-8")
                lista = [json.loads(x) for x in (p2 / "chunks-v2.jsonl").read_text(encoding="utf-8").splitlines() if x]
                self.assertTrue(lista)
                if TEM_JSONSCHEMA:
                    self.assertEqual(modelo.estrutura(doc), [])
                    for chunk in lista:
                        self.assertEqual(chunks.estrutura(chunk), [])
                self.assertEqual(modelo.invariantes(doc), [])
                self.assertEqual(chunks.invariantes(lista, md, doc), [])

    def test_schema_2_sem_chunks_e_sobrescrita_entre_esquemas(self):
        fonte = next(f for f in self.fontes if f.suffix == ".txt")
        with tempfile.TemporaryDirectory() as raw:
            saida = Path(raw)
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                codigo = cli.main(["convert", str(fonte), "-o", str(saida), "--schema", "2"])
            self.assertEqual(codigo, 0)
            pacote = Path(json.loads(buffer.getvalue())["output"])
            self.assertEqual(set(_arquivos(pacote)), {"document.json", "document.md", "LEIA-AVISOS.txt", "manifest.json"})
            codigo, resultados = _converter(fonte, saida, "--overwrite")
            self.assertEqual((codigo, resultados[0]["overwritten"]), (0, True))
            self.assertEqual(json.loads((pacote / "manifest.json").read_bytes())["schema_version"], 1)
            codigo, resultados = _converter(fonte, saida, "--overwrite", "--schema", "2")
            self.assertEqual((codigo, resultados[0]["overwritten"]), (0, True))
            self.assertEqual(json.loads((pacote / "manifest.json").read_bytes())["schema_version"], 2)
            self.assertFalse((pacote / "chunks").exists())

    def test_schema_invalido_e_ajuda(self):
        with tempfile.TemporaryDirectory() as raw:
            erro = io.StringIO()
            with contextlib.redirect_stderr(erro), self.assertRaises(SystemExit) as saida:
                cli.main(["convert", raw, "-o", raw, "--schema", "3"])
            self.assertEqual(saida.exception.code, 2)
            self.assertEqual(json.loads(erro.getvalue())["error_code"], "malformed")
        ajuda = io.StringIO()
        with contextlib.redirect_stdout(ajuda), self.assertRaises(SystemExit):
            cli.main(["convert", "--help"])
        self.assertIn("--schema {1,2}", ajuda.getvalue())
        self.assertIn("EXPERIMENTAL", ajuda.getvalue())


if __name__ == "__main__":
    unittest.main()
