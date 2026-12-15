# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""E4 (3.0.0): chunks v2 (src/traslado/chunks_v2.py) contra o contrato congelado.

Testes de propriedade com gerador pseudoaleatório de semente fixa (sem dependência nova): milhares de documentos
sintéticos com Unicode (fora do BMP, combinantes, brancos não ASCII), notas ligadas e rótulos de página passam pelo
caminho real (layout do `classic`, `para_v2`, intervalos dos chunks v1) e por um enriquecimento sintético válido pelo
contrato do modelo v2. Para cada documento: invariantes de scripts/validar_chunks_v2.py, correspondência com os chunks
v1, spans e texto dos compostos, identidades, `printed_pages`, `footnote_ids` e `section_path` contra cálculo de força
bruta; e mutações (um caractere, um offset, ordem de spans, índice, rótulo, nota) que o validador tem de acusar.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from traslado import chunks_v2
from traslado.chunks import _iter_chunks
from traslado.enrich import structure
from traslado.model import Block, Document, Page
from traslado.model_v2 import ProjecaoDivergente, para_v2
from traslado.render import layout

RAIZ = Path(__file__).resolve().parents[1]
PACOTE = Path(chunks_v2.__file__).resolve().parent / "enrich" / "contrato"
VALIDADOR_CK = RAIZ / "scripts" / "validar_chunks_v2.py"
VALIDADOR_MD = RAIZ / "scripts" / "validar_modelo_v2.py"
TEM_JSONSCHEMA = importlib.util.find_spec("jsonschema") is not None
SEMENTE = 20261215
DOCUMENTOS = 2000


