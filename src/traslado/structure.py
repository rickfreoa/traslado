# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Perfil opcional `--structure` (só PDF com texto nativo): títulos e tabelas no document.md.

Heurística determinística sobre fonte, posição e palavras do próprio PDF; nenhum modelo. O caminho padrão não importa
este módulo. Nada do texto se perde: título é o bloco com um nível, e a tabela só toma o lugar dos blocos cujos
caracteres contém por inteiro (conferência em pdf.py).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import replace
from statistics import median
from typing import Any

import re

from .model import Block, Document

_MAIS = 1.5  # pontos acima do corpo para um tamanho valer como título
_MARCADOR = re.compile(r"[•·▪■●○◦*]|[\-–—]\s*$")
_LEGENDA = re.compile(r"(?:figur[ae]|fig\.|tabel[ae]|table|quadro|gráfico|chart|source|fonte|note|nota)\b[\s:.]*\d*", re.I)
_ITEM = re.compile(r"\(?(?:[a-z]|[ivx]+|\d+(?:\.\d+)*)[.)]\s*\S|\d+(?:\.\d+)+\s+\S", re.I)
_RAZAO_SOCIAL = re.compile(r"\b(?:S\.\s?A|S/A|LTDA|CIA|INC|CO|CORP|LTD)\.$", re.I)
_SO_ARTIGO = re.compile(r"\s*(?:art(?:igo)?\.?|§+)\s*\d+[ºo°]?\.?\s*", re.I)
# Divisão de norma, estatuto ou contrato: vale como título mesmo sem negrito nem letra maior.
_DIVISAO = re.compile(r"(LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SUBSE[ÇC][ÃA]O|SE[ÇC][ÃA]O)\s+(?:[IVXLC]+|\d+|[ÚU]NIC[OA])\b\s*(?:[-–—.:]\s*)?(.*)", re.I | re.S)
_LIGA = r"(?:D[AEO]S?|E|EM|N[AO]S?|AOS?|ÀS?|PARA|COM|POR|PEL[AO]S?|OU)"
_SEGUE = re.compile(rf"\b{_LIGA}\s*$")
_SEGUIDA = re.compile(rf"\s*{_LIGA}\s")
_ROMANO = re.compile(r"C{0,3}(?:X[LC]|L?X{0,3})(?:I[XV]|V?I{0,3})", re.I)
_LETRA_E = re.compile(r"\b(?:CLASSE|SUBCLASSE|S[ÉE]RIE|TIPO|GRUPO|ANEXO|CATEGORIA|N[ÍI]VEL|COTAS?|TRANCHE|EMISS[ÃA]O|LOTE|BLOCO|FAIXA|A[ÇC](?:[ÃA]O|[ÕO]ES))\s+E\s*$")  # a letra, não a conjunção
_NOME_DE_SUMARIO = re.compile(r"(?:SUM[ÁA]RIO|[ÍI]NDICE)\s?:?", re.I)
_RUBRICAS = r"DATA(?:, | E )HOR[AÁ]RIO(?: E LOCAL)?|DATA, HORA E LOCAL|DATA|LOCAL|CONVOCAÇÃO(?: E PRESENÇAS?)?|PRESENÇAS?|PRESENTES|PARTICIPANTES|(?:COMPOSIÇÃO DA )?MESA|ORDEM DO DIA|DELIBERAÇ(?:ÃO|ÕES)|ENCERRAMENTO"
# Sozinhas na linha, em maiúsculas, são título mesmo sem negrito.
_DE_ATA = re.compile(rf"(?:{_RUBRICAS})\s*:|(?:EMENTA|AC[ÓO]RD[ÃA]O|RELAT[ÓO]RIO|VOTO|PARECER|CONSULTA|CONCLUS[ÃA]O)\s*:?")
_NUNCA = re.compile(  # quem fala no julgamento, função de quem assina, cabeça de coluna, unidade de medida, marcador sem texto
    r"[OA]\s+(?:EXM[OA]\b|SENHORA?\b|SRA?\b).*:|(?:VICE-)?PRESIDENTE|SECRET[ÁA]RI[OA]|RELATORA?|(?:SUB)?TOTAL|SALDOS?|\([^()]*\)|\(?(?:[a-z]|[ivxl]+|[\d.]+)[.)]", re.I | re.S)
_FRASE = re.compile(  # começa como oração ou tem verbo flexionado: não é nome de cláusula
    r"(?:[OA]s?|Uma?|Não|Caso|Se|Para|Em|N[oa]s?|Quando|Fica[m]?|Compete[m]?|Cabe[m]?|É|São|Qualquer|Tod[oa]s?|Nenhuma?|Sem|Salvo|Após|Até)\b"
    r"|.*\b(?:é|são|foi|foram|há|tem|têm|deve[m]?|pode[m]?|está|estão|fica[m]?|\w+(?:[aei]rá|[aei]rão))\b", re.S)
