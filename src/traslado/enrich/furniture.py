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
    candidatos = []
    for pag, bf in ctx.blocos():
        if not bf.linhas or len(bf.texto.strip()) < 4:
            continue
        if all((ln["bbox"][3] - ln["bbox"][1]) > 2 * (ln["bbox"][2] - ln["bbox"][0]) for ln in bf.linhas):
            candidatos.append((pag, bf))
    if not candidatos:
        return
    pdf = ctx.pdf()
    if pdf is None:
        return
    por_pagina: dict[int, list] = {}
    for pag, bf in candidatos:
        por_pagina.setdefault(pag.v2["index"], []).append((pag, bf))
    girados = []
    for indice, itens in por_pagina.items():
        try:
            import fitz
            caixas = [ln["bbox"] for _, bf in itens for ln in bf.linhas]
            recorte = fitz.Rect(min(c[0] for c in caixas) - 2, min(c[1] for c in caixas) - 2,
                                max(c[2] for c in caixas) + 2, max(c[3] for c in caixas) + 2)
            # Só a região dos candidatos é relida (recorte), e as linhas se casam por índice de caixa arredondada.
            dados = pdf[indice - 1].get_text("dict", clip=recorte)
        except Exception:
            continue
        indice_linhas: dict[tuple, list] = {}
        for blk in dados.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for ln in blk.get("lines", []):
                indice_linhas.setdefault(tuple(round(x) for x in ln["bbox"]), []).append(ln)
        for pag, bf in itens:
            angulos = set()
            for ln in bf.linhas:
                chave = tuple(round(x) for x in ln["bbox"])
                par = next((x for x in indice_linhas.get(chave, ())
                            if all(abs(a - c) <= 1.0 for a, c in zip(x["bbox"], ln["bbox"]))), None)
                if par is None:
                    break
                angulos.add(_angulo(par["dir"]))
            else:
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
