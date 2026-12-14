# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E3 (3.0.0): Camada A, fixtures por construcao (pre-registro 6, 11.1, 12.4.4, 12.4.5 e 14).

Confere o gerador benchmarks/corpus-a/gerar.py, sem usar codigo de src/: determinismo, manifesto coerente com o
versionado, gabaritos bem-formados, cobertura de C1-C37 e das contagens exigidas, e, por construcao, que o texto
declarado no gabarito esta mesmo na pagina declarada do PDF gerado (extracao simples do PyMuPDF)."""
import codecs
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
    "marca_e_ordem": ["pagina", "corpo_antes", "itens"],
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
    # emenda mkd (14.2)
    "aviso": ["pagina", "codigo", "presente", "onde"],
    "sinal": ["pagina", "caminho"],
    "texto_decodificado": ["texto", "codificacao", "method"],
    "resultado": ["esperado", "proibido_em_saida"],
    "texto_proibido": ["textos"],
    "sem_avisos": ["pagina"],
    "texto_nativo": ["pagina", "observado", "legivel"],
    "margem_k4": ["k", "razao", "segunda_maior"],
    "ocr_illegible": [],
    "imagem": ["largura_exibida", "altura_exibida", "largura_gravada", "altura_gravada", "inalterada"],
    "texto_ocr": ["linhas"],
    "carimbo": ["pagina", "texto", "direction", "role"],
    "diagnostico_intercalacao": [],
    "texto_bloco": ["pagina", "texto"],
}
CONDICOES = {"igual", "nulo", "maior_que", "menor_que", "maior_ou_igual", "aproximado", "em", "algum_maior_que"}
AVISOS = {"source_encoding_inferred", "exif_orientation_applied", "native_text_illegible_suspect",
          "private_use_glyphs", "encoding_mismatch_suspect", "detached_diacritics_suspect"}
FORMS = {"digits", "roman", "letter", "asterisk", "dagger", "symbol", "unknown"}
PRESENTATIONS = {"superscript", "inline", "parenthesized", "flattened", "unknown"}
STATES = {"confirmed", "inferred", "divergent", "unknown"}
NEGATIVOS_15 = {"art.", "arts.", "inc. IV", "§ 1º", "par.", "al.", "fls.", "cf.", "v.", "vol.", "p.", "pp.", "n.",
                "ordinais 1º/2ª (1º)", "ordinais 1º/2ª (2ª)"}
LEXICO = RAIZ / "docs" / "pre-registro" / "lexico-comum.txt"


def _palavra(t):
    return re.sub(r"^[^0-9A-Za-zÀ-ÿ]+|[^0-9A-Za-zÀ-ÿ]+$", "", t).lower()


def _k4(observado, lexico):
    """Recalculo independente (pre-registro 14.7, item 1) para conferir a construcao do C31."""
    toks = [t for t in observado.split() if _palavra(t)]
    def desl(t, k):
        return "".join(chr(ord(c) + k) if 0x21 <= ord(c) + k <= 0x7E else c for c in t)
    r = {k: sum(_palavra(desl(t, k)) in lexico for t in toks) / len(toks) for k in range(-64, 65)}
    return r, len(toks)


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
                for k in ("arquivo", "gabarito"):
                    self.assertEqual((Path(tmp) / f[k]).read_bytes(), (self.saida / f[k]).read_bytes(), f[k])
            self.assertEqual((Path(tmp) / "manifesto.json").read_bytes(), (self.saida / "manifesto.json").read_bytes())

    def test_manifesto_coerente(self):
        m = self.manifesto
        self.assertEqual(m["formato"], "traslado-corpus-a/manifesto-1")
        self.assertEqual(m["gerador_sha256"], _sha((CORPUS / "gerar.py").read_bytes()))
        self.assertEqual(m["lexico_sha256"], _sha(LEXICO.read_bytes()))
        nomes = [f["nome"] for f in m["fixtures"]]
        self.assertEqual(len(nomes), len(set(nomes)))
        import pymupdf
        for f in m["fixtures"]:
            with self.subTest(fixture=f["nome"]):
                arq = (self.saida / f["arquivo"]).read_bytes()
                gab = (self.saida / f["gabarito"]).read_bytes()
                self.assertEqual(_sha(arq), f["arquivo_sha256"])
                self.assertEqual(_sha(gab), f["gabarito_sha256"])
                self.assertTrue(f["licenca_texto"])
                self.assertEqual(f["arquivo"], f"{f['nome']}.{f['tipo_arquivo']}")
                self.assertIn(f["tipo_arquivo"], {"pdf", "txt", "csv", "html", "jpg"})
                if f["tipo_arquivo"] == "pdf":
                    with pymupdf.open("pdf", arq) as doc:
                        self.assertEqual(doc.page_count, f["paginas"])
                        self.assertEqual(doc.metadata["creationDate"], self.gerar.DATA_FIXA)
                else:
                    self.assertIsNone(f["paginas"])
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
                for k in ("formato", "fixture", "arquivo", "tipo_arquivo", "casos", "instancia", "paginas", "texto", "camada_de_texto",
                          "descricao", "gate", "itens"):
                    self.assertIn(k, g)
                self.assertEqual(g["formato"], "traslado-corpus-a/gabarito-1")
                self.assertEqual(g["fixture"], nome)
                self.assertTrue(g["itens"])
                if g.get("suplementar"):
                    self.assertFalse(any(i["gate"] for i in g["itens"]), nome)
                else:
                    self.assertTrue(any(i["gate"] for i in g["itens"]), nome)
                for it in g["itens"]:
                    self.assertTrue(it["id"].startswith(nome + ":"), it["id"])
                    self.assertNotIn(it["id"], ids)
                    ids.add(it["id"])
                    self.assertIn(it["tipo"], TIPOS, it["id"])
                    self.assertTrue(it["regra"].endswith("brancos colapsados e aparados nas bordas."), it["id"])
                    self._sem_bordas(it, it["id"])
                    self.assertIsInstance(it["gate"], bool)
                    for campo in TIPOS[it["tipo"]]:
                        self.assertIn(campo, it, f"{it['id']}: falta {campo}")
                    if "pagina" in it:
                        self.assertTrue(1 <= it["pagina"] <= (g["paginas"] or 1), it["id"])
                    if it["tipo"] == "sinal":
                        self.assertEqual(len(CONDICOES & set(it)), 1, it["id"])
                        self.assertTrue(it["caminho"].startswith("quality_signals."), it["id"])
                    if it["tipo"] == "aviso":
                        self.assertIn(it["codigo"], AVISOS, it["id"])
                    if it["tipo"] == "ligacao":
                        mk = it["chamada"]["mark"]
                        self.assertEqual(set(mk), {"printed", "form", "presentation", "number"})
                        self.assertIn(mk["form"], FORMS)
                        self.assertIn(mk["presentation"], PRESENTATIONS)
                        self.assertEqual(mk["printed"], it["chamada"]["impressa"])
                        self.assertTrue(0 < len(it["chamada"]["contexto_esq"]) <= 20, it["id"])
                        self.assertTrue(set(it["estados_aceitos"]) <= {"confirmed", "candidate"})
                        self.assertTrue(it["nota"]["inicio"])
                    if it["tipo"] == "ancora_proibida":
                        self.assertTrue(0 < len(it["contexto_esq"]) <= 20, it["id"])
                    if it["tipo"] == "ligacao_proibida" and "mark" in it["chamada"]:
                        self.assertIn(it["chamada"]["mark"]["form"], FORMS)
                        self.assertIn(it["chamada"]["mark"]["presentation"], PRESENTATIONS)
                    if it["tipo"] == "sinal" and "em" in it:
                        self.assertEqual({codecs.lookup(a).name for a in it["em"]}, set(it["canonicos"]), it["id"])
                    if it["tipo"] == "rotulo_pagina":
                        for k in ("state_aceitos", "state_proibidos"):
                            self.assertTrue(set(it.get(k, [])) <= STATES)
                    if it["tipo"] in ("alternativas", "continuacao_nota"):
                        self.assertEqual([a["forma"] for a in it["aceitas"]], ["A", "B"])

    def _sem_bordas(self, v, iid):
        if isinstance(v, str):
            self.assertEqual(v, v.strip(), iid)
        elif isinstance(v, list):
            for x in v:
                self._sem_bordas(x, iid)
        elif isinstance(v, dict):
            for x in v.values():
                self._sem_bordas(x, iid)

    def test_cobertura_e_contagens(self):
        casos = {}
        for f in self.manifesto["fixtures"]:
            for c in f["casos"]:
                casos.setdefault(c, []).append(f["instancia"])
        self.assertEqual(set(casos), {f"C{i}" for i in range(1, 38)})
        c15 = casos["C15"]
        self.assertEqual(c15.count("positiva"), 1)
        neg = [i.split(":", 1)[1] for i in c15 if i.startswith("negativo:")]
        self.assertEqual(len(neg), 15)
        self.assertEqual(set(neg), NEGATIVOS_15)
        supl = [f for f in self.manifesto["fixtures"] if f["suplementar"]]
        self.assertEqual([(f["nome"], f["instancia"]) for f in supl], [("c15-neg-inc", "suplementar:inc.4")])
        self.assertTrue(self.gabaritos["c15-neg-inc"]["suplementar"])
        self.assertEqual(sorted(casos["C27"]), ["csv", "txt"])
        self.assertEqual(sorted(casos["C29"]), ["negativo:utf8-sem-bom", "utf16be-bom", "utf16le-bom", "utf8-bom"])
        self.assertEqual(sorted(casos["C30"]), ["http-equiv", "meta-charset"])
        self.assertEqual(sorted(casos["C31"]), ["cesar-3", "deslocado-29"])
        c32 = [self.gabaritos[f["nome"]]["origem_pre_registro"] for f in self.manifesto["fixtures"] if "C32" in f["casos"]]
        self.assertEqual((c32.count("14.2"), c32.count("14.7.3")), (8, 6))
        self.assertEqual(sorted(casos["C33"]), ["corpo", "curta", "ilegivel"])
        self.assertEqual(sorted(casos["C34"]), sorted([f"exif:{m}" for m in range(2, 9)] + ["marca-1", "sem-marca"]))
        self.assertEqual(sorted(casos["C35"]), ["identico", "numerado"])
        self.assertEqual(sorted(casos["C36"]), sorted(["pdf-macroman", "txt-utf8-como-1252", "negativo-pdf:Yalçıner+IRMÃ"] + [
            f"negativo:{p}" for p in ("IRMÃ", "AMANHÃ", "SIMÕES", "São", "Yalçıner")]))
        self.assertEqual(sorted(casos["C37"]), sorted(["negativo:the company´s board", "negativo:shareholders´ equity",
                                                       "negativo:dell´impresa", "positivo:Presta c¸ ˜ao"]))
        self.assertEqual(sorted(casos["C23"]), sorted(["decoracao:p. N", "decoracao:Página N", "decoracao:— N —"]))
        self.assertEqual(sorted(casos["C24"]), ["ausente", "coincidente", "divergente"])
        self.assertEqual(sorted(casos["C20"]), ["entre-colunas", "entre-paginas"])
        # C15: cada negativo tem ancora proibida; a positiva tem ligacao achatada
        for nome, g in self.gabaritos.items():
            if nome.startswith("c15-neg-"):  # inclui a suplementar
                self.assertEqual(sum(i["tipo"] == "ancora_proibida" for i in g["itens"]), 1, nome)
        pos = self.gabaritos["c15-positiva"]["itens"]
        self.assertEqual([i["chamada"]["mark"]["presentation"] for i in pos if i["tipo"] == "ligacao"], ["flattened"])
        # C18 e C21 registram as duas saidas aceitas
        self.assertTrue(any(i["tipo"] == "continuacao_nota" for i in self.gabaritos["c18-nota-continua-sem-numero"]["itens"]))
        self.assertTrue(any(i["tipo"] == "alternativas" for i in self.gabaritos["c21-paragrafo-interrompido-figura"]["itens"]))
        # C12 e C14: ligacoes proibidas com a mesma forma de marca da chamada
        for nome, form in (("c12-mesma-marca-notas-distintas", {"asterisk"}), ("c14-asterisco-e-cruz", {"asterisk", "dagger"})):
            fs = {i["chamada"]["mark"]["form"] for i in self.gabaritos[nome]["itens"] if i["tipo"] == "ligacao_proibida"}
            self.assertEqual(fs, form, nome)
        # C14: formas asterisk e dagger
        forms = {i["chamada"]["mark"]["form"] for i in self.gabaritos["c14-asterisco-e-cruz"]["itens"] if i["tipo"] == "ligacao"}
        self.assertEqual(forms, {"asterisk", "dagger"})

    # -- por construcao, com PyMuPDF ----------------------------------------------------------------------
    def test_texto_declarado_esta_na_pagina(self):
        import pymupdf
        for nome, g in self.gabaritos.items():
            if g["tipo_arquivo"] != "pdf":
                with self.subTest(fixture=nome):
                    self._conferir_nao_pdf(g)
                continue
            with self.subTest(fixture=nome), pymupdf.open(self.saida / g["arquivo"]) as doc:
                if not g["camada_de_texto"]:
                    self._conferir_raster(doc, g)
                    continue
                cru = [doc[i].get_text() for i in range(doc.page_count)]
                txt = [_norm(t) for t in cru]
                sem_hifen = [_norm(re.sub(r"-\n", "", t)) for t in cru]
                com_hifen = [_norm(re.sub(r"-\n", "-", t)) for t in cru]

                def ha(p, s):
                    self.assertIn(_norm(s), txt[p - 1], f"{nome} p.{p}: {s!r}")

                def ha_seq(p, *partes):
                    padrao = r"\s?".join(re.escape(_norm(x)) for x in partes if x)
                    self.assertRegex(txt[p - 1], padrao, f"{nome} p.{p}: {partes!r}")

                for it in g["itens"]:
                    t = it["tipo"]
                    if t == "ligacao":
                        self._conferir_chamada(doc, it["chamada"], nome)
                        ha(it["nota"]["pagina"], self._nota_texto(it["nota"]))
                    elif t == "ligacao_proibida":
                        ha(it["nota"]["pagina"], self._nota_texto(it["nota"]))
                        if "trecho" in it["chamada"]:
                            ha_seq(it["chamada"]["pagina"], it["chamada"]["contexto_esq"], it["chamada"]["trecho"])
                        else:
                            self._conferir_chamada(doc, it["chamada"], nome)
                    elif t == "ancora_proibida":
                        ha_seq(it["pagina"], it["contexto_esq"], it["trecho"], it["contexto_dir"])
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
                    elif t == "marca_e_ordem":
                        base = txt[it["pagina"] - 1]
                        pos = [base.find(_norm(it["corpo_antes"]))] + [base.find(_norm(f"{x['marca']} {x['texto']}"))
                                                                         for x in it["itens"]]
                        self.assertNotIn(-1, pos, nome)
                        self.assertEqual(pos, sorted(pos), nome)
                    elif t == "texto_nativo":
                        ha(it["pagina"], it["observado"])
                    elif t == "texto_bloco":
                        ha(it["pagina"], it["texto"])
                    elif t == "carimbo":
                        linhas = ["".join(sp["text"] for sp in l["spans"])
                                  for b in doc[it["pagina"] - 1].get_text("dict")["blocks"] for l in b.get("lines", [])
                                  if tuple(round(v) for v in l["dir"]) == (0, -1)]
                        self.assertIn(it["texto"], linhas, nome)
                    elif t == "sinal":
                        self._conferir_sinal(doc, it, cru, nome)
                    elif t == "titulos_md":
                        self.assertTrue(any(_norm(it["texto"]) in s for s in txt))

    def _conferir_sinal(self, doc, it, cru, nome):
        texto = cru[it["pagina"] - 1]
        ns = [c for c in texto if not c.isspace()]
        c = it["caminho"]
        if c.endswith("nonspace_chars"):
            self.assertEqual(len(ns), it["igual"], nome)
        elif c.endswith("private_use_ratio") and "aproximado" in it:
            pua = sum(0xE000 <= ord(ch) <= 0xF8FF for ch in ns)
            self.assertAlmostEqual(pua / len(ns), it["aproximado"], delta=it["tolerancia"], msg=nome)
        elif c.endswith("shifted_alphabet.k") or c.endswith("word_count") or c.endswith("common_word_ratio"):
            lex = {l.strip() for l in LEXICO.read_text(encoding="utf-8").splitlines() if l.strip()}
            r, n = _k4(texto, lex)
            if c.endswith("word_count"):
                self.assertEqual(n, it["igual"], nome)
            elif c.endswith("common_word_ratio"):
                self.assertLess(r[0], it["menor_que"], nome)
            else:
                k = it["igual"]
                self.assertGreaterEqual(r[k] - max(v for kk, v in r.items() if kk != k), 0.10, nome)

    def _conferir_nao_pdf(self, g):
        from PIL import Image, ImageOps
        dados = (self.saida / g["arquivo"]).read_bytes()
        nome = g["fixture"]
        if g["tipo_arquivo"] == "jpg":
            im = Image.open(self.saida / g["arquivo"])
            marca = im.getexif().get(0x0112)
            sinal = next(i for i in g["itens"] if i["tipo"] == "sinal" and i["caminho"].endswith("exif"))
            self.assertEqual(marca, sinal["igual"], nome)
            img = next(i for i in g["itens"] if i["tipo"] == "imagem")
            self.assertEqual(im.size, (img["largura_gravada"], img["altura_gravada"]), nome)
            self.assertEqual(ImageOps.exif_transpose(im).size, (img["largura_exibida"], img["altura_exibida"]), nome)
            return
        texto = None
        for it in g["itens"]:
            if it["tipo"] == "texto_decodificado":
                cod = {"utf-8": "utf-8-sig", "utf-16-le": "utf-16", "utf-16-be": "utf-16"}.get(it["codificacao"],
                                                                                               it["codificacao"])
                if it["method"] == "utf8_valid":
                    self.assertFalse(dados.startswith(b"\xef\xbb\xbf"), nome)
                    cod = "utf-8"
                if it["method"] == "bom":
                    self.assertTrue(dados[:2] in (b"\xff\xfe", b"\xfe\xff") or dados[:3] == b"\xef\xbb\xbf", nome)
                if it["method"] == "fallback":
                    self.assertRaises(UnicodeDecodeError, dados.decode, "utf-8")
                texto = dados.decode(cod)
                self.assertEqual(_norm(texto), _norm(it["texto"]), nome)
                self.assertNotIn("\ufffd", texto)
            elif it["tipo"] == "resultado":
                self.assertRaises(UnicodeDecodeError, dados.decode, "utf-8")
                self.assertRaises(UnicodeDecodeError, dados.decode, "cp1252")
            elif it["tipo"] == "sinal" and it["caminho"].endswith("source_encoding.method") and it["igual"] == "declared":
                sn = next(i for i in g["itens"] if i["tipo"] == "sinal" and i["caminho"].endswith(".name"))
                rotulo = re.search(rb'charset="?([A-Za-z0-9_-]+)', dados).group(1).decode()
                self.assertIn(codecs.lookup(rotulo).name, sn["canonicos"], nome)
                self.assertIn(rotulo.lower(), sn["em"], nome)
                self.assertRaises(UnicodeDecodeError, dados.decode, "utf-8")
                texto = dados.decode(rotulo)
        for it in g["itens"]:
            if it["tipo"] == "texto_presente":
                for s in it["textos"]:
                    self.assertIn(s, texto, nome)
            if it["tipo"] == "texto_proibido":
                for s in it["textos"]:
                    self.assertNotIn(s, texto, nome)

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