_MARCADOR_SO = re.compile(r"\s*(?:\(?[a-z]{1,7}\)|\d+(?:\.\d+)*\.?)\s*")
_NOME_NO_INICIO = re.compile(  # "2.9. Condições Suspensivas. A consumação…", "4. ORDEM DO DIA: Deliberar…", "MESA: Presidente…"
    rf"\s*(?:(?P<n>\d+(?:\.\d+)+\.?|\d+\.|\(?[a-z]{{1,7}}\))\s+(?P<nome>[^\W\d_][^.:*_~`\[\]<>\\\d]{{3,89}})(?P<fim>[.:])|(?P<ata>(?:{_RUBRICAS})\s*:))(?=\s+[\"“‘(]?[^\W\d_a-zà-ÿ]|\s+\d)")
_ABREVIADO = re.compile(r"(?:Exm[oa]|Ilm[oa]|Prof[a]?|Des[a]?|Art|Arts)$", re.I)
_NUMERO = re.compile(r"(?:R\$)?[(\-–]?(?:R\$)?\d[\d.,]*%?\)?|[-–—]|n/?a", re.I)  # sobre texto sem espaços
_NUMERADO = re.compile(r"(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.|[A-Z]\.|§+\s*\d+|art(?:igo)?\.?\s*\d+)\s+\S", re.I)


def _sumario(texto: str, sem_pagina: bool = False) -> bool:
    """Linha de sumário: pontilhado e número da página no fim. Sem regex, que tornaria ao pontilhado a cada ponto."""
    t = texto.rstrip()
    antes = t.rstrip("0123456789")
    if antes == t:
        antes = t.rstrip("IVXLCivxlc")  # páginas iniciais em romano; sem D e M, para "Taxa .... CDI" não passar por página
        if antes != t and not _ROMANO.fullmatch(t[len(antes):]):
            return False  # "CIVIL"
    return (antes != t or sem_pagina) and (antes[len(antes.rstrip(". \t\n\xa0")):].count(".") >= 4)


def _diz_sumario(texto: str) -> bool:
    return any(_NOME_DE_SUMARIO.fullmatch(ln.strip()) for ln in texto.split("\n"))


def _sem_nome(texto: str) -> bool:
    """"CAPÍTULO I" sozinho, sem o nome."""
    return (m := _DIVISAO.fullmatch(texto.strip())) is not None and not m[2]


def rotulo_partido(rows: list[list[str]]) -> bool:
    """Linha só com o rótulo, vizinha de outra que a completa: "Caixa e" / "Equivalentes de caixa", "Provisão" / "para contingências".
    Sem ligação no texto não se distingue do nome de um grupo de contas ("Passivo"), e nada se diz."""
    return any(a[0] and b[0] and any(a[1:]) != any(b[1:]) and (_SEGUE.search(a[0].upper()) and not _LETRA_E.search(a[0].upper()) or b[0][0].islower() and _SEGUIDA.match(b[0].upper())) for a, b in zip(rows, rows[1:]))


def _visiveis(linha: dict) -> list[dict]:
    return [s for s in linha["spans"] if s["text"].strip()]


def _negrito(spans: list[dict]) -> bool:
    return bool(spans) and all(s["flags"] & 16 or re.search(r"bold|black|heavy|semibold|demi", s["font"], re.I) for s in spans)


def _corpo(pages: list) -> tuple[float, bool, int] | None:
    """(tamanho predominante, se o negrito distingue, letras nesse tamanho): com 70% do corpo em negrito, ele não distingue nada."""
    pesos: dict[float, int] = {}
    negritos: dict[float, int] = {}
    for page in pages:
        for block in page.blocks:
            for linha in (block.lines or []) if block.kind == "text" else []:
                for s in _visiveis(linha):
                    t = round(s["size"] * 2) / 2
                    pesos[t] = pesos.get(t, 0) + len(s["text"].strip())
                    if _negrito([s]):
                        negritos[t] = negritos.get(t, 0) + len(s["text"].strip())
    if not pesos:
        return None
    # Voto e parecer têm quase tanta nota de rodapé quanto texto: entre tamanhos de peso comparável, o corpo é o maior.
    # Rubrica também pode pesar: o tamanho maior só ganha com mil letras, a maior parte sem negrito.
    corpo = max(pesos, key=lambda t: (pesos[t], -t))
    piso = max(.5 * pesos[corpo], 1000)
    corpo = max([corpo, *(t for t, n in pesos.items() if n >= piso and negritos.get(t, 0) < .5 * n)])
    return corpo, negritos.get(corpo, 0) <= .7 * pesos[corpo], pesos[corpo]


