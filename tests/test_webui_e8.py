# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E8: interface web local. Gate de segurança do servidor (sem token, Host estranho, origem cruzada,
outro site, tipo de conteúdo e corpo: todos recusados), cabeçalhos de defesa, ausência do token no HTML e
uma conversão real de ponta a ponta pela API, com prévia inerte."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if not os.environ.get("T11_EXIGE_INSTALADO") and str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from traslado import webui  # noqa: E402


class ServidorDeTeste:
    def __init__(self) -> None:
        self.server = webui.Servidor(webui.Sessao())
        self.port = self.server.server_address[1]
        self.token = self.server.sessao.token
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def pedir(self, metodo: str, caminho: str, corpo=None, *, token=True, host=None, cabecalhos=None,
              bruto: bytes | None = None):
        conexao = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if token is True:
            headers["X-Traslado-Token"] = self.token
        elif isinstance(token, str):
            headers["X-Traslado-Token"] = token
        dados = bruto
        if corpo is not None:
            dados = json.dumps(corpo).encode()
            headers["Content-Type"] = "application/json"
        headers.update(cabecalhos or {})
        conexao.putrequest(metodo, caminho, skip_host=True, skip_accept_encoding=True)
        for nome, valor in headers.items():
            conexao.putheader(nome, valor)
        if dados is not None:
            conexao.putheader("Content-Length", str(len(dados)))
        conexao.endheaders(dados)
        resposta = conexao.getresponse()
        corpo_resposta = resposta.read()
        conexao.close()
        return resposta, corpo_resposta

    def json(self, metodo, caminho, corpo=None, **kw):
        resposta, dados = self.pedir(metodo, caminho, corpo, **kw)
        return resposta.status, json.loads(dados or b"{}")


