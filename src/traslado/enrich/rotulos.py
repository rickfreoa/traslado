# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""`/PageLabels` lidos do catálogo do PDF (ISO 32000-1, §12.4.2), sem rótulo sintetizado pela biblioteca.

A árvore de números (`/Nums`, `/Kids`) é lida uma vez por documento; cada intervalo tem estilo `/S` (D decimal,
R e r romanos, A e a letras), prefixo `/P` e início `/St` (padrão 1). Letras seguem a norma: 1 = A, 26 = Z,
27 = AA, 28 = BB. Páginas antes do primeiro intervalo ficam sem rótulo declarado; um intervalo inválido deixa só as
suas páginas sem rótulo. Árvore ilegível: nenhum rótulo, e quem chama registra o aviso.

Intervalo sem `/S` e sem `/P` declara o rótulo vazio (""), que é valor, não ausência. `/S`, `/P` e `/St` podem ser
referências indiretas. String de texto (§7.9.2.2): BOM UTF-16BE, BOM UTF-8 (PDF 2.0) ou, sem BOM, PDFDocEncoding
(Anexo D); byte sem caractere atribuído na tabela, ou UTF inválido depois do BOM, invalida o intervalo.
"""
from __future__ import annotations

import re

_TOKEN = re.compile(rb"\s*(<<|>>|\[|\]|/[^\s/\[\]()<>{}%]*|\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>|[-+]?\d*\.?\d+|true|false|null|R)",
                    re.S)
LIMITE_NOS = 10_000


class Ilegivel(ValueError):
    pass


class _Nome(str):
    pass


def _string_literal(bruto: bytes) -> bytes:
    corpo, out, i = bruto[1:-1], bytearray(), 0
    escapes = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f", b"(": b"(", b")": b")", b"\\": b"\\"}
    while i < len(corpo):
        c = corpo[i:i + 1]
        if c == b"\\" and i + 1 < len(corpo):
            n = corpo[i + 1:i + 2]
            if n in escapes:
                out += escapes[n]
                i += 2
            elif n.isdigit():
                j = i + 1
                while j < len(corpo) and j < i + 4 and corpo[j:j + 1].isdigit():
                    j += 1
                out.append(int(corpo[i + 1:j], 8) & 0xFF)
                i = j
            else:
                i += 2 if n in (b"\n", b"\r") else 1
        else:
            out += c
            i += 1
    return bytes(out)


class _TextoInvalido:
    """String de texto que não decodifica: o intervalo que a usa fica sem rótulo."""


# PDFDocEncoding (ISO 32000-1, Anexo D, D.2): igual a ISO 8859-1 salvo os pontos abaixo; None é byte sem caractere.
_PDFDOC = {0x18: "\u02d8", 0x19: "\u02c7", 0x1A: "\u02c6", 0x1B: "\u02d9", 0x1C: "\u02dd", 0x1D: "\u02db",
           0x1E: "\u02da", 0x1F: "\u02dc", 0x7F: None, 0x80: "\u2022", 0x81: "\u2020", 0x82: "\u2021",
           0x83: "\u2026", 0x84: "\u2014", 0x85: "\u2013", 0x86: "\u0192", 0x87: "\u2044", 0x88: "\u2039",
           0x89: "\u203a", 0x8A: "\u2212", 0x8B: "\u2030", 0x8C: "\u201e", 0x8D: "\u201c", 0x8E: "\u201d",
           0x8F: "\u2018", 0x90: "\u2019", 0x91: "\u201a", 0x92: "\u2122", 0x93: "\ufb01", 0x94: "\ufb02",
           0x95: "\u0141", 0x96: "\u0152", 0x97: "\u0160", 0x98: "\u0178", 0x99: "\u017d", 0x9A: "\u0131",
           0x9B: "\u0142", 0x9C: "\u0153", 0x9D: "\u0161", 0x9E: "\u017e", 0x9F: None, 0xA0: "\u20ac", 0xAD: None}


def _pdfdoc(dados: bytes) -> str | None:
    out = []
    for b in dados:
        c = _PDFDOC.get(b, chr(b))
        if c is None:
            return None
        out.append(c)
    return "".join(out)


def _texto(dados: bytes) -> str | _TextoInvalido:
    try:
        if dados.startswith(b"\xfe\xff"):
            return dados[2:].decode("utf-16-be", errors="strict")
        if dados.startswith(b"\xef\xbb\xbf"):
            return dados[3:].decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return _TextoInvalido()
    texto = _pdfdoc(dados)
    return _TextoInvalido() if texto is None else texto


def analisar(fonte: str) -> object:
    """Objeto PDF (dicionário, vetor, nome, número, string, referência) de um trecho de sintaxe PDF."""
    dados = fonte.encode("latin-1", errors="strict")
    toks = [m.group(1) for m in _TOKEN.finditer(dados)]
    pos = 0

    def valor():
        nonlocal pos
        if pos >= len(toks):
            raise Ilegivel("fim inesperado")
        t = toks[pos]
        pos += 1
        if t == b"<<":
            d = {}
            while pos < len(toks) and toks[pos] != b">>":
                chave = valor()
                if not isinstance(chave, _Nome):
                    raise Ilegivel("chave não é nome")
                d[str(chave)] = valor()
            pos += 1
            return d
        if t == b"[":
            v = []
            while pos < len(toks) and toks[pos] != b"]":
                v.append(valor())
            pos += 1
            return v
        if t.startswith(b"/"):
            return _Nome(re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), t[1:]).decode("latin-1"))
        if t.startswith(b"("):
            return _texto(_string_literal(t))
        if t.startswith(b"<"):
            h = re.sub(rb"\s", b"", t[1:-1])
            return _texto(bytes.fromhex((h + b"0" * (len(h) % 2)).decode()))
        if t in (b"true", b"false", b"null"):
            return {b"true": True, b"false": False, b"null": None}[t]
        if re.fullmatch(rb"[-+]?\d+", t):
            n = int(t)
            if pos + 1 < len(toks) and re.fullmatch(rb"\d+", toks[pos]) and toks[pos + 1] == b"R":
                pos += 2
                return ("ref", n)
            return n
        try:
            return float(t)
        except ValueError:
            raise Ilegivel("token") from None
    return valor()


def _romano(n: int) -> str:
    pares = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
             (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
    s = ""
    for v, r in pares:
        q, n = divmod(n, v)
        s += r * q
    return s


def formatar(estilo: str | None, n: int) -> str | None:
    if estilo is None:
        return ""
    if n < 1 and estilo != "D":
        return None
    if estilo == "D":
        return str(n) if n >= 0 else None
    if estilo in ("R", "r"):
        s = _romano(n)
        return s if estilo == "R" else s.lower()
    if estilo in ("A", "a"):
        s = chr(ord("A") + (n - 1) % 26) * ((n - 1) // 26 + 1)
        return s if estilo == "A" else s.lower()
    return None


def ler(pdf) -> tuple[list[str | None] | None, bool]:
    """Rótulos declarados por página (None sem rótulo) e se a árvore estava legível; (None, True) sem /PageLabels."""
    try:
        cat = pdf.pdf_catalog()
        tipo, val = pdf.xref_get_key(cat, "PageLabels")
    except Exception:
        return None, False
    if tipo in ("null", None) or not val or val == "null":
        return None, True
    try:
        def resolver(obj, vistos):
            while isinstance(obj, tuple) and obj and obj[0] == "ref":
                if obj[1] in vistos or len(vistos) > LIMITE_NOS:
                    raise Ilegivel("ciclo")
                vistos.add(obj[1])
                obj = analisar(pdf.xref_object(obj[1], compressed=True))
            return obj
        raiz = resolver(("ref", int(val.split()[0])) if tipo == "xref" else analisar(val), set())
        entradas: list[tuple[int, object]] = []
        pilha, vistos, nos = [raiz], set(), 0
        while pilha:
            no = resolver(pilha.pop(), vistos)
            nos += 1
            if not isinstance(no, dict) or nos > LIMITE_NOS:
                raise Ilegivel("nó")
            nums = no.get("Nums")
            if nums is not None:
                nums = resolver(nums, vistos)
                if not isinstance(nums, list) or len(nums) % 2:
                    raise Ilegivel("Nums")
                entradas += [(nums[k], nums[k + 1]) for k in range(0, len(nums), 2)]
            kids = no.get("Kids")
            if kids is not None:
                kids = resolver(kids, vistos)
                if not isinstance(kids, list):
                    raise Ilegivel("Kids")
                pilha.extend(reversed(kids))
        n = len(pdf)
        rotulos: list[str | None] = [None] * n
        validas = []
        for chave, dic in entradas:
            if not isinstance(chave, int) or isinstance(chave, bool) or chave < 0:
                raise Ilegivel("chave")
            validas.append((chave, resolver(dic, set(vistos))))
        validas.sort(key=lambda x: x[0])
        for k, (inicio, dic) in enumerate(validas):
            fim = validas[k + 1][0] if k + 1 < len(validas) else n
            if not isinstance(dic, dict):
                continue  # intervalo inválido: só as suas páginas ficam sem rótulo
            try:  # /S, /P e /St indiretos; referência quebrada ou cíclica invalida só o intervalo
                estilo = resolver(dic.get("S"), set())
                prefixo = resolver(dic.get("P", ""), set())
                st = resolver(dic.get("St", 1), set())
            except (Ilegivel, ValueError, RuntimeError, IndexError, TypeError):
                continue
            if (estilo is not None and (not isinstance(estilo, _Nome) or estilo not in ("D", "R", "r", "A", "a"))) \
                    or not isinstance(prefixo, str) or not isinstance(st, int) or isinstance(st, bool):
                continue
            for p in range(inicio, min(fim, n)):
                numero = formatar(estilo, st + p - inicio)
                if numero is not None:
                    rotulos[p] = prefixo + numero  # sem /S e sem /P: "" (rótulo vazio declarado)
        return rotulos, True
    except (Ilegivel, ValueError, IndexError, TypeError, UnicodeError, RecursionError):
        return None, False
    except Exception:
        return None, False
