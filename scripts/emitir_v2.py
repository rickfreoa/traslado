# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Ponto de emissão do v2 enriquecido, para teste e medição (E3 da 3.0.0); fora da interface pública.

Uso: emitir_v2.py ENTRADA SAIDA_DIR [--modo auto|native|ocr] [--validar-estrutura] [--embed-text] [--compostos]

Roda o worker do Traslado sobre ENTRADA, com as opções padrão do conversor, e grava em SAIDA_DIR:
`document.json` (v2 enriquecido, já validado pelo worker contra o contrato), `document.md` (Markdown do caminho
padrão), `chunks-v2.jsonl` (chunks v2, E4: mesmos intervalos dos chunks v1 do caminho padrão, conferidos pelo worker
contra as invariantes do contrato; `--embed-text` e `--compostos` ligam as capacidades opcionais), `assets/` quando
houver e, em falha, só `erro.json` {"codigo": ...}. Sai 0 em sucesso e 1 em falha de conversão.
Enriquecimento que falhou (aviso `enrich_failed: <módulo>` no v2, que então é o v2 de base): os arquivos ficam
gravados, com `erro.json` {"codigo": "enrich_failed", "modulo": <módulo>}, e a saída é 4.
O worker valida só as invariantes do contrato; `--validar-estrutura` acrescenta a validação estrutural completa
(scripts/validar_modelo_v2.py e scripts/validar_chunks_v2.py com `jsonschema`): violação, ou `jsonschema` ausente,
dá erro.json {"codigo": "internal"}.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

RAIZ = Path(__file__).resolve().parents[1]


def _ambiente() -> dict[str, str]:
    env = dict(os.environ)
    src = RAIZ / "src"
    if (src / "traslado").is_dir():
        env["PYTHONPATH"] = str(src) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _opcoes(modo: str | None) -> dict:
    if str(RAIZ / "src") not in sys.path and (RAIZ / "src" / "traslado").is_dir():
        sys.path.insert(0, str(RAIZ / "src"))
    from traslado.model import Options
    opcoes = Options() if modo is None else Options(mode=modo)
    return {k: v for k, v in asdict(opcoes).items() if k not in ("legacy", "structure") or v}


def validar_estrutura(caminho: Path) -> list[tuple[str, str]]:
    """Estrutura e invariantes pelo validador do contrato; `jsonschema` ausente é erro, não aviso."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("validar_modelo_v2", RAIZ / "scripts" / "validar_modelo_v2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    doc = json.loads(caminho.read_text(encoding="utf-8"))
    est = mod.estrutura(doc)
    if est is None:
        return [("estrutura_nao_verificada", "jsonschema ausente")]
    return est or mod.invariantes(doc)


def validar_chunks(chunks: Path, markdown: Path, documento: Path) -> list[tuple[str, str]]:
    """Estrutura (exige `jsonschema`) e invariantes cruzadas de chunks-v2.jsonl pelo validador do contrato."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("validar_chunks_v2", RAIZ / "scripts" / "validar_chunks_v2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    md = markdown.read_bytes().decode("utf-8")
    doc = json.loads(documento.read_text(encoding="utf-8"))
    lista = [json.loads(x) for x in chunks.read_text(encoding="utf-8").splitlines() if x.strip()]
    erros: list[tuple[str, str]] = []
    for c in lista:
        est = mod.estrutura(c)
        if est is None:
            return [("estrutura_nao_verificada", "jsonschema ausente")]
        erros += est
    if erros:
        return erros
    try:
        return mod.invariantes(lista, md, doc)
    except (KeyError, TypeError) as exc:
        return [("estrutura_incompleta", repr(exc))]


def _falha(saida: Path, codigo: str) -> int:
    (saida / "erro.json").write_text(json.dumps({"codigo": codigo}) + "\n", encoding="utf-8")
    return 1


ENRICH_FAILED = 4


def _modulo_que_falhou(v2_out: Path) -> str | None:
    try:
        avisos = json.loads(v2_out.read_text(encoding="utf-8")).get("warnings") or []
    except (OSError, ValueError, AttributeError):
        return None
    for aviso in avisos:
        if isinstance(aviso, str) and aviso.startswith("enrich_failed: "):
            return aviso[len("enrich_failed: "):]
    return None


def emitir(entrada: Path, saida: Path, modo: str | None = None, estrutura: bool = False, embed_text: bool = False,
           compostos: bool = False) -> int:
    saida.mkdir(parents=True, exist_ok=True)
    for nome in ("document.json", "document.md", "chunks-v2.jsonl", "erro.json"):
        (saida / nome).unlink(missing_ok=True)
    shutil.rmtree(saida / "assets", ignore_errors=True)
    with tempfile.TemporaryDirectory(prefix="emitir-v2-") as raw:
        raiz = Path(raw)
        snapshot = raiz / ("input" + entrada.suffix.lower())
        shutil.copyfile(entrada, snapshot)
        pacote = raiz / "pacote"
        pacote.mkdir()
        v2_out = raiz / "v2.json"
        chunks_out = raiz / "chunks-v2.jsonl"
        pedido = raiz / "request.json"
        pedido.write_text(json.dumps({"source_name": entrada.name,
                                      "sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                                      "snapshot": str(snapshot), "workspace": str(pacote),
                                      "options": _opcoes(modo), "v2_out": str(v2_out),
                                      "chunks_v2_out": str(chunks_out),
                                      "chunks_v2": {"embed_text": embed_text, "compostos": compostos}}),
                          encoding="utf-8")
        proc = subprocess.run([sys.executable, "-P", "-m", "traslado.worker", str(pedido)], cwd=raiz,
                              env=_ambiente(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode == 0 and v2_out.is_file() and (pacote / "document.md").is_file():
            if estrutura and (validar_estrutura(v2_out) or not chunks_out.is_file()
                              or validar_chunks(chunks_out, pacote / "document.md", v2_out)):
                return _falha(saida, "internal")
            shutil.copyfile(v2_out, saida / "document.json")
            shutil.copyfile(pacote / "document.md", saida / "document.md")
            if chunks_out.is_file():
                shutil.copyfile(chunks_out, saida / "chunks-v2.jsonl")
            if (pacote / "assets").is_dir():
                shutil.rmtree(saida / "assets", ignore_errors=True)
                shutil.copytree(pacote / "assets", saida / "assets")
            modulo = _modulo_que_falhou(v2_out)
            if modulo is not None:
                (saida / "erro.json").write_text(json.dumps({"codigo": "enrich_failed", "modulo": modulo}) + "\n",
                                                 encoding="utf-8")
                return ENRICH_FAILED
            return 0
        codigo = "internal"
        erro = raiz / "worker-error.json"
        if erro.is_file():
            try:
                codigo = json.loads(erro.read_text(encoding="utf-8")).get("code") or "internal"
            except (OSError, ValueError):
                pass
        return _falha(saida, codigo)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("entrada", type=Path)
    ap.add_argument("saida", type=Path)
    ap.add_argument("--modo", choices=("auto", "native", "ocr"))
    ap.add_argument("--validar-estrutura", action="store_true")
    ap.add_argument("--embed-text", action="store_true", help="chunks v2 com embed_text (capacidade opcional)")
    ap.add_argument("--compostos", action="store_true",
                    help="chunks v2 compostos com a nota ligada (footnote_link confirmed), capacidade opcional")
    args = ap.parse_args(argv)
    return emitir(args.entrada, args.saida, args.modo, args.validar_estrutura, args.embed_text, args.compostos)


if __name__ == "__main__":
    raise SystemExit(main())
