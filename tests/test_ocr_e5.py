# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E5 da 3.0.0, sem roteamento por ilegibilidade (fora da 3.0.0, pre-registro 14.7, item 4): nao perda de pagina no
OCR e nenhum acesso a rede durante a conversao, sobre o comportamento atual do conversor.

- OCR que falha ou estoura o tempo em uma pagina nao a remove: pages[] com todas as folhas e aviso ocr_failed, com 1 e
  com 4 workers (Tesseract falso em script).
- Nenhuma rota de conversao abre conexao de rede: gancho de auditoria do Python (PEP 578) no worker de cada formato e
  no supervisor.
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest

from traslado import enrich
from traslado.model import Options

RAIZ = Path(__file__).resolve().parents[1]
SRC = Path(enrich.__file__).resolve().parents[2]
CORPUS = RAIZ / "benchmarks" / "corpus-a"
TEM_PDF = importlib.util.find_spec("fitz") is not None and importlib.util.find_spec("PIL") is not None


def _rodar(cmd, env=None, cwd=None, timeout=900):
    return subprocess.run(cmd, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)


def _tesseract() -> str | None:
    from traslado.ocr import find_tesseract
    try:
        return find_tesseract()
    except Exception:
        return None


def _worker(src: Path, fonte: Path, destino: Path, opcoes: dict, prefixo: list[str] | None = None) -> tuple[int, dict]:
    """Roda o worker de `src` sobre `fonte` com o dicionário de opções dado (chunks v1 e v2 pedidos)."""
    destino.mkdir(parents=True)
    snapshot = destino / ("input" + fonte.suffix.lower())
    shutil.copyfile(fonte, snapshot)
    (destino / "pacote").mkdir()
    pedido = destino / "request.json"
    pedido.write_text(json.dumps({"source_name": fonte.name, "sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                                  "snapshot": str(snapshot), "workspace": str(destino / "pacote"), "options": opcoes,
                                  "v2_out": str(destino / "v2.json"), "chunks_v2_out": str(destino / "chunks-v2.jsonl"),
                                  "chunks_v2": {}}), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(src))
    cmd = prefixo or [sys.executable, "-P", "-m", "traslado.worker"]
    rc = _rodar([*cmd, str(pedido)], env=env, cwd=destino).returncode
    pacote = destino / "pacote"
    leia = lambda p: p.read_bytes() if p.is_file() else None
    v1 = None
    if (pacote / "document.json").is_file():
        v1 = json.loads((pacote / "document.json").read_text(encoding="utf-8"))
        v1.pop("duration_seconds", None)
        # Campo neutralizado pelo contrato da projeção (projecao-schema1.md, §2): a base é de outra versão.
        v1.pop("converter_version", None)
    v2 = None
    if (destino / "v2.json").is_file():
        v2 = json.loads((destino / "v2.json").read_text(encoding="utf-8"))
        v2.pop("duration_seconds", None)
        v2.pop("converter_version", None)  # idem; a versão do motor classic acompanha a do conversor
        for motor in v2.get("engines") or []:
            if motor.get("name") == "classic":
                motor.pop("version", None)
    pasta = pacote / "chunks"
    chunks = {p.name: p.read_bytes() for p in sorted(pasta.iterdir())} if pasta.is_dir() else None
    return rc, {"md": leia(pacote / "document.md"), "chunks": chunks, "json": v1, "layout": leia(pacote / "document-layout.json"),
                "avisos": leia(pacote / "LEIA-AVISOS.txt"), "v2": v2, "chunks_v2": leia(destino / "chunks-v2.jsonl")}


def _opcoes(**valores) -> dict:
    return {k: v for k, v in asdict(Options(chunks=True, **valores)).items() if k not in ("legacy", "structure") or v}


def _gerar_camada_a(destino: Path) -> list[Path]:
    r = _rodar([sys.executable, str(CORPUS / "gerar.py"), "--saida", str(destino)])
    if r.returncode != 0:
        raise unittest.SkipTest("gerar.py falhou: " + r.stderr.decode(errors="replace")[-300:])
    return sorted(p for p in destino.iterdir() if p.suffix != ".json")


