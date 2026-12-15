# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Divisão de bloco em fronteira de linha e reidentificação (E3 da 3.0.0; decisão da coordenação de 14/12/2026).

O `classic` junta num só bloco linhas que o contrato v2 separa (duas notas no mesmo rodapé, título e notas de
capítulo); como um bloco pertence a no máximo uma nota, o bloco se divide. Regras: só em início de linha; cada
`block.text` novo é substring exata do original e a concatenação deles, em ordem, é o texto original (o branco da
fronteira fica no fim do segmento anterior); o `render_map` é reapontado com os mesmos `char_start`/`char_end` e a
mesma transformação, cobrindo exatamente os mesmos intervalos do Markdown; a projeção `--schema 1` continua
derivada do v2 de base. Ids novos pela regra do `block_id`, com
ordinais renumerados contíguos na página.
"""
from __future__ import annotations

from ..model_v2 import block_id
from .fatos import BlocoF, Contexto, PaginaF

_TEMP = "tmp-"


def _uniao(caixas: list[list[float]]) -> list[float] | None:
    if not caixas:
        return None
    return [min(c[0] for c in caixas), min(c[1] for c in caixas), max(c[2] for c in caixas), max(c[3] for c in caixas)]


def dividir(ctx: Contexto, pag: PaginaF, bf: BlocoF, cortes: list[int]) -> list[tuple[BlocoF, int, int, int]] | None:
    """Divide `bf` nas linhas `cortes` (índices de linha que iniciam segmento; o primeiro é 0).

    Devolve [(bloco novo, primeira linha, última linha + 1, início do segmento no texto original)], ou None se a
    divisão não for segura (linha não localizada, intervalo de renderização que atravessaria a fronteira)."""
    offs, linhas, texto = bf.offs, bf.linhas, bf.texto
    if not offs or not linhas or bf.v2["id"].startswith(_TEMP):
        return None
    cortes = sorted(set(c for c in cortes if 0 < c < len(linhas)))
    if not cortes:
        return None
    faixas = list(zip([0, *cortes], [*cortes, len(linhas)]))
    inicios = []
    for a, b in faixas:
        presentes = [offs[i] for i in range(a, b) if offs[i] is not None]
        if not presentes:
            return None
        inicios.append(0 if not inicios else presentes[0][0])
    # Cada segmento vai do início da sua primeira linha ao início do seguinte: o branco da fronteira fica no fim do
    # segmento anterior, a concatenação dos textos novos é o texto original e o render_map cobre o mesmo Markdown.
    segmentos = [(a, b, s, e) for (a, b), s, e in zip(faixas, inicios, [*inicios[1:], len(texto)])]
    if ctx.rmap_por_bloco is None:  # índice único: a busca por bloco não percorre o render_map a cada divisão
        ctx.rmap_por_bloco = {}
        for ri in ctx.v2["render_map"]:
            ctx.rmap_por_bloco.setdefault(ri["block_id"], []).append(ri)
    entradas = ctx.rmap_por_bloco.get(bf.v2["id"], [])
    for ri in entradas:
        if ri["transform"] not in ("literal", "soft_hyphen_join"):
            return None
        if ri.get("removed") and not any(s <= ri["source_start"] and ri["source_end"] <= e for _, _, s, e in segmentos):
            return None
    novos = []
    base = bf.v2
    comum = {"page": base["page"], "ordinal": base["ordinal"], "coord_system": base["coord_system"],
             "role": base["role"], "level": None, "engine": base["engine"], "confidence": base.get("confidence"),
             "rows": base.get("rows")}
    com_caixa = base.get("bbox") is not None
    prefixo = f"{_TEMP}{len(ctx.divisoes)}-"
    for a, b, s, e in segmentos:
        caixa = None
        if com_caixa:
            caixa = list(linhas[a]["bbox"]) if b - a == 1 else _uniao([linhas[i]["bbox"] for i in range(a, b)])
        nv = {"id": prefixo + str(s), **comum, "bbox": caixa, "text": texto[s:e], "warnings": []}
        sub = linhas[a:b]
        # Posições das linhas rebaseadas do bloco original (o texto novo é a fatia [s, e) dele): sem novo alinhamento.
        sub_offs = [None if o is None else (o[0] - s, o[1] - s, [(x - s, y - s, sp) for x, y, sp in o[2]])
                    for o in offs[a:b]]
        novos.append((BlocoF(nv, sub, sub_offs, bf.direcoes[a:b] if bf.direcoes else None), a, b, s))
    ctx.divisoes[bf.v2["id"]] = [(s, e, nb.v2) for (nb, _, _, s), (_, _, _, e) in zip(novos, segmentos)]
    i = pag.blocos.index(bf)
    pag.blocos[i:i + 1] = [nb for nb, *_ in novos]
    return novos


def reidentificar(ctx: Contexto) -> None:
    """Renumera ordinais, recalcula ids e reaponta o render_map, depois de todas as divisões."""
    if not ctx.divisoes:
        return
    mapa: dict[str, str] = {}
    for pag in ctx.paginas:
        if not any(bf.v2["id"].startswith(_TEMP) for bf in pag.blocos):
            continue
        for k, bf in enumerate(pag.blocos):
            b = bf.v2
            if b["ordinal"] == k and not b["id"].startswith(_TEMP):
                continue  # mesmo ordinal, mesmo texto e caixa: o id pela regra do block_id não muda
            novo = block_id(ctx.sha, ctx.cfg, b["page"], k, b.get("bbox"), b["text"])
            mapa[b["id"]] = novo
            b["ordinal"], b["id"] = k, novo
        pag.v2["blocks"] = [bf.v2 for bf in pag.blocos]
    rmap = []
    for ri in ctx.v2["render_map"]:
        segs = ctx.divisoes.get(ri["block_id"])
        if segs is None:
            ri["block_id"] = mapa.get(ri["block_id"], ri["block_id"])
            rmap.append(ri)
            continue
        s, e = ri["source_start"], ri["source_end"]
        for a, b, nv in segs:
            if ri.get("removed"):
                if a <= s and e <= b:
                    rmap.append({**ri, "block_id": nv["id"], "source_start": s - a, "source_end": e - a,
                                 "removed": [{"text_start": x["text_start"] - a, "text_end": x["text_end"] - a}
                                             for x in ri["removed"]]})
                continue
            s2, e2 = max(s, a), min(e, b)
            if s2 < e2:
                cs = ri["char_start"] + (s2 - s)
                rmap.append({**ri, "block_id": nv["id"], "char_start": cs, "char_end": cs + (e2 - s2),
                             "source_start": s2 - a, "source_end": e2 - a})
    ctx.v2["render_map"] = rmap
    ctx.divisoes.clear()
    ctx.rmap_por_bloco = None