def _na_folha(page: Any, corpo: tuple[float, bool, int]) -> tuple[float, bool, float]:
    """(corpo para o tamanho, se o negrito distingue, corpo para o negrito). Anexo em letra menor também tem título em
    negrito; e folha de texto corrido em letra maior não é toda ela título."""
    local = _corpo([page])
    if local is None:
        return corpo[0], corpo[1], corpo[0]
    # Tabela em letra menor no meio do texto comum não rebaixa o corpo: só a folha quase toda em letra menor.
    # Rubrica em maiúsculas não é texto comum.
    comum = 0
    for ln in (ln for b in page.blocks if b.kind == "text" for ln in b.lines or []):
        texto = "".join(s["text"] for s in _visiveis(ln) if s["size"] >= corpo[0] - .6).strip()
        comum += len(texto) if texto != texto.upper() else 0
    if local[0] < corpo[0] and comum >= .1 * local[2]:
        return corpo[0], corpo[1], corpo[0]
    # Folha de texto corrido em outra letra tem corpo próprio; com pouco texto, só o negrito a mede por ela.
    return local[0] if local[2] >= 500 else corpo[0], corpo[1], min(corpo[0], local[0])


def _estilo(linha: dict, corpo: tuple[float, bool, float]) -> tuple[float, bool] | None:
    """(tamanho, negrito) da linha com cara de título; None se for corpo."""
    spans = _visiveis(linha)
    if not spans:
        return None
    menor = min(s["size"] for s in spans)
    negrito = _negrito(spans)
    maior = max(s["size"] for s in spans)  # versalete: só a inicial tem o tamanho cheio
    if menor >= corpo[0] + _MAIS or (negrito and corpo[1] and maior >= corpo[2] - .6):
        return round(maior * 2) / 2, negrito
    return None


def _texto_de_titulo(texto: str, linhas: int = 1, negrito: bool = False) -> bool:
    """Até três linhas; o item numerado em negrito, próprio de formulário e proposta da administração, vai a seis."""
    texto = texto.replace("\u200b", " ")
    t = " ".join(texto.split())
    if _NUNCA.fullmatch(t) or all(_NUNCA.fullmatch(ln.strip()) for ln in texto.split("\n") if ln.strip()):
        return False
    longo = negrito and _ITEM.match(t)
    return (linhas <= (6 if longo else 3) and 3 <= len(t) <= (500 if longo else 160) and sum(c.isalpha() for c in t) >= max(3, .4 * len(t.replace(" ", "")))
            and (not t.endswith((".", ";", ",")) or _RAZAO_SOCIAL.search(t))) and not (
            _LEGENDA.match(t) or _MARCADOR.match(t) or _sumario(t) or re.search(r"^:|\n\s*:", texto))


def _divisao(linhas: list[str]) -> int:
    """Quantas linhas, a partir da primeira, formam "CAPÍTULO I / DA DENOMINAÇÃO E SEDE"; 0 se não for divisão."""
    m = _DIVISAO.fullmatch(linhas[0].strip()) if linhas else None
    if m is None or not linhas[0].strip()[0].isupper() or linhas[0].rstrip().endswith((",", ";")) or _sumario(linhas[0]):
        return 0
    nome = m[2].strip()
    if nome and (not nome[0].isupper() or re.search(r"\s\d+$", nome) or len(nome) > 120 or nome.endswith(".")):
        return 0  # "Capítulo II deste Regulamento", ou linha de sumário com a página
    if not (m[1].isupper() or nome or linhas[0].strip().istitle() or m[1].istitle()):
        return 0
    n = 1
    while n < min(4, len(linhas)) and (t := linhas[n].strip()) and t == t.upper() and sum(c.isalpha() for c in t) >= 3 and not _NUNCA.fullmatch(t) and not _DE_ATA.fullmatch(t) and not _DIVISAO.match(t) and not _ITEM.match(t):
        if _sumario(t):
            return 0  # item de sumário em duas linhas
        n += 1
    return n


def _ao_lado(a: list[float], b: list[float], vao: float) -> bool:
    """Linhas na mesma altura e afastadas: títulos de colunas diferentes. Número e título da seção têm vão menor."""
    return min(a[3], b[3]) > max(a[1], b[1]) and max(a[0], b[0]) - min(a[2], b[2]) > vao


def _linha_a_linha(block: Block) -> tuple[list[dict], list[str]]:
    """Linhas do extrator e do texto, uma a uma; vazias se não coincidirem exatamente."""
    linhas = [ln for ln in block.lines or [] if "".join(s["text"] for s in ln["spans"]).strip()]
    textos = [t for t in block.text.split("\n") if t.strip()]
    if [t.split() for t in textos] != ["".join(s["text"] for s in ln["spans"]).split() for ln in linhas]:
        return [], []
    return linhas, textos


def _parte(block: Block, linhas: list[dict], textos: list[str], g: list[int]) -> Block:
    caixas = [linhas[i]["bbox"] for i in g]
    return replace(block, text="\n".join(textos[i] for i in g).strip(), lines=[linhas[i] for i in g], details=dict(block.details),
                   bbox=[min(c[0] for c in caixas), min(c[1] for c in caixas), max(c[2] for c in caixas), max(c[3] for c in caixas)])