@unittest.skipUnless(TEM_PDF and (CORPUS / "gerar.py").is_file(), "PyMuPDF/Pillow ou gerador da Camada A ausente")
class NaoInterferenciaE4(unittest.TestCase):
    """Frente a t30/e4 (644d02e): document.md, todo o diretorio chunks/ v1, document.json v1, document-layout.json,
    LEIA-AVISOS.txt e chunks-v2.jsonl iguais em todas as fixtures da Camada A e nas entradas extras da E3; no v2 (sem
    duration_seconds) so pode mudar `labels` de pagina com rotulo declarado "" (correcao da pagination)."""
    BASE = "644d02e"

    def test_nao_interferencia_frente_a_base_e4(self):
        if shutil.which("git") is None or _rodar(["git", "-C", str(RAIZ), "cat-file", "-e", self.BASE + "^{commit}"]).returncode:
            self.skipTest("git ou a base 644d02e ausente")
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory(prefix="e5-ni-") as raw:
            d = Path(raw)
            fixtures = _gerar_camada_a(d / "fx")
            base_src = d / "base"
            base_src.mkdir()
            arq = _rodar(["git", "-C", str(RAIZ), "archive", self.BASE, "src"]).stdout
            subprocess.run(["tar", "-x", "-C", str(base_src)], input=arq, check=True)
            e3 = importlib.util.spec_from_file_location("e3_extras_e5", Path(__file__).with_name("test_enrich_e3.py"))
            mod = importlib.util.module_from_spec(e3)
            e3.loader.exec_module(mod)
            extras = mod._entradas_extras(d / "extras")
            op = _opcoes()

            def par(f):
                return f, _worker(base_src / "src", f, d / "b" / f.stem, op), _worker(SRC, f, d / "e" / f.stem, op)
            with ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as pool:
                resultados = list(pool.map(par, [*fixtures, *extras.values()]))
            chaves = ("md", "chunks", "json", "layout", "avisos", "chunks_v2")
            rotulos_mudados = []
            # Decisão do titular de 15/12/2026 (K2): UTF-8 válido prevalece sobre a declaração. Muda, frente a 644d02e,
            # só o que a decisão muda: no HTML UTF-8 declarado ISO-8859-1 que decodificava pelo declarado (k2-h2) os
            # artefatos voltam a ser os da 2.x (conferidos frente a 24c20aa em test_enrich_e3); nas outras entradas do K2,
            # só `source_encoding` e os avisos `declared_encoding_*` do v2.
            decisao_k2 = {"k2-h1.html", "k2-h3.html", "k2-x1.xml"}

            def sem_k2(v2):
                for pg in v2["pages"]:
                    pg["quality_signals"].pop("source_encoding", None)
                    pg["warnings"] = [w for w in pg["warnings"] if not w.startswith("declared_encoding_")]
                return v2
            for f, (rcb, b), (rce, e) in resultados:
                with self.subTest(fixture=f.name):
                    if f.name == "k2-h2.html":
                        self.assertEqual((rcb, rce), (0, 0))
                        continue
                    if f.name in decisao_k2 and b["v2"] is not None and e["v2"] is not None:
                        sem_k2(b["v2"]), sem_k2(e["v2"])
                    self.assertEqual((rcb, *(b[k] for k in chaves)), (rce, *(e[k] for k in chaves)))
                    if b["v2"] is None or e["v2"] is None:
                        self.assertEqual(b["v2"], e["v2"])
                        continue
                    for pb, pe in zip(b["v2"]["pages"], e["v2"]["pages"]):
                        if pb["labels"] != pe["labels"]:
                            self.assertEqual(pb["labels"]["declared"], "", f.name)
                            rotulos_mudados.append((f.name, pb["index"]))
                        pb.pop("labels"), pe.pop("labels")
                    self.assertEqual(b["v2"], e["v2"])
            self.assertGreater(len(resultados), len(fixtures))
            print(f"\nnao interferencia e4: {len(resultados)} entradas; rotulos mudados: {rotulos_mudados}", file=sys.stderr)


FALSO_TESSERACT = textwrap.dedent('''\
    #!{python}
    import sys, time
    from pathlib import Path
    args = sys.argv[1:]
    if "--list-langs" in args:
        print('List of available languages in "/x" (1):')
        print("eng")
        raise SystemExit(0)
    imagem, base = args[0], Path(args[1])
    nome = Path(imagem).name
    if "page-{lenta}." in nome:
        time.sleep(30)
    if "page-{quebrada}." in nome:
        raise SystemExit(7)
    base.with_suffix(".txt").write_text("FOLHA " + nome + "\\n", encoding="utf-8")
    cab = "level\\tpage_num\\tblock_num\\tpar_num\\tline_num\\tword_num\\tleft\\ttop\\twidth\\theight\\tconf\\ttext\\n"
    base.with_suffix(".tsv").write_text(cab + "5\\t1\\t1\\t1\\t1\\t1\\t10\\t10\\t50\\t20\\t96\\tFOLHA\\n"
                                        + "5\\t1\\t1\\t1\\t1\\t2\\t70\\t10\\t90\\t20\\t96\\t" + nome + "\\n", encoding="utf-8")
''')


