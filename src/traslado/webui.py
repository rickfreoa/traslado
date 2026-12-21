# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Interface web local (E8, opção D): servidor da biblioteca padrão em 127.0.0.1, porta efêmera,
aberto no navegador do sistema (janela de aplicativo do Edge ou do Chrome quando houver).

Defesas do servidor, todas exigidas em cada requisição:
- Host exatamente 127.0.0.1:<porta> (recusa DNS rebinding);
- API só com o cabeçalho X-Traslado-Token igual ao token da sessão (secrets, 256 bits), comparado em tempo
  constante; o token chega à página pelo fragmento da URL, que o navegador não envia ao servidor;
- Origin, quando presente, igual à própria origem; Sec-Fetch-Site, quando presente, same-origin (ou none
  na navegação inicial); POST só com Content-Type application/json e corpo de até 64 KB;
- CSP sem script ou estilo de outra origem, sem inline, sem moldura; nosniff; no-referrer; no-store.
A conversão usa o mesmo caminho da interface Tk (discover, execute, inspect) fora da thread do servidor.
"""
from __future__ import annotations

from collections import Counter
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit, parse_qs

from . import __version__
from .doctor import inspect
from .model import Options
from .registry import SUPPORTED, lookup
from .review import warning_label
from .runner import discover, execute
from .runtime import default_language, default_output_path
from .uicore import STATUS, IMAGE_SUFFIXES, capability_text, read_configuration, read_preview_bytes

HOST = "127.0.0.1"
BODY_LIMIT = 64 * 1024
LIST_LIMIT = 2000
EVENT_LIMIT = 5000
FIRST_CONTACT_TIMEOUT = 180.0
IDLE_TIMEOUT = 150.0  # navegadores reduzem timers de janela oculta a um por minuto
ASSETS = Path(__file__).resolve().parent / "assets"
STATIC = {"/": ("webui.html", "text/html; charset=utf-8"),
          "/app.css": ("webui.css", "text/css; charset=utf-8"),
          "/app.js": ("webui.js", "text/javascript; charset=utf-8"),
          "/icone.png": ("traslado.png", "image/png")}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
OPTION_FIELDS = {"mode", "language", "chunks", "chunk_size_chars", "chunk_overlap_chars", "scan_previews", "overwrite"}


class Recusa(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


class Sessao:
    """Estado de uma sessão da interface: um trabalho por vez, eventos numerados, prévias sob demanda."""

    def __init__(self, token: str | None = None) -> None:
        self.token = token or secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.events: list[dict] = []
        self.first_event = 0
        self.results: list[dict] = []
        self.busy = False
        self.cancel_event = threading.Event()
        self.last_contact: float | None = None
        self.started = time.monotonic()
        self.stop = threading.Event()

    # Eventos -------------------------------------------------------------------------------------------------
    def emit(self, kind: str, **data) -> None:
        with self.lock:
            self.events.append({"n": self.first_event + len(self.events), "tipo": kind, **data})
            excess = len(self.events) - EVENT_LIMIT
            if excess > 0:
                del self.events[:excess]
                self.first_event += excess

    def events_since(self, since: int) -> dict:
        with self.lock:
            start = max(0, since - self.first_event)
            return {"eventos": self.events[start:], "proximo": self.first_event + len(self.events),
                    "ocupado": self.busy}

    def touch(self) -> None:
        self.last_contact = time.monotonic()

    # Ações ---------------------------------------------------------------------------------------------------
    @staticmethod
    def options(payload: dict) -> Options:
        config = str(payload.get("config") or "").strip()
        configured = read_configuration(config) if config else {}
        given = payload.get("opcoes") or {}
        if not isinstance(given, dict) or set(given) - OPTION_FIELDS:
            raise ValueError("Opção não reconhecida")
        configured.update(given)
        if not str(configured.get("language", "")).strip():
            configured["language"] = default_language()
        for name in ("chunk_size_chars", "chunk_overlap_chars"):
            if name in configured:
                configured[name] = int(configured[name])
        for name in ("chunks", "scan_previews", "overwrite"):
            if name in configured and not isinstance(configured[name], bool):
                raise ValueError(f"Opção inválida: {name}")
        return Options(**configured)

    def start_doctor(self, payload: dict) -> dict:
        options = self.options(payload)
        with self.lock:
            if self.busy:
                raise Recusa(HTTPStatus.CONFLICT, "Há uma operação em andamento")
            self.busy = True

        def work() -> None:
            try:
                report = inspect(options.tesseract, options.tessdata)
                self.emit("ambiente", texto=capability_text(report, options.language))
            except Exception as exc:  # noqa: BLE001 - a mensagem vai à tela, como na interface Tk
                self.emit("erro", mensagem=str(exc))
            finally:
                with self.lock:
                    self.busy = False
                self.emit("livre")
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def start_conversion(self, payload: dict) -> dict:
        source_text = str(payload.get("entrada") or "").strip().strip('"')
        output_text = str(payload.get("saida") or "").strip().strip('"')
        kind = payload.get("tipo")
        if not source_text or not output_text:
            raise ValueError("Escolha a entrada e a pasta de saída")
        source, output = Path(source_text).expanduser(), Path(output_text).expanduser()
        if kind == "arquivo" and not source.is_file():
            raise ValueError("Selecione um arquivo ou escolha a opção Pasta inteira")
        if kind == "pasta" and not source.is_dir():
            raise ValueError("Selecione uma pasta ou escolha a opção Arquivo individual")
        if kind not in {"arquivo", "pasta"}:
            raise ValueError("Tipo de entrada inválido")
        options = self.options(payload)
        recursive = bool(payload.get("recursivo", True))
        with self.lock:
            if self.busy:
                raise Recusa(HTTPStatus.CONFLICT, "Há uma conversão em andamento")
            self.busy = True
            self.results = []
        self.cancel_event.clear()
        self.emit("inicio", entrada=str(source), saida=str(output), metodo=options.mode, idiomas=options.language)
        threading.Thread(target=self._convert, args=(source, output, options, recursive), daemon=True).start()
        return {"ok": True}

    def _convert(self, source: Path, output: Path, options: Options, recursive: bool) -> None:
        results: list[dict] = []
        try:
            report = inspect(options.tesseract, options.tessdata)
            self.emit("ambiente", texto=capability_text(report, options.language))
            files = discover(source, output, recursive, legacy=options.legacy)
            if not files:
                raise ValueError("Nenhum arquivo suportado encontrado")
            has_ocr_input = any(p.suffix.lower() == ".pdf" or p.suffix.lower() in IMAGE_SUFFIXES for p in files)
            missing = set(options.language.split("+")) - set(report.get("languages", []))
            if options.mode == "ocr" and has_ocr_input and (not report.get("tesseract") or missing):
                raise ValueError("OCR indisponível ou idiomas ausentes. Confira a verificação de instalação.")
            self.emit("total", total=len(files))
            for index, file in enumerate(files, 1):
                if self.cancel_event.is_set():
                    break
                self.emit("arquivo", indice=index, total=len(files), nome=file.name)
                result = execute(file, output, options, self.cancel_event.is_set,
                                 lambda event: self.emit("pagina", pagina=event.get("page"),
                                                         total=event.get("total"), rota=event.get("route", "")))
                results.append(result)
                with self.lock:
                    self.results.append({key: result.get(key) for key in ("source", "status", "output", "error")})
                    position = len(self.results) - 1
                self.emit("resultado", posicao=position, indice=index, **self._describe(result))
                if result["status"] == "cancelled":
                    break
            counts = Counter(r["status"] for r in results)
            summary = "; ".join(f"{STATUS.get(status, status)}: {count}" for status, count in counts.items())
            unprocessed = (len(files) - len(results)) if files else 0
            if unprocessed:
                summary += f"; não processados após cancelamento: {unprocessed}"
            self.emit("fim", resumo=summary or "Cancelado antes da conversão")
        except Exception as exc:  # noqa: BLE001
            self.emit("erro", mensagem=str(exc))
        finally:
            with self.lock:
                self.busy = False
            self.emit("livre")

    @staticmethod
    def _describe(result: dict) -> dict:
        warnings = [{"rotulo": warning_label(code), "quantidade": count}
                    for code, count in sorted((result.get("warning_summary") or {}).items())]
        return {"nome": Path(result["source"]).name, "fonte": result["source"], "estado": result["status"],
                "rotulo": STATUS.get(result["status"], result["status"]), "saida": result.get("output"),
                "motivo": str(result["error"])[:6000] if result.get("error") else None,
                "avisos": result.get("warnings") or 0, "resumo_avisos": warnings,
                "rotas": result.get("routes") or {},
                "imagens_pagina_inteira": result.get("full_page_images_in_original") or 0,
                "aviso_limpeza": str(result["cleanup_warning"]) if result.get("cleanup_warning") else None}

    def cancel(self) -> dict:
        self.cancel_event.set()
        self.emit("cancelando")
        return {"ok": True}

    def preview(self, payload: dict) -> dict:
        try:
            position = int(payload.get("posicao"))
        except (TypeError, ValueError):
            raise ValueError("Resultado inválido") from None
        with self.lock:
            if not 0 <= position < len(self.results):
                raise ValueError("Resultado inválido")
            result = dict(self.results[position])
        if result["status"] not in {"complete", "partial"} or not result.get("output"):
            return {"texto": None, "motivo": result.get("error") or STATUS.get(result["status"], result["status"])}
        try:
            text, truncated = read_preview_bytes(result["output"])
        except OSError:
            return {"texto": None, "motivo": "Prévia indisponível; consulte os arquivos de saída."}
        return {"texto": text, "truncada": truncated}

    @staticmethod
    def listing(payload: dict) -> dict:
        raw = str(payload.get("caminho") or "").strip().strip('"')
        folder = Path(raw).expanduser() if raw else Path.home()
        try:
            folder = folder.resolve(strict=True)
        except OSError:
            raise ValueError("Pasta não encontrada") from None
        if not folder.is_dir():
            folder = folder.parent
        dirs, files = [], []
        try:
            with os.scandir(folder) as entries:
                for entry in sorted(entries, key=lambda e: e.name.casefold()):
                    if entry.name.startswith(".") or entry.is_symlink():
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            dirs.append(entry.name)
                        elif entry.is_file(follow_symlinks=False):
                            suffix = Path(entry.name).suffix.lower()
                            if suffix in SUPPORTED and lookup(suffix).id != "legacy":
                                files.append(entry.name)
                    except OSError:
                        continue
                    if len(dirs) + len(files) >= LIST_LIMIT:
                        break
        except OSError as exc:
            raise ValueError(f"Não foi possível abrir a pasta: {exc.strerror or exc}") from None
        parent = str(folder.parent) if folder.parent != folder else None
        return {"pasta": str(folder), "acima": parent, "pastas": dirs, "arquivos": files,
                "limitado": len(dirs) + len(files) >= LIST_LIMIT}

    @staticmethod
    def open_output(payload: dict) -> dict:
        raw = str(payload.get("caminho") or "").strip().strip('"')
        if not raw or not Path(raw).expanduser().is_dir():
            raise ValueError("Escolha uma pasta de destino existente para abrir.")
        path = str(Path(raw).expanduser().resolve())
        if os.name == "nt":
            os.startfile(path)  # noqa: S606 - pasta local escolhida pelo usuário
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
        return {"ok": True}

    def state(self) -> dict:
        with self.lock:
            proximo = self.first_event + len(self.events)
        return {"versao": __version__, "saida_padrao": str(default_output_path()), "idioma_padrao": default_language(),
                "pasta_inicial": str(Path.home()), "ocupado": self.busy, "proximo": proximo}


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, sessao: Sessao, port: int = 0) -> None:
        self.sessao = sessao
        super().__init__((HOST, port), Handler)
        self.origin = f"http://{HOST}:{self.server_address[1]}"
        self.host_header = f"{HOST}:{self.server_address[1]}"

    @property
    def url(self) -> str:
        return f"{self.origin}/#{self.sessao.token}"


class Handler(BaseHTTPRequestHandler):
    server: Servidor
    protocol_version = "HTTP/1.1"
    server_version = "Traslado"
    sys_version = ""

    def log_message(self, format, *args):  # noqa: A002 - silencioso (pythonw não tem stderr)
        return

    # Respostas -----------------------------------------------------------------------------------------------
    def _headers(self, status: HTTPStatus, content_type: str, length: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()

    def _json(self, status: HTTPStatus, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def _refuse(self, status: HTTPStatus, message: str) -> None:
        self.close_connection = True
        self._json(status, {"erro": message})
        if self.headers.get("Content-Length", "0") == "0" and "Transfer-Encoding" not in self.headers:
            return
        # Fechar com corpo por ler gera RST, e o cliente pode perder esta resposta: encerra a escrita e descarta
        # o que chegou, até 2 * BODY_LIMIT ou 1 s.
        limite, restante = time.monotonic() + 1, 2 * BODY_LIMIT
        try:
            self.connection.shutdown(socket.SHUT_WR)
            while restante > 0 and (espera := limite - time.monotonic()) > 0:
                self.connection.settimeout(espera)
                lido = self.connection.recv(min(restante, 65536))
                if not lido:
                    break
                restante -= len(lido)
        except OSError:
            pass

    # Verificações --------------------------------------------------------------------------------------------
    def _check_common(self, *, navigation: bool) -> None:
        if self.headers.get("Host") != self.server.host_header:
            raise Recusa(HTTPStatus.MISDIRECTED_REQUEST, "Host não autorizado")
        origin = self.headers.get("Origin")
        if origin is not None and origin != self.server.origin:
            raise Recusa(HTTPStatus.FORBIDDEN, "Origem não autorizada")
        site = self.headers.get("Sec-Fetch-Site")
        allowed = {"same-origin", "none"} if navigation else {"same-origin"}
        if site is not None and site not in allowed:
            raise Recusa(HTTPStatus.FORBIDDEN, "Requisição de outro site recusada")

    def _check_token(self) -> None:
        given = self.headers.get("X-Traslado-Token", "")
        if not hmac.compare_digest(given.encode("utf-8", "replace"), self.server.sessao.token.encode()):
            raise Recusa(HTTPStatus.UNAUTHORIZED, "Token ausente ou inválido")
        self.server.sessao.touch()

    def _read_json(self) -> dict:
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise Recusa(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Use application/json")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise Recusa(HTTPStatus.BAD_REQUEST, "Content-Length inválido") from None
        if length < 0 or length > BODY_LIMIT:
            raise Recusa(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Corpo excede 64 KB")
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise Recusa(HTTPStatus.BAD_REQUEST, "JSON inválido") from None
        if not isinstance(payload, dict):
            raise Recusa(HTTPStatus.BAD_REQUEST, "JSON inválido")
        return payload

    # Rotas ---------------------------------------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        parts = urlsplit(self.path)
        try:
            if parts.path in STATIC:
                self._check_common(navigation=parts.path == "/")
                name, ctype = STATIC[parts.path]
                body = (ASSETS / name).read_bytes()
                self._headers(HTTPStatus.OK, ctype, len(body))
                self.wfile.write(body)
                return
            self._check_common(navigation=False)
            self._check_token()
            sessao = self.server.sessao
            if parts.path == "/api/estado":
                self._json(HTTPStatus.OK, sessao.state())
            elif parts.path == "/api/eventos":
                query = parse_qs(parts.query)
                try:
                    since = int(query.get("desde", ["0"])[0])
                except ValueError:
                    since = 0
                self._json(HTTPStatus.OK, sessao.events_since(since))
            else:
                raise Recusa(HTTPStatus.NOT_FOUND, "Não encontrado")
        except Recusa as exc:
            self._refuse(exc.status, str(exc))

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        sessao = self.server.sessao
        routes = {"/api/verificar": sessao.start_doctor, "/api/converter": sessao.start_conversion,
                  "/api/cancelar": lambda payload: sessao.cancel(), "/api/previa": sessao.preview,
                  "/api/listar": sessao.listing, "/api/abrir-saida": sessao.open_output,
                  "/api/encerrar": lambda payload: self._shutdown()}
        try:
            self._check_common(navigation=False)
            self._check_token()
            if path not in routes:
                raise Recusa(HTTPStatus.NOT_FOUND, "Não encontrado")
            payload = self._read_json()
            try:
                self._json(HTTPStatus.OK, routes[path](payload))
            except (ValueError, TypeError, OSError) as exc:
                self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"erro": str(exc)})
        except Recusa as exc:
            self._refuse(exc.status, str(exc))

    def _method_not_allowed(self) -> None:
        self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, "Método não permitido")

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _method_not_allowed  # noqa: N815

    def _shutdown(self) -> dict:
        sessao = self.server.sessao
        sessao.cancel_event.set()
        sessao.stop.set()
        return {"ok": True}


# Navegador ---------------------------------------------------------------------------------------------------
def _app_browsers() -> list[list[str]]:
    """Comandos de janela de aplicativo (Chromium do sistema), na ordem de preferência."""
    if os.name == "nt":
        bases = [os.environ.get(name) for name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        relative = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                    r"Chromium\Application\chrome.exe"]
        found = [str(Path(base) / rel) for rel in relative for base in bases if base and (Path(base) / rel).is_file()]
        return [[path] for path in dict.fromkeys(found)]
    if sys.platform == "darwin":
        apps = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/Applications/Chromium.app/Contents/MacOS/Chromium"]
        return [[app] for app in apps if Path(app).is_file()]
    names = ["microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable", "chromium",
             "chromium-browser"]
    return [[found] for found in dict.fromkeys(filter(None, (shutil.which(name) for name in names)))]


def open_window(url: str) -> str:
    """Abre a página em janela de aplicativo; sem Chromium, no navegador padrão. Devolve o meio usado."""
    for command in _app_browsers():
        try:
            subprocess.Popen(command + [f"--app={url}", "--new-window"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "app:" + Path(command[0]).name
        except OSError:
            continue
    import webbrowser
    if webbrowser.open(url, new=1):
        return "navegador-padrao"
    raise RuntimeError("Nenhum navegador disponível para abrir a interface")


def watchdog(server: Servidor) -> None:
    """Encerra o servidor quando a página fecha (sem contato) ou quando a página pede o encerramento."""
    sessao = server.sessao
    while not sessao.stop.wait(1.0):
        now = time.monotonic()
        if sessao.last_contact is None:
            if now - sessao.started > FIRST_CONTACT_TIMEOUT:
                break
        elif now - sessao.last_contact > IDLE_TIMEOUT:
            sessao.cancel_event.set()
            break
    deadline = time.monotonic() + 30
    while sessao.busy and time.monotonic() < deadline:
        time.sleep(0.2)
    server.shutdown()


def serve(*, open_browser: bool = True, announce=print) -> int:
    server = Servidor(Sessao())
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    if open_browser:
        try:
            open_window(server.url)
        except RuntimeError as exc:
            announce(f"{exc}. Abra manualmente: {server.url}")
    else:
        announce(server.url)
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    return serve(open_browser="--sem-navegador" not in args)


if __name__ == "__main__":
    raise SystemExit(main())