def separar(block: Block, caixa: list[float]) -> list[Block]:
    """Bloco que a tabela corta (legenda colada à primeira linha): as linhas de dentro e as de fora viram blocos próprios,
    para o texto não sair duas vezes. Linha é de dentro se o meio dela está na tabela e ela passa da borda em até 6 pontos
    (espaço no fim da célula). Sem linha a linha exata, ou com linha que só em parte é da tabela, fica como está."""
    linhas, textos = _linha_a_linha(block)
    dentro = []
    for ln in linhas:
        x0, y0, x1, y1 = ln["bbox"]
        meio = caixa[1] <= (y0 + y1) / 2 <= caixa[3] and min(x1, caixa[2]) > max(x0, caixa[0])
        if meio and not (x0 >= caixa[0] - 6 and x1 <= caixa[2] + 6):
            return [block]
        dentro.append(meio)
    if not any(dentro):
        return [block]
    grupos: list[list[int]] = []
    for i, d in enumerate(dentro):
        if grupos and dentro[i - 1] == d:
            grupos[-1].append(i)
        else:
            grupos.append([i])
    partes = [_parte(block, linhas, textos, g) for g in grupos]
    for parte, g in zip(partes, grupos):
        if dentro[g[0]]:
            b = parte.bbox
            parte.bbox = [max(b[0], caixa[0]), max(b[1], caixa[1]), min(b[2], caixa[2]), min(b[3], caixa[3])]
    return partes


def _dividir(block: Block, corpo: tuple[float, bool, float]) -> list[Block]:
    """Separa as linhas de título coladas ao parágrafo pelo extrator. Sem linha a linha exata, o bloco fica como está."""
    linhas, textos = _linha_a_linha(block)
    if len(linhas) < 2:
        return [block]
    estilos = [_estilo(ln, corpo) for ln in linhas]
    i, inicios = 0, set()  # cada divisão ou rubrica é um título próprio, ainda que coladas
    while i < len(linhas):  # divisão no começo do bloco ou depois de frase encerrada; no meio da frase é só remissão
        n = _divisao(textos[i:i + 4]) if i == 0 or textos[i - 1].rstrip().endswith((".", ";", ":")) or estilos[i - 1] else 0
        if not n and _DE_ATA.fullmatch(textos[i].strip()) and (i in inicios or i == 0 or textos[i - 1].rstrip().endswith((".", ";", ":"))):
            n = 1
        if n:
            inicios |= {i, i + n}
        for k in range(i, i + n):
            estilos[k] = estilos[k] or (corpo[0], False)
        i += n or 1
    grupos: list[list[int]] = []
    for i, e in enumerate(estilos):
        if grupos and i not in inicios and estilos[i - 1] == e and not (e and _ao_lado(linhas[i - 1]["bbox"], linhas[i]["bbox"], 3 * e[0])):
            grupos[-1].append(i)
        else:
            grupos.append([i])
    if len(grupos) < 2 or not any(estilos[g[0]] and _texto_de_titulo(" ".join(textos[i] for i in g), len(g), estilos[g[0]][1]) for g in grupos):
        return [block]
    return [_parte(block, linhas, textos, g) for g in grupos]


def _corridos(document: Document) -> set[int]:
    """Cabeçalho ou rodapé: o mesmo texto na mesma altura de três ou mais folhas."""
    lugares: dict[str, list[tuple[float, int, int]]] = {}
    for folha, page in enumerate(document.pages):
        for b in page.blocks:
            if b.kind == "text" and b.bbox and len(b.text) <= 160:
                lugares.setdefault("".join(b.text.split()).lower(), []).append((b.bbox[1], folha, id(b)))
    saida = set()
    for iguais in lugares.values():
        iguais.sort()
        inicio = fim = 0
        folhas: dict[int, int] = {}  # janela de 3 pontos para cada lado: um cabeçalho em 2.000 folhas não custa 2.000²
        for y, _, i in iguais:
            while fim < len(iguais) and iguais[fim][0] <= y + 3:
                folhas[iguais[fim][1]] = folhas.get(iguais[fim][1], 0) + 1
                fim += 1
            while iguais[inicio][0] < y - 3:
                f = iguais[inicio][1]
                folhas[f] -= 1
                if not folhas[f]:
                    del folhas[f]
                inicio += 1
            if len(folhas) >= 3:
                saida.add(i)
    return saida


def _rotulo(block: Block, linhas: dict[int, list[float]]) -> bool:
    """"Relator:" ou "Art. 11" com o texto logo ao lado (até 150 pontos; além disso é outra coluna) não é título."""
    if not block.bbox or not (block.text.rstrip().endswith(":") or _SO_ARTIGO.fullmatch(block.text)):
        return False
    y, x = int(block.bbox[1]), block.bbox[2]
    return any(bisect_left(xs, x) < bisect_right(xs, x + 150) for k in range(y - 4, y + 5) if (xs := linhas.get(k)))


