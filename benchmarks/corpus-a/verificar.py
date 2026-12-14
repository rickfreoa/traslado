#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Confere a Camada A contra o manifesto versionado (benchmarks/corpus-a/manifesto.json).

Regenera tudo num diretorio temporario com gerar.py e exige: (1) o SHA-256 do gerar.py igual ao do manifesto;
(2) o manifesto regenerado igual, byte a byte, ao versionado; (3) cada arquivo de fixture e gabarito em disco com o SHA-256
declarado. Com --dir DIR, confere tambem um diretorio ja gerado (sem regenerar nele).

Saida 0: congelado e reproduzido. Saida 1: divergencia (listada). Saida 2: versoes de PyMuPDF/Pillow diferentes
das fixadas (os bytes nao sao comparaveis).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
MANIFESTO = AQUI / "manifesto.json"


def _gerador():
    spec = importlib.util.spec_from_file_location("corpus_a_gerar", AQUI / "gerar.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def conferir_dir(diretorio: Path, manifesto: dict) -> list[str]:
    erros = []
    for f in manifesto["fixtures"]:
        for chave, hchave in (("arquivo", "arquivo_sha256"), ("gabarito", "gabarito_sha256")):
            p = diretorio / f[chave]
            if not p.exists():
                erros.append(f"ausente: {p.name}")
            elif _sha(p) != f[hchave]:
                erros.append(f"hash divergente: {p.name}")
    return erros


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, help="diretorio ja gerado a conferir tambem")
    a = ap.parse_args(argv)
    gerar = _gerador()
    versionado_bytes = MANIFESTO.read_bytes()
    versionado = json.loads(versionado_bytes)
    erros = []
    atual = {"pymupdf": gerar.fitz.VersionBind, "pillow": gerar.Image.__version__}
    if atual != versionado["versoes"]:
        print(f"versoes {atual} diferem das do manifesto {versionado['versoes']}: bytes nao comparaveis")
        return 2
    if _sha(AQUI / "gerar.py") != versionado["gerador_sha256"]:
        erros.append("gerar.py difere do SHA-256 registrado no manifesto")
    if _sha(gerar.LEXICO_ARQ) != versionado["lexico_sha256"]:
        erros.append("lexico-comum.txt difere do SHA-256 registrado no manifesto")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        gerar.gerar(tmp)
        if (tmp / "manifesto.json").read_bytes() != versionado_bytes:
            erros.append("manifesto regenerado difere do versionado")
        erros += conferir_dir(tmp, versionado)
    if a.dir:
        erros += [f"{a.dir}: {e}" for e in conferir_dir(a.dir, versionado)]
    if erros:
        for e in erros:
            print("ERRO", e)
        return 1
    print(f"ok: {len(versionado['fixtures'])} fixtures reproduzidas; manifesto "
          f"{hashlib.sha256(versionado_bytes).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
