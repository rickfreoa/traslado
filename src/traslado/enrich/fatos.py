# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Fatos de página e de bloco, independentes do motor de layout (E3 da 3.0.0).

Liga cada bloco do v2 de base ao `Block` do `classic` que o originou (mesma página, mesmo ordinal) e às suas linhas
(`Block.lines`: spans com tamanho, bit de sobrescrito e caixa), localiza linhas e spans dentro de `block.text`,
mede o tamanho mediano do corpo e lê do catálogo do PDF os `/PageLabels` (nunca rótulo sintetizado) e, sob demanda,
a direção das linhas. Nenhum fato altera o v2: os módulos seguintes leem daqui e anotam.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
from typing import Any

from ..model import Document, Page

FONTES_DE_TEXTO = {".txt", ".md", ".csv", ".tsv", ".html", ".htm", ".json", ".xml"}
FONTES_DE_IMAGEM = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
FAIXA = 0.10  # faixas de margem: 10% superiores e inferiores da página exibida


def tipo_da_fonte(source_name: str) -> str | None:
    """Categoria da fonte pelo nome, com o mesmo critério do validador do contrato (sufixo de `source_name`)."""
    sufixo = Path(source_name).suffix.lower()
    if sufixo == ".pdf":
        return "pdf"
    if sufixo in FONTES_DE_TEXTO:
        return "texto"
    if sufixo in FONTES_DE_IMAGEM:
        return "imagem"
    return None


def sha_curto(prefixo: str, *partes: Any) -> str:
    base = "|".join(map(str, partes))
    return prefixo + hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]


def alinhar_linhas(texto: str, linhas: list[dict] | None) -> list[tuple[int, int, list[tuple[int, int, dict]]] | None] | None:
    """Posição de cada linha (início, fim, spans com offsets) em `texto`; None se o texto não se explicar pelas linhas.

    O texto do bloco do `classic` é a junção das linhas por quebra de linha, aparada nas bordas; cada linha é procurada
    a partir do fim da anterior, de modo que o custo é linear no texto do bloco."""
    if not linhas:
        return None
    pos, saida = 0, []
    for linha in linhas:
        crua = "".join(s["text"] for s in linha["spans"])
        nucleo = crua.strip()
        if not nucleo:
            saida.append(None)
            continue
        i = texto.find(nucleo, pos)
        if i < 0 or texto[pos:i].strip():
            return None
        base = i - (len(crua) - len(crua.lstrip()))
        spans, c = [], base
        for s in linha["spans"]:
            spans.append((c, c + len(s["text"]), s))
            c += len(s["text"])
        saida.append((i, i + len(nucleo), spans))
        pos = i + len(nucleo)
    if texto[pos:].strip():
        return None
    return saida


_NAO_CALCULADO = object()


class BlocoF:
    """Bloco do v2 com as linhas do extrator; a posição das linhas no texto (`offs`) se calcula sob demanda."""
    __slots__ = ("v2", "linhas", "_offs", "direcoes")

    def __init__(self, v2: dict, linhas: list[dict] | None = None, offs=_NAO_CALCULADO, direcoes: list | None = None):
        self.v2, self.linhas, self.direcoes = v2, linhas, direcoes
        self._offs = offs

    @property
    def offs(self):
        if self._offs is _NAO_CALCULADO:
            self._offs = alinhar_linhas(self.v2["text"], self.linhas) if self.linhas else None
        return self._offs

    @offs.setter
    def offs(self, valor) -> None:
        self._offs = valor

    @property
    def texto(self) -> str:
        return self.v2["text"]

    @property
    def caixa(self) -> list[float] | None:
        return self.v2.get("bbox")

    def tamanhos(self) -> list[float]:
        return [s["size"] for ln in (self.linhas or []) for s in ln["spans"] if s["text"].strip()]


@dataclass
class PaginaF:
    v2: dict
    modelo: Page | None
    blocos: list[BlocoF]
    escaneada: bool
    largura: float | None
    altura: float | None
    declarado: str | None = None
    folios: list = field(default_factory=list)  # blocos do fólio aceito pela página impressa

    def faixa(self, caixa: list[float] | None) -> str | None:
        """'top' ou 'bottom' se a caixa cabe inteira na faixa de margem; None fora dela ou sem geometria."""
        if caixa is None or not self.altura:
            return None
        if caixa[3] <= FAIXA * self.altura:
            return "top"
        if caixa[1] >= (1 - FAIXA) * self.altura:
            return "bottom"
        return None


