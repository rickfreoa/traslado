# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Integração da 3.0.0, `--schema 2`: orçamento de saída e enriquecimento falho.

1. Os arquivos v2 privados (v2.json e chunks-v2.jsonl) dividem o orçamento `max_output_bytes` com o pacote: o worker
   recusa (`resource_limit`) antes de gravar o que não cabe, sem deixar arquivo; o supervisor monitora a pasta deles
   durante a execução e confere o tamanho em disco antes de desserializar o v2. O caminho padrão não muda.
2. Enriquecimento falho (`enrich_failed`) com `--schema 2` é resultado parcial: status `partial`, aviso no resultado
   e no LEIA-AVISOS.txt, código de saída 3."""
from __future__ import annotations

from dataclasses import asdict
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from traslado import cli, runner
from traslado.errors import ConversionError
from traslado.model import Options
from traslado.safety import run_bounded

SRC = Path(__file__).resolve().parents[1] / "src"
FOLGA = 200
TEXTO = "".join(f"Parágrafo {i}: texto de teste com acentuação, para o orçamento de saída.\n\n" for i in range(40))


def _opcoes(**valores) -> dict:
    return {k: v for k, v in asdict(Options(chunks=True, chunk_size_chars=400, chunk_overlap_chars=0,
                                            **valores)).items() if k not in ("legacy", "structure") or v}


def _worker(fonte: Path, destino: Path, opcoes: dict) -> tuple[int, dict | None, Path]:
    destino.mkdir(parents=True)
    pacote = destino / "pacote"
    pacote.mkdir()
    privado = destino / "v2"
    privado.mkdir()
    pedido = destino / "request.json"
    pedido.write_text(json.dumps({"source_name": fonte.name, "sha256": hashlib.sha256(fonte.read_bytes()).hexdigest(),
                                  "snapshot": str(fonte), "workspace": str(pacote), "options": opcoes,
                                  "v2_out": str(privado / "v2.json"),
                                  "chunks_v2_out": str(privado / "chunks-v2.jsonl")}), encoding="utf-8")
    rc = subprocess.run([sys.executable, "-P", "-m", "traslado.worker", str(pedido)], cwd=destino,
                        env=dict(os.environ, PYTHONPATH=str(SRC)), capture_output=True).returncode
    erro = destino / "worker-error.json"
    return rc, json.loads(erro.read_text(encoding="utf-8")) if erro.is_file() else None, destino


def _bytes(*pastas: Path) -> int:
    return sum(p.stat().st_size for pasta in pastas for p in pasta.rglob("*") if p.is_file())


class OrcamentoSchema2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.raiz = Path(cls.tmp.name)
        cls.fonte = cls.raiz / "texto.txt"
        cls.fonte.write_text(TEXTO, encoding="utf-8")
        rc, erro, d = _worker(cls.fonte, cls.raiz / "medida", _opcoes())
        assert rc == 0, erro
        cls.pacote_bytes = _bytes(d / "pacote")
        cls.v2_bytes = _bytes(d / "v2")
        assert cls.v2_bytes > 1000, cls.v2_bytes

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_worker_conta_os_arquivos_v2_privados_no_orcamento(self):
        # O pacote cabe; pacote + v2 privado não cabe (prova da revisão: rc 0 com o v2 fora do orçamento). A folga
        # de 200 bytes cobre a variação de document.json e do v2 (duração e o próprio teto nas opções).
        teto = self.pacote_bytes + self.v2_bytes - FOLGA
        rc, erro, d = _worker(self.fonte, self.raiz / "estouro", _opcoes(max_output_bytes=teto))
        self.assertEqual(rc, 2)
        self.assertEqual(erro["code"], "resource_limit")
        self.assertEqual([p.name for p in (d / "v2").iterdir()], [])  # nenhum arquivo v2, nem parcial

    def test_worker_aceita_quando_cabe_exatamente(self):
        rc, erro, d = _worker(self.fonte, self.raiz / "justo",
                              _opcoes(max_output_bytes=self.pacote_bytes + self.v2_bytes + FOLGA))
        self.assertEqual(rc, 0, erro)
        self.assertEqual(sorted(p.name for p in (d / "v2").iterdir()), ["chunks-v2.jsonl", "v2.json"])

    def test_execute_schema_2_recusa_e_schema_1_nao_muda(self):
        teto = self.pacote_bytes + self.v2_bytes - FOLGA
        opcoes = Options(chunks=True, chunk_size_chars=400, chunk_overlap_chars=0, max_output_bytes=teto)
        r2 = runner.execute(self.fonte, self.raiz / "exec2", opcoes, schema=2)
        self.assertEqual((r2["status"], r2["error_code"]), ("failed", "resource_limit"), r2)
        self.assertFalse([p for p in (self.raiz / "exec2").iterdir()], "nada publicado nem temporário restante")
        r1 = runner.execute(self.fonte, self.raiz / "exec1", opcoes)
        self.assertEqual(r1["status"], "complete", r1)

    def test_supervisor_confere_tamanho_em_disco_antes_de_desserializar(self):
        d = self.raiz / "supervisor"
        pacote, privado = d / "pacote", d / "v2"
        pacote.mkdir(parents=True)
        privado.mkdir()
        (pacote / "document.md").write_text("# x\n", encoding="utf-8")
        (privado / "v2.json").write_bytes(b"{" + b" " * 5000 + b"}")
        with mock.patch.object(runner.json, "loads", side_effect=AssertionError("desserializou antes de medir")):
            with self.assertRaises(ConversionError) as ctx:
                runner._schema2(pacote, privado, "0" * 64, False, 1000)
        self.assertEqual(ctx.exception.code, "resource_limit")

    def test_monitor_conta_pastas_extras_durante_a_execucao(self):
        d = self.raiz / "monitor"
        pacote, extra = d / "pacote", d / "v2"
        pacote.mkdir(parents=True)
        extra.mkdir()
        alvo = extra / "grande.bin"
        filho = [sys.executable, "-c", f"import time; open({str(alvo)!r}, 'wb').write(b'x' * 50000); time.sleep(30)"]
        medidas = {}
        with self.assertRaises(ConversionError) as ctx:
            run_bounded(filho, d, 60, d / "log.txt", budget_root=pacote, max_directory_bytes=10000,
                        measurements=medidas, extra_budget_roots=(extra,))
        self.assertEqual(ctx.exception.code, "resource_limit")
        self.assertEqual(medidas["resource_limit"], "directory")


def _sem_enriquecimento(real):
    """run_bounded com o worker real, mas com o primeiro módulo do enriquecimento falhando (injeção)."""
    def chamar(argv, *args, **kwargs):
        i = argv.index("traslado.worker")
        codigo = ("import sys\nfrom traslado.enrich import fatos\n"
                  "def falha(*a, **k):\n    raise RuntimeError('falha injetada')\n"
                  "fatos.coletar = falha\nfrom traslado import worker\n"
                  "sys.argv = ['worker', sys.argv[1]]\nraise SystemExit(worker.main())\n")
        return real([*argv[:i - 1], "-c", codigo, *argv[i + 1:]], *args, **kwargs)
    return chamar


class EnrichFailedSchema2(unittest.TestCase):
    def test_enrich_failed_e_parcial_com_codigo_3(self):
        with tempfile.TemporaryDirectory() as raw:
            fonte = Path(raw) / "texto.txt"
            fonte.write_text(TEXTO, encoding="utf-8")
            saida = Path(raw) / "saida"
            buffer = io.StringIO()
            with mock.patch.object(runner, "run_bounded", side_effect=_sem_enriquecimento(run_bounded)), \
                    contextlib.redirect_stdout(buffer):
                codigo = cli.main(["convert", str(fonte), "-o", str(saida), "--chunks", "--schema", "2"])
            resultado = json.loads(buffer.getvalue())
            self.assertEqual(codigo, 3, resultado)
            self.assertEqual(resultado["status"], "partial")
            self.assertEqual(resultado["enrich_failed"], "fatos")
            self.assertEqual(resultado["warning_summary"].get("enrich_failed"), 1)
            pacote = Path(resultado["output"])
            avisos = (pacote / "LEIA-AVISOS.txt").read_text(encoding="utf-8")
            self.assertIn("Resultado: partial", avisos)
            self.assertIn("enrich_failed: fatos", avisos)
            self.assertNotIn("Nenhum aviso de extração", avisos)
            manifesto = json.loads((pacote / "manifest.json").read_text(encoding="utf-8"))
            doc = json.loads((pacote / "document.json").read_text(encoding="utf-8"))
            # Pacote inteiro coerente: document.json, manifest e resultado todos parciais.
            self.assertEqual((doc["schema_version"], doc["status"], manifesto["status"], resultado["status"]),
                             (2, "partial", "partial", "partial"))
            self.assertIn("enrich_failed: fatos", doc["warnings"])
            self.assertEqual(manifesto["schema_version"], 2)
            arquivos = {p.relative_to(pacote).as_posix(): p.read_bytes() for p in pacote.rglob("*") if p.is_file()}
            self.assertEqual(sorted(e["path"] for e in manifesto["files"]), sorted(set(arquivos) - {"manifest.json"}))
            for entrada in manifesto["files"]:
                dados = arquivos[entrada["path"]]
                self.assertEqual((entrada["sha256"], entrada["bytes"]), (hashlib.sha256(dados).hexdigest(), len(dados)))
            self.assertEqual(sum(1 for x in avisos.splitlines() if x.startswith("Resultado: ")), 1)
            self.assertIn(f"SHA-256: {doc['source_sha256']}", avisos)
            # O v2 parcial publicado continua válido pelo validador do contrato.
            validador = Path(__file__).resolve().parents[1] / "scripts" / "validar_modelo_v2.py"
            if validador.is_file():
                import importlib.util
                spec = importlib.util.spec_from_file_location("validar_modelo_v2_orc", validador)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                self.assertEqual(mod.invariantes(doc), [])
                estrutura = mod.estrutura(doc)
                if estrutura is not None:
                    self.assertEqual(estrutura, [])
            # Sem --schema 2 a mesma injeção não toca o caminho padrão (o enriquecimento nem é calculado).
            buffer = io.StringIO()
            with mock.patch.object(runner, "run_bounded", side_effect=_sem_enriquecimento(run_bounded)), \
                    contextlib.redirect_stdout(buffer):
                codigo = cli.main(["convert", str(fonte), "-o", str(Path(raw) / "s1"), "--chunks"])
            self.assertEqual(codigo, 0, buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
