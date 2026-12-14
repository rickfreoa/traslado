# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E3 (3.0.0): o oraculo benchmarks/corpus-a/avaliar.py aprova a saida certa e reprova a errada.

Saidas v2 sinteticas minimas, construidas a mao (nenhum codigo de src/): para cada tipo de item do gabarito, uma
saida aprovada e uma reprovada. No fim, um teste de ponta a ponta sobre fixtures reais do gerador."""
import copy
import importlib.util
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = Path(__file__).resolve().parents[1]
CORPUS = RAIZ / "benchmarks" / "corpus-a"
TEM = (CORPUS / "avaliar.py").is_file()


def _mod(nome):
    spec = importlib.util.spec_from_file_location(f"corpus_a_{nome}", CORPUS / f"{nome}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


_ids = itertools.count(1)


def bid():
    return "b-%032x" % next(_ids)


def aid():
    return "a-%032x" % next(_ids)


def nid():
    return "n-%032x" % next(_ids)


def rid():
    return "r-%032x" % next(_ids)


def bloco(pagina, texto, role="body", **kw):
    b = {"id": bid(), "page": pagina, "ordinal": 0, "bbox": [0, 0, 1, 1], "coord_system": "pdf_points",
         "text": texto, "role": role, "level": None, "engine": "teste", "warnings": []}
    b.update(kw)
    return b


def ancora(b, trecho, kind="footnote_call", ocorrencia=1, **mark):
    pos = -1
    for _ in range(ocorrencia):
        pos = b["text"].index(trecho, pos + 1)
    a = {"id": aid(), "kind": kind, "located": True, "text_start": pos, "text_end": pos + len(trecho),
         "evidence": ["superscript"], "confidence": 1.0}
    if kind == "footnote_call":
        a["mark"] = {"printed": trecho, "form": "digits", "presentation": "superscript",
                     "number": int(trecho) if trecho.isdigit() else None}
        a["mark"].update(mark)
    if kind == "object_position":
        a["text_end"] = a["text_start"]
    b.setdefault("anchors", []).append(a)
    return a


def pagina(i, blocos, labels=None, **kw):
    for k, b in enumerate(blocos):
        b["ordinal"] = k
    p = {"index": i, "width": 595, "height": 842, "rotation": 0, "route": "native",
         "labels": labels or {"declared": None, "observed": None, "inferred": None, "state": "unknown"},
         "blocks": blocos, "quality_signals": {}, "warnings": []}
    p.update(kw)
    return p


def documento(paginas, notas=(), relacoes=(), render_map=(), status="complete"):
    return {"schema_version": 2, "status": status, "pages": list(paginas), "notes": list(notas),
            "relations": list(relacoes), "render_map": list(render_map), "warnings": [], "sections": []}


def nota(*partes, printed="1"):
    return {"id": nid(), "mark": {"printed": printed, "form": "digits", "presentation": "inline", "number": None},
            "parts": [p["id"] for p in partes], "state": "confirmed"}


def link(b, a, n, state="confirmed", parte=None):
    return {"id": rid(), "type": "footnote_link", "from": b["id"], "to": parte or n["parts"][0], "state": state,
            "method": "teste", "evidence": ["superscript"], "from_anchor": a["id"], "to_note": n["id"]}


def rel(tipo, de, para, state="candidate", **kw):
    r = {"id": rid(), "type": tipo, "from": de, "to": para, "state": state, "method": "teste", "evidence": ["geometry"]}
    r.update(kw)
    return r


R = " Cadeias exatas comparadas com brancos colapsados e aparados nas bordas."


@unittest.skipUnless(TEM, "sem benchmarks/corpus-a/avaliar.py")
class AvaliarCorpusA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.av = _mod("avaliar")

    def ctx(self, doc, md="", erro=None, saida=None, fixture=None):
        return self.av.Contexto.de_objetos({"casos": ["CX"]}, doc, md, erro, saida, fixture)

    def par(self, item, bom, ruim, motivo=None):
        """bom e ruim: (doc, md) ou Contexto. Exige aprovado no bom e reprovado no ruim."""
        cb = bom if isinstance(bom, self.av.Contexto) else self.ctx(*bom)
        cr = ruim if isinstance(ruim, self.av.Contexto) else self.ctx(*ruim)
        ok, m = self.av.avaliar_item(item, cb)
        self.assertIs(ok, True, f"{item['tipo']} bom: {m}")
        ok, m = self.av.avaliar_item(item, cr)
        self.assertIs(ok, False, f"{item['tipo']} ruim aprovado: {m}")
        if motivo:
            self.assertTrue(m.startswith(motivo), m)
        return m

    # -- notas ------------------------------------------------------------------------------------------------
    def _ligacao(self, mudar=None):
        corpo = bloco(1, "O edital indicará data e hora da assembleia1, bem como a ordem do dia.")
        a = ancora(corpo, "1")
        n1b = bloco(1, "1 Edital publicado por três vezes, no mínimo.", "footnote")
        n1 = nota(n1b)
        rels = [link(corpo, a, n1)]
        if mudar:
            mudar(corpo, a, n1, rels)
        return documento([pagina(1, [corpo, n1b])], [n1], rels), ""

    ITEM_LIG = {"id": "x:L1", "tipo": "ligacao", "gate": True,
                "chamada": {"pagina": 1, "impressa": "1", "contexto_esq": "e hora da assembleia",
                            "mark": {"printed": "1", "form": "digits", "presentation": "superscript", "number": 1}},
                "nota": {"pagina": 1, "marca_impressa": "1", "inicio": "Edital publicado por três vezes, no mínim"},
                "estados_aceitos": ["confirmed"], "regra": "x." + R}

    def test_ligacao(self):
        self.par(self.ITEM_LIG, self._ligacao(), self._ligacao(lambda c, a, n, r: r.clear()), "ligacao_ausente")
        self.par(self.ITEM_LIG, self._ligacao(),
                 self._ligacao(lambda c, a, n, r: r[0].update(state="candidate")), "estado:candidate")
        self.par(self.ITEM_LIG, self._ligacao(),
                 self._ligacao(lambda c, a, n, r: a["mark"].update(form="asterisk")), "mark.form")
        self.par(self.ITEM_LIG, self._ligacao(),
                 self._ligacao(lambda c, a, n, r: a.update(text_start=None, text_end=None, located=False,
                                                           page=1, bbox=[0, 0, 1, 1])), "ancora_nao_localizada")

    def test_ligacao_proibida(self):
        item = {"id": "x:X1", "tipo": "ligacao_proibida", "gate": True, "chamada": self.ITEM_LIG["chamada"],
                "nota": self.ITEM_LIG["nota"], "motivo": "t", "regra": R}
        self.par(item, self._ligacao(lambda c, a, n, r: r.clear()), self._ligacao(), "ligacao_proibida_presente")
        corpo = bloco(1, "Neste ponto, a matéria é regulada pelo art.12 da lei sintética.")
        nb = bloco(1, "12 Nota tentadora.", "footnote")
        n = nota(nb, printed="12")
        a = ancora(corpo, "12")
        item2 = {"id": "x:X2", "tipo": "ligacao_proibida", "gate": True,
                 "chamada": {"pagina": 1, "trecho": "art.12", "contexto_esq": "ria é regulada pelo"},
                 "nota": {"pagina": 1, "marca_impressa": "12", "inicio": "Nota tentadora."}, "motivo": "t", "regra": R}
        ruim = documento([pagina(1, [corpo, nb])], [n], [link(corpo, a, n)])
        bom = documento([pagina(1, [corpo, nb])], [n], [])
        self.par(item2, (bom, ""), (ruim, ""))

    def test_ancora_proibida(self):
        item = {"id": "x:A1", "tipo": "ancora_proibida", "gate": True, "pagina": 1, "trecho": "art.12",
                "contexto_esq": "ria é regulada pelo", "contexto_dir": "da lei sintética e", "ocorrencia": 1,
                "negativo": "art.", "regra": R}
        texto = "Neste ponto, a matéria é regulada pelo art.12 da lei sintética e pela doutrina.12 Fim."
        bom = bloco(1, texto)
        ancora(bom, "12", ocorrencia=2)
        ruim = bloco(1, texto)
        ancora(ruim, "12", ocorrencia=1)
        self.par(item, (documento([pagina(1, [bom])]), ""), (documento([pagina(1, [ruim])]), ""), "ancora_no_negativo")
        self.par(item, (documento([pagina(1, [bom])]), ""),
                 (documento([pagina(1, [bloco(1, "outro texto")])]), ""), "trecho_ausente")

    def test_cardinalidade_e_sem_ligacao(self):
        corpo = bloco(1, "O recesso cabe ao acionista dissidente1 e ao dissidente1 da incorporação.")
        a1, a2 = ancora(corpo, "1", ocorrencia=1), ancora(corpo, "1", ocorrencia=2)
        nb = bloco(1, "1 Dissidente é quem votou contra.", "footnote")
        n = nota(nb)
        ref = {"pagina": 1, "marca_impressa": "1", "inicio": "Dissidente é quem votou contra."}
        item = {"id": "x:Q1", "tipo": "cardinalidade", "gate": True, "nota": ref, "footnote_links": 2, "regra": R}
        dois = documento([pagina(1, [corpo, nb])], [n], [link(corpo, a1, n), link(corpo, a2, n)])
        um = documento([pagina(1, [corpo, nb])], [n], [link(corpo, a1, n)])
        self.par(item, (dois, ""), (um, ""), "footnote_links:1")
        item2 = {"id": "x:S1", "tipo": "sem_ligacao", "gate": True, "nota": ref, "regra": R}
        self.par(item2, (documento([pagina(1, [corpo, nb])], [n], []), ""), (um, ""), "ligacao_presente")

    def test_nota_varios_paragrafos(self):
        item = {"id": "x:N1", "tipo": "nota", "gate": True, "pagina": 1, "marca_impressa": "1",
                "inicio": "O abuso de poder", "contem": ["Em segundo parágrafo, a nota registra"], "partes_min": 1,
                "regra": R}
        p1 = bloco(1, "1 O abuso de poder de controle.", "footnote")
        p2 = bloco(1, "Em segundo parágrafo, a nota registra a reparação.", "footnote")
        bom = documento([pagina(1, [p1, p2])], [nota(p1, p2)])
        ruim = documento([pagina(1, [p1, p2])], [nota(p1), nota(p2)])
        self.par(item, (bom, ""), (ruim, ""), "paragrafo_fora_da_nota")

    def _c18(self, forma):
        n1a = bloco(1, "1 Na cisão parcial, a sociedade cindida subsiste.", "footnote")
        cont = bloco(2, "de noventa dias, contado da publicação dos atos.", "footnote")
        n2b = bloco(2, "2 Oposição por notificação.", "footnote")
        n2 = nota(n2b, printed="2")
        if forma == "A":
            n1, rels = nota(n1a, cont), [rel("continuation", n1a["id"], cont["id"], "confirmed")]
        elif forma == "B":
            n1, rels = nota(n1a), [rel("continuation", n1a["id"], cont["id"], "candidate")]
        elif forma == "A_sem_confirmed":
            n1, rels = nota(n1a, cont), [rel("continuation", n1a["id"], cont["id"], "candidate")]
        else:  # continuacao como parte da nota 2
            n1, rels = nota(n1a), []
            n2 = nota(cont, n2b, printed="2")
        return documento([pagina(1, [n1a]), pagina(2, [cont, n2b])], [n1, n2], rels), ""

    def test_continuacao_nota_formas_a_b(self):
        item = {"id": "x:C1", "tipo": "continuacao_nota", "gate": True,
                "nota": {"pagina": 1, "marca_impressa": "1", "inicio": "Na cisão parcial, a sociedade cindida su"},
                "continuacao": {"pagina": 2, "inicio": "de noventa dias, contado da publicação d"},
                "aceitas": [{"forma": "A"}, {"forma": "B"}], "proibido": [], "regra": R}
        self.par(item, self._c18("A"), self._c18("A_sem_confirmed"), "parte_sem_continuation_confirmed")
        self.par(item, self._c18("B"), self._c18("nota2"), "continuacao_em_outra_nota")

    def test_marca_e_ordem(self):
        item = {"id": "x:O1", "tipo": "marca_e_ordem", "gate": True, "pagina": 1, "corpo_antes": "A diretoria apresentou",
                "itens": [{"marca": "1", "texto": "Considerando a necessidade"},
                          {"marca": "2", "texto": "Considerando a oportunidade"}], "regra": R}
        bom = "A diretoria apresentou as razões.\n\n**1.** Considerando a necessidade.\n\n[2] Considerando a oportunidade.\n"
        sem_marca = "A diretoria apresentou as razões.\n\nConsiderando a necessidade.\n\n2 Considerando a oportunidade.\n"
        trocado = "A diretoria apresentou as razões.\n\n2 Considerando a oportunidade.\n\n1 Considerando a necessidade.\n"
        d = documento([pagina(1, [])])
        self.par(item, (d, bom), (d, sem_marca), "marca_ou_ordem:1")
        self.par(item, (d, bom), (d, trocado), "marca_ou_ordem:2")

    # -- paginas e rotulos ----------------------------------------------------------------------------------------
    def test_rotulo_pagina(self):
        lb = lambda **k: dict({"declared": None, "observed": None, "inferred": None, "state": "unknown"}, **k)
        item = {"id": "x:P1", "tipo": "rotulo_pagina", "gate": True, "pagina": 1, "declared": "1", "observed": "21",
                "state_aceitos": ["divergent"], "divergence": "nao_nulo", "regra": R}
        bom = documento([pagina(1, [], lb(declared="1", observed="21", state="divergent", divergence="1 x 21"))])
        ruim = documento([pagina(1, [], lb(declared="1", observed="21", state="confirmed"))])
        self.par(item, (bom, ""), (ruim, ""), "state:confirmed")
        item2 = {"id": "x:P2", "tipo": "rotulo_pagina", "gate": True, "pagina": 1, "declared": None,
                 "state_proibidos": ["confirmed"], "regra": R}
        self.par(item2, (documento([pagina(1, [], lb())]), ""),
                 (documento([pagina(1, [], lb(declared="1", state="confirmed"))]), ""), "declared")
        sem = documento([pagina(1, [])])
        del sem["pages"][0]["labels"]
        self.assertEqual(self.av.avaliar_item(item2, self.ctx(sem)), (False, "campo_ausente:page.labels"))

    def test_sem_deslocamento_e_sem_confirmed(self):
        lb = lambda v, s="confirmed": {"declared": v, "observed": v, "inferred": None, "state": s}
        item = {"id": "x:S1", "tipo": "sem_deslocamento", "gate": True, "folios": ["i", "1"], "regra": R}
        self.par(item, (documento([pagina(1, [], lb("i")), pagina(2, [], lb("1"))]), ""),
                 (documento([pagina(1, [], lb("i")), pagina(2, [], lb("2"))]), ""), "deslocado:p2")
        item2 = {"id": "x:Z1", "tipo": "sem_confirmed", "gate": True, "regra": R}
        self.par(item2, (documento([pagina(1, [], lb(None, "unknown"))]), ""),
                 (documento([pagina(1, [], lb("1"))]), ""), "confirmed:p1")

    def test_paginas_vazia_escaneada_conversao(self):
        tres = documento([pagina(1, [bloco(1, "a")]), pagina(2, []), pagina(3, [bloco(3, "c")])])
        dois = documento([pagina(1, [bloco(1, "a")]), pagina(2, [bloco(2, "b")])])
        self.par({"id": "x:N1", "tipo": "paginas", "gate": True, "paginas": 3, "regra": R}, (tres, ""), (dois, ""))
        self.par({"id": "x:V1", "tipo": "pagina_vazia", "gate": True, "pagina": 2, "regra": R}, (tres, ""), (dois, ""))
        item = {"id": "x:E1", "tipo": "pagina_escaneada", "gate": True, "pagina": 1,
                "regra": "route 'ocr' ou quality_signals.page_image.in_source true; ao menos um bloco de texto." + R}
        scan = documento([pagina(1, [bloco(1, "texto")], route="ocr")])
        nativa = documento([pagina(1, [bloco(1, "texto")])])
        self.par(item, (scan, ""), (nativa, ""), "rota")
        self.par(item, (scan, ""), (documento([pagina(1, [], route="ocr")]), ""), "sem_bloco")
        conv = {"id": "x:K1", "tipo": "conversao", "gate": True, "status_aceitos": ["complete", "partial"],
                "paginas": 2, "regra": R}
        fb = copy.deepcopy(dois)
        fb["pages"][1]["quality_signals"]["fallback_reason"] = "layout"
        with mock.patch.object(self.av, "validar_v2", return_value=[]):
            self.par(conv, self.ctx(dois), self.ctx(fb), "fallback_sem_aviso")
            self.par(conv, self.ctx(dois), self.ctx(None, "", {"codigo": "exit_1"}), "conversao_falhou")
        with mock.patch.object(self.av, "validar_v2", return_value=["schema"]):
            self.assertEqual(self.av.avaliar_item(conv, self.ctx(dois)), (False, "v2_invalido:schema"))

    # -- papeis, estrutura e Markdown ------------------------------------------------------------------------------
    def test_papel(self):
        item = {"id": "x:R1", "tipo": "papel", "gate": True, "pagina": 2, "texto": "Da Sociedade Anônima",
                "roles_proibidos": ["heading"], "regra": R}
        self.par(item, (documento([pagina(1, []), pagina(2, [bloco(2, "Da Sociedade Anônima", "furniture")])]), ""),
                 (documento([pagina(1, []), pagina(2, [bloco(2, "Da Sociedade Anônima", "heading", level=1)])]), ""),
                 "role_proibido:heading")
        item2 = {"id": "x:R2", "tipo": "papel", "gate": True, "pagina": 1, "texto": "Revista", "role": "furniture",
                 "regra": R}
        self.par(item2, (documento([pagina(1, [bloco(1, "Revista", "furniture")])]), ""),
                 (documento([pagina(1, [bloco(1, "Revista")])]), ""), "role:body")

    def test_textos_no_markdown(self):
        d = documento([pagina(1, [])])
        casos = [
            ({"tipo": "texto_presente", "pagina": 1, "textos": ["Prazo", "8 dias"]}, "| Prazo |\n| 8   dias |", "| 8 dias |"),
            ({"tipo": "palavra_integra", "texto": "sócio-gerente", "proibidas": ["sócio- gerente"]},
             "o sócio-gerente", "o sócio- gerente"),
            ({"tipo": "titulos_md", "texto": "Da Sociedade", "contagem": 1}, "# Da Sociedade\ntexto",
             "# Da Sociedade\n## Da Sociedade"),
            ({"tipo": "texto_md_contagem", "texto": "Fica assegurado", "contagem": 2},
             "Fica assegurado.\n\nFica   assegurado.", "Fica assegurado."),
            ({"tipo": "ordem", "pagina": 1, "sequencia": ["esquerda um", "direita um"]},
             "esquerda um\n\ndireita um", "direita um\n\nesquerda um"),
            ({"tipo": "nao_fundido", "pagina": 2, "texto": "de noventa dias", "corpo_vizinho": "garantias"},
             "as garantias.\n\nde noventa dias", "as garantias. de noventa dias"),
        ]
        for k, (item, bom, ruim) in enumerate(casos):
            item = dict(item, id=f"x:M{k}", gate=True, regra=R)
            with self.subTest(tipo=item["tipo"]):
                self.par(item, (d, bom), (d, ruim))

    def test_celula_mesclada(self):
        item = {"id": "x:M1", "tipo": "celula_mesclada", "gate": True, "pagina": 1, "texto": "Prazo",
                "abrange": ["Início", "Término"], "regra": R}
        com = documento([pagina(1, [bloco(1, "Ato Prazo", "table", rows=[["Ato", "Prazo", ""], ["", "Início", "Término"]])])])
        sem = documento([pagina(1, [bloco(1, "Ato", "table", rows=[["Ato", "", ""], ["", "Início", "Término"]])])])
        self.par(item, (com, ""), (sem, ""), "celula_mesclada_ausente")

    def test_juncao(self):
        item = {"id": "x:J1", "tipo": "juncao", "gate": True, "pagina_inicio": 1, "pagina_fim": 2,
                "antes": "administra-", "depois": "ção", "unido": "pela administração no período", "removido": "-",
                "fragmentos_min": 2, "regra": R}
        texto = "praticados pela administra-\nção no período"
        def doc(com_removed=True, frags=True):
            b = bloco(1, texto)
            if frags:
                b["fragments"] = [{"page": 1, "bbox": [0, 0, 1, 1], "block_id": b["id"], "text_start": 0, "text_end": 27},
                                  {"page": 2, "bbox": [0, 0, 1, 1], "block_id": b["id"], "text_start": 28,
                                   "text_end": len(texto)}]
            rm = {"char_start": 0, "char_end": 40, "block_id": b["id"], "transform": "soft_hyphen_join",
                  "source_start": 0, "source_end": len(texto)}
            if com_removed:
                rm["removed"] = [{"text_start": 26, "text_end": 27}]
            return documento([pagina(1, [b]), pagina(2, [])], render_map=[rm])
        md = "praticados pela administração no período"
        self.par(item, (doc(), md), (doc(com_removed=False), md), "hifen_fora_de_removed")
        self.par(item, (doc(), md), (doc(frags=False), md), "sem_bloco_com_fragmentos")
        self.par(item, (doc(), md), (doc(), "pela administra-ção no período"), "md_sem_juncao")

    def test_alternativas_formas_a_b(self):
        item = {"id": "x:A1", "tipo": "alternativas", "gate": True, "pagina": 1, "antes": "cuja composição",
                "depois": "é definida pelo regimento", "legenda": "Figura 1. Organograma.", "aceitas": [],
                "proibido": [], "regra": R}
        fig = bloco(1, "", "figure")
        leg = bloco(1, "Figura 1. Organograma.", "caption")
        texto = "três comitês, cuja composição é definida pelo regimento interno."
        a_bloco = bloco(1, texto)
        a_bloco["fragments"] = [{"page": 1, "bbox": [0, 0, 1, 1], "block_id": a_bloco["id"], "text_start": 0, "text_end": 30},
                                {"page": 1, "bbox": [0, 0, 1, 1], "block_id": a_bloco["id"], "text_start": 30,
                                 "text_end": len(texto)}]
        anc = ancora(a_bloco, "é definida", kind="object_position")
        forma_a = documento([pagina(1, [a_bloco, fig, leg])],
                            relacoes=[rel("anchored_in", a_bloco["id"], fig["id"], "confirmed", from_anchor=anc["id"])])
        x, y = bloco(1, "três comitês, cuja composição"), bloco(1, "é definida pelo regimento interno.")
        forma_b = documento([pagina(1, [x, fig, leg, y])], relacoes=[rel("continuation", x["id"], y["id"])])
        sem_rel = documento([pagina(1, [x, fig, leg, y])])
        self.par(item, (forma_a, ""), (sem_rel, ""), "nem_A_nem_B")
        self.par(item, (forma_b, ""), (documento([pagina(1, [x, fig, y])],
                                                 relacoes=[rel("continuation", x["id"], y["id"], "confirmed")]), ""))
        z = bloco(1, "três comitês, cuja composição Figura 1. Organograma. é definida pelo regimento interno.")
        self.par(item, (forma_b, ""), (documento([pagina(1, [z, fig])]), ""), "legenda_no_paragrafo")

    def test_fronteira(self):
        item = {"id": "x:B1", "tipo": "fronteira", "gate": True, "pagina": 1, "antes": "expressão seguinte:",
                "depois": "VR = VP × (1 + i) ^ n", "regra": R}
        self.par(item, (documento([pagina(1, [bloco(1, "pela expressão seguinte:"), bloco(1, "VR = VP × (1 + i) ^ n")])]), ""),
                 (documento([pagina(1, [bloco(1, "pela expressão seguinte: VR = VP × (1 + i) ^ n")])]), ""), "mesmo_bloco")

    def test_repeticao_ocr(self):
        linha = "Os administradores tomaram posse."
        item = {"id": "x:D1", "tipo": "repeticao_ocr", "gate": True, "pagina": 1, "texto_repetido": linha,
                "repeticoes_na_imagem": 3, "max_ocorrencias_md": 1, "regra": R}
        def doc(aviso=True, no_mapa=False):
            rep = bloco(1, " ".join([linha] * 3))
            outro = bloco(1, "Termo de posse.")
            rm = [{"char_start": 0, "char_end": 15, "block_id": outro["id"], "transform": "literal",
                   "source_start": 0, "source_end": 15}]
            if no_mapa:
                rm.append({"char_start": 16, "char_end": 20, "block_id": rep["id"], "transform": "literal",
                           "source_start": 0, "source_end": 4})
            return documento([pagina(1, [outro, rep], route="ocr",
                                     quality_signals={"ocr": {"repetition": 0.8 if aviso else 0.0}})], render_map=rm)
        self.par(item, (doc(), "Termo de posse."), (doc(aviso=False), "Termo de posse."), "sem_aviso")
        self.par(item, (doc(), "Termo de posse."), (doc(no_mapa=True), "Termo de posse."), "repeticao_no_render_map")
        self.par(item, (doc(), linha), (doc(), linha + "\n" + linha), "md_ocorrencias")

    def test_carimbo(self):
        c = "Documento assinado eletronicamente por Servidor Sintético, em 01/12/2026"
        item = {"id": "x:S1", "tipo": "carimbo", "gate": True, "pagina": 1, "texto": c, "direction": 90,
                "role": "furniture", "regra": R}
        bom = documento([pagina(1, [bloco(1, "Corpo do despacho."), bloco(1, c, "furniture", direction=90)])])
        no_corpo = documento([pagina(1, [bloco(1, "Corpo do despacho. Documento assinado eletronicamente"),
                                         bloco(1, c, "furniture", direction=90)])])
        sem_dir = documento([pagina(1, [bloco(1, c, "furniture")])])
        self.par(item, (bom, ""), (no_corpo, ""), "carimbo_fora_do_mobiliario")
        self.par(item, (bom, ""), (sem_dir, ""), "sem_bloco_girado")

    # -- emenda mkd: sinais, avisos, fontes de texto e imagem ---------------------------------------------------------
    def test_sinal_condicoes(self):
        def doc(qs):
            return documento([pagina(1, [], quality_signals=qs)])
        base = {"id": "x:Q", "tipo": "sinal", "gate": True, "pagina": 1, "regra": R}
        casos = [
            (dict(caminho="quality_signals.text.shifted_alphabet.k", igual=29),
             {"text": {"shifted_alphabet": {"k": 29}}}, {"text": {"shifted_alphabet": {"k": -3}}}),
            (dict(caminho="quality_signals.text.shifted_alphabet", nulo=True),
             {"text": {"shifted_alphabet": None}}, {"text": {"shifted_alphabet": {"k": 3}}}),
            (dict(caminho="quality_signals.text.common_word_ratio", menor_que=0.02),
             {"text": {"common_word_ratio": 0.0}}, {"text": {"common_word_ratio": 0.3}}),
            (dict(caminho="quality_signals.text.shifted_alphabet.ratio_after", maior_ou_igual=0.10),
             {"text": {"shifted_alphabet": {"ratio_after": 0.46}}}, {"text": {"shifted_alphabet": {"ratio_after": 0.05}}}),
            (dict(caminho="quality_signals.text.private_use_ratio", maior_que=0.0),
             {"text": {"private_use_ratio": 0.01}}, {"text": {"private_use_ratio": 0.0}}),
            (dict(caminho="quality_signals.text.private_use_ratio", aproximado=0.5, tolerancia=1e-6),
             {"text": {"private_use_ratio": 0.5}}, {"text": {"private_use_ratio": 0.49}}),
            (dict(caminho="quality_signals.source_encoding.name", em=["cp1252", "windows-1252"], canonicos=["cp1252"]),
             {"source_encoding": {"name": "Windows-1252"}}, {"source_encoding": {"name": "latin-1"}}),
            (dict(caminho="quality_signals.encoding_mismatch",
                  algum_maior_que={"campos": ["mac_roman_for", "mac_roman_against"], "valor": 0}),
             {"encoding_mismatch": {"mac_roman_for": 0, "mac_roman_against": 2}},
             {"encoding_mismatch": {"mac_roman_for": 0, "mac_roman_against": 0}}),
            (dict(caminho="quality_signals.encoding_mismatch.utf8_as_1252", igual=0, ausente_equivale=0),
             {}, {"encoding_mismatch": {"utf8_as_1252": 1}}),
            (dict(caminho="quality_signals.image_orientation.applied", igual=True),
             {"image_orientation": {"exif": 6, "applied": True}}, {"image_orientation": {"exif": 6, "applied": 1}}),
            (dict(caminho="quality_signals.image_orientation.exif", igual=None),
             {"image_orientation": {"exif": None, "applied": False}}, {"image_orientation": {"exif": 1, "applied": False}}),
        ]
        for k, (cond, bom, ruim) in enumerate(casos):
            with self.subTest(k=k, cond=cond):
                self.par(dict(base, **cond), (doc(bom), ""), (doc(ruim), ""))
        ok, m = self.av.avaliar_item(dict(base, **casos[0][0]), self.ctx(doc({})))
        self.assertEqual((ok, m), (False, "campo_ausente:quality_signals.text"))
        opcional = dict(base, caminho="quality_signals.encoding_mismatch.detached_diacritics", igual=0,
                        regra="se o sinal existir, o contador e zero." + R)
        self.assertIs(self.av.avaliar_item(opcional, self.ctx(doc({})))[0], True)

    def test_aviso_e_sem_avisos(self):
        def doc(*w):
            return documento([pagina(1, [], warnings=list(w))])
        item = {"id": "x:W1", "tipo": "aviso", "gate": True, "pagina": 1, "codigo": "source_encoding_inferred",
                "presente": True, "onde": "page.warnings", "regra": R}
        self.par(item, (doc("source_encoding_inferred"), ""), (doc(), ""), "aviso_ausente")
        self.par(dict(item, presente=False), (doc(), ""), (doc("source_encoding_inferred"), ""), "aviso_presente")
        item2 = {"id": "x:Z1", "tipo": "sem_avisos", "gate": True, "pagina": 1, "regra": R}
        self.par(item2, (doc("outro"), ""), (doc("encoding_mismatch_suspect"), ""))

    def test_textos_de_blocos(self):
        casos = [
            ({"tipo": "texto_decodificado", "texto": "Ação  de\nresponsabilidade", "codificacao": "utf-8", "method": "bom"},
             [bloco(1, "Ação de"), bloco(1, "responsabilidade")], [bloco(1, "AÃ§Ã£o de responsabilidade")]),
            ({"tipo": "texto_proibido", "textos": ["AÃ§Ã£o"]}, [bloco(1, "Ação")], [bloco(1, "AÃ§Ã£o")]),
            ({"tipo": "texto_nativo", "pagina": 1, "observado": "$ /HL 'DV", "legivel": "A Lei Das"},
             [bloco(1, "$ /HL"), bloco(1, "'DV")], [bloco(1, "A Lei Das")]),
            ({"tipo": "texto_bloco", "pagina": 1, "texto": "the company´s board"},
             [bloco(1, "that the company´s board approved")], [bloco(1, "that the companý s board approved")]),
            ({"tipo": "texto_ocr", "linhas": ["ATA DA ASSEMBLEIA", "Aprovada"]},
             [bloco(1, "ATA DA ASSEMBLEIA\nAprovada")], [bloco(1, "ATA DA ASSEMBLE1A Aprovada")]),
        ]
        for k, (item, bons, ruins) in enumerate(casos):
            item = dict(item, id=f"x:T{k}", gate=True, regra=R)
            with self.subTest(tipo=item["tipo"]):
                self.par(item, (documento([pagina(1, bons)]), ""), (documento([pagina(1, ruins)]), ""))
        ufffd = {"id": "x:T9", "tipo": "texto_decodificado", "gate": True, "texto": "Ação", "codificacao": "utf-8",
                 "method": "bom", "regra": R}
        self.par(ufffd, (documento([pagina(1, [bloco(1, "Ação")])]), "Ação"),
                 (documento([pagina(1, [bloco(1, "Ação")])]), "A�"), "U+FFFD")
        csv = {"id": "x:T8", "tipo": "texto_decodificado", "gate": True, "texto": "Ato;Prazo\nCessão;30 dias\n",
               "codificacao": "windows-1252", "method": "fallback", "regra": R}
        tab = lambda rows: documento([pagina(1, [bloco(1, "x", "table", rows=rows)])])
        self.par(csv, (tab([["Ato", "Prazo"], ["Cessão", "30 dias"]]), ""), (tab([["Ato", "Prazo"], ["Cessao", "30 dias"]]), ""))

    def test_resultado_malformed(self):
        item = {"id": "x:K1", "tipo": "resultado", "gate": True, "esperado": "malformed", "proibido_em_saida": "�",
                "regra": R}
        with tempfile.TemporaryDirectory() as t:
            boa, ruim = Path(t) / "boa", Path(t) / "ruim"
            for d in (boa, ruim):
                d.mkdir()
                (d / "erro.json").write_text('{"codigo": "malformed"}', encoding="utf-8")
            (ruim / "document.md").write_text("Texto inv�lido", encoding="utf-8")
            self.par(item, self.ctx(None, None, {"codigo": "malformed"}, boa),
                     self.ctx(None, None, {"codigo": "malformed"}, ruim), "U+FFFD")
            self.par(item, self.ctx(None, None, {"codigo": "malformed"}, boa),
                     self.ctx(documento([pagina(1, [])]), "", None, boa), "sem_erro")

    def _jpeg_exif(self, t, marca):
        from PIL import Image, ImageDraw
        reta = Image.new("L", (84, 26), 255)
        ImageDraw.Draw(reta).rectangle((2, 2, 30, 12), fill=0)  # assimetrica: espelho e giro mudam os pixels
        transp = {2: Image.Transpose.FLIP_LEFT_RIGHT, 6: Image.Transpose.ROTATE_90}
        gravada = reta.transpose(transp[marca]) if marca in transp else reta
        exif = Image.Exif()
        kw = {}
        if marca:
            exif[0x0112] = marca
            kw["exif"] = exif.tobytes()
        entrada = t / f"entrada-{marca}.jpg"
        gravada.save(entrada, format="JPEG", quality=95, **kw)
        return reta, gravada, entrada

    def test_imagem(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "assets").mkdir()
            doc = lambda nome: documento([pagina(1, [bloco(1, "", "figure", asset=f"assets/{nome}")])])
            for marca in (6, 2):
                reta, gravada, entrada = self._jpeg_exif(t, marca)
                reta.save(t / "assets" / f"certa{marca}.png")
                gravada.save(t / "assets" / f"bruta{marca}.png")
                reta.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(t / "assets" / f"espelho{marca}.png")
                item = {"id": "x:I1", "tipo": "imagem", "gate": True, "largura_exibida": reta.width,
                        "altura_exibida": reta.height, "largura_gravada": gravada.width,
                        "altura_gravada": gravada.height, "inalterada": False, "regra": R}
                with self.subTest(marca=marca):
                    m = self.par(item, self.ctx(doc(f"certa{marca}.png"), "", None, t, entrada),
                                 self.ctx(doc(f"bruta{marca}.png"), "", None, t, entrada))
                    self.assertTrue(m.startswith("dimensoes" if marca == 6 else "pixels_divergem"), m)
                    self.par(item, self.ctx(doc(f"certa{marca}.png"), "", None, t, entrada),
                             self.ctx(doc(f"espelho{marca}.png"), "", None, t, entrada), "pixels_divergem")
            self.assertEqual(self.av.avaliar_item(item, self.ctx(documento([pagina(1, [])]), "", None, t, entrada)),
                             (False, "campo_ausente:block.asset"))
            reta, gravada, entrada = self._jpeg_exif(t, None)
            Image.open(entrada).save(t / "assets" / "igual.png")
            Image.new("L", reta.size, 0).save(t / "assets" / "preta.png")
            inal = dict(item, largura_exibida=reta.width, altura_exibida=reta.height, largura_gravada=reta.width,
                        altura_gravada=reta.height, inalterada=True)
            self.par(inal, self.ctx(doc("igual.png"), "", None, t, entrada),
                     self.ctx(doc("preta.png"), "", None, t, entrada), "pixels")

    # -- revisao cega: correcoes ------------------------------------------------------------------------------------
    def test_casos_sem_fixture_sai_2(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "manifesto.json").write_text(json.dumps({"fixtures": [
                {"nome": "c06-x", "casos": ["C6"], "arquivo": "c06-x.pdf", "gabarito": "c06-x.gabarito.json"}]}),
                encoding="utf-8")
            rc = self.av.main(["--fixtures", str(t), "--saidas", str(t / "sv"), "--casos", "C30",
                               "--json", str(t / "r.json")])
            self.assertEqual(rc, 2)
            self.assertIs(json.loads((t / "r.json").read_text(encoding="utf-8"))["aprovado"], False)

    def test_executar_preserva_caminho_windows(self):
        cmd = r'C:\Python313\python.exe -m traslado convert --schema 2'
        self.assertEqual(self.av.montar_comando(cmd, None, "E", "S", windows=True)[0], r"C:\Python313\python.exe")
        lista = self.av.montar_comando(None, json.dumps([r"C:\P\py.exe", "-m", "traslado"]), "E", "S", windows=False)
        self.assertEqual(lista, [r"C:\P\py.exe", "-m", "traslado", "E", "S"])
        self.assertEqual(self.av.montar_comando("py -m t", None, "E", "S", windows=False), ["py", "-m", "t", "E", "S"])

    def test_resultado_pelo_stdout_da_cli(self):
        item = {"id": "x:K1", "tipo": "resultado", "gate": True, "esperado": "malformed", "proibido_em_saida": "\ufffd",
                "regra": R}
        with tempfile.TemporaryDirectory() as t:
            sv = Path(t) / "sv"
            stdout = json.dumps({"files": [{"input": "c28.txt", "status": "failed", "error": "x",
                                            "error_code": "malformed"}]})
            self.av.registrar_execucao(sv, 3, stdout, "")
            self.assertEqual(json.loads((sv / "erro.json").read_text())["codigo"], "malformed")
            ctx = self.av.Contexto({"casos": ["C28"]}, sv, None)
            self.assertEqual(self.av.avaliar_item(item, ctx), (True, "ok"))
            sv2 = Path(t) / "sv2"
            self.av.registrar_execucao(sv2, 0, '{"status": "failed", "error_code": "internal"}\n', "")
            self.assertEqual(self.av.avaliar_item(item, self.av.Contexto({"casos": ["C28"]}, sv2, None))[1],
                             "codigo:internal")

    def test_resultado_varre_so_saidas_do_conversor(self):
        item = {"id": "x:K1", "tipo": "resultado", "gate": True, "esperado": "malformed", "proibido_em_saida": "\ufffd",
                "regra": R}
        with tempfile.TemporaryDirectory() as t:
            sv = Path(t)
            (sv / "erro.json").write_text(json.dumps({"codigo": "malformed", "error": "byte \ufffd"}), encoding="utf-8")
            (sv / "cli-stdout.txt").write_text('{"error": "inv\ufffdlido"}', encoding="utf-8")
            (sv / "outro.log").write_text("\ufffd", encoding="utf-8")
            ctx = self.ctx(None, None, {"codigo": "malformed"}, sv)
            self.assertEqual(self.av.avaliar_item(item, ctx), (True, "ok"))
            (sv / "assets").mkdir()
            (sv / "assets" / "t.txt").write_text("a\ufffd", encoding="utf-8")
            self.assertEqual(self.av.avaliar_item(item, ctx), (False, "U+FFFD_em:t.txt"))

    def test_repeticao_aviso_explicito_e_blocos_consecutivos(self):
        linha = "Os administradores tomaram posse."
        item = {"id": "x:D1", "tipo": "repeticao_ocr", "gate": True, "pagina": 1, "texto_repetido": linha,
                "repeticoes_na_imagem": 3, "max_ocorrencias_md": 1, "regra": R}
        def doc(avisos=(), qs=None, consecutivos=False):
            reps = [bloco(1, linha) for _ in range(3)] if consecutivos else [bloco(1, " ".join([linha] * 3))]
            return documento([pagina(1, [bloco(1, "Termo.")] + reps, route="ocr", warnings=list(avisos),
                                     quality_signals=qs or {})])
        # so o campo do contrato decide; codigo de aviso e diagnostico
        self.par(item, (doc(qs={"ocr": {"repetition": 0.9}}), ""), (doc(["ocr_repetition_suspect"]), ""),
                 "sem_aviso_de_repeticao")
        self.par(item, (doc(qs={"ocr": {"repetition": 0.9}}), ""), (doc(qs={"ocr": {"repetition": 0}}), ""),
                 "sem_aviso_de_repeticao")
        self.par(item, (doc(qs={"ocr": {"repetition": 0.9}}), ""), (doc(qs={"ocr": {"repetition": True}}), ""),
                 "sem_aviso_de_repeticao")
        ok, m = self.av.avaliar_item(item, self.ctx(doc(["ocr_repetition_suspect"])))
        self.assertIn("diagnostico", m)
        self.assertEqual(self.av.avaliar_item(item, self.ctx(doc(qs={"ocr": {"repetition": 0.5}}, consecutivos=True)))[0],
                         True)

    def test_carimbo_fora_de_qualquer_papel_nao_furniture(self):
        c = "Documento assinado eletronicamente por Servidor Sintético, em 01/12/2026"
        item = {"id": "x:S1", "tipo": "carimbo", "gate": True, "pagina": 1, "texto": c, "direction": 90,
                "role": "furniture", "regra": R}
        girado = bloco(1, c, "furniture", direction=90)
        self.par(item, (documento([pagina(1, [bloco(1, "Corpo."), girado])]), ""),
                 (documento([pagina(1, [bloco(1, "Documento assinado eletronicamente", "unknown"), girado])]), ""),
                 "carimbo_fora_do_mobiliario")

    def _negativo_nao_localizado(self, com_link):
        corpo = bloco(1, "Neste ponto, a matéria é regulada pelo art.12 da lei sintética e pela doutrina.12 Fim.")
        legit = ancora(corpo, "12", ocorrencia=2, presentation="flattened")
        nb = bloco(1, "12 Nota tentadora.", "footnote")
        n = nota(nb, printed="12")
        solta = {"id": aid(), "kind": "footnote_call", "located": False, "text_start": None, "text_end": None,
                 "page": 1, "bbox": [0, 0, 1, 1], "evidence": ["flattened_pattern"], "confidence": 0.5,
                 "mark": {"printed": "12", "form": "digits", "presentation": "flattened", "number": 12}}
        corpo["anchors"].append(solta)
        rels = [link(corpo, legit, n)] + ([link(corpo, solta, n)] if com_link else [])
        return documento([pagina(1, [corpo, nb])], [n], rels)

    def test_proibidas_consideram_ancora_nao_localizada(self):
        gab = {"casos": ["C15"], "itens": [{"tipo": "ligacao", "chamada": {"pagina": 1, "impressa": "12",
                                                                           "mark": {"number": 12}},
                                            "nota": {"pagina": 1, "marca_impressa": "12", "inicio": "Nota tentadora."}}]}
        a = {"id": "x:A1", "tipo": "ancora_proibida", "gate": True, "pagina": 1, "trecho": "art.12",
             "contexto_esq": "ria é regulada pelo", "contexto_dir": "da lei sintética e", "ocorrencia": 1,
             "negativo": "art.", "regra": R}
        x = {"id": "x:X1", "tipo": "ligacao_proibida", "gate": True,
             "chamada": {"pagina": 1, "trecho": "art.12", "contexto_esq": "ria é regulada pelo"},
             "nota": {"pagina": 1, "marca_impressa": "12", "inicio": "Nota tentadora."}, "motivo": "t", "regra": R}
        for item in (a, x):
            with self.subTest(tipo=item["tipo"]):
                bom = self.av.Contexto.de_objetos(gab, self._negativo_nao_localizado(False), "")
                ruim = self.av.Contexto.de_objetos(gab, self._negativo_nao_localizado(True), "")
                self.par(item, bom, ruim, "ancora_nao_localizada_ligada")

    def test_proibidas_nao_localizada_com_outra_marca(self):
        gab = {"casos": ["C15"], "itens": [{"tipo": "ligacao", "chamada": {"pagina": 1, "impressa": "12",
                                                                           "mark": {"number": 12}},
                                            "nota": {"pagina": 1, "marca_impressa": "12", "inicio": "Nota tentadora."}}]}
        doc = self._negativo_nao_localizado(True)
        solta = doc["pages"][0]["blocks"][0]["anchors"][-1]
        solta["mark"].update(printed="7", number=7)
        a = {"id": "x:A1", "tipo": "ancora_proibida", "gate": True, "pagina": 1, "trecho": "art.12",
             "contexto_esq": "ria é regulada pelo", "contexto_dir": "da lei sintética e", "ocorrencia": 1,
             "negativo": "art.", "regra": R}
        x = {"id": "x:X1", "tipo": "ligacao_proibida", "gate": True,
             "chamada": {"pagina": 1, "trecho": "art.12", "contexto_esq": "ria é regulada pelo"},
             "nota": {"pagina": 1, "marca_impressa": "12", "inicio": "Nota tentadora."}, "motivo": "t", "regra": R}
        for item in (a, x):
            with self.subTest(tipo=item["tipo"]):
                bom = self.av.Contexto.de_objetos(gab, self._negativo_nao_localizado(False), "")
                self.par(item, bom, self.av.Contexto.de_objetos(gab, doc, ""), "ancora_nao_localizada_ligada")

    def test_csv_tabela_sem_rows_pelo_texto(self):
        item = {"id": "x:T8", "tipo": "texto_decodificado", "gate": True, "texto": "Ato;Prazo\nCessão;30 dias\n",
                "codificacao": "windows-1252", "method": "fallback", "regra": R}
        tab = lambda t: documento([pagina(1, [bloco(1, t, "table", rows=None)])])
        self.par(item, (tab("Ato | Prazo\nCessão | 30 dias"), ""), (tab("Ato | Prazo\nCessao | 30 dias"), ""))

    def test_contrato_v2_implicito(self):
        gab = {"fixture": "c06-x", "casos": ["C6"], "itens": []}
        ctx = self.av.Contexto.de_objetos(gab, documento([pagina(1, [])]), "")
        it = self.av.item_contrato_v2(gab)
        self.assertEqual((it["id"], it["caso"] if "caso" in it else "C6", it["gate"]), ("c06-x:contrato_v2", "C6", True))
        with mock.patch.object(self.av, "validar_v2", return_value=[]):
            self.assertEqual(self.av.avaliar_item(it, ctx), (True, "ok"))
        with mock.patch.object(self.av, "validar_v2", return_value=["schema"]):
            self.assertEqual(self.av.avaliar_item(it, ctx), (False, "v2_invalido:schema"))
        if (RAIZ / "scripts" / "validar_modelo_v2.py").exists() and importlib.util.find_spec("jsonschema"):
            self.assertIs(self.av.avaliar_item(it, ctx)[0], False)  # documento sintetico minimo nao e v2 valido
        self.assertIsNone(self.av.item_contrato_v2({"fixture": "c28", "casos": ["C28"],
                                                    "itens": [{"tipo": "resultado"}]}))

    def test_diagnosticos_nao_contam(self):
        for tipo in ("margem_k4", "ocr_illegible", "diagnostico_intercalacao"):
            ok, m = self.av.avaliar_item({"id": "x:G", "tipo": tipo, "gate": False, "regra": R}, self.ctx(None, None))
            self.assertIsNone(ok)
        ok, m = self.av.avaliar_item({"id": "x:G", "tipo": "texto_renderizado", "gate": False, "pagina": 1,
                                      "linhas": ["abc"], "regra": R}, self.ctx(documento([pagina(1, [bloco(1, "abc")])])))
        self.assertIsNone(ok)
        self.assertTrue(m.startswith("diagnostico:similaridade=1.000"))

    def test_tipos_cobertos(self):
        tipos_gab = set()
        if (CORPUS / "gerar.py").is_file():
            with tempfile.TemporaryDirectory() as t:
                g = _mod("gerar")
                g.gerar(Path(t))
                for f in Path(t).glob("*.gabarito.json"):
                    tipos_gab |= {i["tipo"] for i in json.loads(f.read_text(encoding="utf-8"))["itens"]}
            self.assertEqual(tipos_gab - set(self.av.TIPOS), set())

    def test_casos_padrao(self):
        self.assertEqual(self.av.parse_casos(None), {f"C{i}" for i in range(1, 38)} - {"C1", "C9"})
        self.assertEqual(self.av.parse_casos("C11-C13,C2"), {"C2", "C11", "C12", "C13"})

    # -- ponta a ponta --------------------------------------------------------------------------------------------
    @unittest.skipUnless(importlib.util.find_spec("pymupdf") and importlib.util.find_spec("PIL"), "sem PyMuPDF/Pillow")
    def test_ponta_a_ponta_c06(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            fx, sv = t / "fx", t / "sv"
            _mod("gerar").gerar(fx)
            gab = json.loads((fx / "c06-pagina-em-branco.gabarito.json").read_text(encoding="utf-8"))
            texto = next(i for i in gab["itens"] if i["tipo"] == "texto_presente")["textos"][0]
            doc = documento([pagina(1, [bloco(1, "Página um.")]), pagina(2, []), pagina(3, [bloco(3, texto)])])
            (sv / "c06-pagina-em-branco").mkdir(parents=True)
            (sv / "c06-pagina-em-branco" / "document.json").write_text(json.dumps(doc), encoding="utf-8")
            (sv / "c06-pagina-em-branco" / "document.md").write_text("Página um.\n\n" + texto + "\n", encoding="utf-8")
            args = ["--fixtures", str(fx), "--saidas", str(sv), "--casos", "C6", "--json", str(t / "r.json"),
                    "--relatorio-md", str(t / "r.md")]
            with mock.patch.object(self.av, "validar_v2", return_value=[]):
                rc = self.av.main(args)
            rel_ = json.loads((t / "r.json").read_text(encoding="utf-8"))
            self.assertEqual(rc, 0, rel_)
            self.assertEqual(rel_["por_caso"], {"C6": {"aprovados": 4, "total": 4}})
            self.assertIn("c06-pagina-em-branco:contrato_v2", [i["id"] for i in rel_["fixtures"][0]["itens"]])
            self.assertIn("APROVADO", (t / "r.md").read_text(encoding="utf-8"))
            doc["pages"][1]["blocks"].append(bloco(2, "ruído"))
            (sv / "c06-pagina-em-branco" / "document.json").write_text(json.dumps(doc), encoding="utf-8")
            with mock.patch.object(self.av, "validar_v2", return_value=[]):
                rc = self.av.main(args)
            self.assertEqual(rc, 1)
            itens = json.loads((t / "r.json").read_text(encoding="utf-8"))["fixtures"][0]["itens"]
            self.assertEqual([i["motivo"] for i in itens if i["aprovado"] is False], ["blocos:1"])
            # --executar: comando que nao produz nada vira erro.json e reprova
            sv2 = t / "sv2"
            r = subprocess.run([sys.executable, str(CORPUS / "avaliar.py"), "--fixtures", str(fx), "--saidas", str(sv2),
                                "--casos", "C6", "--json", str(t / "r2.json"),
                                "--executar-json", json.dumps([sys.executable, "-c", "import sys; sys.exit(3)"])],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads((sv2 / "c06-pagina-em-branco" / "erro.json").read_text())["codigo"], "exit_3")

if __name__ == "__main__":
    unittest.main()