def titulos(document: Document) -> None:
    """Marca `level` (1 a 6) nos blocos de título; o render antepõe `#` fora do intervalo do bloco."""
    geral = _corpo(document.pages)
    if geral is None:
        return
    achados: list[tuple[Block, float, bool]] = []
    for page in document.pages:
        if page.route == "ocr":
            continue
        corpo = _na_folha(page, geral)
        blocos = []
        for block in page.blocks:
            blocos.extend(_dividir(block, corpo) if block.kind == "text" and block.engine == "pymupdf" and block.role != "furniture"
                          and not getattr(block, "line_dirs", None) else [block])
        page.blocks = blocos
    corridos = _corridos(document)
    for page in document.pages:
        if page.route == "ocr":
            continue
        corpo = _na_folha(page, geral)
        lados: dict[int, list[float]] = {}  # por altura, onde começa cada bloco
        for b in page.blocks:
            if b.bbox:
                lados.setdefault(int(b.bbox[1]), []).append(b.bbox[0])
        for xs in lados.values():
            xs.sort()
        antes = anterior = None
        nomeada = False  # a folha já disse "SUMÁRIO"
        de_divisoes = any(_DIVISAO.match(ln.strip()) and _sumario(ln) for b in page.blocks if b.kind == "text" for ln in b.text.split("\n"))
        sem_nome = None  # "CAPÍTULO I" sozinho: o nome pode vir no bloco seguinte
        for block in page.blocks:
            acima, sem_nome = sem_nome, None
            nomeada = nomeada or block.kind == "text" and _diz_sumario(block.text)
            if (block.kind != "text" or block.engine != "pymupdf" or block.role == "furniture" or not block.lines
                    or getattr(block, "line_dirs", None) or id(block) in corridos
                    or (_rotulo(block, lados) and not _DE_ATA.fullmatch(block.text.strip()))):
                continue
            linhas = [ln for ln in block.lines if _visiveis(ln)]
            estilos = {_estilo(ln, corpo) for ln in linhas}
            divisao = _divisao([t for t in block.text.split("\n") if t.strip()])
            # Item de sumário em dois ou três blocos: a página vem aqui, e o de cima só parece título, salvo se é o nome do sumário.
            # Prova-o a folha que se diz sumário; a que traz divisão com página, se ele é divisão ou item numerado; ou, fora delas,
            # a frase partida ("… COMPOSIÇÃO DO", "E SEDE …"). Senão, o pontilhado pode ser campo do capítulo.
            if (achados and achados[-1][0] is anterior and _sumario(block.text, nomeada) and not _diz_sumario(anterior.text)
                    and block.bbox and anterior.bbox and -corpo[0] <= block.bbox[1] - anterior.bbox[3] <= 3 * corpo[0]):
                texto, pagina = anterior.text.strip(), block.text.rstrip().rstrip("ivxlc")
                de_cima = len(achados) > 1 and achados[-2][0] is antes and _sem_nome(antes.text)
                if (nomeada or de_divisoes and (de_cima or _DIVISAO.match(texto) or _NUMERADO.match(texto))
                        or pagina == pagina.upper() and (_SEGUE.search(texto) or _SEGUIDA.match(block.text))):
                    del achados[-2 if de_cima else -1:]
            antes, anterior = anterior, block
            if divisao == 1 == len(linhas) and not _DIVISAO.fullmatch(block.text.strip())[2]:
                sem_nome = block
            nomeia = (acima is not None and acima.bbox and block.bbox and 0 <= block.bbox[1] - acima.bbox[3] <= 3 * corpo[0]
                      and block.text == block.text.upper() and not _ITEM.match(block.text.strip()) and _texto_de_titulo(block.text, len(linhas)))
            if (divisao and divisao == len(linhas)) or nomeia or _DE_ATA.fullmatch(block.text.strip()):
                achados.append((block, max([corpo[0], *(e[0] for e in estilos if e)]), bool(estilos) and all(e and e[1] for e in estilos)))
                continue
            if None in estilos or not estilos or not _texto_de_titulo(block.text, len(linhas), all(e[1] for e in estilos)):
                continue
            achados.append((block, max(e[0] for e in estilos), all(e[1] for e in estilos)))
    marcados = _sem_listas(document, _juntar(document, {id(b): (b, t, n) for b, t, n in achados}))
    tamanhos = sorted({t for _, t in marcados}, reverse=True)
    for block, t in marcados:
        # Hífen discricionário depois de branco: juntar as linhas do título tornaria o trecho inexplicável pelo original.
        if re.search(r"\s\xad", block.text):
            continue
        block.role = "body"  # com --furniture off o papel viria vazio; o v2 devolve título sempre como corpo
        block.level = min(tamanhos.index(t) + 2, 6)  # o nível 1 é o nome do arquivo
    for page in document.pages:
        if page.route != "ocr":
            page.blocks = [parte for a, b in zip([None, *page.blocks], page.blocks) for parte in _nome_da_clausula(b, a)]