def _carregar(caminho: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


VCK = _carregar(VALIDADOR_CK if VALIDADOR_CK.exists() else PACOTE / "scripts" / "validar_chunks_v2.py", "vck_e4")
VMD = _carregar(VALIDADOR_MD if VALIDADOR_MD.exists() else PACOTE / "scripts" / "validar_modelo_v2.py", "vmd_e4")

_LETRAS = list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ") * 3 + list("áéíóúçãõâêüñßÀÉÇ")
_RAROS = ["中", "文", "\U0001d538", "\U0001f600", "é", "Ω", "ﬁ", "​", "1", "2", "3", "§", "º", "—", "“", "”"]
_SEPARADORES = [" "] * 12 + [" ", "\t", "  ", ", ", ". ", "; ", "\n"]


def _sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def _hex(rng: random.Random, n: int) -> str:
    return "".join(rng.choice("0123456789abcdef") for _ in range(n))


def _texto(rng: random.Random, minimo: int, maximo: int) -> str:
    alvo, partes, n = rng.randint(minimo, maximo), [], 0
    while n < alvo:
        palavra = "".join(rng.choices(_LETRAS, k=rng.randint(1, 11)))
        if rng.random() < 0.3:
            j = rng.randrange(len(palavra) + 1)
            palavra = palavra[:j] + rng.choice(_RAROS) + palavra[j:]
        sep = rng.choice(_SEPARADORES)
        partes += [palavra, sep]
        n += len(palavra) + len(sep)
    if rng.random() < 0.15:
        partes.insert(rng.randrange(len(partes)), "\n\n")
    t = "".join(partes).strip()
    return t or "x"


def documento_sintetico(rng: random.Random, k: int):
    """(Document, MarkdownLayout, v2 enriquecido e válido pelo contrato do modelo v2)."""
    nome = f"sintetico-{k}." + rng.choice(["pdf", "pdf", "txt", "docx"])
    doc = Document(nome, _hex(rng, 64), options={})
    for numero in range(1, rng.randint(1, 7) + 1):
        pagina = Page(number=numero, route="native")
        pagina.geometry = {"width": 595.0, "height": 842.0, "rotation": 0}
        y = 40.0
        for _ in range(rng.randint(1, 7)):
            curto = rng.random() < 0.2
            texto = _texto(rng, 3, 40) if curto else _texto(rng, 20, 520)
            pagina.blocks.append(Block("text", texto, [40.0, y, 560.0, y + 20.0], engine="pymupdf"))
            y += 25.0
        doc.pages.append(pagina)
    rendered = layout(doc)
    v2 = para_v2(doc, rendered)
    _enriquecer_sintetico(rng, v2)
    erros = VMD.invariantes(v2)
    if erros:
        raise AssertionError(f"gerador produziu v2 inválido: {erros[:3]}")
    return doc, rendered, v2


def _rotulo(rng: random.Random) -> str:
    return rng.choice([str(rng.randint(1, 999)), rng.choice(["i", "ii", "xiv", "XL", "A-3", "§2", "Capa"])])


def _enriquecer_sintetico(rng: random.Random, v2: dict) -> None:
    for p in v2["pages"]:
        estado = rng.choice(["unknown", "confirmed_d", "confirmed_o", "confirmed_do", "inferred", "divergent"])
        rot = {"declared": None, "observed": None, "inferred": None, "state": "unknown"}
        valor = _rotulo(rng)
        if estado == "confirmed_d":
            rot.update(declared=valor, state="confirmed")
        elif estado == "confirmed_o":
            rot.update(observed=valor, state="confirmed")
        elif estado == "confirmed_do":
            rot.update(declared=valor, observed=valor, state="confirmed")
        elif estado == "inferred":
            rot.update(inferred=valor, state="inferred", declared=rng.choice([None, ""]))
        elif estado == "divergent":
            rot.update(declared=valor, observed=valor + "x", state="divergent", divergence="d")
        elif rng.random() < 0.3:
            rot["declared"] = ""
        p["labels"] = rot
    blocos = [b for p in v2["pages"] for b in p["blocks"]]
    livres = list(range(len(blocos)))
    rng.shuffle(livres)
    sha, cfg = v2["source_sha256"], v2["config"]["config_sha256"]
    for _ in range(rng.randint(0, 4)):
        if len(livres) < 2:
            break
        partes = [blocos[livres.pop()]]
        if livres and rng.random() < 0.3:
            partes.append(blocos[livres.pop()])
        chamadores = [blocos[i] for i in livres if blocos[i]["text"].strip()]
        if not chamadores:
            break
        for b in partes:
            b["role"] = "footnote"
        nid = "n-" + _hex(rng, 32)
        estado_nota = rng.choice(["confirmed", "candidate"])
        v2["notes"].append({"id": nid, "mark": {"printed": "1", "form": "digits", "presentation": "superscript",
                                                "number": 1}, "parts": [b["id"] for b in partes], "state": estado_nota})
        for x, y in zip(partes, partes[1:]):
            v2["relations"].append({"id": "r-" + _hex(rng, 32), "type": "continuation", "from": x["id"], "to": y["id"],
                                    "state": "confirmed", "method": "teste", "evidence": ["geometry"]})
        for _ in range(rng.randint(1, 3)):
            b = rng.choice(chamadores)
            pos = [i for i, c in enumerate(b["text"]) if not c.isspace()]
            i = rng.choice(pos)
            aid = "a-" + _hex(rng, 32)
            b.setdefault("anchors", []).append({"id": aid, "kind": "footnote_call", "located": True, "text_start": i,
                                                "text_end": i + 1, "mark": {"printed": b["text"][i], "form": "unknown",
                                                                            "presentation": "unknown", "number": None},
                                                "evidence": ["superscript"], "confidence": 0.9})
            v2["relations"].append({"id": "r-" + _hex(rng, 32), "type": "footnote_link", "from": b["id"],
                                    "to": partes[0]["id"], "state": rng.choice(["confirmed", "candidate"]),
                                    "method": "teste", "evidence": ["superscript"], "from_anchor": aid, "to_note": nid})
    for b in blocos:
        if b["role"] == "unknown" and rng.random() < 0.15:
            b["role"], b["level"] = "heading", rng.randint(1, 3)
        elif b["role"] == "unknown":
            b["role"] = "body"
    ctx = types.SimpleNamespace(v2=v2, sha=sha, cfg=cfg,
                                blocos=lambda: ((None, types.SimpleNamespace(v2=b)) for b in blocos))
    structure._secoes(ctx)


def _extensoes(v2: dict) -> dict[str, tuple[int, int]]:
    ext: dict[str, list[int]] = {}
    for ri in v2["render_map"]:
        e = ext.setdefault(ri["block_id"], [ri["char_start"], ri["char_end"]])
        e[0], e[1] = min(e[0], ri["char_start"]), max(e[1], ri["char_end"])
    return {k: (a, b) for k, (a, b) in ext.items()}


def _posicoes_de_chamada(v2: dict) -> list[tuple[int, str, str]]:
    """(posição no Markdown, nota, estado) por força bruta: caminha o render_map do bloco caractere a caractere."""
    ancoras = {a["id"]: (b, a) for p in v2["pages"] for b in p["blocks"] for a in b.get("anchors", [])}
    saida = []
    for r in v2["relations"]:
        if r["type"] != "footnote_link":
            continue
        b, a = ancoras[r["from_anchor"]]
        for ri in v2["render_map"]:
            if ri["block_id"] == b["id"] and ri["source_start"] <= a["text_start"] < ri["source_end"]:
                saida.append((ri["char_start"] + a["text_start"] - ri["source_start"], r["to_note"], r["state"]))
    return saida


def _esperado_notas(v2, spans, ext, chamadas) -> set[str]:
    achadas = set()
    for n in v2["notes"]:
        for parte in n["parts"]:
            a, b = ext[parte]
            if any(a < e and max(b, a + 1) > s for s, e in spans):
                achadas.add(n["id"])
    for pos, nid, _ in chamadas:
        if any(s <= pos < e for s, e in spans):
            achadas.add(nid)
    return achadas


def _esperado_caminho(v2, blocos, pos) -> list[str]:
    caminho, nivel = [], v2["sections"]
    while True:
        dentro = [s for s in nivel if s["char_start"] <= pos < s["char_end"]]
        if not dentro:
            return caminho
        s = dentro[-1]
        caminho.append(" ".join(blocos[s["title_block_id"]]["text"].split()))
        nivel = s["children"]


class PropriedadesChunksV2(unittest.TestCase):
    """Milhares de documentos sintéticos, semente fixa."""

    @classmethod
    def setUpClass(cls):
        rng = random.Random(SEMENTE)
        cls.casos = []
        for k in range(DOCUMENTOS):
            doc, rendered, v2 = documento_sintetico(rng, k)
            tamanho = rng.choice([256, 300, 400, 700, 1500])
            sobreposicao = rng.choice([0, 0, 25, 100, tamanho // 2, tamanho - 1])
            opcoes = chunks_v2.OpcoesChunksV2(embed_text=rng.random() < 0.5, compostos=rng.random() < 0.7)
            v1 = list(_iter_chunks(doc, rendered.markdown, rendered, [], size_chars=tamanho, overlap_chars=sobreposicao))
            cks = chunks_v2.gerar(v2, rendered.markdown, v1, rendered.refs, opcoes)
            cls.casos.append((rendered.markdown, v2, v1, cks, opcoes))

    def test_gerador_cobre_os_fenomenos(self):
        compostos = sum(1 for *_, cks, _ in self.casos for c in cks if "spans" in c)
        com_nota = sum(1 for _, _, _, cks, _ in self.casos for c in cks if c["footnote_ids"])
        com_rotulo = sum(1 for _, _, _, cks, _ in self.casos for c in cks if c["printed_pages"])
        com_secao = sum(1 for _, _, _, cks, _ in self.casos for c in cks if c["context"]["section_path"])
        astrais = sum(1 for md, *_ in self.casos if any(ord(ch) > 0xFFFF for ch in md))
        varios = sum(1 for _, _, v1, _, _ in self.casos if len(v1) > 1)
        self.assertGreaterEqual(len(self.casos), 1000)
        for nome, n in (("compostos", compostos), ("com nota", com_nota), ("com rótulo", com_rotulo),
                        ("com seção", com_secao), ("fora do BMP", astrais), ("vários chunks", varios)):
            with self.subTest(fenomeno=nome):
                self.assertGreater(n, 200, nome)

    def test_validador_do_contrato_aprova_todos(self):
        for k, (md, v2, _, cks, _) in enumerate(self.casos):
            self.assertEqual(VCK.invariantes(cks, md, v2), [], f"documento {k}")
            if TEM_JSONSCHEMA and k % 40 == 0:
                for c in cks:
                    self.assertEqual(VCK.estrutura(c), [], f"documento {k}, chunk {c['index']}")

    def test_contiguos_correspondem_aos_v1_e_sao_fatias_literais(self):
        for k, (md, v2, v1, cks, _) in enumerate(self.casos):
            contiguos = [c for c in cks if "spans" not in c]
            self.assertEqual(len(contiguos), len(v1), k)
            self.assertEqual([c["index"] for c in contiguos], list(range(1, len(v1) + 1)), k)
            for c, a in zip(contiguos, v1):
                self.assertEqual((c["chunk_id"], c["index"], c["char_start"], c["char_end"], c["char_count"], c["text"]),
                                 (a["chunk_id"], a["index"], a["char_start"], a["char_end"], a["char_count"], a["text"]))
                self.assertEqual(md[c["char_start"]:c["char_end"]], c["text"])
                self.assertEqual(c["chunk_id"], _sha(f"{v2['source_sha256']}:{_sha(md)}:{c['char_start']}:{c['char_end']}"))
                self.assertEqual(c["text_sha256"], _sha(c["text"]))
                self.assertEqual((c["pages"], c["blocks"], c["warnings"], c["actual_overlap_chars"]),
                                 (a["pages"], a["blocks"], a["warnings"], a["actual_overlap_chars"]))
                self.assertEqual(c["headings"], [h["title"] for h in a["headings"]])

    def test_compostos_spans_exatos_texto_e_identidade(self):
        for k, (md, v2, _, cks, opcoes) in enumerate(self.casos):
            if not opcoes.compostos:
                self.assertFalse([c for c in cks if "spans" in c], k)
            for c in (c for c in cks if "spans" in c):
                spans = [(s["char_start"], s["char_end"]) for s in c["spans"]]
                self.assertGreaterEqual(len(spans), 2)
                self.assertTrue(all(a < b for a, b in spans))
                self.assertTrue(all(b1 < a2 for (_, b1), (a2, _) in zip(spans, spans[1:])), "sem sobreposição nem contato")
                self.assertEqual((spans[0][0], spans[-1][1]), (c["envelope_char_start"], c["envelope_char_end"]))
                self.assertEqual(c["text"], "\n\n".join(md[a:b] for a, b in spans))
                base = ";".join(f"{a}-{b}" for a, b in spans)
                self.assertEqual(c["chunk_id"], _sha(f"{v2['source_sha256']}:{_sha(md)}:spans:{base}"))
                self.assertNotIn("char_start", c)

    def test_compostos_exatamente_onde_ha_nota_ligada_fora_do_chunk(self):
        for k, (md, v2, _, cks, opcoes) in enumerate(self.casos):
            if not opcoes.compostos:
                continue
            ext = _extensoes(v2)
            chamadas = _posicoes_de_chamada(v2)
            partes = {n["id"]: [ext[p] for p in n["parts"]] for n in v2["notes"]}
            esperados = 0
            for c in (c for c in cks if "spans" not in c):
                s, e = c["char_start"], c["char_end"]
                notas = {nid for pos, nid, est in chamadas if est == "confirmed" and s <= pos < e}
                fora = [(a, b) for nid in notas for a, b in partes[nid] if not (s <= a and b <= e)]
                # Parte que só prolonga o intervalo do chunk (sobreposta ou encostada) não dá dois spans: sem composto.
                if fora and len(chunks_v2._uniao([(s, e), *fora])) >= 2:
                    esperados += 1
            self.assertEqual(sum(1 for c in cks if "spans" in c), esperados, k)

    def test_indices_totais_rotulos_notas_e_secoes(self):
        for k, (md, v2, _, cks, opcoes) in enumerate(self.casos):
            self.assertEqual([c["index"] for c in cks], list(range(1, len(cks) + 1)))
            self.assertEqual({c["total"] for c in cks}, {len(cks)})
            ext = _extensoes(v2)
            chamadas = _posicoes_de_chamada(v2)
            blocos = {b["id"]: b for p in v2["pages"] for b in p["blocks"]}
            rot = {p["index"]: p["labels"] for p in v2["pages"]}
            ids = {n["id"] for n in v2["notes"]}
            for c in cks:
                spans = ([(s["char_start"], s["char_end"]) for s in c["spans"]] if "spans" in c
                         else [(c["char_start"], c["char_end"])])
                esperadas = list(dict.fromkeys((rot[p]["declared"] or rot[p]["observed"]) for p in c["pages"]
                                               if rot[p]["state"] == "confirmed"))
                self.assertEqual(c["printed_pages"], esperadas)
                confirmados = {x for p in c["pages"] if rot[p]["state"] == "confirmed"
                               for x in (rot[p]["declared"], rot[p]["observed"]) if x is not None}
                self.assertLessEqual(set(c["printed_pages"]), confirmados)
                self.assertEqual(c["context"]["printed_pages"], c["printed_pages"])
                self.assertLessEqual(set(c["footnote_ids"]), ids)
                self.assertEqual(set(c["footnote_ids"]), _esperado_notas(v2, spans, ext, chamadas))
                self.assertEqual(len(c["footnote_ids"]), len(set(c["footnote_ids"])))
                self.assertEqual(c["context"]["footnote_ids"], c["footnote_ids"])
                if "spans" not in c:
                    self.assertEqual(c["context"]["section_path"], _esperado_caminho(v2, blocos, c["char_start"]))
                else:  # composto: o caminho do chunk da chamada, cujo intervalo está num dos spans
                    origens = [o for o in cks if "spans" not in o and any(a <= o["char_start"] and o["char_end"] <= b
                                                                           for a, b in spans)]
                    self.assertIn(c["context"]["section_path"],
                                  [_esperado_caminho(v2, blocos, o["char_start"]) for o in origens])
                if opcoes.embed_text:
                    self.assertTrue(c["embed_text"].endswith(c["text"]))
                    self.assertEqual((c["embed_sha256"], c["embed_synthetic"]), (_sha(c["embed_text"]), True))
                else:
                    self.assertNotIn("embed_text", c)

    def test_mutacoes_sao_acusadas(self):
        rng = random.Random(SEMENTE + 1)
        acusadas = {}
        for k, (md, v2, _, cks, _) in enumerate(self.casos[::4]):
            for nome, mutar, codigos in _mutacoes(rng, md, cks):
                lista = [_copia(c) for c in cks]
                if not mutar(lista):
                    continue
                achados = {cod for cod, _ in VCK.invariantes(lista, md, v2)}
                with self.subTest(documento=k, mutacao=nome):
                    self.assertTrue(achados & codigos, f"{nome}: {achados}")
                acusadas[nome] = acusadas.get(nome, 0) + 1
        for nome in ("caractere", "offset", "ordem_dos_spans", "offset_de_span", "indice", "rotulo_inferido",
                     "nota_inexistente", "contexto", "hash_do_texto"):
            self.assertGreater(acusadas.get(nome, 0), 50, nome)


def _copia(c: dict) -> dict:
    """Cópia suficiente para as mutações: campos de topo, `context` e `spans` (as mutações não tocam o resto)."""
    novo = {**c, "context": dict(c["context"])}
    if "spans" in c:
        novo["spans"] = [dict(s) for s in c["spans"]]
    return novo


def _mutacoes(rng: random.Random, md: str, cks: list[dict]):
    i = rng.randrange(len(cks))

    def caractere(lista):
        c = lista[i]
        if not c["text"]:
            return False
        j = rng.randrange(len(c["text"]))
        novo = "x" if c["text"][j] != "x" else "y"
        c["text"] = c["text"][:j] + novo + c["text"][j + 1:]
        c["text_sha256"] = _sha(c["text"])  # o hash acompanha: só o intervalo denuncia
        return True

    def offset(lista):
        c = lista[i]
        if "spans" in c:
            return False
        c["char_start"] += rng.choice([-1, 1]) if c["char_start"] else 1
        return True

    def offset_de_span(lista):
        c = next((x for x in lista if "spans" in x), None)
        if c is None:
            return False
        s = rng.choice(c["spans"])
        s["char_end"] += 1
        return True

    def ordem_dos_spans(lista):
        c = next((x for x in lista if "spans" in x), None)
        if c is None:
            return False
        c["spans"] = list(reversed(c["spans"]))
        return True

    def indice(lista):
        if len(lista) < 2:
            lista[0]["index"] = 2
        else:
            lista[0]["index"], lista[1]["index"] = lista[1]["index"], lista[0]["index"]
        return True

    def rotulo_inferido(lista):
        c = lista[i]
        c["printed_pages"] = c["printed_pages"] + ["\u0000nao-confirmado"]
        c["context"]["printed_pages"] = list(c["printed_pages"])
        return True

    def nota_inexistente(lista):
        c = lista[i]
        c["footnote_ids"] = c["footnote_ids"] + ["n-" + "f" * 32]
        c["context"]["footnote_ids"] = list(c["footnote_ids"])
        return True

    def contexto(lista):
        lista[i]["context"]["footnote_ids"] = lista[i]["context"]["footnote_ids"] + ["n-" + "e" * 32]
        return True

    def hash_do_texto(lista):
        lista[i]["text_sha256"] = "0" * 64
        return True

    return [("caractere", caractere, {"texto_diverge_do_intervalo", "texto_diverge_dos_spans"}),
            ("offset", offset, {"texto_diverge_do_intervalo", "chunk_id"}),
            ("offset_de_span", offset_de_span, {"texto_diverge_dos_spans", "envelope_inexato",
                                                "spans_fora_de_ordem_ou_do_envelope", "chunk_id"}),
            ("ordem_dos_spans", ordem_dos_spans, {"spans_fora_de_ordem_ou_do_envelope", "envelope_inexato"}),
            ("indice", indice, {"indice_ou_total"}),
            ("rotulo_inferido", rotulo_inferido, {"pagina_impressa_nao_confirmada"}),
            ("nota_inexistente", nota_inexistente, {"footnote_id_inexistente"}),
            ("contexto", contexto, {"context_diverge_do_topo"}),
            ("hash_do_texto", hash_do_texto, {"text_sha256"})]


class UnidadeChunksV2(unittest.TestCase):
    def _caso(self, semente=7):
        rng = random.Random(semente)
        doc, rendered, v2 = documento_sintetico(rng, 0)
        v1 = list(_iter_chunks(doc, rendered.markdown, rendered, [], size_chars=256, overlap_chars=0))
        return doc, rendered, v2, v1

    def test_padrao_sem_embed_e_sem_compostos(self):
        self.assertEqual(chunks_v2.OpcoesChunksV2(), chunks_v2.OpcoesChunksV2(embed_text=False, compostos=False))
        self.assertEqual(chunks_v2.OpcoesChunksV2.de_pedido(None), chunks_v2.OpcoesChunksV2())
        self.assertEqual(chunks_v2.OpcoesChunksV2.de_pedido({"embed_text": "sim", "compostos": 1}),
                         chunks_v2.OpcoesChunksV2())
        _, rendered, v2, v1 = self._caso()
        cks = chunks_v2.gerar(v2, rendered.markdown, v1, rendered.refs)
        self.assertFalse([c for c in cks if "embed_text" in c or "spans" in c])

    def test_markdown_ou_chunk_v1_divergente_e_erro_de_integridade(self):
        _, rendered, v2, v1 = self._caso()
        with self.assertRaises(ProjecaoDivergente):
            chunks_v2.gerar(v2, rendered.markdown + " ", v1, rendered.refs)
        ruim = copy.deepcopy(v1)
        ruim[0]["text"] = ruim[0]["text"][:-1] + "#"
        with self.assertRaises(ProjecaoDivergente):
            chunks_v2.gerar(v2, rendered.markdown, ruim, rendered.refs)

    def test_conferir_acusa_violacao(self):
        _, rendered, v2, v1 = self._caso()
        cks = chunks_v2.gerar(v2, rendered.markdown, v1, rendered.refs)
        chunks_v2.conferir(cks, rendered.markdown, v2)
        cks[0]["text_sha256"] = "0" * 64
        with self.assertRaisesRegex(ProjecaoDivergente, "text_sha256"):
            chunks_v2.conferir(cks, rendered.markdown, v2)

    def test_exemplo_valido_do_contrato_tem_a_forma_emitida(self):
        exemplo = RAIZ / "docs" / "contratos" / "exemplos" / "chunks" / "valido.jsonl"
        if not exemplo.exists():
            self.skipTest("docs/ ausente")
        _, rendered, v2, v1 = self._caso()
        emitido = chunks_v2.gerar(v2, rendered.markdown, v1, rendered.refs,
                                  chunks_v2.OpcoesChunksV2(embed_text=True, compostos=True))
        contrato = [json.loads(x) for x in exemplo.read_text(encoding="utf-8").splitlines()]
        chaves = lambda c: set(c) - {"embed_text", "embed_sha256", "embed_synthetic"}
        self.assertEqual(chaves(emitido[0]), chaves(contrato[0]))


class CopiasDoContratoE4(unittest.TestCase):
    @unittest.skipUnless(VALIDADOR_CK.exists(), "scripts/ ausente (pacote de release)")
    def test_validador_e_esquema_de_chunks_empacotados_sao_identicos(self):
        self.assertEqual((PACOTE / "scripts" / "validar_chunks_v2.py").read_bytes(), VALIDADOR_CK.read_bytes())
        self.assertEqual((PACOTE / "docs" / "contratos" / "chunks-v2.schema.json").read_bytes(),
                         (RAIZ / "docs" / "contratos" / "chunks-v2.schema.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
