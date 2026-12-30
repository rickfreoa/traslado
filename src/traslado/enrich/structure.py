# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Estrutura (E3): títulos com nível, seções, legendas e continuidade candidata entre blocos.

Título: bloco de corpo de até duas linhas e 160 caracteres, fora das faixas de margem, todo em negrito ou em fonte
≥ mediana + 1,5 pt, sem ponto final. O cabeçalho corrido igual ao título fica na faixa de margem e sai mobiliário,
nunca título (C4); o título verdadeiro, fora da faixa, continua título. Nível pelo tamanho: o
maior tamanho de título é o nível 1. Seções a partir dos títulos, em ordem de leitura, aninhadas por nível.
Legenda: bloco curto iniciado por "Figura N", "Tabela N", "Quadro N" ou "Gráfico N" vizinho de figura
(`caption_of`). Continuidade: bloco de corpo que termina sem pontuação final seguido (pulando figura, legenda,
mobiliário e nota) de bloco de corpo iniciado por minúscula recebe `continuation` `candidate` (C21, forma B; C20).
Fórmula em display já é bloco próprio no `classic` (C22): nada a fazer além de não juntá-la.
"""
from __future__ import annotations

import re

from .fatos import BlocoF, Contexto, sha_curto

_LEGENDA = re.compile(r"(?:Figura|Fig\.|Tabela|Quadro|Gráfico)\s+\d+", re.I)
_FINAL = re.compile(r"[.!?:;)\]»”\"]\s*$")


def _titulo(ctx: Contexto, pag, bf: BlocoF) -> float | None:
    b = bf.v2
    if b["role"] != "body" or not bf.linhas or b["text"].strip().count("\n") > 1 or len(b["text"]) > 160:
        return None
    if pag.faixa(b.get("bbox")) is not None or b["text"].rstrip().endswith("."):
        return None
    spans = [s for ln in bf.linhas for s in ln["spans"] if s["text"].strip()]
    if not spans or not any(c.isalpha() for c in b["text"]):
        return None
    tamanho = max(s["size"] for s in spans)
    negrito = all(s["flags"] & 16 for s in spans)
    grande = ctx.mediana is not None and min(s["size"] for s in spans) >= ctx.mediana + 1.5
    return round(tamanho * 2) / 2 if (negrito or grande) else None


def _titulos(ctx: Contexto) -> list[BlocoF]:
    achados = []
    for pag, bf in ctx.blocos():
        t = _titulo(ctx, pag, bf)
        if t is not None:
            achados.append((bf, t))
    tamanhos = sorted({t for _, t in achados}, reverse=True)
    for bf, t in achados:
        bf.v2["role"], bf.v2["level"] = "heading", tamanhos.index(t) + 1
    return [bf for bf, _ in achados]


PROFUNDIDADE_MAXIMA = 64  # teto declarado de aninhamento de seções; abaixo dele a seção sobe a irmã, com aviso


def _secoes(ctx: Contexto) -> None:
    """Seções aninhadas por nível, até PROFUNDIDADE_MAXIMA (o validador do contrato percorre seções por recursão);
    a extensão no Markdown é medida sem recursão, em pós-ordem."""
    extensao: dict[str, list[int]] = {}
    for ri in ctx.v2["render_map"]:
        e = extensao.setdefault(ri["block_id"], [ri["char_start"], ri["char_end"]])
        e[0], e[1] = min(e[0], ri["char_start"]), max(e[1], ri["char_end"])
    raiz: list[dict] = []
    pilha: list[dict] = []
    todas: list[dict] = []
    achatou = False
    for _, bf in ctx.blocos():
        b = bf.v2
        if b["role"] == "heading":
            while pilha and pilha[-1]["level"] >= b["level"]:
                pilha.pop()
            if len(pilha) >= PROFUNDIDADE_MAXIMA:
                del pilha[PROFUNDIDADE_MAXIMA - 1:]
                achatou = True
            sec = {"id": sha_curto("s-", ctx.sha, ctx.cfg, b["id"]), "level": b["level"], "title_block_id": b["id"],
                   "block_ids": [], "char_start": 0, "char_end": 0, "children": []}
            (pilha[-1]["children"] if pilha else raiz).append(sec)
            pilha.append(sec)
            todas.append(sec)
        elif pilha:
            pilha[-1]["block_ids"].append(b["id"])
    # Pós-ordem sem recursão: em ordem inversa de criação, cada seção vem depois de todos os seus descendentes.
    for sec in reversed(todas):
        pontos = [extensao[x] for x in [sec["title_block_id"], *sec["block_ids"]] if x in extensao]
        pontos += [[f["char_start"], f["char_end"]] for f in sec["children"] if f.get("_medida")]
        if pontos:
            sec["char_start"], sec["char_end"] = min(p[0] for p in pontos), max(p[1] for p in pontos)
            sec["_medida"] = True
    for sec in todas:
        sec.pop("_medida", None)
    ctx.v2["sections"] = raiz
    if achatou and "sections_depth_capped" not in ctx.v2["warnings"]:
        ctx.v2["warnings"].append("sections_depth_capped")


def _legendas(ctx: Contexto) -> None:
    for pag in ctx.paginas:
        figuras = [bf.v2 for bf in pag.blocos if bf.v2["role"] == "figure" and bf.v2.get("bbox")]
        for bf in pag.blocos:
            b = bf.v2
            if b["role"] != "body" or not b.get("bbox") or b["text"].strip().count("\n") > 1 or not _LEGENDA.match(b["text"]):
                continue
            perto = [f for f in figuras if min(abs(b["bbox"][1] - f["bbox"][3]), abs(f["bbox"][1] - b["bbox"][3])) <= 30]
            if len(perto) == 1:
                b["role"] = "caption"
                ctx.v2["relations"].append({"id": sha_curto("r-", ctx.sha, ctx.cfg, "caption_of", b["id"], perto[0]["id"]),
                                            "type": "caption_of", "from": b["id"], "to": perto[0]["id"],
                                            "state": "candidate", "method": "enrich.structure", "confidence": 0.6,
                                            "evidence": ["geometry", "lexical"]})


def _continuidade(ctx: Contexto) -> None:
    ordem = [bf.v2 for _, bf in ctx.blocos() if bf.v2["role"] in ("body", "heading", "list_item")]
    existentes = {(r["from"], r["to"]) for r in ctx.v2["relations"] if r["type"] == "continuation"}
    for a, b in zip(ordem, ordem[1:]):
        if a["role"] != "body" or b["role"] != "body":
            continue
        fim, ini = a["text"].rstrip(), b["text"].lstrip()
        if not fim or not ini or _FINAL.search(fim) or not ini[0].islower():
            continue
        if (a["id"], b["id"]) in existentes:
            continue
        evid = ["lexical", "geometry"] if a["page"] == b["page"] else ["lexical", "page_sequence"]
        ctx.v2["relations"].append({"id": sha_curto("r-", ctx.sha, ctx.cfg, "continuation", a["id"], b["id"]),
                                    "type": "continuation", "from": a["id"], "to": b["id"], "state": "candidate",
                                    "method": "enrich.structure", "confidence": 0.5, "evidence": evid})


def aplicar(ctx: Contexto) -> None:
    if ctx.tipo == "pdf":
        if not ctx.v2["config"]["options"].get("structure"):  # com --structure os títulos já vêm decididos, e o Markdown segue aquela decisão
            _titulos(ctx)
        _legendas(ctx)
        _continuidade(ctx)
    _secoes(ctx)