def _nome_da_clausula(block: Block, anterior: Block | None = None) -> list[Block]:
    """Nome no começo do parágrafo não é título, mas orienta a leitura: vira bloco próprio, que o render põe em negrito
    na mesma linha do texto. shortcut: decide por letra e vocabulário, sem ler o sublinhado, que é traço da folha."""
    if block.kind != "text" or block.engine != "pymupdf" or block.role == "furniture" or block.level or getattr(block, "line_dirs", None):
        return [block]
    # Marcador recuado sai do extrator em bloco próprio, à esquerda do parágrafo: vale como o número deste.
    solto = (anterior is not None and anterior.kind == "text" and anterior.bbox and block.bbox and _MARCADOR_SO.fullmatch(anterior.text)
             and abs(anterior.bbox[1] - block.bbox[1]) <= 4 and anterior.bbox[2] <= block.bbox[0] + 1)
    prefixo = anterior.text.strip() + " " if solto else ""
    m = _NOME_NO_INICIO.match(prefixo + block.text.lstrip())
    if m is None or re.search(r"\n\s*(?:\n|[-+#>=]|\d+[.)])|\s\xad", m[0]):  # linha em branco, lista ou traço dentro do nome
        return [block]
    if not m["ata"]:
        nome = " ".join(m["nome"].split())
        maiusculas = nome == nome.upper()
        cheias = [p for p in re.findall(r"[^\W\d_]+", nome) if len(p) > 3]
        solta = re.fullmatch(r"\d+\.", m["n"]) and not re.fullmatch(_RUBRICAS, nome.upper())  # "1. Fulano. Obra": nota ou bibliografia
        if (len(nome.split()) > 14 or not nome[0].isupper() or _ABREVIADO.search(nome) or not cheias
                or maiusculas and _FRASE.match(nome.capitalize()) or not (maiusculas or _realcado(block, m["nome"]) or not solta and (all(p[0].isupper() for p in cheias)
                                                                                    or len(nome.split()) <= 10 and not _FRASE.match(nome)))):
            return [block]
    texto, fim = block.text.lstrip(), m.end() - len(prefixo)
    nome, resto = replace(block, text=texto[:fim].strip(), lines=None, details={**block.details, "run_in_heading": True}), texto[fim:].lstrip()
    return [nome, replace(block, text=resto, details=dict(block.details))]


def _realcado(block: Block, nome: str) -> bool:
    """O nome está em negrito ou itálico e o texto que o segue não."""
    spans = [s for ln in (block.lines or []) for s in _visiveis(ln)]
    alvo, lido = "".join(nome.split()), ""
    for k, s in enumerate(spans):
        t = "".join(s["text"].split())
        if alvo.startswith(t.lstrip("0123456789.()").rstrip(".:")) and len(t) > 2 or lido:
            if not (_negrito([s]) or s["flags"] & 2):
                return False
            lido += t.lstrip("0123456789.()") if not lido else t
            if len(lido.rstrip(".:")) >= len(alvo):
                return lido.rstrip(".:") == alvo and any(not (_negrito([d]) or d["flags"] & 2) for d in spans[k + 1:])
    return False


def _juntar(document: Document, estilo: dict[int, tuple[Block, float, bool]]) -> dict[int, tuple[Block, float]]:
    """Título quebrado em blocos seguidos (mesmo estilo, colados na vertical e sobrepostos na horizontal) é um só."""
    saida = {}
    for page in document.pages:
        blocos: list[Block] = []
        for b in page.blocks:
            a = blocos[-1] if blocos else None
            if (a is not None and id(a) in saida and id(b) in estilo and estilo[id(b)][1:] == estilo[id(a)][1:]
                    and a.role == b.role and not _NUMERADO.match(b.text) and not _DIVISAO.match(b.text)
                    and not _DE_ATA.fullmatch(a.text.strip()) and not _DE_ATA.fullmatch(b.text.strip()) and len(a.text) + len(b.text) < 160
                    and a.bbox and b.bbox and -2 <= b.bbox[1] - a.bbox[3] <= .5 * estilo[id(b)][1]
                    and min(a.bbox[2], b.bbox[2]) > max(a.bbox[0], b.bbox[0])):
                a.text += "\n" + b.text
                a.lines = (a.lines or []) + (b.lines or [])
                a.bbox = [min(a.bbox[0], b.bbox[0]), min(a.bbox[1], b.bbox[1]), max(a.bbox[2], b.bbox[2]), max(a.bbox[3], b.bbox[3])]
                continue
            blocos.append(b)
            if id(b) in estilo:
                saida[id(b)] = estilo[id(b)][:2]
        page.blocks = blocos
    return saida


