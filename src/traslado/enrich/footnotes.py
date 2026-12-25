# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Notas: região, marcas, chamadas e ligação chamada→nota (E3; pré-registro 11.1, 12.2, 12.4.5; D-M4).

Região de nota: linhas cujo texto está todo em fonte menor que a mediana do corpo (≤ mediana − 1 pt), em bloco
fora do mobiliário, com ao menos uma linha iniciada por marca (algarismos, `*`, `†`, `‡`) seguida de texto; o bloco
de rodapé sem marca na parte baixa da página é continuação. Chamadas: span sobrescrito cujo texto é uma marca
(digits, roman, letter, asterisk, dagger, symbol) e a forma achatada `palavra.12`, nunca depois das abreviaturas
da lista negativa do C15 (art., arts., inc., § , par., al., fls., cf., v., vol., p., pp., n.). Ligação: nota de
mesma marca na própria página; sem ela, a primeira página seguinte que tenha nota com a marca (notas por capítulo,
C13); ambiguidade (duas notas de mesma marca na página) não liga. Chamadas repetidas ligam à mesma nota (n:1).

Uma nota é um ou mais blocos `footnote`; partes no mesmo rodapé, consecutivas, se ligam por `continuation`
`confirmed`. A continuação sem número no alto do rodapé da página seguinte só recebe `continuation` `candidate` a
partir da nota anterior (C18, forma B). Região sem nenhuma ligação volta a corpo, intacta (C19). Em página
escaneada, toda `footnote_link` sai `candidate` (D-M4).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from .blocos import dividir, reidentificar
from .fatos import BlocoF, Contexto, PaginaF, sha_curto

_MARCA_NOTA = re.compile(r"\s*(\d{1,3}|[*†‡])\s+(?=\S)")
_MARCA_CHAMADA = re.compile(r"(\d{1,3}|[*†‡]|[ivx]{1,4}|[a-z])")
_ACHATADA = re.compile(r"(?<![\w.])([^\W\d_]{2,})\.(\d{1,3})(?=[\s,;:)\]]|$)")
NEGATIVOS = {"art", "arts", "inc", "par", "al", "fls", "fl", "cf", "v", "vol", "vols", "p", "pp", "n", "ns", "nº",
             "cap", "caps", "item", "itens", "alínea", "alíneas", "ed", "t", "tit", "seç", "sec", "parágrafo"}


def forma(marca: str) -> tuple[str, int | None]:
    if marca.isdigit():
        return "digits", int(marca)
    if marca == "*":
        return "asterisk", None
    if marca == "†":
        return "dagger", None
    if marca in "‡§¶":
        return "symbol", None
    if re.fullmatch(r"[ivx]{1,4}", marca):
        from .pagination import _romano
        return "roman", _romano(marca)
    if re.fullmatch(r"[a-z]", marca):
        return "letter", None
    return "unknown", None


@dataclass
class Segmento:
    bloco: BlocoF
    a: int  # primeira linha
    b: int  # última linha + 1
    papel: str  # "prefixo", "nota", "continuacao"
    nota: "Nota | None" = None
    bloco_novo: BlocoF | None = None  # preenchido na divisão; None = o bloco não foi dividido


@dataclass
class Nota:
    pagina: PaginaF
    marca: str
    segmentos: list[Segmento] = field(default_factory=list)
    ligada: bool = False
    id: str = ""
    partes: list[str] = field(default_factory=list)


@dataclass
class Chamada:
    pagina: PaginaF
    bloco: BlocoF
    inicio: int
    fim: int
    marca: str
    apresentacao: str
    nota: Nota | None = None


def _pequena(ctx: Contexto, linha: dict) -> bool:
    limite = ctx.mediana - 1.0
    vazio = True
    for s in linha["spans"]:
        if s["size"] > limite and s["text"].strip():
            return False
        vazio = vazio and not s["text"].strip()
    return not vazio


def _texto_linha(bf: BlocoF, i: int) -> str:
    o = bf.offs[i]
    return "" if o is None else bf.texto[o[0]:o[1]]


