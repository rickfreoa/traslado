# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E3 (3.0.0): Camada A, fixtures por construcao (pre-registro 6, 11.1, 12.4.4 e 12.4.5).

Confere o gerador benchmarks/corpus-a/gerar.py, sem usar codigo de src/: determinismo, manifesto coerente com o
versionado, gabaritos bem-formados, cobertura de C1-C26 e das contagens exigidas, e, por construcao, que o texto
declarado no gabarito esta mesmo na pagina declarada do PDF gerado (extracao simples do PyMuPDF)."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import tempfile
import unittest

RAIZ = Path(__file__).resolve().parents[1]
CORPUS = RAIZ / "benchmarks" / "corpus-a"
TEM_PDF = importlib.util.find_spec("pymupdf") is not None and importlib.util.find_spec("PIL") is not None
# No sdist e no pacote instalado nao ha benchmarks/: sem o gerador, a classe e pulada.
TEM_GERADOR = (CORPUS / "gerar.py").is_file()

TIPOS = {
    "ligacao": ["chamada", "nota", "estados_aceitos"],
    "ligacao_proibida": ["chamada", "nota", "motivo"],
    "ancora_proibida": ["pagina", "trecho", "contexto_esq", "contexto_dir", "ocorrencia", "negativo"],
    "rotulo_pagina": ["pagina"],
    "sem_deslocamento": ["folios"],
    "papel": ["pagina", "texto"],
    "titulos_md": ["texto", "contagem"],
    "texto_presente": ["pagina", "textos"],
    "celula_mesclada": ["pagina", "texto", "abrange"],
    "paginas": ["paginas"],
    "pagina_vazia": ["pagina"],
    "palavra_integra": ["texto", "proibidas"],
    "pagina_escaneada": ["pagina"],
    "texto_renderizado": ["pagina", "linhas"],
    "conversao": ["status_aceitos", "paginas"],
    "sem_confirmed": [],
    "ordem": ["pagina", "sequencia"],
    "nao_fundido": ["pagina", "texto", "corpo_vizinho"],
    "cardinalidade": ["nota", "footnote_links"],
    "nota": ["pagina", "marca_impressa", "inicio", "contem", "partes_min"],
    "continuacao_nota": ["nota", "continuacao", "aceitas", "proibido"],
    "sem_ligacao": ["nota"],
    "juncao": ["pagina_inicio", "pagina_fim", "antes", "depois", "unido", "removido", "fragmentos_min"],
    "alternativas": ["pagina", "antes", "depois", "aceitas", "proibido"],
    "fronteira": ["pagina", "antes", "depois"],
    "texto_md_contagem": ["texto", "contagem"],
    "repeticao_ocr": ["pagina", "texto_repetido", "repeticoes_na_imagem", "max_ocorrencias_md"],
}
FORMS = {"digits", "roman", "letter", "asterisk", "dagger", "symbol", "unknown"}
PRESENTATIONS = {"superscript", "inline", "parenthesized", "flattened", "unknown"}
STATES = {"confirmed", "inferred", "divergent", "unknown"}
NEGATIVOS_16 = {"art.", "arts.", "inc. IV", "§ 1º", "par.", "al.", "fls.", "cf.", "v.", "vol.", "p.", "pp.", "n.",
                "ordinais 1º/2ª (1º)", "ordinais 1º/2ª (2ª)", "inc. IV (abreviatura com algarismo)"}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _gerador():
    spec = importlib.util.spec_from_file_location("corpus_a_gerar", CORPUS / "gerar.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


@unittest.skipUnless(TEM_PDF, "perfil sem PyMuPDF/Pillow")
@unittest.skipUnless(TEM_GERADOR, "sem benchmarks/corpus-a/gerar.py (pacote instalado ou sdist)")
class CorpusAE3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.saida = Path(cls._tmp.name) / "a"
        cls.gerar = _gerador()
        cls.manifesto = cls.gerar.gerar(cls.saida)
        cls.gabaritos = {f["nome"]: json.loads((cls.saida / f["gabarito"]).read_text(encoding="utf-8"))
                         for f in cls.manifesto["fixtures"]}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _versoes_fixadas(self):
        return self.manifesto["versoes"] == self.gerar.VERSOES_ESPERADAS

    # -- determinismo e manifesto -------------------------------------------------------------------------
    def test_determinismo_duas_execucoes(self):
        with tempfile.TemporaryDirectory() as tmp:
            outro = self.gerar.gerar(Path(tmp))
            self.assertEqual(outro, self.manifesto)
            for f in self.manifesto["fixtures"]:
                for k in ("pdf", "gabarito"):
                    self.assertEqual((Path(tmp) / f[k]).read_bytes(), (self.saida / f[k]).read_bytes(), f[k])
            self.assertEqual((Path(tmp) / "manifesto.json").read_bytes(), (self.saida / "manifesto.json").read_bytes())

    def test_manifesto_coerente(self):
        m = self.manifesto
        self.assertEqual(m["formato"], "traslado-corpus-a/manifesto-1")
        self.assertEqual(m["gerador_sha256"], _sha((CORPUS / "gerar.py").read_bytes()))
        nomes = [f["nome"] for f in m["fixtures"]]
        self.assertEqual(len(nomes), len(set(nomes)))
        import pymupdf
        for f in m["fixtures"]:
            with self.subTest(fixture=f["nome"]):
                pdf = (self.saida / f["pdf"]).read_bytes()
                gab = (self.saida / f["gabarito"]).read_bytes()
                self.assertEqual(_sha(pdf), f["pdf_sha256"])
                self.assertEqual(_sha(gab), f["gabarito_sha256"])
                self.assertTrue(f["licenca_texto"])
                with pymupdf.open("pdf", pdf) as doc:
                    self.assertEqual(doc.page_count, f["paginas"])
                    self.assertEqual(doc.metadata["creationDate"], self.gerar.DATA_FIXA)
                self.assertNotIn(b"\r\n", gab)
        self.assertNotIn(b"\r", (CORPUS / "gerar.py").read_bytes())

    def test_manifesto_versionado_reproduzido(self):
        versionado = CORPUS / "manifesto.json"
        self.assertTrue(versionado.exists(), "manifesto.json versionado ausente")
        if not self._versoes_fixadas():
            self.skipTest(f"versoes {self.manifesto['versoes']} diferem das fixadas; bytes nao comparaveis")
        self.assertEqual((self.saida / "manifesto.json").read_bytes(), versionado.read_bytes(),
                         "manifesto regenerado difere do versionado: rode gerar.py --atualizar-manifesto "
                         "so se a mudanca do gerador for intencional e anterior ao congelamento")

    # -- gabaritos ----------------------------------------------------------------------------------------
    def test_gabaritos_bem_formados(self):
        ids = set()
        for nome, g in self.gabaritos.items():
            with self.subTest(fixture=nome):
                for k in ("formato", "fixture", "pdf", "casos", "instancia", "paginas", "texto", "camada_de_texto",
                          "descricao", "gate", "itens"):
                    self.assertIn(k, g)
                self.assertEqual(g["formato"], "traslado-corpus-a/gabarito-1")
                self.assertEqual(g["fixture"], nome)
                self.assertTrue(g["itens"])
                self.assertTrue(any(i["gate"] for i in g["itens"]))
                for it in g["itens"]:
                    self.assertTrue(it["id"].startswith(nome + ":"), it["id"])
                    self.assertNotIn(it["id"], ids)
                    ids.add(it["id"])
                    self.assertIn(it["tipo"], TIPOS, it["id"])
                    self.assertIsInstance(it["gate"], bool)
                    for campo in TIPOS[it["tipo"]]:
                        self.assertIn(campo, it, f"{it['id']}: falta {campo}")
                    if "pagina" in it:
                        self.assertTrue(1 <= it["pagina"] <= g["paginas"], it["id"])
                    if it["tipo"] == "ligacao":
                        mk = it["chamada"]["mark"]
                        self.assertEqual(set(mk), {"printed", "form", "presentation", "number"})
                        self.assertIn(mk["form"], FORMS)
                        self.assertIn(mk["presentation"], PRESENTATIONS)
                        self.assertEqual(mk["printed"], it["chamada"]["impressa"])
                        self.assertEqual(len(it["chamada"]["contexto_esq"]), 20, it["id"])
                        self.assertTrue(set(it["estados_aceitos"]) <= {"confirmed", "candidate"})
                        self.assertTrue(it["nota"]["inicio"])
                    if it["tipo"] == "ancora_proibida":
                        self.assertEqual(len(it["contexto_esq"]), 20, it["id"])
                    if it["tipo"] == "rotulo_pagina":
                        for k in ("state_aceitos", "state_proibidos"):
                            self.assertTrue(set(it.get(k, [])) <= STATES)
                    if it["tipo"] in ("alternativas", "continuacao_nota"):
                        self.assertEqual([a["forma"] for a in it["aceitas"]], ["A", "B"])

    def test_cobertura_e_contagens(self):
        casos = {}
        for f in self.manifesto["fixtures"]:
            for c in f["casos"]:
                casos.setdefault(c, []).append(f["instancia"])
        self.assertEqual(set(casos), {f"C{i}" for i in range(1, 27)})
        c15 = casos["C15"]
        self.assertEqual(c15.count("positiva"), 1)
        neg = [i.split(":", 1)[1] for i in c15 if i.startswith("negativo:")]
        self.assertEqual(len(neg), 16)
        self.assertEqual(set(neg), NEGATIVOS_16)
        self.assertEqual(sorted(casos["C23"]), sorted(["decoracao:p. N", "decoracao:Página N", "decoracao:— N —"]))
        self.assertEqual(sorted(casos["C24"]), ["ausente", "coincidente", "divergente"])
        self.assertEqual(sorted(casos["C20"]), ["entre-colunas", "entre-paginas"])
        # C15: cada negativo tem ancora proibida; a positiva tem ligacao achatada
        for nome, g in self.gabaritos.items():
            if nome.startswith("c15-neg-"):
                self.assertEqual(sum(i["tipo"] == "ancora_proibida" for i in g["itens"]), 1, nome)
        pos = self.gabaritos["c15-positiva"]["itens"]
        self.assertEqual([i["chamada"]["mark"]["presentation"] for i in pos if i["tipo"] == "ligacao"], ["flattened"])
        # C18 e C21 registram as duas saidas aceitas
        self.assertTrue(any(i["tipo"] == "continuacao_nota" for i in self.gabaritos["c18-nota-continua-sem-numero"]["itens"]))
        self.assertTrue(any(i["tipo"] == "alternativas" for i in self.gabaritos["c21-paragrafo-interrompido-figura"]["itens"]))
        # C14: formas asterisk e dagger
        forms = {i["chamada"]["mark"]["form"] for i in self.gabaritos["c14-asterisco-e-cruz"]["itens"] if i["tipo"] == "ligacao"}
        self.assertEqual(forms, {"asterisk", "dagger"})

    # -- por construcao, com PyMuPDF ----------------------------------------------------------------------
    def test_texto_declarado_esta_na_pagina(self):
        import pymupdf
        for nome, g in self.gabaritos.items():
            with self.subTest(fixture=nome), pymupdf.open(self.saida / g["pdf"]) as doc:
                if not g["camada_de_texto"]:
                    self._conferir_raster(doc, g)
                    continue
                cru = [doc[i].get_text() for i in range(doc.page_count)]
                txt = [_norm(t) for t in cru]
                sem_hifen = [_norm(re.sub(r"-\n", "", t)) for t in cru]
                com_hifen = [_norm(re.sub(r"-\n", "-", t)) for t in cru]

                def ha(p, s):
                    self.assertIn(_norm(s), txt[p - 1], f"{nome} p.{p}: {s!r}")

                for it in g["itens"]:
                    t = it["tipo"]
                    if t == "ligacao":
                        self._conferir_chamada(doc, it["chamada"], nome)
                        ha(it["nota"]["pagina"], self._nota_texto(it["nota"]))
                    elif t == "ligacao_proibida":
                        ha(it["nota"]["pagina"], self._nota_texto(it["nota"]))
                        if "trecho" in it["chamada"]:
                            ha(it["chamada"]["pagina"], it["chamada"]["contexto_esq"] + it["chamada"]["trecho"])
                        else:
                            self._conferir_chamada(doc, it["chamada"], nome)
                    elif t == "ancora_proibida":
                        ha(it["pagina"], it["contexto_esq"] + it["trecho"] + it["contexto_dir"])
                    elif t == "rotulo_pagina":
                        self._conferir_rotulo(doc, it, nome)
                    elif t == "sem_deslocamento":
                        self.assertEqual([doc[i].get_label() for i in range(doc.page_count)], it["folios"])
                    elif t in ("papel", "nao_fundido"):
                        ha(it["pagina"], it["texto"])
                    elif t == "texto_presente":
                        for s in it["textos"]:
                            ha(it["pagina"], s)
                    elif t == "celula_mesclada":
                        for s in [it["texto"]] + it["abrange"]:
                            ha(it["pagina"], s)
                    elif t == "ordem":
                        pos = [txt[it["pagina"] - 1].find(_norm(s)) for s in it["sequencia"]]
                        self.assertNotIn(-1, pos, f"{nome}: {it['sequencia']}")
                    elif t in ("paginas", "conversao"):
                        self.assertEqual(doc.page_count, it["paginas"])
                    elif t == "pagina_vazia":
                        pg = doc[it["pagina"] - 1]
                        self.assertEqual(pg.get_text().strip(), "")
                        self.assertEqual(pg.get_images(), [])
                        self.assertEqual(pg.get_drawings(), [])
                    elif t == "palavra_integra":
                        alvo = _norm(it["texto"])
                        self.assertTrue(any(alvo in s for s in sem_hifen + com_hifen), f"{nome}: {alvo!r}")
                    elif t == "nota":
                        ha(it["pagina"], it["inicio"])
                        for s in it["contem"]:
                            ha(it["pagina"], s)
                    elif t == "continuacao_nota":
                        ha(it["nota"]["pagina"], it["nota"]["inicio"])
                        ha(it["continuacao"]["pagina"], it["continuacao"]["inicio"])
                    elif t in ("sem_ligacao", "cardinalidade"):
                        ha(it["nota"]["pagina"], self._nota_texto(it["nota"]))
                    elif t == "juncao":
                        linhas_a = [l.strip() for l in cru[it["pagina_inicio"] - 1].splitlines()]
                        linhas_b = [l.strip() for l in cru[it["pagina_fim"] - 1].splitlines()]
                        self.assertTrue(any(l.endswith(it["antes"]) for l in linhas_a), nome)
                        self.assertTrue(any(l.startswith(it["depois"]) for l in linhas_b), nome)
                        la = next(l for l in linhas_a if l.endswith(it["antes"]))
                        lb = next(l for l in linhas_b if l.startswith(it["depois"]))
                        self.assertIn(_norm(it["unido"]), _norm(la[:-len(it["removido"])] + lb), nome)
                    elif t in ("alternativas", "fronteira"):
                        ha(it["pagina"], it["antes"])
                        ha(it["pagina"], it["depois"])
                        if "legenda" in it:
                            ha(it["pagina"], it["legenda"])
                    elif t == "texto_md_contagem" and it["gate"]:
                        self.assertEqual(sum(s.count(_norm(it["texto"])) for s in txt), it["contagem"])
                    elif t == "titulos_md":
                        self.assertTrue(any(_norm(it["texto"]) in s for s in txt))

    @staticmethod
    def _nota_texto(n):
        return (n["marca_impressa"] + " " + n["inicio"]) if n.get("marca_impressa") else n["inicio"]

    def _conferir_chamada(self, doc, ch, nome):
        pg = doc[ch["pagina"] - 1]
        mk = ch["mark"]
        if mk["presentation"] == "flattened":
            self.assertTrue(pg.search_for(ch["contexto_esq"] + ch["impressa"]), f"{nome}: {ch}")
            return
        todos = [s for b in pg.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
        ok = False
        for s in todos:
            if s["text"].strip() != ch["impressa"] or s["size"] >= 8:
                continue
            x0, y0, _, y1 = s["bbox"]
            esq = sorted((t for t in todos if t["size"] >= 8 and t["bbox"][2] <= x0 + 1.0
                          and t["bbox"][1] < y1 and t["bbox"][3] > y0), key=lambda t: t["bbox"][0])
            if "".join(t["text"] for t in esq).endswith(ch["contexto_esq"]):
                ok = True
        self.assertTrue(ok, f"{nome}: chamada sobrescrita {ch['impressa']!r} apos {ch['contexto_esq']!r}")

    def _conferir_rotulo(self, doc, it, nome):
        p = doc[it["pagina"] - 1]
        if "declared" in it:
            tem_labels = doc.xref_get_key(doc.pdf_catalog(), "PageLabels")[0] != "null"
            if it["declared"] is None:
                self.assertFalse(tem_labels, nome)
            else:
                self.assertTrue(tem_labels, nome)
                self.assertEqual(p.get_label(), it["declared"], nome)
        if it.get("observed") is not None:
            rodape = _norm(p.get_text(clip=pymupdf_rect(p, 0.92)))
            self.assertIn(it["observed"], re.findall(r"[0-9ivxlcdm]+", rodape), nome)
        elif "observed" in it:
            self.assertEqual(_norm(p.get_text(clip=pymupdf_rect(p, 0.92))), "", nome)
        if it.get("divergence") == "nao_nulo":
            self.assertNotEqual(p.get_label(), it["observed"], nome)

    def _conferir_raster(self, doc, g):
        for i in range(doc.page_count):
            pg = doc[i]
            self.assertEqual(pg.get_text().strip(), "", g["fixture"])
            self.assertEqual(len(pg.get_images()), 1, g["fixture"])
        for it in g["itens"]:
            if it["tipo"] == "rotulo_pagina" and "declared" in it and it["declared"] is None:
                self.assertEqual(doc.xref_get_key(doc.pdf_catalog(), "PageLabels")[0], "null")
            if it["tipo"] == "paginas":
                self.assertEqual(doc.page_count, it["paginas"])
            if it["tipo"] == "repeticao_ocr":
                linhas = next(x for x in g["itens"] if x["tipo"] == "texto_renderizado")["linhas"]
                self.assertEqual(linhas.count(it["texto_repetido"]), it["repeticoes_na_imagem"])


def pymupdf_rect(pagina, fracao):
    r = pagina.rect
    return type(r)(r.x0, r.y0 + r.height * fracao, r.x1, r.y1)


if __name__ == "__main__":
    unittest.main()