def _sem_listas(document: Document, marcados: dict[int, tuple[Block, float]]) -> list[tuple[Block, float]]:
    """Quatro ou mais "títulos" seguidos do mesmo tamanho, sem corpo entre eles, são sumário ou lista."""
    saida, fila = [], []

    def fechar():
        if len(fila) < 4 or _descida([b.text for b, _ in fila]) or all(_DE_ATA.fullmatch(b.text.strip()) for b, _ in fila):
            saida.extend(fila)
        fila.clear()

    for page in document.pages:
        for b in page.blocks:
            m = marcados.get(id(b))
            if m is None:
                if b.role != "furniture":
                    fechar()
                continue
            if fila and fila[-1][1] != m[1]:
                fechar()
            fila.append(m)
    fechar()
    return saida


def _descida(textos: list[str]) -> bool:
    """Capítulo, seção e item em sequência descem de nível; sumário e lista repetem o mesmo."""
    niveis = []
    for t in textos:
        d, n = _DIVISAO.match(t), re.match(r"\s*(\d+(?:\.\d+)*)[.\s]", t)
        if d:
            niveis.append(next(i for i, inicio in enumerate(("L", "T", "C", "SE", "")) if d[1].upper().startswith(inicio)))
        elif n:
            niveis.append(5 + n[1].rstrip(".").count("."))
    return len(niveis) >= 2 and len(textos) <= 8 and all(a < b for a, b in zip(niveis, niveis[1:]))


def _cheias(rows: list[list[str]]) -> float:
    celulas = [c for r in rows for c in r]
    return sum(bool(c.strip()) for c in celulas) / len(celulas) if celulas else 0.


def _cruza(a: Any, b: Any) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _sem_rotacao(source: Any, caixa: Any) -> list[float]:
    """find_tables dá a caixa na folha exibida; blocos e palavras vêm sem a rotação."""
    if not source.rotation:
        return [float(x) for x in caixa]
    x0, y0, x1, y1 = caixa
    a, b, c, d, e, f = source.derotation_matrix
    xs, ys = [a * x0 + c * y0 + e, a * x1 + c * y1 + e], [b * x0 + d * y0 + f, b * x1 + d * y1 + f]
    return [min(xs), min(ys), max(xs), max(ys)]


def tabelas(source: Any) -> list[tuple[list[float], list[list[str]], str, bool]]:
    """(caixa, linhas, estratégia, há célula mesclada). Entre as duas leituras de linhas desenhadas da mesma região,
    vale a de maior proporção de células preenchidas; região quase vazia é gráfico, não tabela."""
    candidatas = []
    for estrategia in ("lines_strict", "lines"):
        for t in source.find_tables(strategy=estrategia).tables:
            rows = [["" if c is None else str(c) for c in row] for row in t.extract()]
            if len(rows) < 2 or max(map(len, rows)) < 2 or not any(c.strip() for r in rows for c in r):
                continue
            cheias = _cheias(rows)
            if estrategia == "lines" and cheias <= .5:
                continue
            candidatas.append((cheias, _sem_rotacao(source, t.bbox), rows, estrategia,
                               any(c is None for row in t.rows for c in row.cells)))
    candidatas.sort(key=lambda c: -c[0])  # estável: no empate, lines_strict
    saida: list[tuple] = []
    for _, caixa, rows, estrategia, mescla in candidatas:
        if not any(_cruza(caixa, s[0]) for s in saida):
            saida.append((caixa, rows, estrategia, mescla))
    for caixa, rows in _sem_borda(source, [s[0] for s in saida]):
        saida.append((caixa, rows, "aligned_words", False))
    return sorted(saida, key=lambda s: (s[0][1], s[0][0]))