def _regioes(ctx: Contexto, pag: PaginaF) -> tuple[list[Segmento], list[Nota]]:
    segmentos: list[Segmento] = []
    notas: list[Nota] = []
    atual: Nota | None = None
    for bf in pag.blocos:
        b = bf.v2
        if b["role"] not in ("body", "unknown") or not bf.linhas:
            continue
        pequenas = [_pequena(ctx, ln) for ln in bf.linhas]
        if True not in pequenas or not bf.offs:
            continue
        f = pequenas.index(True)
        if not all(pequenas[f:]):
            continue
        marcadas = [i for i in range(f, len(bf.linhas)) if _MARCA_NOTA.match(_texto_linha(bf, i))]
        baixo = bool(b.get("bbox")) and bool(pag.altura) and b["bbox"][1] >= 0.6 * pag.altura
        if not marcadas and not (f == 0 and baixo and not notas):
            continue
        if f > 0:
            segmentos.append(Segmento(bf, 0, f, "prefixo"))
        inicios = sorted({f, *marcadas})
        for a, z in zip(inicios, [*inicios[1:], len(bf.linhas)]):
            m = _MARCA_NOTA.match(_texto_linha(bf, a))
            if m:
                atual = Nota(pag, m.group(1))
                notas.append(atual)
                seg = Segmento(bf, a, z, "nota", atual)
                atual.segmentos.append(seg)
            elif atual is not None:
                seg = Segmento(bf, a, z, "nota", atual)
                atual.segmentos.append(seg)
            else:
                seg = Segmento(bf, a, z, "continuacao")
            segmentos.append(seg)
    return segmentos, notas


def _sobrescrito(span: dict, linha: dict) -> bool:
    if span["flags"] & 1:
        return True
    maiores = [s["size"] for s in linha["spans"] if s["text"].strip()]
    return bool(maiores) and span["size"] <= 0.75 * max(maiores) and span["bbox"][3] < linha["bbox"][3] - 1.5


def _chamadas(ctx: Contexto, pag: PaginaF, em_regiao: set[tuple[int, int]]) -> list[Chamada]:
    saida = []
    for bf in pag.blocos:
        b = bf.v2
        if b["role"] not in ("body", "unknown", "heading", "list_item") or not bf.linhas:
            continue
        # Só o bloco com algum span candidato (marca sobrescrita) precisa das posições das linhas no texto.
        if not any(_MARCA_CHAMADA.fullmatch(sp["text"].strip()) and _sobrescrito(sp, ln)
                   for ln in bf.linhas for sp in ln["spans"] if sp["text"].strip()) or not bf.offs:
            continue
        for li, o in enumerate(bf.offs):
            if o is None or (id(bf), li) in em_regiao:
                continue
            linha = bf.linhas[li]
            for k, (s, e, span) in enumerate(o[2]):
                nucleo = span["text"].strip()
                if not nucleo or not _MARCA_CHAMADA.fullmatch(nucleo) or (k == 0 and s <= o[0]):
                    continue
                if not _sobrescrito(span, linha):
                    continue
                i = bf.texto.find(nucleo, max(s, 0), e)
                if i >= 0:
                    saida.append(Chamada(pag, bf, i, i + len(nucleo), nucleo, "superscript"))
    return saida


def _achatadas(pag: PaginaF, em_regiao: set[tuple[int, int]], numeros: set[str], ocupadas: dict[int, list]) -> list[Chamada]:
    saida = []
    if not numeros:
        return saida
    regiao = {b for b, _ in em_regiao}
    for bf in pag.blocos:
        if bf.v2["role"] not in ("body", "unknown") or not bf.linhas:
            continue
        if id(bf) not in regiao:
            faixas = [(0, len(bf.texto))]  # bloco fora da região de nota: o texto inteiro, sem posições de linha
        elif bf.offs:
            faixas = [(o[0], o[1]) for li, o in enumerate(bf.offs) if o is not None and (id(bf), li) not in em_regiao]
        else:
            continue
        for ini, fim in faixas:
            for m in _ACHATADA.finditer(bf.texto, ini, fim):
                palavra, num = m.group(1), m.group(2)
                if palavra.lower() in NEGATIVOS or num not in numeros:
                    continue
                if any(a < m.end(2) + 2 and m.start(2) < z for a, z in ocupadas.get(id(bf), ())):
                    continue  # chamada sobrescrita colada ou vizinha ("lei.1" + "1"): o número não é chamada achatada
                saida.append(Chamada(pag, bf, m.start(2), m.end(2), num, "flattened"))
    return saida