class SegurancaDoServidorE8(unittest.TestCase):
    def setUp(self) -> None:
        self.s = ServidorDeTeste()

    def tearDown(self) -> None:
        self.s.close()

    def test_escuta_so_no_loopback_em_porta_efemera(self):
        self.assertEqual(self.s.server.server_address[0], "127.0.0.1")
        self.assertNotEqual(self.s.port, 0)
        self.assertGreaterEqual(len(self.s.token), 40)

    def test_api_sem_token_ou_com_token_errado_recusada(self):
        for token in (False, "", "x" * 43, self.s.token[:-1] + ("A" if self.s.token[-1] != "A" else "B")):
            for metodo, caminho, corpo in (("GET", "/api/estado", None), ("GET", "/api/eventos?desde=0", None),
                                           ("POST", "/api/listar", {}), ("POST", "/api/converter", {}),
                                           ("POST", "/api/encerrar", {})):
                with self.subTest(token=token, caminho=caminho):
                    status, _ = self.s.json(metodo, caminho, corpo, token=token)
                    self.assertEqual(status, 401)
        self.assertFalse(self.s.server.sessao.stop.is_set())

    def test_host_estranho_recusado_mesmo_com_token(self):
        for host in ("evil.example", f"evil.example:{self.s.port}", f"localhost:{self.s.port}",
                     f"127.0.0.1:{self.s.port + 1}", "127.0.0.1", f"[::1]:{self.s.port}"):
            for caminho in ("/", "/app.js", "/api/estado"):
                with self.subTest(host=host, caminho=caminho):
                    resposta, _ = self.s.pedir("GET", caminho, host=host)
                    self.assertEqual(resposta.status, 421)

    def test_origem_cruzada_recusada(self):
        for origem in ("http://evil.example", f"http://localhost:{self.s.port}", "null",
                       f"https://127.0.0.1:{self.s.port}"):
            with self.subTest(origem=origem):
                status, _ = self.s.json("POST", "/api/listar", {}, cabecalhos={"Origin": origem})
                self.assertEqual(status, 403)
                resposta, _ = self.s.pedir("GET", "/", cabecalhos={"Origin": origem})
                self.assertEqual(resposta.status, 403)
        status, _ = self.s.json("POST", "/api/listar", {}, cabecalhos={"Origin": f"http://127.0.0.1:{self.s.port}"})
        self.assertEqual(status, 200)

    def test_outro_site_recusado_por_sec_fetch_site(self):
        for site in ("cross-site", "same-site"):
            with self.subTest(site=site):
                status, _ = self.s.json("POST", "/api/listar", {}, cabecalhos={"Sec-Fetch-Site": site})
                self.assertEqual(status, 403)
                resposta, _ = self.s.pedir("GET", "/", cabecalhos={"Sec-Fetch-Site": site})
                self.assertEqual(resposta.status, 403)
        resposta, _ = self.s.pedir("GET", "/", cabecalhos={"Sec-Fetch-Site": "none"}, token=False)
        self.assertEqual(resposta.status, 200)
        status, _ = self.s.json("POST", "/api/listar", {}, cabecalhos={"Sec-Fetch-Site": "none"})
        self.assertEqual(status, 403)

    def test_post_exige_json_e_limite_de_corpo(self):
        resposta, _ = self.s.pedir("POST", "/api/listar", bruto=b"caminho=/",
                                   cabecalhos={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(resposta.status, 415)
        resposta, _ = self.s.pedir("POST", "/api/listar", bruto=b"{}", cabecalhos={"Content-Type": "text/plain"})
        self.assertEqual(resposta.status, 415)
        grande = json.dumps({"caminho": "x" * (webui.BODY_LIMIT + 10)}).encode()
        resposta, _ = self.s.pedir("POST", "/api/listar", bruto=grande, cabecalhos={"Content-Type": "application/json"})
        self.assertEqual(resposta.status, 413)
        resposta, _ = self.s.pedir("POST", "/api/listar", bruto=b"[1]", cabecalhos={"Content-Type": "application/json"})
        self.assertEqual(resposta.status, 400)

    def test_recusa_com_corpo_por_ler_nao_derruba_a_conexao(self):
        # Corpo que chega depois da recusa: sem o descarte, o envio seguinte encontra a conexão derrubada.
        with socket.create_connection(("127.0.0.1", self.s.port), timeout=10) as conexao:
            conexao.sendall((f"POST /api/listar HTTP/1.1\r\nHost: 127.0.0.1:{self.s.port}\r\n"
                             f"X-Traslado-Token: {self.s.token}\r\nContent-Type: text/plain\r\n"
                             "Content-Length: 4\r\n\r\n{}").encode())
            time.sleep(0.3)
            conexao.sendall(b"{")
            time.sleep(0.1)
            conexao.sendall(b"}")  # falha com BrokenPipe ou ConnectionReset se o envio anterior recebeu RST
            resposta = b""
            while parte := conexao.recv(65536):
                resposta += parte
        self.assertTrue(resposta.startswith(b"HTTP/1.1 415"), resposta[:80])

    def test_recusa_sem_corpo_fecha_sem_esperar_o_cliente(self):
        with socket.create_connection(("127.0.0.1", self.s.port), timeout=10) as conexao:
            inicio = time.monotonic()
            conexao.sendall(f"GET /api/estado HTTP/1.1\r\nHost: 127.0.0.1:{self.s.port}\r\n\r\n".encode())
            while conexao.recv(65536):
                pass
            aberta = time.monotonic()
            # O FIN chega antes; só o envio depois dele mostra se o servidor ainda segura a conexão.
            time.sleep(0.3)
            with self.assertRaises(OSError):
                for _ in range(3):
                    conexao.sendall(b"x")
                    time.sleep(0.05)
        self.assertLess(aberta - inicio, 5)

    def test_metodos_nao_previstos_e_rotas_desconhecidas(self):
        for metodo in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            with self.subTest(metodo=metodo):
                resposta, _ = self.s.pedir(metodo, "/api/estado")
                self.assertEqual(resposta.status, 405)
        resposta, _ = self.s.pedir("GET", "/api/nada")
        self.assertEqual(resposta.status, 404)
        resposta, _ = self.s.pedir("GET", "/../../etc/passwd")
        self.assertEqual(resposta.status, 404)
        resposta, _ = self.s.pedir("GET", "/../../etc/passwd", token=False)
        self.assertEqual(resposta.status, 401)

    def test_cabecalhos_de_defesa_e_html_sem_token(self):
        resposta, corpo = self.s.pedir("GET", "/", token=False)
        self.assertEqual(resposta.status, 200)
        csp = resposta.getheader("Content-Security-Policy")
        for diretiva in ("default-src 'none'", "script-src 'self'", "frame-ancestors 'none'", "form-action 'none'"):
            self.assertIn(diretiva, csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(resposta.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resposta.getheader("Referrer-Policy"), "no-referrer")
        self.assertEqual(resposta.getheader("Cache-Control"), "no-store")
        self.assertNotIn(self.s.token.encode(), corpo)
        self.assertNotIn(b"<script>", corpo.lower())
        self.assertNotIn(b" style=", corpo.lower())
        self.assertNotIn(b"Access-Control-Allow-Origin", b"".join(f"{k}:{v}".encode() for k, v in resposta.getheaders()))

    def test_opcao_desconhecida_recusada(self):
        status, dados = self.s.json("POST", "/api/verificar", {"opcoes": {"advanced_kit": "/tmp/x"}})
        self.assertEqual(status, 422)
        self.assertIn("Opção", dados["erro"])


class ContrasteE8(unittest.TestCase):
    @unittest.skipUnless((ROOT / "scripts/contraste_webui.py").is_file(), "script de contraste ausente no pacote")
    def test_pares_de_cor_atendem_wcag_nos_dois_esquemas(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("contraste_webui", ROOT / "scripts/contraste_webui.py")
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        css = (Path(webui.__file__).resolve().parent / "assets/webui.css").read_text(encoding="utf-8")
        self.assertEqual(modulo.conferir(css), [])
        self.assertNotEqual(modulo.conferir(css.replace("--texto-2: #4a4a4f;", "--texto-2: #9a9a9f;")), [])

    def test_ativos_da_pagina_estao_no_pacote(self):
        for nome in ("webui.html", "webui.css", "webui.js", "traslado.png"):
            self.assertTrue((webui.ASSETS / nome).is_file(), nome)


class ConversaoPelaApiE8(unittest.TestCase):
    def setUp(self) -> None:
        self.s = ServidorDeTeste()
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.s.close()
        self.tmp.cleanup()

    def esperar_livre(self, desde=0, limite=120):
        fim = time.monotonic() + limite
        eventos = []
        while time.monotonic() < fim:
            status, dados = self.s.json("GET", f"/api/eventos?desde={desde}")
            self.assertEqual(status, 200)
            eventos += dados["eventos"]
            desde = dados["proximo"]
            if any(e["tipo"] == "livre" for e in dados["eventos"]):
                return eventos, desde
            time.sleep(0.1)
        self.fail(f"sem 'livre' em {limite} s: {eventos[-5:]}")

    def test_converte_texto_e_mostra_previa_inerte(self):
        entrada = self.base / "entrada.md"
        entrada.write_text("# Título\n\nTexto com <script>alert(1)</script> & acentuação.\n", encoding="utf-8")
        saida = self.base / "saida"
        # A primeira conversão fica retida em execute() até a segunda requisição ser respondida: com a primeira
        # em curso, a segunda é sempre recusada com 409, sem depender da velocidade da máquina.
        real, iniciou, liberar = webui.execute, threading.Event(), threading.Event()

        def retida(*args, **kwargs):
            iniciou.set()
            liberar.wait(30)
            return real(*args, **kwargs)
        with mock.patch.object(webui, "execute", side_effect=retida):
            status, _ = self.s.json("POST", "/api/converter", {
                "tipo": "arquivo", "entrada": str(entrada), "saida": str(saida), "recursivo": True,
                "opcoes": {"mode": "auto", "language": "eng", "chunks": True, "chunk_size_chars": 6000,
                           "chunk_overlap_chars": 600, "scan_previews": False, "overwrite": False}})
            self.assertEqual(status, 200)
            self.assertTrue(iniciou.wait(30))
            try:
                status, _ = self.s.json("POST", "/api/converter", {"tipo": "arquivo", "entrada": str(entrada),
                                                                    "saida": str(saida)})
                self.assertEqual(status, 409)
            finally:
                liberar.set()
            eventos, _ = self.esperar_livre()
        resultados = [e for e in eventos if e["tipo"] == "resultado"]
        self.assertEqual(len(resultados), 1, eventos)
        self.assertIn(resultados[0]["estado"], {"complete", "partial"})
        self.assertTrue(Path(resultados[0]["saida"], "document.md").is_file())
        status, previa = self.s.json("POST", "/api/previa", {"posicao": resultados[0]["posicao"]})
        self.assertEqual(status, 200)
        self.assertIn("acentuação", previa["texto"])
        self.assertFalse(previa["truncada"])
        status, _ = self.s.json("POST", "/api/previa", {"posicao": 99})
        self.assertEqual(status, 422)

    def test_entrada_invalida_vira_erro_legivel(self):
        status, dados = self.s.json("POST", "/api/converter", {"tipo": "arquivo", "entrada": str(self.base / "nao"),
                                                               "saida": str(self.base / "s")})
        self.assertEqual(status, 422)
        self.assertIn("Selecione um arquivo", dados["erro"])
        self.assertFalse(self.s.server.sessao.busy)

    def test_listagem_mostra_pastas_e_so_arquivos_suportados(self):
        (self.base / "sub").mkdir()
        (self.base / ".oculta").mkdir()
        (self.base / "a.pdf").write_bytes(b"%PDF-1.4\n")
        (self.base / "b.exe").write_bytes(b"MZ")
        status, dados = self.s.json("POST", "/api/listar", {"caminho": str(self.base)})
        self.assertEqual(status, 200)
        self.assertEqual(dados["pastas"], ["sub"])
        self.assertEqual(dados["arquivos"], ["a.pdf"])
        status, _ = self.s.json("POST", "/api/listar", {"caminho": str(self.base / "inexistente")})
        self.assertEqual(status, 422)

    def test_encerrar_para_o_servidor(self):
        status, _ = self.s.json("POST", "/api/encerrar", {})
        self.assertEqual(status, 200)
        self.assertTrue(self.s.server.sessao.stop.is_set())


if __name__ == "__main__":
    unittest.main()