def _segmentos(source: Any, ocupadas: list) -> list[list[list]]:
    """Linhas visuais da página; cada uma, segmentos [x0, y0, x1, y1, texto] separados por vão maior que o espaço normal."""
    palavras = [w for w in source.get_text("words", sort=False)
                if w[4].strip() and not any(_cruza(w[:4], o) for o in ocupadas)]
    linhas: list[list] = []
    for w in sorted(palavras, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        meio, altura = (w[1] + w[3]) / 2, w[3] - w[1]
        if linhas and abs(meio - linhas[-1][0]) <= .4 * max(altura, 1):
            linhas[-1][1].append(w)
        else:
            linhas.append([meio, [w]])
    saida = []
    for _, ws in linhas:
        ws.sort(key=lambda w: w[0])
        altura = median(w[3] - w[1] for w in ws)
        segs = [list(ws[0][:5])]
        for anterior, w in zip(ws, ws[1:]):
            # Outra linha do extrator (bloco, linha) é indício de outra célula: basta vão menor.
            if w[0] - segs[-1][2] > (.75 if anterior[5:7] == w[5:7] else .3) * altura:
                segs.append(list(w[:5]))
            else:
                s = segs[-1]
                s[1], s[2], s[3], s[4] = min(s[1], w[1]), max(s[2], w[2]), max(s[3], w[3]), s[4] + " " + w[4]
        saida.append(segs)
    return saida


def _colunas(anteriores: list[list[float]], segs: list[list]) -> list[list[float]]:
    """Faixas horizontais disjuntas: as anteriores mais as dos segmentos de outra linha."""
    faixas: list[list[float]] = []
    for x0, x1 in sorted([*map(tuple, anteriores), *((s[0], s[2]) for s in segs)]):
        if faixas and x0 < faixas[-1][1]:
            faixas[-1][1] = max(faixas[-1][1], x1)
        else:
            faixas.append([x0, x1])
    return faixas


def _prosa(segs: list[list]) -> bool:
    """Linha com mais da metade dos segmentos iniciada por minúscula: prosa espaçada, fronteira de tabela."""
    return sum(s[4][:1].islower() for s in segs) > .5 * len(segs)


def _numerica(linhas: list[list[list]]) -> bool:
    demais = ["".join(s[4].split()) for segs in linhas for s in segs[1:]]
    return len(demais) >= 4 and sum(bool(_NUMERO.fullmatch(t)) for t in demais) >= .7 * len(demais)


def _alinhadas(linhas: list[list[list]], colunas: list[list[float]]) -> int:
    """Colunas que são de tabela: em 60% das linhas e com a mesma borda esquerda, direita ou centro. Prosa em colunas
    justificadas também abre vãos e encosta nas margens: denunciam-na as células longas (e as linhas de `_prosa`, que nem chegam aqui)."""
    celulas = [s for segs in linhas for s in segs]
    # Demonstração financeira tem rótulo longo só na primeira coluna; as outras são números.
    if not _numerica(linhas) and sum(len(s[4].split()) >= 4 for s in celulas) > .3 * len(celulas):
        return 0
    folga = .35 * median(s[3] - s[1] for s in celulas)
    total = 0
    for a, b in colunas:
        col = [s for s in celulas if s[0] >= a - .01 and s[2] <= b + .01]
        if len(col) < .6 * len(linhas):
            continue
        for borda in ([s[0] for s in col], [s[2] for s in col], [(s[0] + s[2]) / 2 for s in col]):
            m = median(borda)
            if sum(abs(x - m) <= folga for x in borda) >= .7 * len(col):
                total += 1
                break
    return total


def _sem_borda(source: Any, ocupadas: list) -> list[tuple[list[float], list[list[str]]]]:
    """Tabela sem grade: três ou mais linhas seguidas cujos segmentos formam as mesmas três ou mais colunas."""
    linhas = _segmentos(source, ocupadas)
    achadas = []
    i = 0
    while i < len(linhas):
        if len(linhas[i]) < 3 or _prosa(linhas[i]):
            i += 1
            continue
        fim = i + 1
        colunas = _colunas([], linhas[i])
        while fim < len(linhas):
            segs = linhas[fim]
            proximas = _colunas(colunas, segs)
            passo = min(s[1] for s in segs) - max(s[3] for s in linhas[fim - 1])
            altura = median(s[3] - s[1] for s in linhas[fim - 1])
            if passo > (3 if len(proximas) == len(colunas) and len(segs) == len(linhas[fim - 1]) and _numerica([linhas[fim - 1], segs]) else 1.8) * altura or len(segs) < 2 and len(linhas[fim - 1]) < 2 or _prosa(segs):
                break
            if not 3 <= len(proximas) <= max(100, len(linhas[i])):  # sem teto, linhas que nunca se alinham custariam o quadrado
                break
            colunas = proximas
            fim += 1
        while fim > i and len(linhas[fim - 1]) < 2:
            fim -= 1
        corpo = linhas[i:fim]
        colunas = [c for c in colunas if any(s[0] >= c[0] - .01 and s[2] <= c[1] + .01 for segs in corpo for s in segs)]
        if len(corpo) >= 3 and _alinhadas(corpo, colunas) >= 3 and sum(len(s) >= 3 for s in corpo) >= .6 * len(corpo):
            rows = []
            for segs in corpo:
                row = [""] * len(colunas)
                for s in segs:
                    k = next(k for k, c in enumerate(colunas) if s[0] >= c[0] - .01 and s[2] <= c[1] + .01)
                    row[k] = (row[k] + " " + s[4]).strip()
                rows.append(row)
            if _cheias(rows) >= .5:
                todos = [s for segs in corpo for s in segs]
                achadas.append(([min(s[0] for s in todos), min(s[1] for s in todos), max(s[2] for s in todos),
                                 max(s[3] for s in todos)], rows))
        i = max(fim, i + 1)
    return achadas