def _ligar(chamadas: list[Chamada], notas_por_pagina: list[list[Nota]], indice: dict[int, int]) -> None:
    for ch in chamadas:
        i = indice[id(ch.pagina)]
        for j in range(i, min(i + 31, len(notas_por_pagina))):
            iguais = [n for n in notas_por_pagina[j] if n.marca == ch.marca]
            if len(iguais) == 1:
                ch.nota = iguais[0]
                iguais[0].ligada = True
                break
            if iguais:
                break  # mesma marca duas vezes na página: ambíguo, não liga


def aplicar(ctx: Contexto) -> None:
    if ctx.tipo != "pdf" or ctx.mediana is None:
        return
    indice = {id(p): i for i, p in enumerate(ctx.paginas)}
    por_pagina = [_regioes(ctx, p) for p in ctx.paginas]
    notas_por_pagina = [n for _, n in por_pagina]
    chamadas: list[Chamada] = []
    for pag, (segs, notas) in zip(ctx.paginas, por_pagina):
        em_regiao = {(id(s.bloco), li) for s in segs if s.papel != "prefixo" for li in range(s.a, s.b)}
        sup = _chamadas(ctx, pag, em_regiao)
        ocupadas: dict[int, list] = {}
        for c in sup:
            ocupadas.setdefault(id(c.bloco), []).append((c.inicio, c.fim))
        numeros = {n.marca for n in notas if n.marca.isdigit()}
        chamadas.extend(sup + _achatadas(pag, em_regiao, numeros, ocupadas))
    _ligar([c for c in chamadas if c.apresentacao == "superscript"], notas_por_pagina, indice)
    achatadas = [c for c in chamadas if c.apresentacao == "flattened"]
    _ligar(achatadas, notas_por_pagina, indice)
    chamadas = [c for c in chamadas if c.apresentacao != "flattened" or c.nota is not None]
    # Regiões mantidas: página com alguma nota ligada; continuação só depois de página com região mantida.
    mantidas: list[list[Segmento]] = []
    anterior: Nota | None = None
    continuacoes: list[tuple[Nota, Segmento]] = []
    for pag, (segs, notas) in zip(ctx.paginas, por_pagina):
        manter = any(n.ligada for n in notas)
        guardar = []
        for s in segs:
            if s.papel == "continuacao":
                if anterior is not None:
                    guardar.append(s)
                    continuacoes.append((anterior, s))
            elif manter:
                guardar.append(s)
        guardar = [s for s in guardar if s.papel != "prefixo" or manter]
        mantidas.append(guardar)
        anterior = notas[-1] if manter and notas else None
    # Divisão dos blocos nas fronteiras dos segmentos mantidos.
    novo_de: dict[tuple[int, int], tuple[BlocoF, int]] = {}  # (id bloco antigo, linha) -> (bloco novo, início antigo)
    for pag, segs in zip(ctx.paginas, mantidas):
        por_bloco: dict[int, list[Segmento]] = {}
        for s in segs:
            por_bloco.setdefault(id(s.bloco), []).append(s)
        for lista in por_bloco.values():
            bf = lista[0].bloco
            cortes = sorted({s.a for s in lista} | {s.b for s in lista if s.b < len(bf.linhas)})
            novos = dividir(ctx, pag, bf, cortes) if any(c > 0 for c in cortes) else None
            if novos is None:
                if any(c > 0 for c in cortes):
                    for s in lista:
                        s.papel = "descartado"  # divisão insegura: nada se anota
                    continue
                for s in lista:
                    novo_de[(id(bf), s.a)] = (bf, 0)
                continue
            for nb, a, _b, inicio in novos:
                novo_de[(id(bf), a)] = (nb, inicio)
            for s in lista:
                s.bloco_novo = novo_de[(id(bf), s.a)][0]
    reidentificar(ctx)
    for segs in mantidas:
        for s in segs:
            if s.papel == "descartado":
                continue
            nb = s.bloco if s.bloco_novo is None else s.bloco_novo
            if s.papel in ("nota", "continuacao"):
                nb.v2["role"] = "footnote"
                if s.nota is not None:
                    s.nota.partes.append(nb.v2["id"])
    _emitir(ctx, chamadas, [n for ns in notas_por_pagina for n in ns], continuacoes, novo_de)