@dataclass
class Contexto:
    v2: dict
    documento: Document
    snapshot: Path | None
    tipo: str | None
    paginas: list[PaginaF]
    mediana: float | None
    cfg: str
    sha: str
    divisoes: dict[str, list] = field(default_factory=dict)
    rmap_por_bloco: dict[str, list] | None = None
    _pdf: Any = None
    _pdf_tentado: bool = False

    def pdf(self):
        """Documento PyMuPDF do snapshot, aberto uma vez e só se algum módulo precisar (rótulos, direção de linha)."""
        if not self._pdf_tentado:
            self._pdf_tentado = True
            if self.tipo == "pdf" and self.snapshot is not None:
                try:
                    import fitz
                    self._pdf = fitz.open(self.snapshot)
                except Exception:
                    self._pdf = None
        return self._pdf

    def fechar(self) -> None:
        if self._pdf is not None:
            try:
                self._pdf.close()
            except Exception:
                pass
            self._pdf = None

    def blocos(self):
        for pag in self.paginas:
            for bf in pag.blocos:
                yield pag, bf


def escaneada(page_v2: dict) -> bool:
    """Página escaneada para as regras da 3.0 (D-M4): rota de OCR ou página-imagem no original."""
    im = page_v2.get("quality_signals", {}).get("page_image") or {}
    return page_v2.get("route") == "ocr" or bool(im.get("in_source"))


def _mediana_ponderada(pares: list[tuple[float, int]]) -> float | None:
    total = sum(p for _, p in pares)
    if not total:
        return None
    pares = sorted(pares)
    meio, acum = (total - 1) / 2, 0
    for tamanho, peso in pares:
        acum += peso
        if acum > meio:
            return tamanho
    return pares[-1][0]


def _rotulos_declarados(ctx: Contexto) -> None:
    """`/PageLabels` do catálogo, lidos pela árvore de números (rotulos.py); sem eles, `declared` fica nulo."""
    from .rotulos import ler
    pdf = ctx.pdf()
    if pdf is None:
        return
    rotulos, legivel = ler(pdf)
    if not legivel:
        if "page_labels_unreadable" not in ctx.v2["warnings"]:
            ctx.v2["warnings"].append("page_labels_unreadable")
        return
    if rotulos is None:
        return
    for pag in ctx.paginas:
        i = pag.v2["index"] - 1
        pag.declarado = rotulos[i] if 0 <= i < len(rotulos) else None


def coletar(v2: dict, documento: Document, snapshot: Path | None) -> Contexto:
    tipo = tipo_da_fonte(v2["source_name"])
    paginas = []
    pesos: dict[float, int] = {}
    modelos = list(documento.pages)
    for i, pv in enumerate(v2["pages"]):
        modelo = modelos[i] if i < len(modelos) and modelos[i].number == pv["index"] else None
        brutos = getattr(modelo, "blocks", None) or [] if modelo is not None else []
        blocos = []
        for k, bv in enumerate(pv["blocks"]):
            bruto = brutos[k] if k < len(brutos) and brutos[k].text == bv["text"] else None
            linhas = getattr(bruto, "lines", None) if bruto is not None else None
            dirs = getattr(bruto, "line_dirs", None) if linhas else None
            bf = BlocoF(bv, linhas, direcoes=dirs if dirs is not None and len(dirs) == len(linhas) else None)
            blocos.append(bf)
            if linhas and bv["role"] in ("body", "unknown"):
                for ln in linhas:
                    for sp in ln["spans"]:
                        n = len(sp["text"].strip())
                        if n:
                            pesos[sp["size"]] = pesos.get(sp["size"], 0) + n
        paginas.append(PaginaF(pv, modelo, blocos, escaneada(pv), pv.get("width"), pv.get("height")))
    ctx = Contexto(v2, documento, snapshot, tipo, paginas, _mediana_ponderada(list(pesos.items())),
                   v2["config"]["config_sha256"], v2["source_sha256"])
    if tipo == "pdf":
        _rotulos_declarados(ctx)
    return ctx
