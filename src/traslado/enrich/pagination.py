# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Página impressa (E3): `declared` do catálogo, `observed` do fólio visível, `inferred` da sequência.

Regra de estado (pré-registro 12.2, D-M4 e C10): `declared` e `observed` iguais dão `confirmed`; diferentes dão
`divergent`, com o registro em `divergence`. Só `observed`, coerente com a sequência de um vizinho, dá `confirmed`;
isolado, `inferred`. Sem fólio, nunca `confirmed`: a sequência dos vizinhos pode dar `inferred`, senão `unknown`.
Página escaneada (rota `ocr` ou página-imagem no original) nunca é `confirmed`: o melhor estado é `inferred`.
O fólio é procurado só em blocos de uma linha nas faixas de margem: número isolado, `p. 12`, `pág. 12`,
`Página 12`, `— 12 —` ou romano canônico em uma só caixa; romano isolado só conta se coerente com a sequência
(vizinho observado ou declarado), se vier decorado ou se for igual ao declarado da própria página.
Declarado "" (intervalo sem /S e sem /P; estilo "Nenhum" do Acrobat, comum em capa e pré-textuais) é "declarado sem
numeração": fica em `declared`, mas não se compara com o fólio nem dá `divergent` ou `confirmed` por si; a página segue
a regra de observed/inferred como se o declarado fosse nulo. Nela, ano isolado (arábico de 4 dígitos entre 1500 e
2100, sem decoração) só conta como fólio coerente com a sequência de um vizinho.
"""
from __future__ import annotations

import re

from .fatos import Contexto

_ROMANO = re.compile(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")
_NUCLEO = r"(\d{1,4}|[ivxlcdm]{1,8}|[IVXLCDM]{1,8})"
_FORMAS = (re.compile(rf"{_NUCLEO}"), re.compile(rf"(?:p|pp|pág|pag)\.\s*{_NUCLEO}", re.I),
           re.compile(rf"página\s+{_NUCLEO}", re.I), re.compile(rf"[—–-]\s*{_NUCLEO}\s*[—–-]"))


def _romano(token: str) -> int | None:
    if not (token.isupper() or token.islower()) or not _ROMANO.fullmatch(token.upper()):
        return None
    valores = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total, anterior = 0, 0
    for c in reversed(token.upper()):
        v = valores[c]
        total = total - v if v < anterior else total + v
        anterior = max(anterior, v)
    return total or None


def folio(texto: str) -> str | None:
    """O número do fólio (como impresso, sem a decoração) ou None."""
    achado = _folio(texto)
    return None if achado is None else achado[0]


def _folio(texto: str) -> tuple[str, bool] | None:
    """(número, decorado) do fólio: decorado é `p. xii`, `Página xii`, `— xii —`; o número isolado não é."""
    t = " ".join(texto.split())
    for k, forma in enumerate(_FORMAS):
        m = forma.fullmatch(t)
        if m:
            token = m.group(1)
            if token.isdigit() or _romano(token) is not None:
                return token, k > 0
    return None


def _valor(rotulo: str) -> tuple[str, int] | None:
    if rotulo.isdigit():
        return ("arabic", int(rotulo))
    r = _romano(rotulo)
    return None if r is None else ("roman_upper" if rotulo.isupper() else "roman_lower", r)


def _formatar(tipo: str, n: int) -> str | None:
    if tipo == "arabic":
        return str(n) if n >= 0 else None
    if n <= 0 or n >= 4000:
        return None
    pares = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
             (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
    s = ""
    for v, r in pares:
        while n >= v:
            s, n = s + r, n - v
    return s if tipo == "roman_upper" else s.lower()


def _candidatos(pag) -> tuple[tuple[str, bool] | None, list[dict]]:
    """Fólio da página (um só valor nas faixas de margem) e os blocos que o trazem."""
    achados: dict[str, bool] = {}
    blocos = []
    for bf in pag.blocos:
        b = bf.v2
        if "\n" in b["text"].strip() or pag.faixa(b.get("bbox")) is None:
            continue
        f = _folio(b["text"])
        if f is not None:
            achados[f[0]] = achados.get(f[0], False) or f[1]
            blocos.append(b)
    if len(achados) != 1:
        return None, []
    token, decorado = next(iter(achados.items()))
    return (token, decorado), blocos


def aplicar(ctx: Contexto) -> None:
    n = len(ctx.paginas)
    cands = [_candidatos(p) if ctx.tipo == "pdf" else (None, []) for p in ctx.paginas]
    decl = [None if p.declarado is None else _valor(p.declarado) for p in ctx.paginas]
    brutos = [None if c is None else _valor(c[0]) for c, _ in cands]

    def vizinho_coerente(i: int, v) -> bool:
        for j in (i - 1, i + 1):
            if 0 <= j < n and any(w is not None and w[0] == v[0] and w[1] - v[1] == j - i for w in (brutos[j], decl[j])):
                return True
        return False
    # Romano isolado só conta como fólio coerente com a sequência (vizinho observado ou declarado), decorado ou igual
    # ao declarado da própria página (mesmo valor e caixa); algarismo arábico isolado na faixa conta sempre.
    obs = []
    for i, (c, blocos) in enumerate(cands):
        v = brutos[i]
        ano = (ctx.paginas[i].declarado == "" and c is not None and not c[1] and v is not None and v[0] == "arabic"
               and len(c[0]) == 4 and 1500 <= v[1] <= 2100)
        aceito = c is not None and v is not None and (
            vizinho_coerente(i, v) if ano else (v[0] == "arabic" or c[1] or v == decl[i] or vizinho_coerente(i, v)))
        obs.append(c[0] if aceito else None)
        ctx.paginas[i].folios = blocos if aceito else []
    vals = [None if o is None else _valor(o) for o in obs]
    for i, pag in enumerate(ctx.paginas):
        declarado, observado = pag.declarado, obs[i]
        comparavel = declarado is not None and declarado != ""  # "" é declarado sem numeração: não se compara
        coerente = any(0 <= j < n and vals[j] is not None and vals[i] is not None and vals[j][0] == vals[i][0]
                       and vals[j][1] - vals[i][1] == j - i for j in (i - 1, i + 1))
        inferido = None
        if observado is None:
            for j in (i - 1, i + 1):
                if 0 <= j < n and vals[j] is not None:
                    inferido = _formatar(vals[j][0], vals[j][1] + (i - j))
                    if inferido is not None:
                        break
        rot = {"declared": declarado, "observed": observado, "inferred": None, "state": "unknown"}
        if comparavel and observado is not None:
            if declarado == observado:
                rot["state"] = "confirmed"
            else:
                rot["state"], rot["divergence"] = "divergent", f"declared={declarado}; observed={observado}"
        elif observado is not None:
            if coerente:
                rot["state"] = "confirmed"
            else:
                rot["inferred"], rot["state"] = observado, "inferred"
        elif inferido is not None:
            rot["inferred"], rot["state"] = inferido, "inferred"
        if pag.escaneada and rot["state"] == "confirmed":
            # D-M4: em scan, página impressa sai `inferred`, nunca `confirmed`.
            rot["inferred"], rot["state"] = observado or declarado, "inferred"
        pag.v2["labels"] = rot
