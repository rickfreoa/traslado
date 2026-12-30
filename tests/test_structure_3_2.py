# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""`--structure`: títulos e tabelas no document.md; sem a opção, nada muda e o módulo nem é importado."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from traslado.model import Block, Document, Options, Page
from traslado.render import layout
from traslado.runner import execute

TEM_PDF = importlib.util.find_spec("fitz") is not None
CORPO = "O texto do corpo segue em linhas comuns, sem destaque, para dar peso ao tamanho dez."


def pdf(caminho, desenhar):
    import fitz
    with fitz.open() as doc:
        for d in desenhar if isinstance(desenhar, list) else [desenhar]:
            d(doc.new_page(width=595, height=842))
        doc.save(caminho)


def prosa(p, y, n=6, x=60):
    for k in range(n):
        p.insert_text((x, y + 13 * k), CORPO, fontsize=10)


@unittest.skipUnless(TEM_PDF, "PyMuPDF ausente (perfil Core)")
class Estrutura(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)

    def converter(self, desenhar, schema=1, **opcoes):
        fonte = self.raiz / "doc.pdf"
        pdf(fonte, desenhar)
        saida = self.raiz / f"saida-{len(list(self.raiz.iterdir()))}"
        r = execute(fonte, saida, Options(mode="native", language="eng", images=False, chunks=True, **opcoes), schema=schema)
        self.assertIn(r["status"], ("complete", "partial"), r)
        pasta = Path(r["output"])
        return (pasta / "document.md").read_text(encoding="utf-8"), json.loads((pasta / "document.json").read_text(encoding="utf-8")), pasta

    @staticmethod
    def titulado(p):
        p.insert_text((60, 120), "Do acordo de acionistas", fontsize=16)
        prosa(p, 150)
        p.insert_text((60, 260), "Cláusula primeira", fontname="hebo", fontsize=10)
        prosa(p, 273)  # sem espaço: o extrator pode colar o título ao parágrafo

    def test_divisao_e_rubrica_de_ata_sem_negrito_sao_titulo(self):
        def d(p):
            p.insert_text((250, 80), "CAPÍTULO I", fontsize=10)
            p.insert_text((180, 93), "DA DENOMINAÇÃO, SEDE E OBJETO", fontsize=10)
            prosa(p, 120)
            p.insert_text((60, 230), "PRESENTES:", fontsize=10)
            p.insert_text((60, 260), "O disposto no Capítulo II deste Regulamento aplica-se às operações da forma do", fontsize=10)
            p.insert_text((60, 273), "Capítulo III deste Regulamento, no que couber às partes.", fontsize=10)
        md, doc, _ = self.converter(d, structure=True)
        self.assertIn("\n\n## CAPÍTULO I DA DENOMINAÇÃO, SEDE E OBJETO\n\n", md)
        self.assertIn("\n\n## PRESENTES:\n\n", md)
        self.assertEqual(sum(bool(b.get("level")) for b in doc["pages"][0]["blocks"]), 2)  # remissão a capítulo não é título

    def test_nome_da_clausula_em_destaque_sem_virar_titulo(self):
        def d(p):
            prosa(p, 80)
            for y, t in ((180, "2.9. Condições Suspensivas. A consumação da operação depende de aprovação prévia."),
                         (210, "4. ORDEM DO DIA: Deliberar sobre a incorporação da sociedade."),
                         (240, "MESA: Presidente, Fulano; secretária, Beltrana."),
                         (270, "3.1. A Companhia pagará o preço. Os juros correm da data do fechamento."),
                         (300, "5.2 PAS CVM 19957. Voto do relator, julgado em dezembro."),
                         (330, "RELATOR: Ministro Fulano de Tal, da Terceira Turma.")):
                p.insert_text((60, y), t, fontsize=10)
        md, doc, pasta = self.converter(d, structure=True)
        self.assertIn("\n\n**2.9. Condições Suspensivas.** A consumação da operação", md)
        self.assertIn("\n\n**4. ORDEM DO DIA:** Deliberar", md)
        self.assertIn("\n\n**MESA:** Presidente", md)
        self.assertEqual(md.count("**"), 6)
        self.assertFalse(any(b.get("level") for b in doc["pages"][0]["blocks"]))
        for linha in next(pasta.rglob("chunks.jsonl")).read_text(encoding="utf-8").splitlines():
            c = json.loads(linha)
            self.assertEqual(md[c["char_start"]:c["char_end"]], c["text"])
        v2 = self.converter(d, schema=2, structure=True)[1]
        self.assertEqual(sum(bool(b.get("run_in_heading")) for b in v2["pages"][0]["blocks"]), 3)
        self.assertNotIn("**", self.converter(d)[0])

    def test_nome_da_clausula_com_minusculas_e_o_que_nunca_e_titulo(self):
        from traslado.structure import _nome_da_clausula, _texto_de_titulo
        def nome(t, antes=None):
            b = Block("text", t, [90, 100, 500, 112], engine="pymupdf")
            partes = _nome_da_clausula(b, antes)
            return partes[0].text if len(partes) == 2 else None
        self.assertEqual(nome("4.6. Restrições aos cotistas. Não há restrições."), "4.6. Restrições aos cotistas.")
        self.assertEqual(nome("1. Data, Hora e Local: Aos 2 de julho."), "1. Data, Hora e Local:")
        self.assertEqual(nome("(xxviii) Público-alvo: As debêntures."), "(xxviii) Público-alvo:")
        self.assertEqual(nome("Valor Total da Emissão. O valor é certo.", Block("text", "(iii)", [60, 100, 80, 112], engine="pymupdf")), "Valor Total da Emissão.")
        for t in ("5.1. Não se aplica o prazo. Os demais correm.", "5.2. Compete ao conselho convocar. A diretoria assiste.",
                  "5.3. Dividendos serão pagos em julho. O saldo fica retido.", "1. Comparato. O poder de controle.", "Valor Total da Emissão. O valor é certo."):
            self.assertIsNone(nome(t), t)
        self.assertEqual(nome("8.5. Boa-fé; Nulidade. Este Contrato foi celebrado."), "8.5. Boa-fé; Nulidade.")
        for t in ("(iii)", "(viii)\u200b", "Presidente", "Total", "O EXMO. SR. MINISTRO FULANO DE TAL (Relator):", "Presidente\nSecretário\u200b", "(Valores expressos em milhares de reais)"):
            self.assertFalse(_texto_de_titulo(t, 1, True), t)
        self.assertTrue(_texto_de_titulo("(iii) Forma de pagamento", 1, True))

    def test_tabela_numerica_sem_fios_e_rotulo_longo(self):
        def d(p):
            prosa(p, 80)
            for k, linha in enumerate((("Caixa e equivalentes de caixa", "85.907", "59"), ("Contas a receber de clientes", "1.200", "300"),
                                       ("Total do ativo circulante da companhia", "86.135", "42.936"), ("Fornecedores de bens e serviços", "(164.409)", "-"))):
                for x, t in zip((60, 350, 450), linha):
                    p.insert_text((x, 220 + 26 * k), t, fontsize=10)
        md, _, _ = self.converter(d, structure=True)
        self.assertIn("| Total do ativo circulante da companhia | 86.135 | 42.936 |", md)

    def test_legenda_colada_a_tabela_nao_repete_a_primeira_linha(self):
        for y, fim in ((207, ""), (208, ""), (210, ""), (207, " "), (207, "     ")):
            def d(p):
                p.insert_text((60, y), "Legenda", fontsize=10)
                for k, linha in enumerate((("Rotulo longo de caixa", "1", "2"), ("Rotulo longo de clientes", "3", "4"), ("Rotulo longo de estoques", "5", "6"))):
                    for x, t in zip((60, 350, 450), linha):
                        p.insert_text((x, 220 + 26 * k), t + fim, fontsize=10)
            md, doc, _ = self.converter(d, structure=True)
            with self.subTest(y=y, fim=fim):
                self.assertEqual([md.count(t) for t in ("Legenda", "longo de caixa", "longo de clientes", "longo de estoques")], [1, 1, 1, 1])
                self.assertFalse(any("duplication" in w for w in doc["pages"][0]["warnings"]))
                if len(fim) < 2:
                    self.assertIn("| Rotulo longo de caixa | 1 | 2 |", md)

    def test_tabela_que_nao_substitui_exatamente_o_texto_e_recusada(self):
        def d(p):
            for i, t in enumerate(("Rotulo longo de caixa", "Rotulo longo de clientes", "Rotulo longo de estoques")):
                p.insert_text((60, 220 + 10 * i), t, fontsize=10)
                if i == 0:
                    p.insert_text((160, 215), " ", fontsize=20)  # desloca o meio da linha para fora da tabela
            for i in range(3):
                for j, x in enumerate((350, 450)):
                    p.insert_text((x, 220 + 10 * i), str(101 + 200 * i + 100 * j), fontsize=10)
        md, _, _ = self.converter(d, structure=True)
        self.assertEqual([md.count(t) for t in ("longo de caixa", "longo de clientes", "101", "501")], [1, 1, 1, 1])

    def test_hifen_discricionario_depois_de_branco_nao_quebra_a_conversao(self):
        from traslado.model_v2 import para_v2
        from traslado.structure import titulos
        def bloco(t, y, tam):
            ls = t.split("\n")
            return Block("text", t, [60, y, 500, y + 12 * len(ls)], engine="pymupdf", lines=[
                {"bbox": [60, y + 12 * k, 500, y + 12 * k + 11], "spans": [{"text": x, "size": tam, "flags": 0, "font": "helv"}]} for k, x in enumerate(ls)])
        for t, tam in (("2.9. Condições\n\xad Suspensivas. A consumação depende.", 10), ("Condições\n\xad Suspensivas", 18), ("CAPÍTULO I\n\xad DO OBJETO", 10),
                       ("Respon\xad\nsabilidade civil", 18), ("2.9. Condi\xad\nções Suspensivas. A consumação depende.", 10)):
            doc = Document("a.pdf", "0" * 64, pages=[Page(1, "native", [bloco(t, 60, tam), *(bloco(CORPO, 200 + 20 * k, 10) for k in range(12))])])
            titulos(doc)
            para_v2(doc, layout(doc))  # lança ProjecaoDivergente se o texto não for explicável pela fonte

    def test_linhas_numericas_deslocadas_nao_custam_o_quadrado(self):
        import time
        from traslado.structure import _sem_borda
        class Folha:
            def get_text(self, *_, **__):
                return [(20 * i + 5 * j, 4 * i, 20 * i + 5 * j + 3, 4 * i + 1.4, t, i, j, 0) for i in range(3000) for j, t in enumerate(("Rotulo", "1", "2"))]
        inicio = time.perf_counter()
        self.assertEqual(_sem_borda(Folha(), []), [])
        self.assertLess(time.perf_counter() - inicio, 3)

    def test_sumario_em_blocos_e_campo_pontilhado(self):
        for linhas, titulos in (((("CAPÍTULO I", 120), ("DA DENOMINAÇÃO E COMPOSIÇÃO DO", 146), ("FUNDO ........................ 3", 172)), 0),
                                ((("CAPÍTULO I DA DENOMINAÇÃO E COMPOSIÇÃO DO", 120), ("FUNDO ........................ 3", 146)), 0),
                                ((("CAPÍTULO I\nDO CAPITAL SOCIAL", 120), ("VALOR NOMINAL .................... 5", 160)), 1),
                                ((("RELATÓRIO\nVOTO\nPARECER\nCONCLUSÃO", 120),), 4)):
            def d(p):
                for t, y in linhas:
                    p.insert_text((60, y), t, fontsize=10)
                prosa(p, 260)
            _, doc, _ = self.converter(d, structure=True)
            self.assertEqual(sum(bool(b.get("level")) for b in doc["pages"][0]["blocks"]), titulos, linhas)

    def test_folha_de_sumario_e_pagina_em_romano(self):
        pontos = " ...................... "
        divisoes = [("CAPÍTULO I DENOMINAÇÃO SOCIAL", 130), ("SEDE E FORO" + pontos + "3", 156), ("CAPÍTULO II CAPITAL SOCIAL" + pontos + "4", 182)]
        for nome, linhas, titulos in (
                ("folha nomeada", [("SUMÁRIO", 90), *divisoes[:2]], []),
                ("divisão com a página", divisoes, []),
                ("minúsculas", [("Índice", 90), ("CAPÍTULO I DA DENOMINAÇÃO", 130), ("Fundo" + pontos + "3", 156)], []),
                ("continuação", [("CAPÍTULO I DENOMINAÇÃO SOCIAL", 130), ("E SEDE" + pontos + "3", 156)], []),
                ("sem nome", [("CAPÍTULO I", 130), ("DO CAPITAL SOCIAL" + pontos + "3", 156)], []),
                ("romano", [("CAPÍTULO I DO CAPITAL SOCIAL" + pontos + "IV", 130)], []),
                ("romano em dois blocos", [("CAPÍTULO I DA COMPOSIÇÃO DO", 130), ("FUNDO" + pontos + "ix", 156)], []),
                ("campos do capítulo", [("CAPÍTULO II DO CAPITAL SOCIAL", 130), ("VALOR NOMINAL" + pontos + "5", 156), ("QUANTIDADE" + pontos + "10", 182)],
                 ["CAPÍTULO II DO CAPITAL SOCIAL"]),
                ("campos de duas divisões", [("CAPÍTULO I DO CAPITAL", 100), ("VALOR NOMINAL" + pontos + "5", 126), ("SEÇÃO I DAS AÇÕES", 170), ("QUANTIDADE" + pontos + "10", 196)],
                 ["CAPÍTULO I DO CAPITAL", "SEÇÃO I DAS AÇÕES"]),
                ("campo de capítulo sem nome", [("CAPÍTULO I", 130), ("VALOR NOMINAL" + pontos + "5", 156)], ["CAPÍTULO I"]),
                ("campo que não é página", [("CAPÍTULO I DA", 130), ("TAXA" + pontos + "CDI", 156)], ["CAPÍTULO I DA"]),
                ("página em linha própria", [("SUMÁRIO", 90), ("CAPÍTULO I DO CAPITAL", 130), ("SOCIAL ............\n3", 156)], []),
                ("página em bloco próprio", [("SUMÁRIO", 90), ("CAPÍTULO I DO CAPITAL", 130), ("SOCIAL ............", 156), ("3", 182)], []),
                ("palavra que não é página", [("CAPÍTULO I DO CAPITAL", 100), ("VALOR NOMINAL" + pontos + "5", 126), ("CAPÍTULO II DIREITO" + pontos + "CIVIL", 190)],
                 ["CAPÍTULO I DO CAPITAL", "CAPÍTULO II DIREITO" + pontos + "CIVIL"]),
                ("página noventa", [("SUMÁRIO", 90), ("CAPÍTULO I OBJETO" + pontos + "XC", 130)], [])):
            with self.subTest(nome):
                def d(p):
                    for t, y in linhas:
                        p.insert_text((60, y), t, fontsize=10)
                    prosa(p, 260)
                _, doc, _ = self.converter(d, structure=True)
                self.assertEqual([b["text"] for b in doc["pages"][0]["blocks"] if b.get("level")], titulos)

    def test_nome_do_sumario_continua_titulo_e_item_sem_numero_nao(self):
        for nome, itens in (("SUMÁRIO", ("CAPÍTULO I DENOMINAÇÃO ................ 3", "CAPÍTULO II CAPITAL ................ 4")),
                            ("SUMÁRIO", ("DO OBJETO ................ 3",)), ("ÍNDICE", ("*Relatório do Comitê de Auditoria", ".................... 50"))):
            def d(p):
                p.insert_text((60, 90), nome, fontname="hebo", fontsize=14)
                for k, t in enumerate(itens):
                    p.insert_text((60, 112 + 26 * k), t.lstrip("*"), fontsize=14 if t[0] == "*" else 10)
                prosa(p, 260)
            with self.subTest(itens=itens):
                self.assertEqual([x for x in self.converter(d, structure=True)[0].splitlines() if x.startswith("#")][1:], ["## " + nome])
                v2 = self.converter(d, schema=2, structure=True)[1]
                self.assertEqual([b["text"] for b in v2["pages"][0]["blocks"] if b["role"] == "heading"], [nome])
                self.assertEqual(len(v2["sections"]), 1)

    def test_folha_de_sumario_tem_custo_linear(self):
        from traslado import structure
        inicio = time.perf_counter()
        for t in ("SUMARIO" + " " * 200_000 + "X", "CAPÍTULO I" + " " * 200_000 + ".... Z", "." * 200_000 + "Z"):
            self.assertFalse(structure._diz_sumario(t) or structure._sumario(t))
        self.assertLess(time.perf_counter() - inicio, 5)  # com retrocesso, passaria de um minuto

    def test_rotulo_de_tabela_partido_gera_aviso(self):
        aviso = "pdf_table_split_label_need_review"
        for rotulos, espera in ((("Caixa e", "Equivalentes de caixa"), True), (("Provisão", "para contingências"), True), (("Caixa", "Passivo"), False), (("Ativo circulante", "caixa e bancos"), False), (("CLASSE E", "Caixa"), False), (("Cota E", "Caixa"), False),
                                 (("Custos de emissão e", "Colocação de títulos"), True)):
            for vazio in (0, 1):  # os valores acompanham a segunda ou a primeira linha do rótulo
                if vazio and rotulos[1][0].islower():
                    continue  # linha toda em minúscula é tida por prosa: não há tabela, e o texto fica como está
                def d(p):
                    linhas = [("Conta", "2026", "2025"), *[(r, "", "") if k == vazio else (r, "100", "200") for k, r in enumerate(rotulos)],
                              ("Clientes", "300", "400"), ("Estoques", "500", "600")]
                    for i, linha in enumerate(linhas):
                        for x, c in zip((60, 350, 450), linha):
                            if c:
                                p.insert_text((x, 100 + 20 * i), c, fontsize=10)
                    prosa(p, 400)
                with self.subTest(rotulos=rotulos, vazio=vazio):
                    md, doc, _ = self.converter(d, structure=True)
                    self.assertIn("| Clientes | 300 | 400 |", md)
                    self.assertEqual(aviso in doc["pages"][0]["warnings"], espera)

    def test_rubricas_coladas_sao_titulos_separados(self):
        for texto, titulos in (("RELATÓRIO\nVOTO\n", ["RELATÓRIO", "VOTO"]), ("PRESENTES:\nORDEM DO DIA:\n", ["PRESENTES:", "ORDEM DO DIA:"]),
                               ("CAPÍTULO I\n(VALORES EM REAIS)\n", ["CAPÍTULO I"])):
            _, doc, _ = self.converter(lambda p: p.insert_text((60, 100), texto + CORPO, fontsize=10), structure=True)
            self.assertEqual([b["text"] for b in doc["pages"][0]["blocks"] if b.get("level")], titulos)

    def test_achados_da_revisao_da_3_5_0(self):
        import time
        from traslado.structure import _descida, _dividir, _divisao, _nome_da_clausula, _numerica
        self.assertTrue(_descida(["TİTULO I", "CAPÍTULO I", "SEÇÃO I", "1. Objeto"]))  # İ (U+0130) casa com i em re.I
        for t in ("2.9. Condições [Suspensivas. A consumação](url) depende.", "2.9. Condições _Suspensivas. A consumação_ depende.",
                  "2.9. Condições\n \nSuspensivas. A consumação depende.", "2.9. Condições\n- Suspensivas. A consumação depende.", "2.9. NADA FOI PAGO. O saldo segue."):
            self.assertEqual(len(_nome_da_clausula(Block("text", t, engine="pymupdf"))), 1, t)
        n = 40000
        linha = {"bbox": [0, 0, 1, 1], "spans": [{"text": "Texto comum.", "size": 10, "flags": 0, "font": "helv"}]}
        inicio = time.perf_counter()
        _divisao(["CAPÍTULO I " + "." * n + "X"])
        _dividir(Block("text", "\n".join(["Texto comum."] * n), lines=[linha] * n), (10, True, 10))
        _numerica([[[0, 0, 1, 1, "a"]] + [[0, 0, 1, 1, "R$" + "\u2003" * n + "X"]] * 4])
        self.assertLess(time.perf_counter() - inicio, 3)  # quadrático levava mais de 5 s só na primeira

    def test_nome_do_capitulo_em_outro_bloco_e_relatorio_colado_ao_texto(self):
        def d(p):
            p.insert_text((220, 100), "CAPÍTULO I", fontsize=10)
            p.insert_text((160, 126), "DA DENOMINAÇÃO, SEDE E OBJETO", fontsize=10)
            prosa(p, 180)
            p.insert_text((60, 300), "RELATÓRIO\n" + CORPO, fontsize=10)
        md, doc, _ = self.converter(d, structure=True)
        for t in ("CAPÍTULO I", "DA DENOMINAÇÃO, SEDE E OBJETO", "RELATÓRIO"):
            self.assertRegex(md, rf"\n## [^\n]*{t}")

    def test_capitulo_secao_e_itens_seguidos_nao_sao_sumario(self):
        from traslado.structure import _descida
        from traslado.structure import _divisao
        self.assertEqual(_divisao(["CAPÍTULO I DA DENOMINAÇÃO E COMPOSIÇÃO DO", "FUNDO ........................ 3"]), 0)
        self.assertEqual(_divisao(["CAPÍTULO I", "DO CAPITAL SOCIAL", "Valor nominal .................... 5"]), 2)
        self.assertTrue(_descida(["CAPÍTULO I", "DO FUNDO", "SEÇÃO I", "1. Objeto"]))
        self.assertFalse(_descida(["CAPÍTULO I - A", "CAPÍTULO II - B", "CAPÍTULO III - C", "CAPÍTULO IV - D"]))

    def test_titulos_por_tamanho_e_negrito_com_nivel(self):
        md, doc, _ = self.converter(self.titulado, structure=True)
        self.assertIn("\n\n## Do acordo de acionistas\n\n", md)
        self.assertIn("\n\n### Cláusula primeira\n\n", md)
        self.assertEqual(md.count("Cláusula primeira"), 1)
        self.assertIs(doc["options"]["structure"], True)
        self.assertEqual([b["level"] for b in doc["pages"][0]["blocks"] if "level" in b], [2, 3])

    def test_sem_a_opcao_nada_muda_e_o_modulo_nao_e_importado(self):
        md, doc, _ = self.converter(self.titulado)
        self.assertNotIn("##", md)
        self.assertNotIn("structure", doc["options"])
        self.assertFalse([b for b in doc["pages"][0]["blocks"] if "level" in b])
        codigo = ("import sys; from pathlib import Path; from traslado import pdf; from traslado.model import Document, Options;"
                  "w = Path(sys.argv[2]); w.mkdir(); pdf.extract(Path(sys.argv[1]), w, Options(mode='native'), Document('doc.pdf', '0' * 64));"
                  "sys.exit('traslado.structure' in sys.modules)")
        r = subprocess.run([sys.executable, "-c", codigo, str(self.raiz / "doc.pdf"), str(self.raiz / "w")], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])

    def test_cabecalho_repetido_nao_e_titulo_e_ata_numerada_no_mesmo_lugar_e(self):
        def folha(k):
            def d(p):
                p.insert_text((60, 60), "COMISSÃO DE VALORES", fontname="hebo", fontsize=14)
                p.insert_text((60, 120), f"ATA DA REUNIÃO {k}", fontname="hebo", fontsize=14)
                prosa(p, 160)
            return d
        md, _, _ = self.converter([folha(k) for k in (45, 46, 47)], structure=True)
        self.assertEqual((md.count("# COMISSÃO DE VALORES"), md.count("COMISSÃO DE VALORES")), (0, 3))
        self.assertEqual([md.count(f"## ATA DA REUNIÃO {k}") for k in (45, 46, 47)], [1, 1, 1])

    def test_rotulo_de_ficha_artigo_ao_lado_e_linha_de_sumario_nao_sao_titulos(self):
        def d(p):
            for y, rotulo, valor in ((100, "Relatora:", "Diretora Fulana de Tal"), (130, "Art. 11", "A manutenção temporária")):
                p.insert_text((60, y), rotulo, fontname="hebo", fontsize=10)
                p.insert_text((160, y), valor, fontsize=10)
            p.insert_text((60, 170), "CAPÍTULO II: SAÍDA .................... 26", fontname="hebo", fontsize=10)
            prosa(p, 220)
        md, _, _ = self.converter(d, structure=True)
        self.assertNotIn("##", md)

    def test_titulo_com_dois_pontos_ao_lado_de_outra_coluna_continua_titulo(self):
        def d(p):
            p.insert_text((40, 120), "Direitos dos acionistas:", fontname="hebo", fontsize=10)
            for x, y in ((330, 120), (40, 140)):
                for k in range(20):
                    p.insert_text((x, y + 13 * k), CORPO[:45], fontsize=10)
        md, _, _ = self.converter(d, structure=True)
        self.assertIn("## Direitos dos acionistas:", md)

    def test_muita_nota_de_rodape_nao_faz_do_texto_um_titulo(self):
        def d(p):
            for k in range(12):
                p.insert_text((60, 80 + 40 * k), CORPO[:70], fontsize=12)
            for k in range(20):
                p.insert_text((60, 580 + 11 * k), CORPO, fontsize=9)
        md, _, _ = self.converter(d, structure=True)
        self.assertNotIn("##", md)

    def test_rubrica_extensa_em_documento_curto_continua_titulo(self):
        def d(p):
            p.insert_text((40, 100), "DA RESPONSABILIDADE DOS ADMINISTRADORES NA GESTAO DA COMPANHIA", fontname="hebo", fontsize=12)
            p.insert_text((40, 135), "O conselho deve examinar os documentos e deliberar sobre a proposta.", fontsize=10)
            p.insert_text((40, 150), "Os administradores devem informar os acionistas.", fontsize=10)
        md, _, _ = self.converter(d, structure=True)
        self.assertIn("## DA RESPONSABILIDADE DOS ADMINISTRADORES", md)

    def test_folhas_de_letra_diferente_tem_cada_uma_o_seu_corpo(self):
        def menor(p):
            p.insert_text((40, 80), "DOS DEVERES DOS ADMINISTRADORES", fontsize=12)
            for k in range(20):
                p.insert_text((40, 105 + 13 * k), CORPO, fontsize=10)

        def maior(p):
            for k in range(15):
                p.insert_text((40, 80 + 19 * k), CORPO[:74], fontsize=12)
        md, _, _ = self.converter([menor, maior], structure=True)
        self.assertEqual([x for x in md.splitlines() if x.startswith("##")], ["## DOS DEVERES DOS ADMINISTRADORES"])

        def secoes(p):
            for i, t in enumerate(("DA RESPONSABILIDADE DOS ADMINISTRADORES NA GESTAO DA COMPANHIA",
                                   "DOS DEVERES DOS CONSELHEIROS NA FISCALIZACAO DOS ATOS DE GESTAO",
                                   "DA RESPONSABILIDADE DOS ACIONISTAS NO EXERCICIO DO DIREITO DE VOTO")):
                p.insert_text((40, 80 + 220 * i), t, fontsize=12)
                prosa(p, 105 + 220 * i, 6, 40)
        md, _, _ = self.converter([secoes, maior], structure=True)
        self.assertEqual(sum(x.startswith("## ") for x in md.splitlines()), 3)

    def test_cabecalho_de_tabela_em_letra_menor_nao_e_titulo_e_razao_social_no_fim_e(self):
        def d(p):
            prosa(p, 80, 12)
            for k in range(16):
                p.insert_text((60, 270 + 14 * k), "Total do período" if k % 5 == 0 else "Provisão para áreas, conforme nota",
                              fontname="hebo" if k % 5 == 0 else "helv", fontsize=7)
            p.insert_text((60, 560), "PLEITO DE CONTA COLETIVA DA OBSA INTERNATIONAL INC.", fontname="hebo", fontsize=10)
            prosa(p, 590)
        md, _, _ = self.converter([d, lambda p: prosa(p, 80, 40)], structure=True)
        self.assertEqual([x for x in md.splitlines() if x.startswith("##")], ["## PLEITO DE CONTA COLETIVA DA OBSA INTERNATIONAL INC."])

    def test_titulo_em_anexo_de_letra_menor_e_corpo_de_letra_maior(self):
        def anexo(p):
            p.insert_text((60, 100), "ANEXO I", fontname="hebo", fontsize=8)
            for k in range(8):
                p.insert_text((60, 130 + 11 * k), CORPO, fontsize=8)

        def maior(p):
            for k in range(8):
                p.insert_text((60, 130 + 60 * k), CORPO[:60], fontsize=13)
                p.insert_text((60, 146 + 60 * k), CORPO[:60], fontsize=13)
        md, _, _ = self.converter([lambda p: prosa(p, 100, 40), anexo, maior], structure=True)
        self.assertEqual([x for x in md.splitlines() if x.startswith("##")], ["## ANEXO I"])

    def test_item_longo_numerado_em_negrito_e_titulo_e_paragrafo_longo_em_negrito_nao(self):
        longo = ["(a) objetivos da política ou prática de remuneração, informando se a política foi",
                 "aprovada, o órgão responsável por sua aprovação, a data da aprovação e, caso o emissor",
                 "divulgue a política, os locais na rede mundial de computadores em que o documento",
                 "pode ser consultado pelos acionistas da companhia"]

        def d(p):
            for y, linhas in ((100, longo), (300, [longo[0][4:], *longo[1:]])):
                for k, t in enumerate(linhas):
                    p.insert_text((60, y + 12 * k), t, fontname="hebo", fontsize=10)
                prosa(p, y + 70)
        md, _, _ = self.converter([d, lambda p: prosa(p, 100, 40)], structure=True)
        self.assertEqual(sum(x.startswith("##") for x in md.splitlines()), 1)
        self.assertIn("## (a) objetivos", md)

    def test_marcador_do_titulo_fica_fora_do_intervalo_do_bloco(self):
        bloco = Block("text", "Título\nquebrado", engine="pymupdf", level=2)
        pronto = layout(Document("a.pdf", "0" * 64, pages=[Page(1, "native", [bloco])]))
        ref, = pronto.refs
        self.assertEqual(pronto.markdown[ref["char_start"]:ref["char_end"]], "Título quebrado")
        self.assertTrue(pronto.markdown.endswith("\n\n## Título quebrado\n"))

    def test_sumario_nao_vira_titulo(self):
        def sumario(p):
            for k in range(6):
                p.insert_text((60, 120 + 30 * k), f"Capítulo {k} da obra", fontname="hebo", fontsize=12)
            prosa(p, 400, 12)
        self.assertNotIn("##", self.converter(sumario, structure=True)[0])

    def test_documento_todo_em_negrito_nao_vira_titulo(self):
        def negrito(p):
            for k in range(10):
                p.insert_text((60, 120 + 30 * k), "Linha solta em negrito", fontname="hebo", fontsize=10)
                p.insert_text((60, 480 + 13 * k), "linha comum", fontsize=8)
        self.assertNotIn("##", self.converter(negrito, structure=True)[0])

    LINHAS = [("Classe", "Quantidade", "Percentual"), ("ON", "1.000", "50,0"), ("PNA", "600", "30,0"), ("PNB", "400", "20,0")]

    def test_tabela_sem_grade_com_cabecalho_da_fonte(self):
        def tabela(p):
            prosa(p, 120)
            for i, linha in enumerate(self.LINHAS):
                for x, c in zip((80, 220, 360), linha):
                    p.insert_text((x, 260 + 15 * i), c, fontsize=10)
        md, doc, _ = self.converter(tabela, structure=True)
        self.assertIn("| Classe | Quantidade | Percentual |\n| --- | --- | --- |\n| ON | 1.000 | 50,0 |", md)
        self.assertEqual(md.count("Quantidade"), 1)
        self.assertNotIn("Coluna 1", md)
        t, = [b for b in doc["pages"][0]["blocks"] if b["kind"] == "table"]
        self.assertEqual(t["details"], {"header_inferred": True, "strategy": "aligned_words"})
        self.assertNotIn("|", self.converter(tabela)[0])

    def test_prosa_justificada_em_colunas_nao_vira_tabela(self):
        import fitz
        palavras = "a sociedade anônima aberta divulga fato relevante quando o controlador aliena ações e o conselho delibera sobre a oferta".split()

        def colunas(p):
            for c, x in enumerate((50, 225, 400)):
                for k in range(14):
                    linha = [palavras[(5 * c + 3 * k + j) % len(palavras)] for j in range(3)]
                    larguras = [fitz.get_text_length(w, fontsize=9) for w in linha]
                    vao = (150 - sum(larguras)) / 2  # justificada: a última palavra encosta na margem direita
                    for j, w in enumerate(linha):
                        p.insert_text((x + sum(larguras[:j]) + j * vao, 120 + 13 * k), w, fontsize=9)
        self.assertNotIn("|", self.converter(colunas, structure=True)[0])

    def test_esquema_2_e_chunks_aceitam_a_estrutura(self):
        md, v2, pasta = self.converter(self.titulado, schema=2, structure=True)
        self.assertEqual([b["level"] for p in v2["pages"] for b in p["blocks"] if b["role"] == "heading"], [2, 3])
        self.assertFalse([a for a in v2["warnings"] if a.startswith("enrich_failed")])
        self.assertTrue(v2["sections"])
        md1, _, pasta1 = self.converter(self.titulado, structure=True)
        self.assertEqual(md, md1)
        chunks = [json.loads(x) for x in next(pasta1.rglob("chunks.jsonl")).read_text(encoding="utf-8").splitlines()]
        for c in chunks:
            self.assertEqual(c["text"], md1[c["char_start"]:c["char_end"]])

    def test_mobiliario_desligado(self):
        self.assertIn("## Do acordo de acionistas", self.converter(self.titulado, structure=True, furniture="off")[0])

    def test_tabela_em_folha_girada_sai_uma_vez_so(self):
        for rotacao in (0, 90, 180, 270):
            def grade(p):
                for x in (60, 180, 300, 420):
                    p.draw_line((x, 200), (x, 260))
                for y in (200, 220, 240, 260):
                    p.draw_line((60, y), (420, y))
                for i in range(3):
                    for j in range(3):
                        p.insert_text((65 + 120 * j, 215 + 20 * i), f"Cel{i}{j}", fontsize=10)
                p.set_rotation(rotacao)
            with self.subTest(rotacao=rotacao):
                md = self.converter(grade, structure=True)[0]
                for i in range(3):
                    for j in range(3):
                        self.assertEqual(md.count(f"Cel{i}{j}"), 1)

    def test_titulos_lado_a_lado_nao_se_unem_e_numero_da_secao_fica(self):
        def colunas(p):
            for x, nome in ((40, "Título esquerdo"), (330, "Título direito")):
                p.insert_text((x, 120), nome, fontsize=16)
                for k in range(8):
                    p.insert_text((x, 150 + 13 * k), "Texto comum da coluna, sem destaque.", fontsize=10)
            p.insert_text((40, 300), "4.3", fontname="hebo", fontsize=10)
            p.insert_text((68, 300), "Alienação do controle", fontname="hebo", fontsize=10)
            for k in range(4):
                p.insert_text((40, 330 + 13 * k), "Texto comum da coluna, sem destaque.", fontsize=10)
        md = self.converter(colunas, structure=True)[0]
        self.assertIn("## Título esquerdo\n", md)
        self.assertIn("## Título direito\n", md)
        self.assertRegex(md, r"### 4\.3\s+Alienação do controle\n")

    def test_tabela_logo_abaixo_de_prosa_espacada(self):
        def mista(p):
            for i in range(9):
                for j, x in enumerate((40, 200, 400)):
                    p.insert_text((x, 100 + 13 * i), "prosa comum" if i < 5 else f"Cel{i - 5}{j}", fontsize=10)
        md = self.converter(mista, structure=True)[0]
        self.assertIn("| Cel00 | Cel01 | Cel02 |\n| --- | --- | --- |\n| Cel10 |", md)
        self.assertNotIn("| prosa", md)

    def test_busca_sem_grade_e_linear_nas_linhas(self):
        import fitz
        from unittest.mock import patch
        from traslado import structure
        vistos = []
        for n in (80, 160):
            with fitz.open() as doc:
                p = doc.new_page(width=595, height=842)
                for i in range(n):
                    for x in (40, 200, 400):
                        p.insert_text((x, 30 + 4 * i), "Abc de fg hi", fontsize=2)
                original, conta = structure._colunas, []
                with patch.object(structure, "_colunas", side_effect=lambda a, s: conta.append(len(a) + len(s)) or original(a, s)):
                    self.assertEqual(structure._sem_borda(p, []), [])
                vistos.append(sum(conta))
        self.assertLess(vistos[1], 2.5 * vistos[0])


if __name__ == "__main__":
    unittest.main()
