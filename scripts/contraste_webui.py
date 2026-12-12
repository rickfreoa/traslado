#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Confere o contraste das cores da interface web (WCAG 2.1: 1.4.3 texto 4,5:1; 1.4.11 limites de componente
e indicador de foco 3:1) nos esquemas claro e escuro, lendo as variáveis de webui.css. Sai com 1 se algum par falhar."""
from __future__ import annotations

from pathlib import Path
import re
import sys

CSS = Path(__file__).resolve().parents[1] / "src/traslado/assets/webui.css"
TEXTO = [("texto", "fundo"), ("texto", "cartao"), ("texto", "campo"), ("texto-2", "fundo"), ("texto-2", "cartao"),
         ("texto-2", "campo"), ("acento", "cartao"), ("acento", "fundo"), ("sobre-acento", "acento"),
         ("sobre-acento", "acento-forte"), ("ok", "campo"), ("ok", "selecao"), ("parcial", "campo"),
         ("parcial", "selecao"), ("falha", "campo"), ("falha", "selecao"), ("falha", "cartao"), ("texto", "selecao"),
         ("texto-2", "selecao")]
COMPONENTE = [("borda-campo", "campo"), ("borda-campo", "cartao"), ("foco", "cartao"), ("foco", "fundo"),
              ("acento", "selecao"), ("acento", "campo")]


def variaveis(css: str) -> tuple[dict, dict]:
    claro = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", css.split("@media (prefers-color-scheme: dark)")[0]))
    bloco = re.search(r"@media \(prefers-color-scheme: dark\)\s*\{\s*:root\s*\{(.*?)\}", css, re.S).group(1)
    escuro = dict(claro, **dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", bloco)))
    return claro, escuro


def luminancia(cor: str) -> float:
    canais = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def razao(a: str, b: str) -> float:
    la, lb = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def conferir(css: str) -> list[str]:
    falhas = []
    for nome, cores in zip(("claro", "escuro"), variaveis(css)):
        for pares, minimo in ((TEXTO, 4.5), (COMPONENTE, 3.0)):
            for frente, fundo in pares:
                r = razao(cores[frente], cores[fundo])
                linha = f"{nome:6s} {frente:>12s} sobre {fundo:<12s} {r:5.2f}:1 (mínimo {minimo})"
                print(("ok    " if r >= minimo else "FALHA ") + linha)
                if r < minimo:
                    falhas.append(linha)
    return falhas


if __name__ == "__main__":
    sys.exit(1 if conferir(CSS.read_text(encoding="utf-8")) else 0)
