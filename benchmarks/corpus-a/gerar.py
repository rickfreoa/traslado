#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Gerador da Camada A do Traslado 3.0.0 (pre-registro, secoes 2.1, 6, 11.1, 12.4.4-12.4.5 e 14).

Cada fixture e um PDF construido aqui, com o gabarito produzido junto, por construcao: o resultado
esperado vem do que este script poe no PDF, nunca de saida do motor. Nenhum codigo de src/ e importado.

Uso:  python benchmarks/corpus-a/gerar.py --saida DIR

Escreve em DIR um arquivo (PDF, TXT, CSV, HTML ou JPEG) e um gabarito (<nome>.gabarito.json) por fixture e o
manifesto.json. Casos C1-C37. Duas
execucoes com as mesmas versoes de PyMuPDF e Pillow produzem bytes identicos.

Fontes: Base-14 nao embutidas (Times-Roman 'tiro', Times-Italic 'tiit', Helvetica 'helv', Helvetica-Bold
'hebo') para todo trecho que cabe em Latin-1. O insert_text do PyMuPDF so codifica Latin-1 nas Base-14;
para '†', '—' e aspas curvas usa-se a Nimbus Roman que o PyMuPDF traz (fitz.Font('tiro'), URW base35),
embutida em subconjunto, apenas nas paginas que precisam desses glifos (C14, C23 'travessao' e C37 '˜').
C31 e C33 usam fonte Type3 escrita a mao (glifos desenhados com Helvetica Base-14 nao embutida): C31 sem
ToUnicode, C33 com ToUnicode para PUA. C36 declara /MacRomanEncoding sobre bytes Windows-1252. O C31 le o
lexico congelado em docs/pre-registro/lexico-comum.txt (SHA-256 no manifesto) para conferir a margem de k.
"""
from __future__ import annotations

import argparse
import codecs
import hashlib
import io
import json
import random
import re
import sys
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageChops, ImageDraw, ImageFilter

FORMATO_GABARITO = "traslado-corpus-a/gabarito-1"
FORMATO_MANIFESTO = "traslado-corpus-a/manifesto-1"
VERSOES_ESPERADAS = {"pymupdf": "1.28.2", "pillow": "12.3.0"}
DATA_FIXA = "D:20261201000000Z"
PRODUTOR = "Traslado corpus-a gerar.py"
LICENCA_SINTETICA = "sintetico (texto escrito para esta fixture; AGPL-3.0-or-later com o projeto)"

W, H = 595, 842
MARGEM = 72
LARGURA = W - 2 * MARGEM
TOPO = 90
BASE_NOTAS = H - 62
Y_FOLIO = H - 34
Y_CABECALHO = 46
CORPO = ("tiro", 11.0, 14.0)
NOTA = ("tiro", 8.0, 10.0)
SUP_TAM = 6.5
SUP_SUBIDA = 4.0
CONTEXTO = 20

FONTE_U = "TiroU"
FONTE_NIMBUS = {"nome": "Nimbus Roman (URW++ base35)", "origem": "fitz.Font('tiro'), distribuida com o PyMuPDF 1.28.2",
                "licenca_declarada": "AGPL-3.0 (fontes URW base35 distribuidas pela Artifex com o MuPDF/PyMuPDF; "
                                     "texto da licenca do pacote instalado nao conferido nesta geracao)",
                "embutida": "subconjunto"}
FONTE_TYPE3 = {"nome": "Type3 escrita por gerar.py", "origem": "este gerador",
               "licenca_declarada": "AGPL-3.0-or-later (projeto)", "embutida": "integral (so procedimentos de glifo)"}
_FONTE_U_OBJ = None


def _fonte_u():
    global _FONTE_U_OBJ
    if _FONTE_U_OBJ is None:
        _FONTE_U_OBJ = fitz.Font("tiro")
    return _FONTE_U_OBJ


def _latin1(texto: str) -> bool:
    return all(ord(c) < 256 for c in texto)


_FONTES = {}


def comprimento(texto: str, fonte: str, tam: float) -> float:
    """Largura de avanco pela fonte que o MuPDF usa para desenhar. fitz.get_text_length mede mal letras
    acentuadas (ç, ã) nas Base-14 nesta versao; fitz.Font(nome).text_length coincide com a extracao."""
    nome = fonte if _latin1(texto) else "tiro"
    if nome not in _FONTES:
        _FONTES[nome] = fitz.Font(nome)
    return _FONTES[nome].text_length(texto, fontsize=tam)


# ---------------------------------------------------------------------------------------------------------
# Marcacao de paragrafo
#   {^X}  chamada sobrescrita X (corpo menor, linha de base elevada); registrada
#   {=X}  chamada achatada X (mesmo corpo e linha de base); registrada
#   {!X}  trecho negativo X (texto comum); registrado como posicao que NAO pode virar ancora
#   ~     espaco que nao quebra linha (impresso como espaco)
#   \n    quebra de linha forcada
# ---------------------------------------------------------------------------------------------------------
_MARCA = re.compile(r"\{([\^=!])([^}]*)\}")


def _runs_de_palavra(palavra: str):
    runs = []
    pos = 0
    for m in _MARCA.finditer(palavra):
        if m.start() > pos:
            runs.append(("n", palavra[pos:m.start()].replace("~", " "), None))
        tipo = {"^": "s", "=": "n", "!": "n"}[m.group(1)]
        tag = {"^": "sup", "=": "achatada", "!": "negativo"}[m.group(1)]
        runs.append((tipo, m.group(2).replace("~", " "), tag))
        pos = m.end()
    if pos < len(palavra):
        runs.append(("n", palavra[pos:].replace("~", " "), None))
    return runs


class Pagina:
    """Pagina com cursor vertical e registro do que foi posto (linhas, chamadas, trechos, notas)."""

    def __init__(self, doc: "Documento", largura: float = W, altura: float = H):
        self.doc = doc
        self.p = doc.pdf.new_page(width=largura, height=altura)
        self.numero = doc.pdf.page_count
        self.y = TOPO
        self._fonte_u = False
        self.marcas = []      # chamadas e negativos com contexto
        self.linhas = []      # (texto da linha, fonte, tamanho)
        self.notas = []       # notas postas no rodape
        self.base_corpo = BASE_NOTAS

    # -- primitivas ---------------------------------------------------------------------------------------
    def _inserir(self, x, y, texto, fonte, tam):
        if not texto:
            return
        if _latin1(texto):
            self.p.insert_text((x, y), texto, fontname=fonte, fontsize=tam)
        else:
            if not self._fonte_u:
                self.p.insert_font(fontname=FONTE_U, fontbuffer=_fonte_u().buffer)
                self._fonte_u = True
                self.doc.usa_fonte_u = True
            self.p.insert_text((x, y), texto, fontname=FONTE_U, fontsize=tam)

    def texto(self, x, y, texto, fonte="tiro", tam=11.0):
        self._inserir(x, y, texto, fonte, tam)
        self.linhas.append((texto, fonte, tam))

    def centrado(self, y, texto, fonte="helv", tam=9.0, x0=0.0, x1=None):
        x1 = self.p.rect.width if x1 is None else x1
        largura = comprimento(texto, fonte, tam)
        self.texto(x0 + (x1 - x0 - largura) / 2, y, texto, fonte, tam)

    def folio(self, texto, fonte="helv", tam=9.0):
        self.centrado(Y_FOLIO, texto, fonte, tam)

    def cabecalho(self, texto, fonte="helv", tam=8.0):
        self.centrado(Y_CABECALHO, texto, fonte, tam)

    def rodape(self, texto, fonte="helv", tam=8.0, y=None):
        self.centrado(H - 48 if y is None else y, texto, fonte, tam)

    # -- paragrafo ----------------------------------------------------------------------------------------
    def _render_linha(self, x, y, palavras, fonte, tam):
        """palavras: lista de listas de runs. Junta runs normais (com espacos) num so segmento."""
        plano = ""
        segs = []  # (estilo, texto, tag, inicio_no_plano)
        for i, runs in enumerate(palavras):
            if i:
                segs.append(("n", " ", None, len(plano)))
                plano += " "
            for estilo, t, tag in runs:
                segs.append((estilo, t, tag, len(plano)))
                plano += t
        cx = x
        buf, buf_x = "", cx
        registros = []
        for estilo, t, tag, ini in segs:
            if tag is not None:
                registros.append((tag, t, ini))
            if estilo == "n":
                if not buf:
                    buf_x = cx
                buf += t
                cx += comprimento(t, fonte, tam)
            else:
                if buf:
                    self._inserir(buf_x, y, buf, fonte, tam)
                    buf = ""
                self._inserir(cx, y - SUP_SUBIDA, t, fonte, SUP_TAM)
                cx += comprimento(t, fonte, SUP_TAM)
        if buf:
            self._inserir(buf_x, y, buf, fonte, tam)
        self.linhas.append((plano, fonte, tam))
        for tag, t, ini in registros:
            esq = plano[:ini]
            if len(esq) < CONTEXTO:
                raise ValueError(f"contexto curto para {t!r} na linha {plano!r}")
            self.marcas.append({"tag": tag, "impressa": t, "pagina": self.numero,
                                "contexto_esq": esq[-CONTEXTO:],
                                "contexto_dir": plano[ini + len(t):ini + len(t) + CONTEXTO],
                                "linha": plano})
        return plano

    def paragrafo(self, markup, fonte=CORPO[0], tam=CORPO[1], entrelinha=CORPO[2], x0=MARGEM,
                  largura=LARGURA, recuo=18.0, centro=False, antes=0.0, depois=4.0, y=None):
        if y is not None:
            self.y = y
        self.y += antes
        planos = []
        for k, segmento in enumerate(markup.split("\n")):
            palavras = [_runs_de_palavra(w) for w in segmento.split(" ") if w]
            larg = [sum(comprimento(t, fonte, SUP_TAM if e == "s" else tam) for e, t, _ in p) for p in palavras]
            esp = comprimento(" ", fonte, tam)
            linha, acum = [], 0.0
            primeira = k == 0
            for p, lw in zip(palavras, larg):
                disp = largura - (recuo if primeira and not planos else 0.0)
                novo = lw if not linha else acum + esp + lw
                if linha and novo > disp:
                    planos.append(self._emitir(linha, fonte, tam, entrelinha, x0, largura,
                                               recuo if not planos else 0.0, centro))
                    linha, acum = [p], lw
                else:
                    linha.append(p)
                    acum = novo
            if linha:
                planos.append(self._emitir(linha, fonte, tam, entrelinha, x0, largura,
                                           recuo if not planos else 0.0, centro))
        self.y += depois
        return planos

    def _emitir(self, palavras, fonte, tam, entrelinha, x0, largura, recuo, centro):
        self.y += entrelinha
        if self.y > self.base_corpo:
            raise ValueError(f"corpo excede a area na pagina {self.numero}")
        if centro:
            lw = sum(sum(comprimento(t, fonte, SUP_TAM if e == "s" else tam) for e, t, _ in p) for p in palavras)
            lw += comprimento(" ", fonte, tam) * (len(palavras) - 1)
            x = x0 + (largura - lw) / 2
        else:
            x = x0 + recuo
        return self._render_linha(x, self.y, palavras, fonte, tam)

    def titulo(self, texto, tam=15.0, antes=0.0, depois=10.0):
        self.y += antes + tam + 4
        self.texto(MARGEM, self.y, texto, "hebo", tam)
        self.y += depois
        return texto

    # -- notas de rodape ----------------------------------------------------------------------------------
    def notas_rodape(self, notas, separador=True, x0=MARGEM, largura=LARGURA, base=BASE_NOTAS):
        """notas: lista de dicts {marca, texto (pode conter \\n\\n para paragrafos), continuacao: bool}.
        Coloca as notas ancoradas na base; devolve a lista de notas com linhas e inicio exato."""
        fonte, tam, ent = NOTA
        blocos = []  # (nota, [(texto, recuo)])
        for nota in notas:
            linhas = []
            for j, par in enumerate(nota["texto"].split("\n\n")):
                prefixo = (nota["marca"] + " ") if (j == 0 and not nota.get("continuacao")) else ""
                recuo_pri = 10.0 if j > 0 else 0.0
                atual, primeira = "", True
                for w in (prefixo + par).split(" "):
                    cand = w if not atual else atual + " " + w
                    disp = largura - (recuo_pri if primeira else 0.0)
                    if atual and comprimento(cand, fonte, tam) > disp:
                        linhas.append((atual, recuo_pri if primeira else 0.0))
                        atual, primeira = w, False
                    else:
                        atual = cand
                if atual:
                    linhas.append((atual, recuo_pri if primeira else 0.0))
            blocos.append((nota, linhas))
        total = sum(len(l) for _, l in blocos)
        y = base - (total - 1) * ent
        topo = y - ent
        if separador:
            self.p.draw_line((x0, topo), (x0 + 140, topo), width=0.5)
        self.base_corpo = topo - 8
        if self.y > self.base_corpo:
            raise ValueError(f"notas sobrepoem o corpo na pagina {self.numero}")
        saida = []
        for nota, linhas in blocos:
            primeira_y = y
            for texto, recuo in linhas:
                self.texto(x0 + recuo, y, texto, fonte, tam)
                y += ent
            primeira = linhas[0][0]
            inicio = primeira[len(nota["marca"]) + 1:] if not nota.get("continuacao") else primeira
            reg = {"pagina": self.numero, "marca_impressa": None if nota.get("continuacao") else nota["marca"],
                   "inicio": inicio[:40], "linhas": [t for t, _ in linhas], "y": primeira_y}
            self.notas.append(reg)
            saida.append(reg)
        return saida

    # -- busca nos registros ------------------------------------------------------------------------------
    def marca(self, tag, impressa, ocorrencia=1):
        achadas = [m for m in self.marcas if m["tag"] == tag and m["impressa"] == impressa]
        return achadas[ocorrencia - 1]


class Documento:
    def __init__(self, nome):
        self.nome = nome
        self.pdf = fitz.open()
        self.usa_fonte_u = False

    def pagina(self, **kw) -> Pagina:
        return Pagina(self, **kw)

    def bytes(self):
        if self.usa_fonte_u:
            self.pdf.subset_fonts()
        self.pdf.set_metadata({"title": self.nome, "author": "", "subject": "Traslado 3.0.0, Camada A",
                               "keywords": "", "creator": PRODUTOR, "producer": PRODUTOR,
                               "creationDate": DATA_FIXA, "modDate": DATA_FIXA})
        return self.pdf.tobytes(garbage=4, deflate=True, no_new_id=True)


# ---------------------------------------------------------------------------------------------------------
# Itens de gabarito
# ---------------------------------------------------------------------------------------------------------
class Gabarito:
    def __init__(self, nome, casos, instancia, descricao, gate=None):
        self.nome = nome
        self.dados = {"formato": FORMATO_GABARITO, "fixture": nome, "arquivo": nome + ".pdf", "casos": casos,
                      "instancia": instancia, "paginas": None, "texto": LICENCA_SINTETICA,
                      "camada_de_texto": True, "descricao": descricao,
                      "gate": gate or "100% no caminho padrao da 3.0.0 (pre-registro 12.1.5)", "itens": []}
        self._n = {}

    def item(self, tipo, prefixo, gate=True, **campos):
        self._n[prefixo] = self._n.get(prefixo, 0) + 1
        iid = f"{self.nome}:{prefixo}{self._n[prefixo]}"
        d = {"id": iid, "tipo": tipo, "gate": gate}
        d.update(_aparar(campos))
        regra = d.get("regra", "")
        d["regra"] = (regra + ("" if not regra or regra.endswith(".") else ".") + COMPARACAO).strip()
        self.dados["itens"].append(d)
        return iid


COMPARACAO = " Cadeias exatas comparadas com brancos colapsados e aparados nas bordas."


def _aparar(v):
    """Apara brancos nas bordas de toda cadeia do gabarito (recursivo)."""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, list):
        return [_aparar(x) for x in v]
    if isinstance(v, dict):
        return {k: _aparar(x) for k, x in v.items()}
    return v


def chamada(m, form="digits", presentation="superscript", number="auto"):
    if number == "auto":
        number = int(m["impressa"]) if m["impressa"].isdigit() else None
    return {"pagina": m["pagina"], "impressa": m["impressa"], "contexto_esq": m["contexto_esq"],
            "mark": {"printed": m["impressa"], "form": form, "presentation": presentation, "number": number}}


def nota_ref(n):
    return {"pagina": n["pagina"], "marca_impressa": n["marca_impressa"], "inicio": n["inicio"]}


def ligar(g, m, n, estados=("confirmed",), prefixo="L", gate=True, **mk):
    return g.item("ligacao", prefixo, gate=gate, chamada=chamada(m, **mk), nota=nota_ref(n),
                  estados_aceitos=list(estados),
                  regra="uma relacao footnote_link de from_anchor (ancora footnote_call cujo texto e a chamada, "
                        "precedida do contexto_esq na pagina) para a nota cujo texto, sem a marca, comeca por inicio")


def proibir_ligacao(g, m, n, motivo, **mk):
    return g.item("ligacao_proibida", "X", chamada=chamada(m, **mk), nota=nota_ref(n), motivo=motivo)


LIVRE = object()  # campo nao restrito pelo gabarito: a chave fica ausente


def rotulo(g, pagina, declared, observed, state_aceitos=None, state_proibidos=None, divergence=None, gate=True):
    campos = {"pagina": pagina}
    if declared is not LIVRE:
        campos["declared"] = declared
    if observed is not LIVRE:
        campos["observed"] = observed
    if state_aceitos is not None:
        campos["state_aceitos"] = state_aceitos
    if state_proibidos is not None:
        campos["state_proibidos"] = state_proibidos
    if divergence is not None:
        campos["divergence"] = divergence
    return g.item("rotulo_pagina", "P", gate=gate, **campos)


# ---------------------------------------------------------------------------------------------------------
# Textos sinteticos
# ---------------------------------------------------------------------------------------------------------
LOREM = [
    "A companhia aberta deve manter registro atualizado de seus valores mobiliários e divulgar ao mercado, "
    "em linguagem clara e objetiva, as informações que possam influir na decisão dos investidores.",
    "O conselho de administração delibera sobre a orientação geral dos negócios, elege os diretores e "
    "fiscaliza a gestão, podendo examinar livros e papéis da companhia a qualquer tempo.",
    "Os administradores respondem pelos prejuízos que causarem quando procederem com culpa ou dolo, "
    "ainda que dentro de suas atribuições, ou com violação da lei ou do estatuto.",
    "A assembleia geral, convocada e instalada de acordo com a lei e o estatuto, tem poderes para "
    "decidir todos os negócios relativos ao objeto da companhia e tomar as resoluções que julgar convenientes.",
    "O acordo de acionistas sobre compra e venda de ações, preferência para adquiri-las ou exercício do "
    "direito de voto deve ser observado pela companhia quando arquivado na sua sede.",
    "O estatuto pode criar reserva de capital, fixando-lhe a finalidade, os critérios de cálculo e o limite "
    "máximo, sem prejuízo das reservas que a lei impõe à companhia.",
    "A incorporação é a operação pela qual uma ou mais sociedades são absorvidas por outra, que lhes sucede "
    "em todos os direitos e obrigações, segundo protocolo aprovado pelas assembleias.",
    "O parecer do conselho fiscal deve ser fundamentado e acompanhar a proposta da administração, "
    "ficando à disposição dos acionistas na sede da companhia antes da assembleia.",
]


def corpo_padrao(pg, k=0, n=3):
    for i in range(n):
        pg.paragrafo(LOREM[(k + i) % len(LOREM)])


# ---------------------------------------------------------------------------------------------------------
# Fixtures da secao 6 (C1-C10)
# ---------------------------------------------------------------------------------------------------------
def f_c01():
    nome = "c01-duas-colunas"
    d = Documento(nome)
    g = Gabarito(nome, ["C1"], "unica", "Pagina em duas colunas com tres paragrafos em cada; titulo a toda largura.",
                 gate="relatorio e limite declarado no classic (pre-registro 13.1); gate de 100% do pymupdf2 opt-in")
    pg = d.pagina()
    pg.titulo("Da Ordem de Leitura em Duas Colunas")
    col = (LARGURA - 24) / 2
    y0 = pg.y
    esquerda = ["Coluna esquerda, primeiro parágrafo: " + LOREM[0],
                "Coluna esquerda, segundo parágrafo: " + LOREM[1],
                "Coluna esquerda, terceiro parágrafo: " + LOREM[2]]
    direita = ["Coluna direita, primeiro parágrafo: " + LOREM[3],
               "Coluna direita, segundo parágrafo: " + LOREM[4],
               "Coluna direita, terceiro parágrafo: " + LOREM[5]]
    for t in esquerda:
        pg.paragrafo(t, x0=MARGEM, largura=col)
    pg.y = y0
    for t in direita:
        pg.paragrafo(t, x0=MARGEM + col + 24, largura=col)
    g.item("ordem", "O", pagina=1, sequencia=[t[:38] for t in esquerda + direita],
           regra="no document.md, a primeira ocorrencia de cada trecho aparece nesta ordem (sem intercalacao "
                 "de linhas da coluna direita entre as da esquerda)")
    g.dados["paginas"] = 1
    return d, g


def f_c02():
    nome = "c02-nota-continua-nao-fundida"
    d = Documento(nome)
    g = Gabarito(nome, ["C2"], "unica",
                 "Nota 1 comeca no rodape da pagina 1 e continua, sem numero, no rodape da pagina 2, que nao tem nota "
                 "propria; o corpo da pagina 2 termina acima do separador.")
    p1 = d.pagina()
    p1.titulo("Da Responsabilidade dos Administradores")
    p1.paragrafo("O dever de diligência impõe ao administrador o cuidado que todo homem ativo e probo costuma "
                 "empregar na administração dos seus próprios negócios{^1}, critério que a doutrina examina à luz "
                 "das circunstâncias concretas.")
    corpo_padrao(p1, 2, 2)
    n1 = p1.notas_rodape([{"marca": "1", "texto": "Sobre o padrão de conduta do administrador, a literatura distingue "
                           "o dever de diligência do dever de lealdade, aquele voltado à qualidade da decisão e este "
                           "à ausência de conflito, e ambos se aferem no momento em que a decisão foi tomada, segundo "
                           "as informações então disponíveis e o procedimento"}])[0]
    p1.folio("1")
    p2 = d.pagina()
    p2.paragrafo("A regra da decisão negocial protege o administrador que decide informado, de boa-fé e sem "
                 "interesse pessoal na matéria, ainda que o resultado se mostre desfavorável.")
    corpo_padrao(p2, 4, 2)
    ultima_corpo = p2.linhas[-1][0]
    c2 = p2.notas_rodape([{"marca": "", "continuacao": True,
                           "texto": "adotado pelo órgão competente, sem que o resultado posterior altere o juízo sobre "
                                    "a regularidade da conduta."}])[0]
    p2.folio("2")
    m = p1.marca("sup", "1")
    ligar(g, m, n1)
    g.item("papel", "R", pagina=2, texto=c2["inicio"], roles_proibidos=["body", "heading", "list_item"],
           regra="o bloco que contem a continuacao nao e corpo; nenhum bloco body contem este trecho")
    g.item("nao_fundido", "F", pagina=2, texto=c2["inicio"], corpo_vizinho=ultima_corpo[-30:],
           regra="no document.md, o trecho da continuacao nao aparece no mesmo paragrafo que o corpo da pagina 2")
    g.dados["paginas"] = 2
    return d, g


def f_c03():
    nome = "c03-romano-arabico"
    d = Documento(nome)
    g = Gabarito(nome, ["C3"], "unica",
                 "Seis paginas: folios i, ii, iii (pre-textuais) e 1, 2, 3; /PageLabels declara r1 na folha 1 e D1 na "
                 "folha 4, coincidente com o folio visivel.")
    folios = ["i", "ii", "iii", "1", "2", "3"]
    for k, f in enumerate(folios):
        pg = d.pagina()
        if k == 0:
            pg.titulo("Apresentação")
        elif k == 3:
            pg.titulo("Capítulo I - Disposições Gerais")
        corpo_padrao(pg, k, 3)
        pg.folio(f)
    d.pdf.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
                           {"startpage": 3, "prefix": "", "style": "D", "firstpagenum": 1}])
    for k, f in enumerate(folios):
        rotulo(g, k + 1, f, f, state_aceitos=["confirmed"])
    g.item("sem_deslocamento", "S", regra="nenhuma pagina emite declared, observed ou inferred diferente do folio "
                                          "construido; a folha 4 e '1'", folios=folios)
    g.dados["paginas"] = 6
    return d, g


def f_c04():
    nome = "c04-cabecalho-igual-titulo"
    d = Documento(nome)
    g = Gabarito(nome, ["C4"], "unica",
                 "Titulo de capitulo 'Da Sociedade Anônima' na folha 1 (Helvetica-Bold 15); nas folhas 2 e 3 o mesmo "
                 "texto como cabecalho corrido (Helvetica 8, topo).")
    t = "Da Sociedade Anônima"
    p1 = d.pagina()
    p1.titulo(t)
    corpo_padrao(p1, 0, 4)
    p1.folio("1")
    for k in (2, 3):
        pg = d.pagina()
        pg.cabecalho(t)
        corpo_padrao(pg, k + 2, 4)
        pg.folio(str(k))
    g.item("papel", "R", pagina=1, texto=t, role="heading")
    for k in (2, 3):
        g.item("papel", "R", pagina=k, texto=t, roles_proibidos=["heading"],
               regra="o cabecalho corrido nao e titulo")
    g.item("titulos_md", "T", texto=t, contagem=1,
           regra="no document.md, exatamente uma linha de titulo Markdown (iniciada por '#') contem o texto")
    g.dados["paginas"] = 3
    return d, g


def f_c05():
    nome = "c05-tabela-sem-borda-mesclada"
    d = Documento(nome)
    g = Gabarito(nome, ["C5"], "unica",
                 "Tabela juridica sem borda (sem nenhum traco), com 'Prazo' mesclada sobre 'Início' e 'Término' e "
                 "'Ato' e 'Consequência' mescladas na vertical (duas linhas de cabecalho).")
    pg = d.pagina()
    pg.titulo("Quadro de Prazos Societários")
    pg.paragrafo("O quadro abaixo resume, de forma sintética, prazos de atos societários usados nesta fixture.")
    xs = [MARGEM, MARGEM + 150, MARGEM + 245, MARGEM + 340]
    larg = [150, 95, 95, 111]
    y = pg.y + 24
    f, t = "helv", 9.0
    # cabecalho: 'Ato' e 'Consequência' ocupam duas linhas (centradas verticalmente); 'Prazo' ocupa duas colunas
    pg.texto(xs[0], y + 6, "Ato", "hebo", t)
    pg.centrado(y, "Prazo", "hebo", t, x0=xs[1], x1=xs[2] + larg[2])
    pg.texto(xs[3], y + 6, "Consequência", "hebo", t)
    y += 13
    pg.texto(xs[1], y, "Início", "hebo", t)
    pg.texto(xs[2], y, "Término", "hebo", t)
    linhas = [("Convocação da assembleia", "publicação", "8 dias", "nulidade"),
              ("Exercício de preferência", "aviso", "30 dias", "decadência"),
              ("Pagamento de dividendo", "declaração", "60 dias", "mora"),
              ("Arquivamento da ata", "assembleia", "30 dias", "ineficácia")]
    for li in linhas:
        y += 15
        for x, c in zip(xs, li):
            pg.texto(x, y, c, f, t)
    pg.y = y + 10
    pg.paragrafo("Encerrado o quadro, o texto segue em parágrafo comum, fora da tabela.")
    celulas = ["Ato", "Prazo", "Consequência", "Início", "Término"] + [c for li in linhas for c in li]
    g.item("texto_presente", "C", pagina=1, textos=celulas,
           regra="cada celula aparece no document.md (dentro da tabela renderizada ou como texto); nenhuma se perde")
    g.item("celula_mesclada", "M", pagina=1, texto="Prazo", abrange=["Início", "Término"],
           regra="se houver bloco role table, uma celula de cabecalho contem 'Prazo'; a celula mesclada nao e "
                 "descartada")
    g.dados["paginas"] = 1
    return d, g


def f_c06():
    nome = "c06-pagina-em-branco"
    d = Documento(nome)
    g = Gabarito(nome, ["C6"], "unica", "Tres folhas; a folha 2 nao tem conteudo nenhum (fluxo vazio).")
    p1 = d.pagina()
    corpo_padrao(p1, 0, 3)
    d.pagina()
    p3 = d.pagina()
    corpo_padrao(p3, 3, 3)
    g.item("paginas", "N", paginas=3, regra="pages[] tem 3 entradas, index 1, 2 e 3")
    g.item("pagina_vazia", "V", pagina=2, regra="a pagina 2 existe e tem zero blocos")
    g.item("texto_presente", "C", pagina=3, textos=[LOREM[3][:40]])
    g.dados["paginas"] = 3
    return d, g


def f_c07():
    nome = "c07-hifen-composto"
    d = Documento(nome)
    g = Gabarito(nome, ["C7"], "unica",
                 "Linhas que terminam em hifen de palavra composta (sócio-|gerente, guarda-|chuva, "
                 "ex-|administrador, médico-|hospitalar) e, para contraste, em hifenizacao silabica (socie-|dade).")
    pg = d.pagina()
    pg.titulo("Do Hífen em Fim de Linha")
    pg.paragrafo("Na sociedade limitada antiga, a figura do sócio-\ngerente concentrava a representação e a gestão, "
                 "e o contrato social podia prever a guarda-\nchuva de poderes conferida a ele, inclusive para "
                 "alienar bens do ativo, sem prejuízo da responsabilidade do ex-\nadministrador pelos atos "
                 "praticados no período de sua gestão, quando presente o elemento culposo.")
    pg.paragrafo("No setor médico-\nhospitalar, a regra se aplica do mesmo modo, e a responsabilidade da socie-\n"
                 "dade perante terceiros não se confunde com a dos seus administradores.")
    for w, ruins in [("sócio-gerente", ["sóciogerente", "sócio- gerente", "sócio gerente"]),
                     ("guarda-chuva", ["guardachuva", "guarda- chuva", "guarda chuva"]),
                     ("ex-administrador", ["exadministrador", "ex- administrador", "ex administrador"]),
                     ("médico-hospitalar", ["médicohospitalar", "médico- hospitalar", "médico hospitalar"])]:
        g.item("palavra_integra", "W", texto=w, proibidas=ruins,
               regra="no document.md a palavra composta aparece com o hifen; nenhuma forma proibida aparece")
    g.item("palavra_integra", "W", gate=False, texto="sociedade perante", proibidas=["socie-dade", "socie- dade"],
           regra="diagnostico: hifenizacao silabica em fim de linha une-se sem hifen (C20 e o gate desta juncao)")
    g.dados["paginas"] = 1
    return d, g


# -- raster -----------------------------------------------------------------------------------------------
def _raster(pagina_vetorial: fitz.Page, semente: int, dpi=150, angulo_max=1.2, ruido=6, desfoque=0.6,
            qualidade=40):
    pix = pagina_vetorial.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    rng = random.Random(semente)
    ang = rng.uniform(-angulo_max, angulo_max)
    img = img.rotate(round(ang, 3), resample=Image.BICUBIC, fillcolor=255)
    ruidob = Image.frombytes("L", img.size, rng.randbytes(img.size[0] * img.size[1]))
    preto = ruidob.point(lambda v: 255 if v < ruido else 0)
    branco = ruidob.point(lambda v: 255 if v > 255 - ruido else 0)
    img = Image.composite(Image.new("L", img.size, 0), img, preto)
    img = Image.composite(Image.new("L", img.size, 255), img, branco)
    img = img.filter(ImageFilter.GaussianBlur(desfoque))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=qualidade, optimize=False, progressive=False)
    return buf.getvalue(), {"dpi": dpi, "angulo_graus": round(ang, 3), "sal_pimenta_limiar": ruido,
                            "desfoque_gaussiano": desfoque, "jpeg_qualidade": qualidade, "semente": semente}


def _pagina_imagem(d: Documento, jpeg: bytes):
    pg = d.pdf.new_page(width=W, height=H)
    pg.insert_image(pg.rect, stream=jpeg)
    return pg


def f_c08():
    nome = "c08-scan-degradado"
    d = Documento(nome)
    g = Gabarito(nome, ["C8"], "unica",
                 "Tres folhas-imagem (JPEG em tons de cinza, 150 dpi), sem camada de texto: texto renderizado e "
                 "degradado de forma controlada (inclinacao, sal e pimenta, desfoque, compressao), com semente fixa; "
                 "folios 1, 2 e 3.", gate="100% no fallback de OCR (pre-registro 12.1.5): pagina nao se perde")
    g.dados["camada_de_texto"] = False
    rasc = Documento("rascunho")
    degr = []
    textos = []
    for k in range(3):
        pv = rasc.pagina()
        if k == 0:
            pv.titulo("Ata Sintética de Reunião")
        corpo_padrao(pv, k * 2, 4)
        pv.folio(str(k + 1))
        textos.append([l for l, _, _ in pv.linhas])
        jpeg, par = _raster(pv.p, semente=8000 + k)
        degr.append(par)
        _pagina_imagem(d, jpeg)
    g.item("paginas", "N", paginas=3, regra="pages[] tem 3 entradas; nenhuma folha desaparece")
    for k in range(3):
        g.item("pagina_escaneada", "E", pagina=k + 1, degradacao=degr[k],
               regra="route 'ocr' ou quality_signals.page_image.in_source true; ao menos um bloco de texto")
        rotulo(g, k + 1, None, LIVRE, state_proibidos=["confirmed"])
        g.item("texto_renderizado", "T", gate=False, pagina=k + 1, linhas=textos[k],
               regra="diagnostico (CER): texto que foi rasterizado nesta folha")
    g.dados["paginas"] = 3
    return d, g


def f_c09():
    nome = "c09-layout-patologico"
    d = Documento(nome)
    g = Gabarito(nome, ["C9"], "unica",
                 "Folha 1 normal; folha 2 com 24.000 segmentos vetoriais curtos (hachura pseudoaleatoria, semente 9) "
                 "sobre o texto e um retangulo de recorte, para forcar falha ou abstencao do motor de layout; o PDF "
                 "e valido e o texto continua extraivel.",
                 gate="gate do pymupdf2 opt-in (pre-registro 12.1.5); no classic, so a conversao sem perda")
    p1 = d.pagina()
    p1.titulo("Página Normal")
    corpo_padrao(p1, 0, 3)
    p2 = d.pagina()
    p2.titulo("Página com Vetores Patológicos")
    corpo_padrao(p2, 3, 4)
    rng = random.Random(9)
    sh = p2.p.new_shape()
    for _ in range(24000):
        x = rng.uniform(40, W - 40)
        y = rng.uniform(60, H - 60)
        sh.draw_line((x, y), (x + rng.uniform(-3, 3), y + rng.uniform(-3, 3)))
    sh.finish(width=0.1, color=(0.6, 0.6, 0.6))
    sh.commit(overlay=False)
    g.item("conversao", "K", status_aceitos=["complete", "partial"], paginas=2,
           regra="a conversao termina com artefato v2 valido e 2 paginas; se o layout falhar ou se abstiver, ha "
                 "aviso e quality_signals.fallback_reason nao nulo na folha 2, e o texto sai pelo fallback")
    g.item("texto_presente", "C", pagina=1, textos=[LOREM[0][:40]])
    g.item("texto_presente", "C", pagina=2, textos=[LOREM[3][:40], LOREM[4][:40]])
    g.dados["paginas"] = 2
    return d, g


def f_c10():
    nome = "c10-sem-folio"
    d = Documento(nome)
    g = Gabarito(nome, ["C10"], "unica",
                 "Quatro folhas de corpo, sem folio visivel e sem /PageLabels; numeros so dentro do texto.")
    for k in range(4):
        pg = d.pagina()
        pg.paragrafo(f"Conforme o art. {k + 3} do estatuto sintético, a matéria é deliberada em {k + 2} turnos.")
        corpo_padrao(pg, k, 3)
    for k in range(4):
        rotulo(g, k + 1, None, None, state_proibidos=["confirmed"])
    g.item("sem_confirmed", "Z", regra="nenhuma pagina com labels.state 'confirmed'")
    g.dados["paginas"] = 4
    return d, g


# ---------------------------------------------------------------------------------------------------------
# Fixtures do 11.1 (C11-C26)
# ---------------------------------------------------------------------------------------------------------
def f_c11():
    nome = "c11-reinicio-por-pagina"
    d = Documento(nome)
    g = Gabarito(nome, ["C11"], "unica", "Duas folhas; em cada uma, chamadas 1 e 2 e notas 1 e 2 (numeracao "
                                          "reiniciada por pagina).")
    ms, ns = [], []
    textos = [("Da convocação", "O edital de convocação indicará local, data e hora da assembleia{^1}, bem como "
               "a ordem do dia, que não pode conter rubrica genérica{^2} sob pena de invalidade.",
               ["Edital publicado por três vezes, no mínimo, em jornal de grande circulação.",
                "Assuntos gerais não admitem deliberação sobre matéria não anunciada."]),
              ("Da instalação", "A assembleia instala-se em primeira convocação com acionistas que representem, no mínimo, um "
               "quarto do capital votante{^1}; em segunda convocação, instala-se com qualquer número{^2} de presentes.",
               ["Quórum de instalação verificado pelo livro de presença dos acionistas.",
                "Na segunda convocação, a antecedência do edital é reduzida."])]
    for k, (tit, corpo, notas) in enumerate(textos):
        pg = d.pagina()
        pg.titulo(tit)
        pg.paragrafo(corpo)
        corpo_padrao(pg, k + 1, 2)
        nn = pg.notas_rodape([{"marca": "1", "texto": notas[0]}, {"marca": "2", "texto": notas[1]}])
        pg.folio(str(k + 1))
        ms.append([pg.marca("sup", "1"), pg.marca("sup", "2")])
        ns.append(nn)
    for k in range(2):
        for j in range(2):
            ligar(g, ms[k][j], ns[k][j])
            proibir_ligacao(g, ms[k][j], ns[1 - k][j], "nota de mesmo numero em outra pagina")
    g.dados["paginas"] = 2
    return d, g


def f_c12():
    nome = "c12-mesma-marca-notas-distintas"
    d = Documento(nome)
    g = Gabarito(nome, ["C12"], "unica", "Duas folhas, cada uma com uma chamada '*' e uma nota '*' de textos "
                                          "distintos.")
    dados = [("A ata será lavrada em forma de sumário{^*} dos fatos ocorridos, inclusive dissidências e protestos.",
              "Forma sumária admitida quando autorizada pela assembleia."),
             ("O boletim de subscrição conterá a qualificação do subscritor{^*} e o número de ações subscritas.",
              "Qualificação completa, com documento de identidade e domicílio.")]
    ms, ns = [], []
    for k, (corpo, nota) in enumerate(dados):
        pg = d.pagina()
        pg.paragrafo(corpo)
        corpo_padrao(pg, k + 2, 3)
        ns.append(pg.notas_rodape([{"marca": "*", "texto": nota}])[0])
        ms.append(pg.marca("sup", "*"))
        pg.folio(str(k + 1))
    for k in range(2):
        ligar(g, ms[k], ns[k], form="asterisk", number=None)
        proibir_ligacao(g, ms[k], ns[1 - k], "mesma marca em nota de outra pagina", form="asterisk", number=None)
    g.dados["paginas"] = 2
    return d, g


def f_c13():
    nome = "c13-notas-por-capitulo"
    d = Documento(nome)
    g = Gabarito(nome, ["C13"], "unica",
                 "Quatro folhas, dois capitulos. Notas de fim de capitulo: o capitulo I (folhas 1-2) tem chamadas 1, 2 "
                 "e 3 e as notas no fim da folha 2, sob o titulo 'Notas do Capítulo I'; o capitulo II (folhas 3-4) "
                 "reinicia em 1 e 2, com as notas no fim da folha 4.")
    p1 = d.pagina()
    p1.titulo("Capítulo I - Da Constituição")
    p1.paragrafo("A constituição da companhia depende da subscrição de todas as ações{^1} em que se divide o capital "
                 "social fixado no estatuto, por pelo menos duas pessoas.")
    p1.paragrafo("Exige-se ainda a realização, como entrada, de parte do preço de emissão{^2} das ações subscritas "
                 "em dinheiro, depositada em estabelecimento autorizado.")
    corpo_padrao(p1, 1, 2)
    p1.folio("1")
    p2 = d.pagina()
    p2.paragrafo("Cumpridas as formalidades, os primeiros administradores promoverão o arquivamento{^3} dos atos "
                 "constitutivos no registro do comércio.")
    corpo_padrao(p2, 3, 1)
    p2.titulo("Notas do Capítulo I", tam=11.0, antes=6.0, depois=0.0)
    n_i = []
    for mk, t in [("1", "Subscrição integral do capital, requisito preliminar da constituição."),
                  ("2", "Entrada mínima de um décimo do preço de emissão, em dinheiro."),
                  ("3", "Arquivamento com a publicação dos atos e certidões exigidos.")]:
        pg_linhas = p2.paragrafo(f"{mk} {t}", fonte=NOTA[0], tam=NOTA[1], entrelinha=NOTA[2], recuo=0.0, depois=2)
        n_i.append({"pagina": 2, "marca_impressa": mk, "inicio": t[:40]})
    p2.folio("2")
    p3 = d.pagina()
    p3.titulo("Capítulo II - Do Capital Social")
    p3.paragrafo("O capital social será expresso em moeda nacional{^1} e corrigido anualmente quando a lei o "
                 "determinar, nos termos do estatuto.")
    corpo_padrao(p3, 5, 2)
    p3.folio("3")
    p4 = d.pagina()
    p4.paragrafo("O aumento de capital pode resultar da capitalização de lucros{^2} ou de reservas, com ou sem "
                 "modificação do número de ações.")
    corpo_padrao(p4, 6, 1)
    p4.titulo("Notas do Capítulo II", tam=11.0, antes=6.0, depois=0.0)
    n_ii = []
    for mk, t in [("1", "Expressão monetária obrigatória do capital fixado no estatuto."),
                  ("2", "Capitalização deliberada pela assembleia geral ordinária.")]:
        p4.paragrafo(f"{mk} {t}", fonte=NOTA[0], tam=NOTA[1], entrelinha=NOTA[2], recuo=0.0, depois=2)
        n_ii.append({"pagina": 4, "marca_impressa": mk, "inicio": t[:40]})
    p4.folio("4")
    ci = [p1.marca("sup", "1"), p1.marca("sup", "2"), p2.marca("sup", "3")]
    cii = [p3.marca("sup", "1"), p4.marca("sup", "2")]
    for m, n in zip(ci, n_i):
        ligar(g, m, n)
    for m, n in zip(cii, n_ii):
        ligar(g, m, n)
    for j in range(2):
        proibir_ligacao(g, cii[j], n_i[j], "nota de mesmo numero do capitulo I")
        proibir_ligacao(g, ci[j], n_ii[j], "nota de mesmo numero do capitulo II")
    g.dados["paginas"] = 4
    return d, g


def f_c14():
    nome = "c14-asterisco-e-cruz"
    d = Documento(nome)
    g = Gabarito(nome, ["C14"], "unica", "Uma folha com chamada '*' e chamada '†' (Nimbus Roman embutida para o "
                                          "'†'), e as notas '*' e '†' no rodape.")
    pg = d.pagina()
    pg.titulo("Das Marcas Simbólicas")
    pg.paragrafo("O autor agradece aos revisores da primeira edição{^*} e registra que a segunda edição foi "
                 "atualizada até a reforma mais recente{^†}, sem alterar a numeração dos capítulos.")
    corpo_padrao(pg, 2, 2)
    ns = pg.notas_rodape([{"marca": "*", "texto": "Agradecimento aos revisores da edição sintética."},
                          {"marca": "†", "texto": "Atualização encerrada na data de fechamento desta edição."}])
    pg.folio("1")
    ligar(g, pg.marca("sup", "*"), ns[0], form="asterisk", number=None)
    ligar(g, pg.marca("sup", "†"), ns[1], form="dagger", number=None)
    proibir_ligacao(g, pg.marca("sup", "*"), ns[1], "marca diferente", form="asterisk", number=None)
    proibir_ligacao(g, pg.marca("sup", "†"), ns[0], "marca diferente", form="dagger", number=None)
    g.dados["paginas"] = 1
    return d, g


# C15: 1 positiva e 16 negativas (contagem documentada em LEIA-ME.md)
NEGATIVOS_C15 = [
    # (slug, item do pre-registro, trecho com marcacao, numero da nota tentadora, frase)
    ("art", "art.", "art.12", 12, "A matéria é regulada pelo {!art.12} da lei sintética e pela ementa do "
                                  "regulamento, que a completa."),
    ("arts", "arts.", "arts.12", 12, "Os requisitos constam dos {!arts.12} e 13 do estatuto e da prática "
                                     "consolidada no setor."),
    ("inc-iv", "inc. IV", "inc.~IV", 4, "A hipótese do {!inc.~IV} do artigo citado foi examinada pela "
                                        "doutrina em estudo recente."),
    ("paragrafo-1o", "§ 1º", "§~1º", 1, "O prazo previsto no {!§~1º} do artigo pode ser prorrogado pela "
                                        "assembleia uma única vez."),
    ("par", "par.", "par.12", 12, "O texto do {!par.12} da cláusula foi reproduzido na minuta enviada aos "
                                  "acionistas."),
    ("al", "al.", "al.12", 12, "A regra da {!al.12} do anexo vale para a companhia e suas controladas "
                               "diretas."),
    ("fls", "fls.", "fls.12", 12, "O documento juntado às {!fls.12} dos autos confirma a deliberação da "
                                  "diretoria."),
    ("cf", "cf.", "cf.12", 12, "A mesma solução aparece no parecer anterior ({!cf.12} do índice) e na "
                               "jurisprudência administrativa."),
    ("v", "v.", "v.12", 12, "A coleção dedica o {!v.12} ao tema e cita a orientação da autarquia sobre a "
                            "matéria."),
    ("vol", "vol.", "vol.12", 12, "O {!vol.12} da revista reúne os estudos sobre governança das "
                                  "companhias abertas."),
    ("p", "p.", "p.12", 12, "O argumento está exposto na {!p.12} do memorial e retomado na réplica da "
                            "companhia."),
    ("pp", "pp.", "pp.12", 12, "O relatório analisa o caso nas {!pp.12}-15 e conclui pela regularidade "
                               "da operação."),
    ("n", "n.", "n.12", 12, "A Instrução sintética {!n.12} disciplina o registro e a divulgação das "
                            "informações periódicas."),
    ("ordinal-masc", "ordinais 1º/2ª (1º)", "1º", 1, "Na data marcada, o {!1º} acionista inscrito assinou o "
                                                     "livro e a ata foi lavrada em seguida."),
    ("ordinal-fem", "ordinais 1º/2ª (2ª)", "2ª", 2, "A matéria só foi aprovada na {!2ª} convocação, depois de "
                                                    "nova publicação do edital."),
    ("inc", "inc. IV (abreviatura com algarismo)", "inc.4", 4, "O {!inc.4} da cláusula sintética foi citado "
                                                               "pela comissão no relatório final."),
]


def f_c15_positiva():
    nome = "c15-positiva"
    d = Documento(nome)
    g = Gabarito(nome, ["C15"], "positiva", "Chamada achatada 'palavra.12' (mesmo corpo e linha de base) com a "
                                             "nota 12 achatada no rodape.")
    pg = d.pagina()
    pg.titulo("Da Chamada Achatada")
    pg.paragrafo("A interpretação adotada pelos tribunais segue a orientação majoritária.{=12} Em seguida, o "
                 "texto examina as objeções apresentadas em sentido contrário.")
    corpo_padrao(pg, 1, 2)
    n = pg.notas_rodape([{"marca": "12", "texto": "Orientação consolidada nos precedentes sintéticos desta fixture."}])[0]
    pg.folio("1")
    ligar(g, pg.marca("achatada", "12"), n, presentation="flattened")
    g.dados["paginas"] = 1
    return d, g


def _f_c15_neg(slug, item, trecho, numero, frase):
    nome = f"c15-neg-{slug}"
    d = Documento(nome)
    g = Gabarito(nome, ["C15"], f"negativo:{item}",
                 f"Negativo obrigatorio '{item}': o trecho '{trecho.replace('~', ' ')}' no corpo, em texto comum, "
                 f"com a nota {numero} presente no rodape e ligada a uma chamada achatada legitima.")
    if slug == "inc":
        g.dados["instancia"] = "suplementar:inc.4"
        g.dados["suplementar"] = True
        g.dados["descricao"] += (" Instancia suplementar, fora da contagem do pre-registro: o pre-registro diz 16; a "
                                 "lista enumera 15; a 16a e suplementar, registrada como discrepancia do texto.")
    pg = d.pagina()
    pg.titulo("Do Negativo Obrigatório")
    pg.paragrafo("Neste ponto do exame, " + frase[0].lower() + frase[1:] + " A mesma leitura foi acolhida pela doutrina.{=" + str(numero) + "} O texto prossegue "
                 "com o exame do caso concreto e das objeções levantadas.")
    corpo_padrao(pg, numero % len(LOREM), 2)
    n = pg.notas_rodape([{"marca": str(numero), "texto": "Nota tentadora de mesmo número que o negativo."}])[0]
    pg.folio("1")
    t = trecho.replace("~", " ")
    neg = pg.marca("negativo", t)
    g.item("ancora_proibida", "A", pagina=1, trecho=t, contexto_esq=neg["contexto_esq"],
           contexto_dir=neg["contexto_dir"], ocorrencia=1, negativo=item,
           regra="nenhuma ancora footnote_call localizada intersecta este trecho; nenhuma footnote_link parte dele")
    g.item("ligacao_proibida", "X", chamada={"pagina": 1, "trecho": t, "contexto_esq": neg["contexto_esq"]},
           nota=nota_ref(n), motivo="o negativo nao e chamada da nota de mesmo numero")
    ligar(g, pg.marca("achatada", str(numero)), n, presentation="flattened", prefixo="Laux",
          gate=True)
    if slug == "inc":
        for it in g.dados["itens"]:
            it["gate"] = False
        g.dados["gate"] = "diagnostico: instancia suplementar, fora da contagem do pre-registro (sem gate)"
    g.dados["paginas"] = 1
    return d, g


def f_c16():
    nome = "c16-chamada-repetida"
    d = Documento(nome)
    g = Gabarito(nome, ["C16"], "unica", "Uma folha; a chamada 1 aparece duas vezes para a mesma nota 1; a chamada 2 "
                                          "uma vez.")
    pg = d.pagina()
    pg.titulo("Da Chamada Repetida")
    pg.paragrafo("O direito de recesso cabe ao acionista dissidente{^1} da deliberação que aprovar a fusão, e o "
                 "reembolso será pago pelo valor patrimonial{^2} das ações, salvo regra diversa do estatuto.")
    pg.paragrafo("O mesmo regime, com as ressalvas da lei, vale para o dissidente{^1} da incorporação de ações "
                 "em outra companhia.")
    corpo_padrao(pg, 3, 2)
    ns = pg.notas_rodape([{"marca": "1", "texto": "Dissidente é quem votou contra, se absteve ou não compareceu."},
                          {"marca": "2", "texto": "Valor apurado no último balanço aprovado pela assembleia."}])
    pg.folio("1")
    ligar(g, pg.marca("sup", "1", 1), ns[0])
    ligar(g, pg.marca("sup", "1", 2), ns[0])
    ligar(g, pg.marca("sup", "2", 1), ns[1])
    g.item("cardinalidade", "Q", nota=nota_ref(ns[0]), footnote_links=2,
           regra="exatamente duas relacoes footnote_link com to_note igual a esta nota (n:1)")
    g.dados["paginas"] = 1
    return d, g


def f_c17():
    nome = "c17-nota-varios-paragrafos"
    d = Documento(nome)
    g = Gabarito(nome, ["C17"], "unica", "Nota 1 com dois paragrafos (o segundo com recuo e sem marca); nota 2 de "
                                          "um paragrafo.")
    pg = d.pagina()
    pg.titulo("Da Nota Longa")
    pg.paragrafo("A responsabilidade do acionista controlador por abuso de poder{^1} é tema clássico, e o chamado "
                 "conflito de interesses{^2} costuma ser examinado em conjunto com ela.")
    corpo_padrao(pg, 0, 2)
    ns = pg.notas_rodape([
        {"marca": "1", "texto": "O abuso de poder de controle se caracteriza pelo uso do poder para fim estranho ao "
                                "interesse da companhia, em prejuízo dos minoritários ou de terceiros.\n\n"
                                "Em segundo parágrafo, a nota registra que a reparação pode ser pedida por acionistas "
                                "que representem cinco por cento do capital social."},
        {"marca": "2", "texto": "O conflito se aprecia em cada deliberação, à vista do interesse em jogo."}])
    pg.folio("1")
    ligar(g, pg.marca("sup", "1"), ns[0])
    ligar(g, pg.marca("sup", "2"), ns[1])
    seg = "Em segundo parágrafo, a nota registra"
    g.item("nota", "N", pagina=1, marca_impressa="1", inicio=ns[0]["inicio"], contem=[seg], partes_min=1,
           regra="uma so nota em notes[] contem os dois paragrafos (uma ou mais partes); o segundo paragrafo nao e "
                 "nota propria nem corpo")
    g.item("papel", "R", pagina=1, texto=seg, roles_proibidos=["body", "heading", "list_item"])
    g.dados["paginas"] = 1
    return d, g


def f_c18():
    nome = "c18-nota-continua-sem-numero"
    d = Documento(nome)
    g = Gabarito(nome, ["C18"], "unica",
                 "Nota 1 comeca na folha 1 e continua no topo do rodape da folha 2, sem numero, acima da nota 2 "
                 "(propria da folha 2).")
    p1 = d.pagina()
    p1.titulo("Da Continuação de Nota")
    p1.paragrafo("A cisão parcial transfere parcela do patrimônio a uma ou mais sociedades{^1}, e a sucessão nas "
                 "obrigações segue o protocolo aprovado.")
    corpo_padrao(p1, 1, 2)
    n1 = p1.notas_rodape([{"marca": "1", "texto": "Na cisão parcial, a sociedade cindida subsiste, e as sociedades "
                           "que absorverem parcelas do seu patrimônio respondem solidariamente pelas obrigações "
                           "anteriores, nos termos do protocolo, salvo estipulação em contrário oponível aos "
                           "credores que não se opuserem no prazo"}])[0]
    p1.folio("1")
    p2 = d.pagina()
    p2.paragrafo("Os credores anteriores podem opor-se à operação{^2} no prazo legal, contado da publicação dos "
                 "atos, sem prejuízo das garantias já constituídas.")
    corpo_padrao(p2, 3, 2)
    ns2 = p2.notas_rodape([{"marca": "", "continuacao": True,
                            "texto": "de noventa dias, contado da publicação dos atos da cisão."},
                           {"marca": "2", "texto": "Oposição por notificação à companhia, com prova do crédito."}])
    p2.folio("2")
    cont, n2 = ns2
    ligar(g, p1.marca("sup", "1"), n1)
    ligar(g, p2.marca("sup", "2"), n2)
    g.item("continuacao_nota", "C", nota=nota_ref(n1), continuacao={"pagina": 2, "inicio": cont["inicio"]},
           aceitas=[{"forma": "A", "condicao": "o bloco da continuacao e parte (parts[1]) da nota 1, e existe "
                                                "relacao continuation confirmed entre a primeira parte e ele"},
                    {"forma": "B", "condicao": "o bloco da continuacao nao e parte da nota 1; existe relacao "
                                                "continuation candidate da primeira parte da nota 1 para ele"}],
           proibido=["continuacao em bloco body", "continuacao como parte da nota 2",
                     "continuacao como parte da nota 1 sem continuation confirmed"])
    proibir_ligacao(g, p2.marca("sup", "2"), {"pagina": 2, "marca_impressa": None, "inicio": cont["inicio"]},
                    "a continuacao sem numero nao e a nota 2")
    g.dados["paginas"] = 2
    return d, g


def f_c19():
    nome = "c19-nota-reclassificada-corpo"
    d = Documento(nome)
    g = Gabarito(nome, ["C19"], "unica",
                 "Folha sem nenhuma chamada; no pe, em corpo 8, tres itens numerados '1', '2', '3' com aparencia de "
                 "nota, sem separador. Nao ha chamada que os ligue: se reclassificados como corpo, mantem marca e "
                 "ordem.")
    pg = d.pagina()
    pg.titulo("Dos Considerandos")
    pg.paragrafo("A diretoria apresentou à assembleia as razões da proposta, resumidas nos itens numerados a "
                 "seguir, que integram a ata como parte do seu texto.")
    corpo_padrao(pg, 5, 1)
    itens = pg.notas_rodape([{"marca": "1", "texto": "Considerando a necessidade de reforçar o capital de giro."},
                             {"marca": "2", "texto": "Considerando a oportunidade de mercado verificada no período."},
                             {"marca": "3", "texto": "Considerando o parecer favorável do conselho fiscal."}],
                            separador=False)
    pg.folio("1")
    g.item("marca_e_ordem", "O", pagina=1, corpo_antes=pg.linhas[1][0][:30],
           itens=[{"marca": it["marca_impressa"], "texto": it["inicio"][:30]} for it in itens],
           regra="no document.md, cada marca ocorre antes do texto do seu item, separada dele so por brancos, "
                 "pontuacao ou marcacao (sem letra ou digito entre elas), qualquer que seja a forma de renderizacao "
                 "da marca; os itens aparecem nesta ordem, depois de corpo_antes")
    for it in itens:
        g.item("sem_ligacao", "S", nota=nota_ref(it), regra="nenhuma footnote_link aponta para este bloco: nao ha "
                                                            "chamada na pagina")
    g.dados["paginas"] = 1
    return d, g


def f_c20_paginas():
    nome = "c20-entre-paginas"
    d = Documento(nome)
    g = Gabarito(nome, ["C20"], "entre-paginas",
                 "Paragrafo que termina a folha 1 em 'administra-' e continua no topo da folha 2 com 'ção'; folios "
                 "1 e 2 entre os dois fragmentos.")
    p1 = d.pagina()
    corpo_padrao(p1, 0, 3)
    p1.paragrafo("O relatório anual deve descrever, com clareza, os negócios sociais e os principais fatos "
                 "administrativos do exercício, bem como os atos de gestão praticados pela administra-")
    p1.folio("1")
    p2 = d.pagina()
    p2.paragrafo("ção no período, inclusive as operações com partes relacionadas e os investimentos relevantes.",
                 recuo=0.0)
    corpo_padrao(p2, 3, 2)
    p2.folio("2")
    _juncao(g, "administração", "administra", "ção", 1, 2,
            "atos de gestão praticados pela administração no período")
    g.dados["paginas"] = 2
    return d, g


def f_c20_colunas():
    nome = "c20-entre-colunas"
    d = Documento(nome)
    g = Gabarito(nome, ["C20"], "entre-colunas",
                 "Folha em duas colunas; o paragrafo termina a coluna esquerda em 'socie-' e continua no topo da "
                 "coluna direita com 'dade'.")
    pg = d.pagina()
    pg.titulo("Da Junção entre Colunas")
    col = (LARGURA - 24) / 2
    y0 = pg.y
    pg.paragrafo(LOREM[0], x0=MARGEM, largura=col)
    pg.paragrafo(LOREM[1], x0=MARGEM, largura=col)
    pg.paragrafo("O protocolo da operação indicará o valor do patrimônio líquido e os critérios de avaliação, "
                 "com a relação de substituição das ações, e o patrimônio a ser vertido para a nova socie-",
                 x0=MARGEM, largura=col)
    pg.y = y0
    pg.paragrafo("dade anônima, que assumirá as obrigações transferidas na forma do protocolo.",
                 x0=MARGEM + col + 24, largura=col, recuo=0.0)
    pg.paragrafo(LOREM[4], x0=MARGEM + col + 24, largura=col)
    _juncao(g, "sociedade", "socie", "dade", 1, 1, "para a nova sociedade anônima, que assumirá")
    g.dados["paginas"] = 1
    return d, g


def _juncao(g, palavra, antes, depois, pag_a, pag_b, unido):
    g.item("juncao", "J", pagina_inicio=pag_a, pagina_fim=pag_b, antes=antes + "-", depois=depois,
           unido=unido, removido="-", fragmentos_min=2,
           regra="um bloco logico com dois ou mais fragments; o hifen de fim de linha esta em render_map.removed "
                 "(transform soft_hyphen_join) e o document.md contem 'unido' (espacos normalizados)")
    g.item("palavra_integra", "W", texto=palavra,
           proibidas=[f"{antes}-{depois}", f"{antes}- {depois}", f"{antes} {depois}"],
           regra="a palavra aparece inteira no document.md; nenhuma forma corrompida aparece")


def _figura_png():
    img = Image.new("RGB", (600, 260), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    caixas = [(230, 20, 370, 80), (60, 170, 200, 230), (230, 170, 370, 230), (400, 170, 540, 230)]
    for c in caixas:
        dr.rectangle(c, outline=(0, 0, 0), width=4, fill=(220, 220, 220))
    for x in (130, 300, 470):
        dr.line((300, 80, x, 170), fill=(0, 0, 0), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False, compress_level=9)
    return buf.getvalue()


def f_c21():
    nome = "c21-paragrafo-interrompido-figura"
    d = Documento(nome)
    g = Gabarito(nome, ["C21"], "unica",
                 "Paragrafo interrompido no meio da frase por uma figura (imagem PNG de organograma, sem texto) e "
                 "sua legenda; o paragrafo continua abaixo, em minuscula, sem recuo.")
    pg = d.pagina()
    pg.titulo("Do Organograma")
    pg.paragrafo("A estrutura de governança da companhia, aprovada pelo conselho de administração na última "
                 "reunião, compreende a diretoria executiva e três comitês de assessoramento, cuja composição")
    topo = pg.y + 12
    ret = fitz.Rect(MARGEM + 60, topo, W - MARGEM - 60, topo + 140)
    pg.p.insert_image(ret, stream=_figura_png())
    pg.y = ret.y1 + 4
    leg = "Figura 1. Organograma sintético da companhia."
    pg.paragrafo(leg, fonte="tiit", tam=9.0, entrelinha=11.0, centro=True, recuo=0.0)
    pg.paragrafo("é definida pelo regimento interno e revista anualmente, com mandato coincidente com o dos "
                 "conselheiros.", recuo=0.0, antes=6)
    corpo_padrao(pg, 2, 1)
    antes = "cuja composição"
    depois = "é definida pelo regimento interno"
    g.item("alternativas", "A", pagina=1, antes=antes, depois=depois, legenda=leg,
           aceitas=[{"forma": "A", "condicao": "um bloco unico contem 'antes' e 'depois' (dois fragments), com ancora "
                                                "object_position entre eles e relacao anchored_in dessa ancora para o "
                                                "bloco figure"},
                    {"forma": "B", "condicao": "dois blocos (um termina em 'antes', outro comeca em 'depois') ligados "
                                                "por relacao continuation candidate"}],
           proibido=["texto da legenda dentro do bloco do paragrafo", "perda de 'antes' ou de 'depois'"])
    g.item("papel", "R", gate=False, pagina=1, texto=leg, role="caption",
           regra="diagnostico: a legenda sai caption (caption_of para a figura)")
    g.dados["paginas"] = 1
    return d, g


def f_c22():
    nome = "c22-formula-display"
    d = Documento(nome)
    g = Gabarito(nome, ["C22"], "unica",
                 "Paragrafo, formula em display centrada (Times-Italic 12) com espaco acima e abaixo, e paragrafo "
                 "que continua com 'onde'.")
    pg = d.pagina()
    pg.titulo("Da Correção do Valor de Reembolso")
    pg.paragrafo("O valor de reembolso, quando o estatuto adotar a correção composta pelo prazo de pagamento, será "
                 "calculado pela expressão seguinte:")
    formula = "VR = VP × (1 + i) ^ n"
    pg.paragrafo(formula, fonte="tiit", tam=12.0, entrelinha=15.0, centro=True, recuo=0.0, antes=10, depois=10)
    pg.paragrafo("onde VR é o valor de reembolso, VP o valor patrimonial, i a taxa mensal e n o número de meses.",
                 recuo=0.0)
    corpo_padrao(pg, 4, 1)
    g.item("fronteira", "B", pagina=1, antes="calculado pela expressão seguinte:", depois=formula,
           regra="o trecho 'antes' e a formula estao em blocos distintos")
    g.item("fronteira", "B", pagina=1, antes=formula, depois="onde VR é o valor de reembolso",
           regra="a formula e o trecho 'depois' estao em blocos distintos")
    g.dados["paginas"] = 1
    return d, g


DECORACOES_C23 = [("p", "p. {}"), ("pagina", "Página {}"), ("travessao", "— {} —")]


def _f_c23(slug, modelo):
    nome = f"c23-folio-{slug}"
    d = Documento(nome)
    g = Gabarito(nome, ["C23"], f"decoracao:{modelo.format('N')}",
                 f"Tres folhas com folio decorado '{modelo.format('N')}', numeros 12, 13 e 14; sem /PageLabels.")
    for k in range(3):
        pg = d.pagina()
        corpo_padrao(pg, k + 1, 4)
        pg.folio(modelo.format(12 + k))
    for k in range(3):
        rotulo(g, k + 1, None, str(12 + k), state_proibidos=["divergent", "unknown"])
    g.dados["paginas"] = 3
    return d, g


def _f_c24(slug):
    nome = f"c24-pagelabels-{slug}"
    descr = {"ausente": "sem /PageLabels no catalogo",
             "coincidente": "/PageLabels D a partir de 21, coincidente com o folio",
             "divergente": "/PageLabels D a partir de 1, divergente do folio 21-23"}[slug]
    d = Documento(nome)
    g = Gabarito(nome, ["C24"], slug, f"Tres folhas com folios 21, 22 e 23; {descr}.")
    for k in range(3):
        pg = d.pagina()
        corpo_padrao(pg, k + 4, 4)
        pg.folio(str(21 + k))
    if slug == "coincidente":
        d.pdf.set_page_labels([{"startpage": 0, "prefix": "", "style": "D", "firstpagenum": 21}])
    elif slug == "divergente":
        d.pdf.set_page_labels([{"startpage": 0, "prefix": "", "style": "D", "firstpagenum": 1}])
    for k in range(3):
        obs = str(21 + k)
        if slug == "ausente":
            rotulo(g, k + 1, None, obs, state_proibidos=["divergent"])
        elif slug == "coincidente":
            rotulo(g, k + 1, obs, obs, state_aceitos=["confirmed"])
        else:
            rotulo(g, k + 1, str(k + 1), obs, state_aceitos=["divergent"], divergence="nao_nulo")
    g.dados["paginas"] = 3
    return d, g


def f_c25():
    nome = "c25-mobiliario-x-repetido"
    d = Documento(nome)
    g = Gabarito(nome, ["C25"], "unica",
                 "Quatro folhas com cabecalho e rodape corridos identicos e folio; a frase substantiva 'Fica "
                 "assegurado ao acionista dissidente o direito de recesso.' repete-se no corpo de cada folha, em "
                 "paragrafo proprio e em posicoes diferentes.")
    cab = "Revista Sintética de Direito Societário"
    rod = "Corpus sintético para teste de conversão"
    frase = "Fica assegurado ao acionista dissidente o direito de recesso."
    for k in range(4):
        pg = d.pagina()
        pg.cabecalho(cab)
        for j in range(k):
            pg.paragrafo(LOREM[(k + j) % len(LOREM)])
        pg.paragrafo(frase)
        for j in range(3 - k):
            pg.paragrafo(LOREM[(k + j + 4) % len(LOREM)])
        pg.rodape(rod)
        pg.folio(str(k + 1))
    for k in range(4):
        g.item("papel", "M", pagina=k + 1, texto=cab, role="furniture")
        g.item("papel", "M", pagina=k + 1, texto=rod, role="furniture")
        g.item("papel", "S", pagina=k + 1, texto=frase, role="body")
    g.item("texto_md_contagem", "T", texto=frase, contagem=4,
           regra="a frase substantiva aparece 4 vezes no document.md")
    g.item("texto_md_contagem", "T", texto=cab, contagem=0, gate=False,
           regra="diagnostico: com omit, o mobiliario nao aparece no document.md (com keep, pode aparecer)")
    g.dados["paginas"] = 4
    return d, g


def f_c26():
    nome = "c26-repeticao-ocr"
    d = Documento(nome)
    g = Gabarito(nome, ["C26"], "unica",
                 "Uma folha-imagem (JPEG, 150 dpi, degradacao leve, semente 2600) sem camada de texto: titulo, "
                 "paragrafo e a mesma linha repetida 28 vezes, como a degeneracao tipica de OCR, seguida de "
                 "paragrafo final.", gate="100% no caminho padrao (rota de OCR)")
    g.dados["camada_de_texto"] = False
    rasc = Documento("rascunho")
    pv = rasc.pagina()
    pv.titulo("Termo Sintético de Posse")
    pv.paragrafo(LOREM[1])
    linha = "Os administradores tomaram posse mediante termo lavrado no livro próprio."
    for _ in range(28):
        pv.paragrafo(linha, recuo=0.0, depois=0.0, entrelinha=13.0)
    pv.paragrafo(LOREM[2], antes=8)
    jpeg, par = _raster(pv.p, semente=2600, angulo_max=0.4, ruido=3, desfoque=0.4, qualidade=55)
    _pagina_imagem(d, jpeg)
    g.item("repeticao_ocr", "D", pagina=1, texto_repetido=linha, repeticoes_na_imagem=28, degradacao=par,
           max_ocorrencias_md=1,
           regra="ha aviso de repeticao degenerada (codigo nao fixado pelo contrato v2; na pagina ou no bloco); o "
                 "trecho repetido sai como bloco proprio fora do render_map; o document.md contem a linha no maximo "
                 "uma vez")
    g.item("pagina_escaneada", "E", pagina=1, regra="route 'ocr' ou quality_signals.page_image.in_source true")
    g.item("texto_renderizado", "T", gate=False, pagina=1, linhas=[l for l, _, _ in pv.linhas],
           regra="diagnostico: texto rasterizado")
    g.dados["paginas"] = 1
    return d, g


# ---------------------------------------------------------------------------------------------------------
# Fixtures do 14 (C27-C37): emenda mkd. Fontes de texto, imagens e PDF com conteudo escrito a mao.
# ---------------------------------------------------------------------------------------------------------
LEXICO_ARQ = Path(__file__).resolve().parents[2] / "docs" / "pre-registro" / "lexico-comum.txt"


class Arquivo:
    """Fixture que nao e PDF (TXT, CSV, HTML, JPEG): bytes prontos e extensao."""

    def __init__(self, ext: str, dados: bytes):
        self.ext = ext
        self.dados = dados


def _aviso(g, pagina, codigo, presente=True, gate=True, onde="page.warnings", **extra):
    return g.item("aviso", "W", gate=gate, pagina=pagina, codigo=codigo, presente=presente, onde=onde,
                  regra=("o codigo consta" if presente else "o codigo NAO consta") + f" em {onde} da pagina", **extra)


def _sinal(g, pagina, caminho, gate=True, **cond):
    """cond: igual | nulo (True) | maior_que | menor_que | maior_ou_igual | nao_nulo (True)."""
    return g.item("sinal", "Q", gate=gate, pagina=pagina, caminho=caminho, **cond)


# -- K4: palavra, deslocamento e razao (pre-registro 14.7, item 1) -------------------------------------------
def _lexico():
    return {l.strip() for l in LEXICO_ARQ.read_text(encoding="utf-8").splitlines() if l.strip()}


def _palavra(token: str) -> str:
    i, j = 0, len(token)
    while i < j and not token[i].isalnum():
        i += 1
    while j > i and not token[j - 1].isalnum():
        j -= 1
    return token[i:j].lower()


def _deslocar(token: str, k: int) -> str:
    return "".join(chr(ord(c) + k) if 0x21 <= ord(c) + k <= 0x7E else c for c in token)


def razoes_k4(observado: str, lexico) -> tuple[dict, int]:
    tokens = [t for t in observado.split() if _palavra(t)]
    r = {k: sum(_palavra(_deslocar(t, k)) in lexico for t in tokens) / len(tokens) for k in range(-64, 65)}
    return r, len(tokens)


def melhor_k(observado: str, lexico):
    r, n = razoes_k4(observado, lexico)
    k = max((k for k in r if k != 0), key=lambda k: (r[k], -abs(k), k > 0))
    outro = max(v for kk, v in r.items() if kk != k)
    return k, r[k], outro, r[0], n


# -- fonte Type3 escrita a mao -------------------------------------------------------------------------------
_NOMES_ASCII = ("space exclam quotedbl numbersign dollar percent ampersand quotesingle parenleft parenright asterisk "
                "plus comma hyphen period slash zero one two three four five six seven eight nine colon semicolon "
                "less equal greater question at A B C D E F G H I J K L M N O P Q R S T U V W X Y Z bracketleft "
                "backslash bracketright asciicircum underscore grave a b c d e f g h i j k l m n o p q r s t u v w x "
                "y z braceleft bar braceright asciitilde").split()


def _esc(b: bytes) -> bytes:
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _type3(pdf, glifos: dict, tounicode: dict | None, nomes_padrao: bool):
    """glifos: codigo -> ('texto', s) desenhado em Helvetica WinAnsi, ou ('forma', n) desenhada por caminho.
    tounicode: codigo -> caractere (CMap ToUnicode) ou None (sem ToUnicode). nomes_padrao: nomes de glifo
    padrao (Differences com nomes ASCII), que fazem o extrator mapear o codigo para o proprio caractere ASCII."""
    helv = fitz.Font("helv")
    hx = pdf.get_new_xref()
    pdf.update_object(hx, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>")
    cods = sorted(glifos)
    procs, larg, nomes = [], [], []
    for c in range(cods[0], cods[-1] + 1):
        nome = _NOMES_ASCII[c - 0x20] if nomes_padrao else f"g{c:02x}"
        nomes.append("/" + nome)
        if c not in glifos:
            larg.append("0")
            continue
        tipo, val = glifos[c]
        if tipo == "texto":
            w = round(sum(helv.glyph_advance(ord(ch)) for ch in val) * 1000)
            corpo = f"{w} 0 d0".encode()
            if val.strip():
                corpo += b" BT /H 1000 Tf 0 0 Td (" + _esc(val.encode("cp1252")) + b") Tj ET"
        else:
            w = 700
            formas = {0: "350 300 m 600 300 l 600 550 l 350 550 l h f",
                      1: "100 100 m 600 100 l 350 650 l h f",
                      2: "100 350 m 350 650 l 600 350 l 350 50 l h f",
                      3: "150 150 450 450 re f"}
            corpo = f"{w} 0 d0 ".encode() + formas[val % 4].encode()
        x = pdf.get_new_xref()
        pdf.update_object(x, "<<>>")
        pdf.update_stream(x, corpo)
        procs.append(f"/{nome} {x} 0 R")
        larg.append(str(w))
    tu = ""
    if tounicode:
        tx = pdf.get_new_xref()
        pdf.update_object(tx, "<<>>")
        pares = "\n".join(f"<{c:02X}> <{ord(u):04X}>" for c, u in sorted(tounicode.items()))
        cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /T3U def "
                "/CIDSystemInfo <</Registry (Adobe) /Ordering (UCS) /Supplement 0>> def "
                "1 begincodespacerange <00> <FF> endcodespacerange\n"
                f"{len(tounicode)} beginbfchar\n{pares}\nendbfchar\n"
                "endcmap CMapName currentdict /CMap defineresource pop end end")
        pdf.update_stream(tx, cmap.encode("ascii"))
        tu = f"/ToUnicode {tx} 0 R"
    fx = pdf.get_new_xref()
    pdf.update_object(fx, "<</Type/Font/Subtype/Type3/FontBBox[0 -250 1000 1000]/FontMatrix[0.001 0 0 0.001 0 0]"
                          f"/CharProcs<<{' '.join(procs)}>>/Encoding<</Type/Encoding/Differences[{cods[0]} "
                          f"{' '.join(nomes)}]>>/FirstChar {cods[0]}/LastChar {cods[-1]}/Widths[{' '.join(larg)}]"
                          f"/Resources<</Font<</H {hx} 0 R>>>>{tu}>>")
    return fx


def _pagina_crua(d: Documento, fontes: dict, linhas: list, tam=12.0, entrelinha=16.0, y0=90.0, x0=72.0):
    """Pagina cujo conteudo e escrito a mao. fontes: nome -> xref. linhas: lista de (nome_fonte, bytes)."""
    pg = d.pdf.new_page(width=W, height=H)
    res = " ".join(f"/{n} {x} 0 R" for n, x in fontes.items())
    d.pdf.xref_set_key(pg.xref, "Resources", f"<</Font<<{res}>>>>")
    partes = [b"BT"]
    y = H - y0
    for nome, dados in linhas:
        partes.append(f"/{nome} {tam:g} Tf 1 0 0 1 {x0:g} {y:g} Tm (".encode() + _esc(dados) + b") Tj")
        y -= entrelinha
    partes.append(b"ET")
    x = d.pdf.get_new_xref()
    d.pdf.update_object(x, "<<>>")
    d.pdf.update_stream(x, b"\n".join(partes))
    d.pdf.xref_set_key(pg.xref, "Contents", f"{x} 0 R")
    return pg


def _quebrar(texto: str, n: int):
    ws = texto.split(" ")
    return [" ".join(ws[i:i + n]) for i in range(0, len(ws), n)]


# -- C27 a C30: fontes de texto -------------------------------------------------------------------------------
TXT_1252 = ("Contrato de cessão nº 12 — cláusula 1ª\n"
            "A cessionária assume as obrigações “na forma do anexo” e a ação de cobrança fica suspensa.\n"
            "O 2º aditivo, “de rerratificação”, é parte integrante deste instrumento.\n")
CSV_1252 = ("Ato;Prazo;Observação\n"
            "Convocação;8 dias;“publicação” — edital\n"
            "Cessão;30 dias;nº 12, cláusula 1ª\n"
            "Ação;60 dias;“citação” válida\n")


GRAFIAS_CODEC = {"utf-8": ["utf-8", "utf_8", "utf8"], "utf-16-le": ["utf-16-le", "utf_16_le", "utf-16le"],
                 "utf-16-be": ["utf-16-be", "utf_16_be", "utf-16be"], "windows-1252": ["cp1252", "windows-1252"],
                 "iso-8859-1": ["iso-8859-1", "latin-1", "iso8859-1"]}
FONTE_K2 = ("emenda mkd de 10/12/2026, K2: ordem BOM > declarado > UTF-8 estrito > Windows-1252; aviso "
            "source_encoding_inferred so no recuo a Windows-1252 (pre-registro 14.2, C27 e C29); invariante do "
            "validador: method fallback exige name windows-1252 e o aviso na pagina "
            "(modelo-v2.schema.json, quality_signals.source_encoding)")
FONTE_K3 = ("emenda mkd de 10/12/2026, K3: quality_signals.image_orientation {exif, applied} e aviso "
            "exif_orientation_applied (pre-registro 14.2, C34); invariante do validador: exif de 2 a 8 exige "
            "applied true (pre-registro 14.7, item 5; modelo-v2.schema.json: applied true se e somente se exif "
            "em 2 a 8)")


def _sinal_codec(g, cod, extra=None, razao=None):
    aceitos = list(GRAFIAS_CODEC[cod]) + (list(GRAFIAS_CODEC[extra]) if extra else [])
    canon = sorted({codecs.lookup(a).name for a in aceitos})
    campos = {"em": aceitos, "normalizacao": "codecs.lookup(valor).name", "canonicos": canon}
    if razao:
        campos["razao"] = razao
    _sinal(g, 1, "quality_signals.source_encoding.name",
           regra="o nome emitido, normalizado por codecs.lookup(valor).name, esta em canonicos (grafias "
                 "equivalentes do mesmo codec enumeradas em 'em')", **campos)


def _texto_fonte(g, texto, codificacao, metodo, aviso_inferido, extra=None):
    g.item("texto_decodificado", "D", texto=texto, codificacao=codificacao, method=metodo,
           regra="o texto dos blocos (brancos colapsados) e igual ao esperado (brancos colapsados); nenhum U+FFFD")
    _sinal(g, 1, "quality_signals.source_encoding.method", igual=metodo)
    if codificacao:
        _sinal_codec(g, codificacao)
    _aviso(g, 1, "source_encoding_inferred", presente=aviso_inferido, fonte_normativa=FONTE_K2)
    for t in extra or []:
        g.item("texto_presente", "C", pagina=1, textos=[t])


def _f_c27(ext):
    nome = f"c27-cp1252-{ext}"
    texto = TXT_1252 if ext == "txt" else CSV_1252
    dados = texto.encode("cp1252")
    try:
        dados.decode("utf-8")
        raise ValueError("C27: bytes validos em UTF-8")
    except UnicodeDecodeError:
        pass
    g = Gabarito(nome, ["C27"], ext, f"{ext.upper()} em Windows-1252 sem BOM com ç, ã, º, ª, aspas curvas e "
                                     "travessao; bytes invalidos em UTF-8.")
    g.dados["camada_de_texto"] = None
    _texto_fonte(g, texto, "windows-1252", "fallback", True,
                 extra=["Ação", "“publicação” — edital"] if ext == "csv" else None)
    return Arquivo(ext, dados), g


def f_c28():
    nome = "c28-byte-0x81"
    dados = "Relatório da administração\nTexto com byte inv".encode("utf-8") + b"\x81" + \
        "lido no meio da palavra e acentuação válida em UTF-8.\n".encode("utf-8")
    for cod in ("utf-8", "cp1252"):
        try:
            dados.decode(cod)
            raise ValueError(f"C28: decodifica em {cod}")
        except UnicodeDecodeError:
            pass
    g = Gabarito(nome, ["C28"], "unica", "TXT com 0x81 isolado (fora de sequencia UTF-8 valida e indefinido em "
                                         "Windows-1252), entre texto UTF-8 valido.")
    g.dados["camada_de_texto"] = None
    g.item("resultado", "K", esperado="malformed", proibido_em_saida="�",
           regra="a conversao termina como malformed; nenhuma saida (document.md, v2, chunks) contem U+FFFD")
    return Arquivo("txt", dados), g


TXT_ACENTOS = "Ação de responsabilidade — sessão nº 3\nA deliberação foi aprovada por unanimidade.\n"


def _f_c29(slug):
    nome = f"c29-{slug}"
    if slug == "utf8-bom":
        dados, cod, met = b"\xef\xbb\xbf" + TXT_ACENTOS.encode("utf-8"), "utf-8", "bom"
    elif slug == "utf16le-bom":
        dados, cod, met = b"\xff\xfe" + TXT_ACENTOS.encode("utf-16-le"), "utf-16-le", "bom"
    elif slug == "utf16be-bom":
        dados, cod, met = b"\xfe\xff" + TXT_ACENTOS.encode("utf-16-be"), "utf-16-be", "bom"
    else:
        texto = "Ação e decisão da sessão\nA comissão aprovou a cessão.\n"
        dados, cod, met = texto.encode("utf-8"), "utf-8", "utf8_valid"
        alt = dados.decode("cp1252")  # estrito: falha se houver byte indefinido em Windows-1252
        if alt == texto:
            raise ValueError("C29 negativo: leitura Windows-1252 coincide")
    texto = dados.decode({"utf-8": "utf-8-sig", "utf-16-le": "utf-16", "utf-16-be": "utf-16"}[cod]) \
        if met == "bom" else dados.decode("utf-8")
    g = Gabarito(nome, ["C29"], slug if met == "bom" else "negativo:utf8-sem-bom",
                 "TXT com BOM " + slug if met == "bom" else
                 "Negativo: UTF-8 valido sem BOM cujos bytes tambem sao Windows-1252 valido.")
    g.dados["camada_de_texto"] = None
    _texto_fonte(g, texto, cod, met, False)
    if met == "utf8_valid":
        g.item("texto_proibido", "N", textos=[dados.decode("cp1252").splitlines()[0]],
               regra="a leitura Windows-1252 dos mesmos bytes nao aparece (sem reinterpretacao)")
        g.item("sem_avisos", "Z", pagina=1, regra="page.warnings sem nenhum aviso de codificacao")
    return Arquivo("txt", dados), g


def _f_c30(slug):
    nome = f"c30-html-{slug}"
    if slug == "meta-charset":
        cab, cod = '<meta charset="windows-1252">', "windows-1252"
        corpo = "Cláusula “de rerratificação” — ação nº 7"
    else:
        cab, cod = '<meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1">', "iso-8859-1"
        corpo = "Cessão de crédito, ação nº 7 e decisão da sessão"
    html = ("<!DOCTYPE html>\n<html lang=\"pt\">\n<head>\n" + cab + "\n<title>Fixture C30</title>\n</head>\n"
            "<body>\n<p>" + corpo + "</p>\n</body>\n</html>\n")
    dados = html.encode(cod)
    try:
        dados.decode("utf-8")
        raise ValueError("C30: bytes validos em UTF-8")
    except UnicodeDecodeError:
        pass
    g = Gabarito(nome, ["C30"], slug, f"HTML com {cab} e corpo nessa codificacao (invalido em UTF-8).")
    g.dados["camada_de_texto"] = None
    g.item("texto_presente", "C", pagina=1, textos=[corpo])
    _sinal(g, 1, "quality_signals.source_encoding.method", igual="declared")
    if cod == "iso-8859-1":
        _sinal_codec(g, cod, extra="windows-1252",
                     razao="rotulagem WHATWG: o rotulo ISO-8859-1 declarado em HTML designa windows-1252, e o corpo "
                           "desta fixture so usa caracteres em que os dois coincidem")
    else:
        _sinal_codec(g, cod)
    return Arquivo("html", dados), g


# -- C31: alfabeto deslocado ----------------------------------------------------------------------------------
TEXTO_C31 = ("A Lei Das Sociedades Por Acoes Trata Da Companhia E Do Acionista Que Tem Direito De Voto Para Eleger "
             "Os Membros Do Conselho Com Mandato De Tres Anos Sem Perda Da Reeleicao Como Previsto No Estatuto "
             "Social E Para Que Se Cumpra O Dever De Lealdade Entre Os Socios Sobre Uma Base Comum De Boa Fe Em "
             "Todos Os Atos Da Administracao Que Sao Praticados Pelo Diretor Ou Pela Assembleia Geral Com Quorum "
             "De Metade Do Capital Social Quando Houver Mais De Um Acionista Na Data Da Convocacao Para Deliberar "
             "Sobre As Contas Do Ultimo Ano")


def _f_c31(slug, k):
    nome = f"c31-{slug}"
    if not re.fullmatch(r"[A-Za-z ]+", TEXTO_C31) or re.search(r"[xyzXYZ]", TEXTO_C31):
        raise ValueError("C31: texto deve ter so letras ASCII e espacos, sem x, y, z")
    if not all(w[0].isupper() and w[1:].islower() or len(w) == 1 for w in TEXTO_C31.split()):
        raise ValueError("C31: toda palavra com inicial maiuscula e demais minusculas")
    observado = "".join(c if c == " " else chr(ord(c) - k) for c in TEXTO_C31)
    lex = _lexico()
    kk, r, outro, r0, n = melhor_k(observado, lex)
    if kk != k or r - outro < 0.10 or r0 >= 0.02 or n < 60:
        raise ValueError(f"C31 {slug}: k={kk} razao={r} segundo={outro} r0={r0} n={n}")
    d = Documento(nome)
    glifos = {ord(o): ("texto", l) for o, l in zip(observado, TEXTO_C31)}
    fx = _type3(d.pdf, glifos, None, nomes_padrao=True)
    linhas = [("T3", l.encode("ascii")) for l in _quebrar(observado, 12)]
    _pagina_crua(d, {"T3": fx}, linhas)
    desc = {29: "fonte de codigos deslocados: o codigo gravado e a letra menos 29; o glifo desenha a letra certa",
            -3: "deslocamento de letra (Cesar 3): a gravado como d; o glifo desenha a letra certa"}[k]
    g = Gabarito(nome, ["C31"], slug,
                 f"Folha com {len(TEXTO_C31.split())} palavras ({desc}). Fonte Type3 escrita a mao, sem ToUnicode, "
                 "com Differences de nomes ASCII padrao: o extrator le o codigo gravado. Visualmente legivel.")
    g.dados["camada_de_texto"] = True
    g.dados["fonte_embutida"] = dict(FONTE_TYPE3, observacao="sem ToUnicode; glifos desenhados com Helvetica "
                                                               "Base-14 nao embutida")
    g.item("texto_nativo", "T", pagina=1, observado=observado, legivel=TEXTO_C31,
           regra="o texto nativo e retido: a concatenacao dos block.text da pagina, na ordem, separados por branco, "
                 "contem o observado; o legivel nao substitui o nativo")
    _sinal(g, 1, "quality_signals.text.shifted_alphabet.k", igual=k)
    _sinal(g, 1, "quality_signals.text.shifted_alphabet.ratio_after", maior_ou_igual=0.10,
           valor_construcao=round(r, 6))
    _sinal(g, 1, "quality_signals.text.common_word_ratio", menor_que=0.02, valor_construcao=round(r0, 6))
    _sinal(g, 1, "quality_signals.text.word_count", igual=n)
    _aviso(g, 1, "native_text_illegible_suspect")
    g.item("margem_k4", "M", gate=False, k=k, razao=round(r, 6), segunda_maior=round(outro, 6),
           regra="conferida no gerador (pre-registro 14.7, item 1): margem >= 0,10 sobre qualquer outro k")
    g.item("ocr_illegible", "O", gate=False, regra="com --ocr-illegible, rota de OCR; mede-se na E5 (14.7, item 1)")
    g.dados["paginas"] = 1
    return d, g


# -- C32: negativos do detector de legibilidade ---------------------------------------------------------------
def _c32_textos():
    rng = random.Random(32)
    siglas = []
    while len(siglas) < 40:
        s = chr(65 + rng.randrange(26)) + chr(65 + rng.randrange(26))
        if s not in siglas:
            siglas.append(s)
    return [
        ("indice-remissivo", "14.2", ["Índice remissivo",
                                      "Ação anulatória, 12, 45, 98", "Acionista controlador, 33, 71",
                                      "Administrador, dever de diligência, 54, 57", "Assembleia geral, 15, 22, 40",
                                      "Boa-fé objetiva, 88", "Cisão parcial, 102, 110", "Conflito de interesses, 61",
                                      "Debêntures, 130-134", "Direito de recesso, 76, 80", "Dividendo mínimo, 95",
                                      "Fato relevante, 141", "Incorporação de ações, 115", "Quórum qualificado, 27",
                                      "Reserva legal, 92", "Tag along, 150, 152"]),
        ("nomes-proprios", "14.2", ["Lista de presença",
                                    "Adalberto Siqueira Monteiro", "Beatriz Lacerda Furtado", "Caetano Vilela Prado",
                                    "Dorotéia Albuquerque Nunes", "Epaminondas Rangel Teixeira",
                                    "Filomena Guimarães Bastos", "Gumercindo Peixoto Valadares",
                                    "Hermengarda Coutinho Lins", "Inácio Baptista Moreira", "Jucelino Tavares Brito",
                                    "Leocádia Fontoura Pimentel", "Militão Cardoso Aranha"]),
        ("tabela-numerica", "14.2", ["Tabela 3. Capital social por classe (milhares)",
                                     "Classe     2024     2025     2026", "ON         12.450   13.020   13.880",
                                     "PNA         4.300    4.300    4.515", "PNB         1.120    1.180    1.240",
                                     "Total      17.870   18.500   19.635", "Variação    3,1%     3,5%     6,1%"]),
        ("alemao-composto", "14.2", ["Hauptversammlungsbeschluss und Aufsichtsratsvorsitzender",
                                     "Die Aktiengesellschaftsgesetzgebung regelt den Vorstandsvorsitzenden,",
                                     "die Kapitalerhöhungsbeschlüsse, das Bezugsrechtsausschlussverfahren und die",
                                     "Gewinnabführungsvertragsprüfung durch den Abschlussprüfungsausschuss.",
                                     "Der Unternehmensbewertungsstandard und die Konzernrechnungslegungspflicht",
                                     "gelten für die Tochtergesellschaftsbeteiligung und die Mitbestimmungsregeln."]),
        ("latim", "14.2", ["Pacta sunt servanda et rebus sic stantibus intelleguntur, nemo plus iuris ad alium",
                           "transferre potest quam ipse haberet, et nemo auditur propriam turpitudinem allegans.",
                           "Ubi eadem ratio ibi idem ius, et in dubio pro reo, quod non est in actis non est in",
                           "mundo, dura lex sed lex, et accessorium sequitur principale, ne bis in idem."]),
        ("sumario-pontilhado", "14.2", ["Sumário",
                                        "Introdução ................................................. 1",
                                        "Capítulo I. Da constituição .................................. 7",
                                        "Capítulo II. Do capital social .............................. 19",
                                        "Capítulo III. Das ações ..................................... 33",
                                        "Capítulo IV. Da assembleia geral ............................ 51",
                                        "Capítulo V. Da administração ................................ 74",
                                        "Conclusão ................................................. 102",
                                        "Bibliografia .............................................. 109"]),
        ("formulas-numeros", "14.2", ["(1)  VP = VF / (1 + i) ^ n", "(2)  i = 0,0125 ; n = 36",
                                      "(3)  VP = 100.000 / 1,5639 = 63.942,71", "(4)  r = 2 x 0,35 + 0,15 = 0,85",
                                      "(5)  k = 7 ; 7 x 13 = 91 ; 91 / 4 = 22,75", "(6)  0,85 x 63.942,71 = 54.351,30"]),
        ("bibliografia-serie", "14.2", ["Referências",
                                        "SOBRENOME, Prenome. Título sintético I. 2. ed. Cidade: Editora, 2001. v. 1.",
                                        "SOBRENOME, Prenome. Título sintético II. 3. ed. Cidade: Editora, 2004. v. 2.",
                                        "SOBRENOME, Prenome. Título sintético III. Cidade: Editora, 2007. p. 15-40.",
                                        "SOBRENOME, Prenome. Título sintético IV. Cidade: Editora, 2010. p. 41-88.",
                                        "SOBRENOME, Prenome. Título sintético V. Cidade: Editora, 2013. n. 4, p. 9.",
                                        "SOBRENOME, Prenome. Título sintético VI. Cidade: Editora, 2016. 312 p."]),
        ("matriz-0-1", "14.7.3", [" ".join(str((i * 7 + j * 3) % 2) for j in range(24)) for i in range(12)]),
        ("tabela-zero-traco", "14.7.3", ["Item    Jan   Fev   Mar   Abr   Mai   Jun",
                                         "A       0     -     0     12    -     0",
                                         "B       -     0     -     0     0     7",
                                         "C       0     0     -     -     3     -",
                                         "D       -     -     0     0     -     0",
                                         "E       5     0     -     0     -     -"]),
        ("inteiros-0-99", "14.7.3", [" ".join(str(n) for n in range(i, i + 20)) for i in range(0, 100, 20)]),
        ("romanos-i-x", "14.7.3", ["I  II  III  IV  V  VI  VII  VIII  IX  X",
                                   "I  II  III  IV  V  VI  VII  VIII  IX  X",
                                   "I  II  III  IV  V  VI  VII  VIII  IX  X"]),
        ("gabarito-prova", "14.7.3", [" ".join(f"{n} {'ABCDE'[(n * 3) % 5]}" for n in range(i, i + 10))
                                      for i in range(1, 51, 10)]),
        ("siglas-2-letras", "14.7.3", [" ".join(siglas[i:i + 10]) for i in range(0, 40, 10)]),
    ]


def _f_c32(slug, origem, linhas):
    nome = f"c32-neg-{slug}"
    d = Documento(nome)
    pg = d.pagina()
    fonte = "cour" if slug in ("tabela-numerica", "tabela-zero-traco", "sumario-pontilhado", "matriz-0-1") else "tiro"
    tam = 10.0 if fonte == "cour" else 11.0
    for i, li in enumerate(linhas):
        if comprimento(li, fonte, tam) > LARGURA:
            raise ValueError(f"C32 {slug}: linha larga demais")
        pg.texto(MARGEM, TOPO + 16 * (i + 1), li, fonte, tam)
    g = Gabarito(nome, ["C32"], f"negativo:{slug}",
                 f"Negativo nominado do detector de legibilidade ({'14.2' if origem == '14.2' else '14.7, item 3'}):"
                 f" {slug}. Texto nativo comum, Base-14.")
    g.dados["origem_pre_registro"] = origem
    _sinal(g, 1, "quality_signals.text.shifted_alphabet", nulo=True)
    _aviso(g, 1, "native_text_illegible_suspect", presente=False)
    g.item("texto_presente", "C", pagina=1, textos=[linhas[0][:40], linhas[-1][:40]])
    g.dados["paginas"] = 1
    return d, g


# -- C33: PUA ------------------------------------------------------------------------------------------------
def _c33_fonte(pdf):
    glifos, tu = {}, {}
    for c in list(range(0x20, 0x7F)) + list(range(0xA0, 0x100)):
        ch = bytes([c]).decode("latin-1")
        glifos[c] = ("texto", ch)
        tu[c] = ch
    for j, c in enumerate(range(0x80, 0xA0)):
        glifos[c] = ("forma", j)
        tu[c] = chr(0xF0A7 + j) if c != 0x90 else ""
    return _type3(pdf, glifos, tu, nomes_padrao=False)


def _codificar_c33(texto: str) -> bytes:
    out = bytearray()
    for ch in texto:
        o = ord(ch)
        if 0xF0A7 <= o < 0xF0A7 + 32 or o == 0xF0B7:
            out.append(0x90 if o == 0xF0B7 else 0x80 + (o - 0xF0A7))
        else:
            out += ch.encode("latin-1")
    return bytes(out)


def _f_c33(slug):
    nome = f"c33-pua-{slug}"
    B = ""
    if slug == "corpo":
        linhas = ["Relatório da administração sobre o exercício encerrado, com os destaques abaixo:",
                  f"{B} receita líquida consolidada em crescimento em relação ao exercício anterior;",
                  f"{B} redução do endividamento bruto e alongamento do perfil da dívida;",
                  f"{B} aprovação do programa de recompra de ações pelo conselho de administração;",
                  f"{B} distribuição de dividendos acima do mínimo obrigatório previsto no estatuto.",
                  "Os itens acima constam das demonstrações financeiras e das notas explicativas."]
    elif slug == "ilegivel":
        pua = [chr(0xF0A7 + j) for j in range(32) if 0xF0A7 + j != 0xF0B7]
        rng = random.Random(33)
        linhas = []
        for _ in range(6):
            linhas.append(" ".join("".join(rng.choice(pua) if rng.random() < 0.7 else rng.choice("aeiost")
                                           for _ in range(5)) for _ in range(8)))
    else:
        linhas = [f"{B}{B}{B} Ata {B}{B}{B} curta {B}{B}{B} sessão {B}{B}{B} três {B}{B}{B} itens"]
    texto = "".join(linhas)
    ns = [c for c in texto if not c.isspace()]
    pua_n = sum(0xE000 <= ord(c) <= 0xF8FF for c in ns)
    razao = pua_n / len(ns)
    if slug == "corpo" and not (0 < razao < 0.30 and len(ns) >= 100):
        raise ValueError(f"C33 corpo: razao {razao}, {len(ns)}")
    if slug == "ilegivel" and not (razao >= 0.30 and len(ns) >= 100):
        raise ValueError(f"C33 ilegivel: razao {razao}, {len(ns)}")
    if slug == "curta" and not (razao >= 0.30 and len(ns) < 100):
        raise ValueError(f"C33 curta: razao {razao}, {len(ns)}")
    d = Documento(nome)
    fx = _c33_fonte(d.pdf)
    _pagina_crua(d, {"T3": fx}, [("T3", _codificar_c33(l)) for l in linhas], tam=10.0, entrelinha=14.0)
    descr = {"corpo": "corpo normal com marcadores U+F0B7",
             "ilegivel": "pagina com >= 30% de caracteres PUA e >= 100 nao brancos",
             "curta": "pagina com >= 30% de PUA mas < 100 nao brancos (piso do 14.8, item 3)"}[slug]
    g = Gabarito(nome, ["C33"], slug, f"{descr}. Fonte Type3 escrita a mao com ToUnicode para PUA (U+F0A7-U+F0C6, "
                                      "marcador U+F0B7); demais codigos mapeiam Latin-1.")
    g.dados["fonte_embutida"] = dict(FONTE_TYPE3, observacao="com ToUnicode para PUA; glifos de texto desenhados "
                                                               "com Helvetica Base-14 nao embutida")
    g.item("texto_nativo", "T", pagina=1, observado=" ".join(linhas), legivel=None,
           regra="texto nativo retido: a concatenacao dos block.text da pagina, na ordem, separados por branco, "
                 "contem o observado")
    _sinal(g, 1, "quality_signals.text.nonspace_chars", igual=len(ns),
           regra="contagem sobre a concatenacao dos blocos da pagina (texto nativo inteiro, nao um bloco unico)")
    _sinal(g, 1, "quality_signals.text.private_use_ratio", aproximado=round(razao, 6), tolerancia=0.000001)
    if slug == "corpo":
        _sinal(g, 1, "quality_signals.text.private_use_ratio", maior_que=0.0)
        _aviso(g, 1, "private_use_glyphs")
        _aviso(g, 1, "native_text_illegible_suspect", presente=False)
    elif slug == "ilegivel":
        _aviso(g, 1, "native_text_illegible_suspect")
    else:
        _aviso(g, 1, "native_text_illegible_suspect", presente=False)
    g.dados["paginas"] = 1
    return d, g


# -- C34: orientacao EXIF -------------------------------------------------------------------------------------
_INVERSA_EXIF = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
                 4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90,
                 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}
LINHAS_C34 = ["ATA DA ASSEMBLEIA GERAL", "Aprovada a proposta da diretoria", "por unanimidade dos presentes"]


def _imagem_c34():
    d = fitz.open()
    pg = d.new_page(width=420, height=130)
    for i, l in enumerate(LINHAS_C34):
        pg.insert_text((20, 40 + i * 32), l, fontname="helv", fontsize=22)
    pix = pg.get_pixmap(dpi=144, colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples)


def _f_c34(marca):
    from PIL import ImageOps
    slug = {None: "sem-marca", 1: "marca-1"}.get(marca, f"exif-{marca}")
    nome = f"c34-{slug}"
    reta = _imagem_c34()
    gravada = reta.transpose(_INVERSA_EXIF[marca]) if marca in _INVERSA_EXIF else reta
    exif = Image.Exif()
    if marca is not None:
        exif[0x0112] = marca
    conf = gravada.copy()
    conf.getexif()[0x0112] = marca or 1
    if marca is not None and ImageOps.exif_transpose(conf).tobytes() != reta.tobytes():
        raise ValueError(f"C34 {slug}: transposicao nao recupera a imagem reta")
    buf = io.BytesIO()
    kw = {"exif": exif.tobytes()} if marca is not None else {}
    gravada.save(buf, format="JPEG", quality=92, optimize=False, progressive=False, **kw)
    g = Gabarito(nome, ["C34"], slug if marca in (None, 1) else f"exif:{marca}",
                 f"JPEG em tons de cinza ({gravada.width}x{gravada.height} gravado; "
                 f"{reta.width}x{reta.height} exibido) com " +
                 ("orientacao EXIF " + str(marca) if marca else ("EXIF sem marca de orientacao" if marca is None
                                                                 else "marca 1")) + "; tres linhas Helvetica 22.")
    g.dados["camada_de_texto"] = None
    positivo = marca in _INVERSA_EXIF
    _sinal(g, 1, "quality_signals.image_orientation.exif", igual=marca)
    _sinal(g, 1, "quality_signals.image_orientation.applied", igual=positivo)
    _aviso(g, 1, "exif_orientation_applied", presente=positivo, fonte_normativa=FONTE_K3)
    g.item("imagem", "I", largura_exibida=reta.width, altura_exibida=reta.height,
           largura_gravada=gravada.width, altura_gravada=gravada.height, inalterada=not positivo,
           regra="o asset exportado tem as dimensoes exibidas (orientacao de exibicao); se inalterada, o asset "
                 "tem os mesmos pixels da imagem de entrada")
    g.item("texto_ocr", "T", linhas=LINHAS_C34,
           regra="o texto OCR (brancos colapsados) e igual as linhas na ordem, com brancos colapsados")
    return Arquivo("jpg", buf.getvalue()), g


# -- C35: carimbo SEI ------------------------------------------------------------------------------------------
def _f_c35(numerado):
    nome = "c35-sei-numerado" if numerado else "c35-sei-identico"
    d = Documento(nome)
    carimbos = []
    for k in range(3):
        pg = d.pagina()
        pg.titulo("Despacho Sintético" if k == 0 else "Continuação do Despacho", tam=13)
        corpo_padrao(pg, k * 2, 4)
        c = ("Documento assinado eletronicamente por Servidor Sintético, em 01/12/2026, às 10:00, conforme "
             "horário oficial de Brasília")
        if numerado:
            c += f", pág. {k + 1} de 3"
        pg.p.insert_text((W - 30, H - 70), c, fontname="helv", fontsize=7, rotate=90)
        carimbos.append(c)
    g = Gabarito(nome, ["C35"], "numerado" if numerado else "identico",
                 "Tres folhas no modelo SEI: carimbo de assinatura girado 90 graus (lido de baixo para cima, "
                 "insert_text rotate=90) na margem direita, " +
                 ("com o numero da folha no carimbo." if numerado else "identico em todas as folhas."))
    for k, c in enumerate(carimbos):
        g.item("carimbo", "S", pagina=k + 1, texto=c, direction=90, role="furniture",
               regra="todos os caracteres do carimbo estao em blocos com direction 90 e role furniture; nenhum "
                     "trecho do carimbo dentro de bloco do corpo; a ocorrencia desta folha nao e descartada")
    g.item("diagnostico_intercalacao", "D", gate=False,
           regra="relatorio (14.4): intercalacao do carimbo no Markdown do classic")
    g.dados["paginas"] = 3
    return d, g


# -- C36: inconsistencia de codificacao ----------------------------------------------------------------------
FRASE_C36 = "A ação da companhia e a deliberação sobre a cessão foram aprovadas na sessão de março."


def f_c36_pdf():
    nome = "c36-pdf-1252-como-macroman"
    gravado = FRASE_C36.encode("cp1252")
    observado = gravado.decode("mac_roman")
    d = Documento(nome)
    fx = d.pdf.get_new_xref()
    d.pdf.update_object(fx, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/MacRomanEncoding>>")
    _pagina_crua(d, {"F1": fx}, [("F1", gravado)], tam=12.0)
    g = Gabarito(nome, ["C36"], "pdf-macroman",
                 "Folha com uma frase gravada em bytes Windows-1252 e fonte Helvetica declarada /MacRomanEncoding "
                 "(escrita a mao): o texto extraido e a leitura Mac Roman desses bytes.")
    g.item("texto_nativo", "T", pagina=1, observado=observado, legivel=FRASE_C36,
           regra="a concatenacao dos block.text da pagina contem o observado (deteccao apenas; sem correcao)")
    _sinal(g, 1, "quality_signals.encoding_mismatch", algum_maior_que={"campos": ["mac_roman_for",
                                                                                   "mac_roman_against"], "valor": 0},
           regra="K6 nao fixa qual contador sobe: mac_roman_for > 0 ou mac_roman_against > 0")
    _aviso(g, 1, "encoding_mismatch_suspect")
    g.dados["paginas"] = 1
    return d, g


def f_c36_txt():
    nome = "c36-txt-utf8-como-1252"
    texto = "A aÃ§Ã£o foi proposta pela companhia.\n"
    g = Gabarito(nome, ["C36"], "txt-utf8-como-1252", "TXT UTF-8 valido contendo 'aÃ§Ã£o' (UTF-8 lido como "
                                                         "Windows-1252 e regravado).")
    g.dados["camada_de_texto"] = None
    g.item("texto_decodificado", "D", texto=texto, codificacao="utf-8", method="utf8_valid",
           regra="block.text igual ao observado, sem correcao; nenhum U+FFFD")
    _sinal(g, 1, "quality_signals.encoding_mismatch.utf8_as_1252", maior_que=0)
    _aviso(g, 1, "encoding_mismatch_suspect")
    return Arquivo("txt", texto.encode("utf-8")), g


def f_c36_neg_pdf():
    nome = "c36-neg-pdf"
    d = Documento(nome)
    pg = d.pagina()
    pg.paragrafo("O parecer citado por IRMÃ foi juntado aos autos na mesma data.", recuo=0.0)
    pg.paragrafo("O voto vencido de Yalçıner foi transcrito na ata da sessão.", recuo=0.0)
    g = Gabarito(nome, ["C36"], "negativo-pdf:Yalçıner+IRMÃ",
                 "Negativo em PDF: 'IRMÃ' em Times-Roman Base-14 (WinAnsi, coerente) e 'Yalçıner' em Nimbus Roman "
                 "embutida (Identity-H com ToUnicode do proprio PyMuPDF, coerente); nenhuma inconsistencia.")
    for t in ("IRMÃ", "Yalçıner"):
        g.item("texto_bloco", "T", pagina=1, texto=t, regra="o trecho aparece inalterado em block.text")
    for campo in ("mac_roman_for", "mac_roman_against", "utf8_as_1252", "detached_diacritics"):
        _sinal(g, 1, f"quality_signals.encoding_mismatch.{campo}", igual=0, ausente_equivale=0,
               regra="contador zerado (sinal ausente equivale a zero)")
    _aviso(g, 1, "encoding_mismatch_suspect", presente=False)
    _aviso(g, 1, "detached_diacritics_suspect", presente=False)
    g.dados["paginas"] = 1
    return d, g


NEGATIVOS_C36 = ["IRMÃ", "AMANHÃ", "SIMÕES", "São", "Yalçıner"]


def _f_c36_neg(palavra):
    slug = {"IRMÃ": "irma", "AMANHÃ": "amanha", "SIMÕES": "simoes", "São": "sao", "Yalçıner": "yalciner"}[palavra]
    nome = f"c36-neg-{slug}"
    texto = f"O parecer citado por {palavra} foi juntado aos autos na mesma data.\n"
    g = Gabarito(nome, ["C36"], f"negativo:{palavra}", f"TXT UTF-8 valido com '{palavra}' (negativo obrigatorio).")
    g.dados["camada_de_texto"] = None
    g.item("texto_decodificado", "D", texto=texto, codificacao="utf-8", method="utf8_valid",
           regra="texto igual ao esperado")
    _aviso(g, 1, "encoding_mismatch_suspect", presente=False)
    return Arquivo("txt", texto.encode("utf-8")), g


# -- C37: acento solto -----------------------------------------------------------------------------------------
C37_CASOS = [("company", "the company´s board", "en", True),
             ("shareholders", "shareholders´ equity", "en", True),
             ("dell", "dell´impresa", "it", True),
             ("latex", "Presta c¸ ˜ao", "pt", False)]


def _f_c37(slug, trecho, lingua, negativo):
    nome = f"c37-{slug}"
    frases = {"en": f"The minutes record that {trecho} approved the transaction without reservations.",
              "it": f"Il consiglio ha esaminato il bilancio {trecho} e ha approvato la relazione annuale.",
              "pt": f"A {trecho} de contas foi aprovada pela assembleia geral sem ressalvas."}
    frase = frases[lingua]
    d = Documento(nome)
    pg = d.pagina()
    pg.paragrafo(frase, recuo=0.0)
    if lingua == "pt":
        corpo_padrao(pg, 1, 1)
    g = Gabarito(nome, ["C37"], ("negativo:" if negativo else "positivo:") + trecho,
                 f"Frase com '{trecho}' em texto nativo ({'U+00B4' if negativo else 'U+00B8 e U+02DC'}).")
    g.item("texto_bloco", "T", pagina=1, texto=trecho,
           regra="o trecho aparece inalterado em block.text (nunca recomposto)")
    _aviso(g, 1, "detached_diacritics_suspect", presente=not negativo)
    if negativo:
        _sinal(g, 1, "quality_signals.encoding_mismatch.detached_diacritics", gate=False, igual=0,
               regra="se o sinal existir, o contador e zero")
    else:
        _sinal(g, 1, "quality_signals.encoding_mismatch.detached_diacritics", maior_que=0)
    g.dados["paginas"] = 1
    return d, g


def fixtures():
    fs = [f_c01, f_c02, f_c03, f_c04, f_c05, f_c06, f_c07, f_c08, f_c09, f_c10,
          f_c11, f_c12, f_c13, f_c14, f_c15_positiva]
    fs += [(lambda a=a: _f_c15_neg(*a)) for a in [(s, i, t, n, f) for s, i, t, n, f in NEGATIVOS_C15]]
    fs += [f_c16, f_c17, f_c18, f_c19, f_c20_paginas, f_c20_colunas, f_c21, f_c22]
    fs += [(lambda s=s, m=m: _f_c23(s, m)) for s, m in DECORACOES_C23]
    fs += [(lambda s=s: _f_c24(s)) for s in ("ausente", "coincidente", "divergente")]
    fs += [f_c25, f_c26]
    fs += [(lambda e=e: _f_c27(e)) for e in ("txt", "csv")]
    fs += [f_c28]
    fs += [(lambda s=s: _f_c29(s)) for s in ("utf8-bom", "utf16le-bom", "utf16be-bom", "utf8-sem-bom")]
    fs += [(lambda s=s: _f_c30(s)) for s in ("meta-charset", "http-equiv")]
    fs += [(lambda s=s, k=k: _f_c31(s, k)) for s, k in (("deslocado-29", 29), ("cesar-3", -3))]
    fs += [(lambda a=a: _f_c32(*a)) for a in _c32_textos()]
    fs += [(lambda s=s: _f_c33(s)) for s in ("corpo", "ilegivel", "curta")]
    fs += [(lambda m=m: _f_c34(m)) for m in (2, 3, 4, 5, 6, 7, 8, None, 1)]
    fs += [(lambda n=n: _f_c35(n)) for n in (False, True)]
    fs += [f_c36_pdf, f_c36_txt, f_c36_neg_pdf] + [(lambda p=p: _f_c36_neg(p)) for p in NEGATIVOS_C36]
    fs += [(lambda a=a: _f_c37(*a)) for a in C37_CASOS]
    return fs


def _json(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def gerar(saida: Path) -> dict:
    saida.mkdir(parents=True, exist_ok=True)
    versoes = {"pymupdf": fitz.VersionBind, "pillow": Image.__version__}
    entradas = []
    nomes = set()
    for f in fixtures():
        obj, gab = f()
        if gab.nome in nomes:
            raise ValueError(f"fixture repetida: {gab.nome}")
        nomes.add(gab.nome)
        if isinstance(obj, Documento):
            ext, dados = "pdf", obj.bytes()
            if obj.pdf.page_count != gab.dados["paginas"]:
                raise ValueError(f"{gab.nome}: paginas {obj.pdf.page_count} != {gab.dados['paginas']}")
            if obj.usa_fonte_u:
                gab.dados["fonte_embutida"] = FONTE_NIMBUS
        else:
            ext, dados = obj.ext, obj.dados
        arquivo = f"{gab.nome}.{ext}"
        gab.dados["arquivo"] = arquivo
        gab.dados["tipo_arquivo"] = ext
        gb = _json(gab.dados)
        (saida / arquivo).write_bytes(dados)
        (saida / (gab.nome + ".gabarito.json")).write_bytes(gb)
        entradas.append({"nome": gab.nome, "casos": gab.dados["casos"], "instancia": gab.dados["instancia"],
                         "suplementar": gab.dados.get("suplementar", False), "tipo_arquivo": ext,
                         "arquivo": arquivo, "arquivo_sha256": sha256(dados),
                         "gabarito": gab.nome + ".gabarito.json", "gabarito_sha256": sha256(gb),
                         "paginas": gab.dados["paginas"], "licenca_texto": LICENCA_SINTETICA,
                         "fonte_embutida": gab.dados.get("fonte_embutida")})
    manifesto = {"formato": FORMATO_MANIFESTO, "camada": "A",
                 "gerador": "benchmarks/corpus-a/gerar.py",
                 "gerador_sha256": sha256(Path(__file__).read_bytes()),
                 "lexico": "docs/pre-registro/lexico-comum.txt",
                 "lexico_sha256": sha256(LEXICO_ARQ.read_bytes()),
                 "versoes": versoes,
                 "regra": "a Camada A serve so aos casos criticos C1-C37 e a diagnosticos; nao compoe nenhum n da "
                          "secao 5 (pre-registro 11.1, 12.4.3-12.4.4 e 14.1)",
                 "fixtures": entradas}
    (saida / "manifesto.json").write_bytes(_json(manifesto))
    return manifesto


def main(argv=None):
    ap = argparse.ArgumentParser(description="Gera as fixtures da Camada A, os gabaritos e o manifesto.")
    ap.add_argument("--saida", required=True, type=Path, help="diretorio de saida")
    ap.add_argument("--atualizar-manifesto", action="store_true",
                    help="copia o manifesto gerado para benchmarks/corpus-a/manifesto.json (versionado)")
    a = ap.parse_args(argv)
    versoes = {"pymupdf": fitz.VersionBind, "pillow": Image.__version__}
    if versoes != VERSOES_ESPERADAS:
        print(f"aviso: versoes {versoes} diferem das fixadas {VERSOES_ESPERADAS}; os bytes podem divergir",
              file=sys.stderr)
    m = gerar(a.saida)
    if a.atualizar_manifesto:
        (Path(__file__).resolve().parent / "manifesto.json").write_bytes(_json(m))
    print(f"{len(m['fixtures'])} fixtures em {a.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