@unittest.skipUnless(TEM_PDF and os.name != "nt", "PyMuPDF/Pillow ausente ou Windows (falso Tesseract em script)")
class OcrSemPerdaDePagina(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="e5-ocr-")
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _escaneado(self, folhas: int) -> Path:
        import fitz
        from PIL import Image, ImageDraw
        doc = fitz.open()
        for i in range(1, folhas + 1):
            img = Image.new("RGB", (800, 450), "white")
            ImageDraw.Draw(img).text((60, 80 + 10 * i), f"FOLHA {i} DIGITALIZADA", fill="black")
            buf = io.BytesIO()
            img.save(buf, "PNG")
            pagina = doc.new_page(width=400, height=225)
            pagina.insert_image(pagina.rect, stream=buf.getvalue())
        alvo = self.dir / "escaneado.pdf"
        doc.save(alvo)
        doc.close()
        return alvo

    def _falso(self, lenta: int, quebrada: int) -> Path:
        exe = self.dir / "tesseract"
        exe.write_text(FALSO_TESSERACT.format(python=sys.executable, lenta=lenta, quebrada=quebrada), encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        return exe

    def test_timeout_e_falha_de_ocr_mantem_todas_as_folhas(self):
        from traslado.runner import execute
        fonte = self._escaneado(4)
        exe = self._falso(lenta=2, quebrada=3)
        for workers in (1, 4):
            with self.subTest(ocr_workers=workers):
                saida = self.dir / f"saida-{workers}"
                res = execute(fonte, saida, Options(language="eng", tesseract=str(exe), ocr_timeout=2,
                                                    ocr_workers=workers, chunks=True))
                self.assertEqual(res["status"], "partial", res)
                pacote = Path(res["output"])
                doc = json.loads((pacote / "document.json").read_text(encoding="utf-8"))
                self.assertEqual([p["number"] for p in doc["pages"]], [1, 2, 3, 4])
                self.assertEqual([p["route"] for p in doc["pages"]], ["ocr"] * 4)
                falhas = {p["number"]: [w for w in p["warnings"] if w.startswith("ocr_failed:")] for p in doc["pages"]}
                self.assertEqual(sorted(n for n, w in falhas.items() if w), [2, 3])
                for n in (1, 4):
                    self.assertTrue(any(b["engine"] == "tesseract" for b in doc["pages"][n - 1]["blocks"]))
                avisos = (pacote / "LEIA-AVISOS.txt").read_text(encoding="utf-8")
                self.assertIn("OCR falhou nesta página", avisos)
                self.assertIn("(2 páginas): 2, 3", avisos)
                md = (pacote / "document.md").read_text(encoding="utf-8")
                self.assertIn("page-1.png", md)
                self.assertIn("page-4.png", md)


# ------------------------------------------------------------------------------------------- nenhum acesso à rede
GANCHO = textwrap.dedent('''\
    import sys
    registro = sys.argv.pop(1)
    EVENTOS = ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.bind",
               "socket.sendto", "socket.sendmsg", "socket.__new__", "http.client.connect", "http.client.send",
               "urllib.Request", "ftplib.connect", "smtplib.connect", "imaplib.open", "poplib.connect",
               "nntplib.connect", "telnetlib.Telnet.open", "webbrowser.open")
    def gancho(evento, args):
        if evento in EVENTOS:
            with open(registro, "a", encoding="utf-8") as saida:
                saida.write(evento + "\\n")
            raise PermissionError("rede bloqueada no teste: " + evento)
    sys.addaudithook(gancho)
    from traslado.worker import main
    raise SystemExit(main())
''')


@unittest.skipUnless(TEM_PDF, "PyMuPDF/Pillow ausente")
class SemRede(unittest.TestCase):
    """Nenhuma rota de conversão abre conexão de rede: um gancho de auditoria (PEP 578) registra e bloqueia criação de
    socket, resolução de nome e clientes de rede da biblioteca padrão no worker de cada formato. O Tesseract é processo
    nativo, fora do alcance do gancho (limite declarado)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="e5-rede-")
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _entradas(self) -> dict[str, tuple[Path, dict]]:
        import fitz
        from PIL import Image, ImageDraw
        d = self.dir / "in"
        d.mkdir()
        e: dict[str, tuple[Path, dict]] = {}

        def pôr(nome, dados, **op):
            alvo = d / nome
            alvo.write_bytes(dados) if isinstance(dados, bytes) else alvo.write_text(dados, encoding="utf-8")
            e[nome] = (alvo, op)
        pôr("a.txt", "Texto simples com acentuação.\n")
        pôr("a.md", "# Título\n\nParágrafo.\n")
        pôr("a.json", '{"chave": "valor"}\n')
        pôr("a.xml", "<raiz><item>valor</item></raiz>\n")
        pôr("a.csv", "a,b\n1,2\n")
        pôr("a.tsv", "a\tb\n1\t2\n")
        pôr("a.html", '<html><head><meta charset="utf-8"><link rel="stylesheet" href="http://192.0.2.1/x.css">'
                      '</head><body><p>Olá</p><img src="http://192.0.2.1/x.png"></body></html>\n')
        import docx
        doc = docx.Document()
        doc.add_paragraph("Parágrafo do DOCX.")
        doc.add_table(rows=1, cols=2).rows[0].cells[0].text = "célula"
        buf = io.BytesIO(); doc.save(buf); pôr("a.docx", buf.getvalue())
        import openpyxl
        wb = openpyxl.Workbook(); wb.active["A1"] = "planilha"; wb.active["B1"] = 3
        buf = io.BytesIO(); wb.save(buf); pôr("a.xlsx", buf.getvalue())
        from pptx import Presentation
        prs = Presentation(); slide = prs.slides.add_slide(prs.slide_layouts[1]); slide.shapes.title.text = "Lâmina"
        buf = io.BytesIO(); prs.save(buf); pôr("a.pptx", buf.getvalue())
        img = Image.new("RGB", (600, 200), "white"); ImageDraw.Draw(img).text((20, 80), "IMAGEM 123", fill="black")
        for formato, nome in (("PNG", "a.png"), ("JPEG", "a.jpg")):
            buf = io.BytesIO(); img.save(buf, formato); pôr(nome, buf.getvalue())
        pdf = fitz.open(); pg = pdf.new_page(); pg.insert_text((72, 72), "PDF nativo com texto."); pg.insert_link(
            {"kind": fitz.LINK_URI, "from": fitz.Rect(72, 60, 200, 80), "uri": "http://192.0.2.1/"})
        pôr("nativo.pdf", pdf.tobytes()); pdf.close()
        buf = io.BytesIO(); img.save(buf, "PNG")
        pdf = fitz.open(); pg = pdf.new_page(width=600, height=200); pg.insert_image(pg.rect, stream=buf.getvalue())
        pôr("escaneado.pdf", pdf.tobytes()); pdf.close()
        return e

    def test_nenhuma_conversao_abre_rede(self):
        gancho = self.dir / "gancho.py"
        gancho.write_text(GANCHO, encoding="utf-8")
        entradas = self._entradas()
        tess = _tesseract()
        casos = []
        for nome, (f, op) in entradas.items():
            casos.append((nome, f, _opcoes(language="eng", **op)))
        casos.append(("nativo.pdf[ocr]", entradas["nativo.pdf"][0], _opcoes(language="eng", mode="ocr")))
        if (CORPUS / "gerar.py").is_file():
            fx = _gerar_camada_a(self.dir / "fx")
            for f in fx:
                if f.stem in ("c31-deslocado-29", "c27-cp1252-txt", "c34-exif-6", "c30-meta-charset", "c11-reinicio-por-pagina"):
                    casos.append((f.name, f, _opcoes(language="eng")))
        convertidos = elegiveis = 0
        for nome, f, op in casos:
            with self.subTest(entrada=nome):
                registro = self.dir / "reg" / (nome.replace("[", "_").replace("]", "") + ".txt")
                registro.parent.mkdir(exist_ok=True)
                rc, saida = _worker(SRC, f, self.dir / "out" / registro.stem, op,
                                    prefixo=[sys.executable, "-P", str(gancho), str(registro)])
                self.assertFalse(registro.exists(), registro.read_text(encoding="utf-8") if registro.exists() else "")
                if tess is not None or not (f.suffix in (".png", ".jpg") or "escaneado" in nome or "[ocr" in nome):
                    elegiveis += 1
                    self.assertEqual(rc, 0, nome)
                    self.assertIsNotNone(saida["md"], nome)
                    convertidos += 1
        # Todo caso elegivel no ambiente converte; sem Tesseract ou sem benchmarks/ (pacote de release) ha menos casos,
        # mas os dez formatos nativos sempre entram.
        self.assertEqual(convertidos, elegiveis)
        self.assertGreaterEqual(elegiveis, 10)

    def test_supervisor_sem_rede(self):
        """O supervisor (runner.execute) também não abre rede; o gancho só registra enquanto está armado."""
        armado = {"on": False, "eventos": []}

        def gancho(evento, args):
            if armado["on"] and evento.startswith(("socket.", "http.client.", "urllib.", "ftplib.", "smtplib.")):
                armado["eventos"].append(evento)
        sys.addaudithook(gancho)
        from traslado.runner import execute
        f = self.dir / "a.txt"
        f.write_text("texto\n", encoding="utf-8")
        armado["on"] = True
        try:
            res = execute(f, self.dir / "saida", Options(chunks=True))
        finally:
            armado["on"] = False
        self.assertEqual(res["status"], "complete", res)
        self.assertEqual(armado["eventos"], [])


if __name__ == "__main__":
    unittest.main()
