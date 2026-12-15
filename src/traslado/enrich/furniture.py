# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Mobiliário (cabeçalho e rodapé corridos, fólio) e texto girado em margem (E3; emenda mkd, K5).

Só papel e direção mudam; texto, ordem e render_map ficam. Faixas de margem: 10% superiores e inferiores. Um texto
de faixa vira `furniture` quando, normalizado (minúsculas, sem algarismos, brancos colapsados, bordas não
alfanuméricas aparadas), se repete na mesma faixa em duas ou mais páginas, ou quando é fólio isolado ou decorado;
linha iniciada por marca de nota seguida de palavra exclui o bloco (rodapé de notas de estrutura repetida).
Texto substantivo repetido fora das faixas continua corpo (C25). Bloco girado (direção da linha difere da página
exibida em mais de 10°) recebe `direction`; repetido entre páginas (brancos colapsados, cada sequência de
algarismos como um marcador), cada ocorrência sai `furniture`, sem descarte (K5, pré-registro 14.7, item 5).
"""
from __future__ import annotations

import math
import re

from .fatos import Contexto

_DIGITOS = re.compile(r"(\d+)")
_NOTA = re.compile(r"\s*(\d{1,3}|[*†‡])\s+[^\W\d_]")


def _normal(texto: str) -> str:
    t = " ".join(re.sub(r"\d", "", texto.lower()).split())
    i, j = 0, len(t)
    while i < j and not t[i].isalnum():
        i += 1
    while j > i and not t[j - 1].isalnum():
        j -= 1
    return t[i:j]


def chave_girada(texto: str) -> tuple:
    partes = _DIGITOS.split(" ".join(texto.split()))
    return tuple(None if i % 2 else p for i, p in enumerate(partes))


def _faixas(ctx: Contexto) -> None:
    grupos: dict[tuple[str, str], set[int]] = {}
    candidatos = []
    for pag, bf in ctx.blocos():
        b = bf.v2
        if b["role"] not in ("body", "unknown") or not b["text"].strip():
            continue
        faixa = pag.faixa(b.get("bbox"))
        if faixa is None or b["text"].strip().count("\n") > 1:
            continue
        if any(b is f for f in pag.folios):
            b["role"] = "furniture"  # fólio aceito pela página impressa (romano só com sequência ou decoração)
            continue
        if any(_NOTA.match(linha) for linha in b["text"].strip().split("\n")):
            continue  # linha iniciada por marca de nota: rodapé de notas, nunca mobiliário por repetição
        chave = (faixa, _normal(b["text"]))
        if chave[1]:
            grupos.setdefault(chave, set()).add(pag.v2["index"])
            candidatos.append((b, chave))
    for b, chave in candidatos:
        if len(grupos[chave]) >= 2:
            b["role"] = "furniture"


def _angulo(direcao) -> int:
    dx, dy = direcao
    return int(round(math.degrees(math.atan2(-dy, dx)))) % 360


def _girados(ctx: Contexto) -> None:
    """Direção pelas linhas registradas pelo extrator (sem reler o PDF); bloco só recebe `direction` se todas as
    suas linhas tiverem o mesmo ângulo, diferente da página exibida em mais de 10°."""
    girados = []
    for pag, bf in ctx.blocos():
        if not bf.direcoes or not bf.texto.strip():
            continue
        angulos = {_angulo(d) for d in bf.direcoes}
        if len(angulos) != 1:
            continue
        ang = (angulos.pop() - int(pag.v2.get("rotation") or 0)) % 360
        if min(ang, 360 - ang) > 10:
            bf.v2["direction"] = ang
            girados.append((pag, bf))
    grupos: dict[tuple, set[int]] = {}
    for pag, bf in girados:
        grupos.setdefault(chave_girada(bf.texto), set()).add(pag.v2["index"])
    for pag, bf in girados:
        if len(grupos[chave_girada(bf.texto)]) >= 2:
            bf.v2["role"] = "furniture"


def aplicar(ctx: Contexto) -> None:
    if ctx.tipo != "pdf":
        return
    _faixas(ctx)
    _girados(ctx)
