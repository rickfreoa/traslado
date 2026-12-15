# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Sinais de qualidade do texto (emenda mkd, K2 a K6; pré-registro 14.7 e 14.8) e repetição degenerada de OCR (C26).

Só detecção: nenhum `block.text` muda e nenhuma página muda de rota (o roteamento por ilegibilidade é da E5).
- K2/K3: `source_encoding` e `image_orientation`, registrados pelo extrator na página do `classic`.
- K4: `text` = {common_word_ratio, private_use_ratio, control_ratio, shifted_alphabet, word_count, nonspace_chars}
  sobre o texto nativo retido de cada página de PDF, pela definição de palavra do 14.7, item 1; teste de
  deslocamento k em [−64, 64] só quando a página tem ≥ 25 palavras e razão original < 0,02, com a guarda do item 2.
  Aviso `native_text_illegible_suspect` (deslocamento, ou PUA ≥ 0,30 com ≥ 100 não brancos, 14.8);
  `private_use_glyphs` quando há PUA e a página não é marcada.
- K6: `encoding_mismatch` = {mac_roman_for, mac_roman_against, utf8_as_1252, detached_diacritics}; avisos
  `encoding_mismatch_suspect` e `detached_diacritics_suspect`.
Os avisos de K4 a K6 existem só no v2 (14.7, item 7).
"""
from __future__ import annotations

from pathlib import Path
import re

from .fatos import Contexto

_LEXICO: frozenset[str] | None = None
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_PUA = re.compile(r"[-]")


def lexico() -> frozenset[str]:
    """Léxico versionado do pré-registro (14.6), cópia empacotada de docs/pre-registro/lexico-comum.txt."""
    global _LEXICO
    if _LEXICO is None:
        texto = (Path(__file__).resolve().parent / "lexico-comum.txt").read_text(encoding="utf-8")
        _LEXICO = frozenset(p.strip() for p in texto.splitlines() if p.strip())
    return _LEXICO


def _bordas(token: str) -> str:
    if token.isalnum():
        return token.lower()
    i, j = 0, len(token)
    while i < j and not token[i].isalnum():
        i += 1
    while j > i and not token[j - 1].isalnum():
        j -= 1
    return token[i:j].lower()


def _deslocar(token: str, k: int) -> str:
    return "".join(chr(o + k) if 0x21 <= (o := ord(c)) <= 0x7E and 0x21 <= o + k <= 0x7E else c for c in token)


_PONTUACAO_ASCII = "".join(chr(c) for c in range(0x80) if not chr(c).isalnum() and not chr(c).isspace())
_TABELAS: dict[int, dict[int, int]] = {}


def _tabela(k: int) -> dict[int, int]:
    t = _TABELAS.get(k)
    if t is None:
        t = _TABELAS[k] = {o: o + k for o in range(0x21, 0x7F) if 0x21 <= o + k <= 0x7E}
    return t


def _deslocamento(tokens: list[str], n: int, lex: frozenset[str]) -> dict | None:
    """Teste positivo do 14.7, itens 1 e 2. Token só ASCII: desloca-se o texto inteiro por tabela (str.translate) e
    as bordas não alfanuméricas ASCII se aparam em laço de C; token com outro caractere segue o caminho exato."""
    from itertools import repeat
    crus = [t for t in tokens if _bordas(t)]
    ascii_ = [t for t in crus if t.isascii()]
    outros = [t for t in crus if not t.isascii()]
    junto = " ".join(ascii_)
    melhor = None
    for k in sorted((k for k in range(-64, 65) if k), key=lambda k: (abs(k), k < 0)):
        partes = junto.translate(_tabela(k)).lower().split(" ") if ascii_ else []
        acertos = sum(map(lex.__contains__, map(str.strip, partes, repeat(_PONTUACAO_ASCII))))
        acertos += sum(1 for t in outros if _bordas(_deslocar(t, k)) in lex)
        if melhor is None or acertos > melhor[1]:
            melhor = (k, acertos)
    if melhor is None or melhor[1] / n < 0.10:
        return None
    k = melhor[0]
    achadas = [w for w in (_bordas(_deslocar(t, k)) for t in crus) if w in lex]
    distintas = set(achadas)
    if len(distintas) >= 4 and sum(1 for w in distintas if len(w) >= 3) >= 2:
        return {"k": k, "ratio_after": len(achadas) / n}
    return None


def legibilidade(texto: str) -> dict:
    tokens = texto.split()
    palavras = [t.lower() if t.isalnum() else _bordas(t) for t in tokens]
    palavras = [p for p in palavras if p]
    lex = lexico()
    n = len(palavras)
    nao_brancos = sum(map(len, tokens))
    razao = (sum(map(lex.__contains__, palavras)) / n) if n else 0.0
    desl = None
    if n >= 25 and razao < 0.02:
        desl = _deslocamento(tokens, n, lex)
    return {"common_word_ratio": razao,
            "private_use_ratio": (len(_PUA.findall(texto)) / nao_brancos) if nao_brancos else 0.0,
            "control_ratio": (len(_CONTROLE.findall(texto)) / nao_brancos) if nao_brancos else 0.0,
            "shifted_alphabet": desl, "word_count": n, "nonspace_chars": nao_brancos}


# K6 -------------------------------------------------------------------------------------------------------------
_LETRAS_PT = set("áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ")
_DIACRITICO_SOLTO = set("¸˜ˆ¨ˇ˘˙˚˝ˆ˜")  # cedilha, til, circunflexo, trema e afins como caracteres próprios
_APOSTROFO_POSSIVEL = set("´`")


_LEAD_UTF8 = re.compile(r"[\u00c2-\u00df](?=.)", re.S)
_NAO_ASCII = re.compile(r"[^\x00-\x7f]")
_SOLTOS = re.compile("[" + "".join(sorted(_DIACRITICO_SOLTO | _APOSTROFO_POSSIVEL)) + "]")


def _utf8_como_1252(texto: str) -> int:
    """Sequências que, regravadas em Windows-1252, formam UTF-8 válido de letra acentuada ("aÃ§Ã£o")."""
    n, fim = 0, -1
    for m in _LEAD_UTF8.finditer(texto):
        i = m.start()
        if i < fim:
            continue
        try:
            dec = texto[i:i + 2].encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if len(dec) == 1 and dec.isalpha():
            n, fim = n + 1, i + 2
    return n


_TOKEN = re.compile(r"\S+")
_BORDAS_TOKEN = ".,;:!?()[]{}\"'«»“”"


def _mac_roman(texto: str) -> tuple[int, int]:
    """Caractere não minúsculo, não ASCII, dentro de palavra minúscula: a favor se, lido como Mac Roman e regravado
    em Windows-1252, vira letra acentuada; contra se não vira. Uma passada pelos tokens: linear no texto."""
    a_favor = contra = 0
    for m in _TOKEN.finditer(texto):
        token = m.group()
        if token.isascii():
            continue
        palavra = token.strip(_BORDAS_TOKEN)
        if len(palavra) < 2 or not any("a" <= x <= "z" for x in palavra) or any("A" <= x <= "Z" for x in palavra[1:]):
            continue
        for c in palavra[1:]:
            if ord(c) < 0x80 or c.islower() or c in _APOSTROFO_POSSIVEL:
                continue
            try:
                alt = c.encode("mac_roman").decode("cp1252")
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
            if alt in _LETRAS_PT and alt.islower():
                a_favor += 1
            else:
                contra += 1
    return a_favor, contra


def _diacriticos_soltos(texto: str) -> int:
    n = 0
    for m in _SOLTOS.finditer(texto):
        i, c = m.start(), m.group()
        antes = texto[i - 1] if i else " "
        depois = texto[i + 1] if i + 1 < len(texto) else " "
        if c in _DIACRITICO_SOLTO:
            if (antes.isspace() and depois.isalpha()) or (antes.isalpha() and (depois.isspace() or not depois.isalnum())):
                n += 1
        elif antes.isspace() and depois.isalpha():
            n += 1  # acento agudo/grave solto antes da letra ("sa ´ude"); entre letras é apóstrofo e não conta
    return n


def codificacao(texto: str) -> dict:
    a_favor, contra = _mac_roman(texto)
    return {"mac_roman_for": a_favor, "mac_roman_against": contra, "utf8_as_1252": _utf8_como_1252(texto),
            "detached_diacritics": _diacriticos_soltos(texto)}


def _repeticao(texto: str) -> float:
    """Repetição degenerada (C26): fração das linhas no maior grupo de linhas quase iguais (razão ≥ 0,8, 5+ palavras),
    quando o grupo tem ao menos 5 linhas; senão 0."""
    from difflib import SequenceMatcher  # só em página de OCR
    todas = [" ".join(re.sub(r"[^\w\s]", " ", ln.lower()).split()) for ln in texto.splitlines()]
    linhas = [ln for ln in todas if len(ln.split()) >= 5][:400]
    grupos: list[list[str]] = []
    for ln in linhas:
        for g in grupos:
            if SequenceMatcher(None, g[0], ln, autojunk=False).ratio() >= 0.8:
                g.append(ln)
                break
        else:
            grupos.append([ln])
    maior = max((len(g) for g in grupos), default=0)
    return maior / len([ln for ln in todas if ln]) if maior >= 5 else 0.0


def _avisar(pagina: dict, codigo: str) -> None:
    if codigo not in pagina["warnings"]:
        pagina["warnings"].append(codigo)


def aplicar(ctx: Contexto) -> None:
    for pag in ctx.paginas:
        pv, modelo = pag.v2, pag.modelo
        qs = pv["quality_signals"]
        if ctx.tipo == "texto":
            enc = getattr(modelo, "source_encoding", None) if modelo is not None else None
            if enc is not None:
                qs["source_encoding"] = {"name": enc["name"], "method": enc["method"]}
                if enc.get("declared_invalid"):
                    _avisar(pv, "declared_encoding_invalid")  # só no v2: a projeção não muda
                if enc.get("declared_ignored"):
                    _avisar(pv, "declared_encoding_ignored")  # UTF-8 válido prevaleceu sobre a declaração; só no v2
            partes = [b["text"] for b in pv["blocks"]]
            partes += ["\t".join(linha) for b in pv["blocks"] for linha in (b.get("rows") or [])]
            texto = "\n".join(partes)
            em = codificacao(texto)
            qs["encoding_mismatch"] = em
        elif ctx.tipo == "pdf":
            nativo = getattr(modelo, "native_text", None) or ""
            tx = legibilidade(nativo)
            qs["text"] = tx
            if tx["shifted_alphabet"] is not None or (tx["private_use_ratio"] >= 0.30 and tx["nonspace_chars"] >= 100):
                _avisar(pv, "native_text_illegible_suspect")
            elif tx["private_use_ratio"] > 0:
                _avisar(pv, "private_use_glyphs")
            em = codificacao(nativo)
            qs["encoding_mismatch"] = em
        else:
            em = None
            if ctx.tipo == "imagem":
                ori = getattr(modelo, "image_orientation", None) if modelo is not None else None
                if ori is not None:
                    qs["image_orientation"] = dict(ori)
        if em is not None:
            if em["utf8_as_1252"] > 0 or (em["mac_roman_for"] >= 2 and em["mac_roman_for"] > 2 * em["mac_roman_against"]):
                _avisar(pv, "encoding_mismatch_suspect")
            if em["detached_diacritics"] > 0:
                _avisar(pv, "detached_diacritics_suspect")
        if pag.escaneada or pv.get("route") == "ocr":
            maior = 0.0
            for b in pv["blocks"]:
                if b["engine"] != "pymupdf" and b["text"].count("\n") >= 4:
                    r = _repeticao(b["text"])
                    if r > 0:
                        maior = max(maior, r)
                        if "ocr_repetition_suspect" not in b["warnings"]:
                            b["warnings"].append("ocr_repetition_suspect")
            if maior > 0:
                qs.setdefault("ocr", {})["repetition"] = min(1.0, maior)
                _avisar(pv, "ocr_repetition_suspect")