def _emitir(ctx: Contexto, chamadas: list[Chamada], notas: list[Nota], continuacoes: list[tuple[Nota, Segmento]],
            novo_de: dict[tuple[int, int], tuple[BlocoF, int]]) -> None:
    rels = ctx.v2["relations"]
    validas = []
    for n in notas:
        if not n.partes or len(n.partes) != len(n.segmentos):
            continue
        n.id = sha_curto("n-", ctx.sha, ctx.cfg, *n.partes)
        f, num = forma(n.marca)
        estado = "candidate" if n.pagina.escaneada or not n.ligada else "confirmed"
        ctx.v2["notes"].append({"id": n.id, "mark": {"printed": n.marca, "form": f, "presentation": "inline",
                                                     "number": num}, "parts": list(n.partes), "state": estado})
        for x, y in zip(n.partes, n.partes[1:]):
            rels.append(_relacao(ctx, "continuation", x, y, "confirmed", ["smaller_font", "geometry",
                                                                           "layout_footnote_region"], 0.9))
        validas.append(n)
    ok = {id(n) for n in validas}
    for nota, seg in continuacoes:
        destino = seg.bloco if seg.bloco_novo is None else seg.bloco_novo
        if id(nota) in ok and seg.papel == "continuacao" and destino.v2["role"] == "footnote":
            rels.append(_relacao(ctx, "continuation", nota.partes[0], destino.v2["id"], "candidate",
                                 ["smaller_font", "page_sequence", "layout_footnote_region"], 0.5))
    # Índices montados uma vez: blocos vivos por página e pedaços de cada bloco dividido, em ordem de início.
    vivos = {id(bf) for pag in ctx.paginas for bf in pag.blocos}
    pedacos_de: dict[int, list] = {}
    for (bid, _), (nb, ini) in novo_de.items():
        if nb is not None and id(nb) != bid:
            pedacos_de.setdefault(bid, []).append((ini, nb))
    for lista in pedacos_de.values():
        lista.sort(key=lambda x: x[0])
    for ch in chamadas:
        bloco, delta = ch.bloco, 0
        if id(bloco) not in vivos:
            # Bloco dividido: a chamada passa ao segmento que a contém, com offset rebaseado.
            pedacos = pedacos_de.get(id(ch.bloco), [])
            dentro = [(ini, nb) for ini, nb in pedacos if ini <= ch.inicio and ch.fim - ini <= len(nb.texto)]
            if not dentro:
                continue
            ini, bloco = dentro[-1]
            delta = -ini
        b = bloco.v2
        nota = ch.nota if ch.nota is not None and id(ch.nota) in ok else None
        aid = sha_curto("a-", ctx.sha, ctx.cfg, b["id"], ch.inicio + delta, ch.fim + delta)
        f, num = forma(ch.marca)
        evid = ["superscript", "smaller_font"] if ch.apresentacao == "superscript" else ["flattened_pattern"]
        b.setdefault("anchors", []).append({"id": aid, "kind": "footnote_call", "located": True,
                                            "text_start": ch.inicio + delta, "text_end": ch.fim + delta,
                                            "mark": {"printed": ch.marca, "form": f, "presentation": ch.apresentacao,
                                                     "number": num},
                                            "evidence": evid, "confidence": 0.9 if ch.apresentacao == "superscript" else 0.6})
        if nota is None:
            if "unlinked_footnote_call" not in b["warnings"]:
                b["warnings"].append("unlinked_footnote_call")
            continue
        estado = "candidate" if ch.pagina.escaneada else "confirmed"
        evr = (["superscript", "smaller_font", "numbering", "layout_footnote_region"] if ch.apresentacao == "superscript"
               else ["flattened_pattern", "numbering", "layout_footnote_region"])
        if nota.pagina is not ch.pagina:
            evr.append("page_sequence")
        rel = _relacao(ctx, "footnote_link", b["id"], nota.partes[0], estado, evr,
                       0.9 if ch.apresentacao == "superscript" else 0.7, sha_curto("r-", ctx.sha, ctx.cfg,
                                                                                    "footnote_link", aid, nota.id))
        rel["from_anchor"], rel["to_note"] = aid, nota.id
        rels.append(rel)


def _relacao(ctx, tipo, de, para, estado, evidencias, confianca, rid=None) -> dict:
    return {"id": rid or sha_curto("r-", ctx.sha, ctx.cfg, tipo, de, para), "type": tipo, "from": de, "to": para,
            "state": estado, "method": "enrich." + ("footnotes" if tipo == "footnote_link" else "continuity"),
            "confidence": confianca, "evidence": evidencias}
