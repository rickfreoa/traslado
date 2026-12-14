#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Oraculo da Camada A: confere a saida do conversor contra os gabaritos congelados (benchmarks/corpus-a).

Uso:
  python benchmarks/corpus-a/avaliar.py --fixtures DIR --saidas DIR [--executar "CMD"] [--casos C11-C37]
                                        [--json ARQ] [--relatorio-md ARQ]

--fixtures: diretorio gerado por gerar.py (manifesto.json, fixtures e <nome>.gabarito.json).
--saidas:   para cada fixture <nome>, DIR/<nome>/document.json (v2), DIR/<nome>/document.md e, se a conversao
            falhou, DIR/<nome>/erro.json ({"codigo": ...}).
--executar: roda `CMD ENTRADA DIR/<nome>` para cada fixture antes de avaliar (shlex.split; posix=False em
            Windows, para nao destruir barras invertidas). --executar-json: o mesmo, com o comando como lista JSON.
            Protocolo de erro: o stdout da CLI fica em DIR/<nome>/cli-stdout.txt; se ele trouxer um resultado JSON
            com status failed, cancelled ou timeout e error_code (docs/CONTRATOS-2.0.md, secao 3; uma linha JSON
            por arquivo ou um objeto unico, com ou sem lista "files"/"results"), ou se o stderr trouxer
            {"status": "failed", "error_code": ...}, grava-se erro.json {"codigo": <error_code>,
            "origem": "stdout"|"stderr"}. Sem error_code e com saida diferente de zero: {"codigo": "exit_<rc>"}.
            erro.json ja deixado pelo conversor prevalece.
--casos:    lista e intervalos (C11-C37,C2). Padrao: todos menos C1 e C9, que no caminho padrao sao relatorio
            (pre-registro 13.1 e 12.1.5).

Saida 0 so se todos os itens gate das fixtures dos casos selecionados forem aprovados; 1 se algum reprovar; 2 se
--casos nao selecionar nenhuma fixture. Toda fixture cuja conversao nao deve falhar (sem item `resultado`) ganha o
item gate implicito <nome>:contrato_v2: document.json valido por scripts/validar_modelo_v2.py. Cada item e avaliado pela
`regra` do gabarito: cadeias comparadas em NFC, com brancos colapsados e aparados. Ancoras, notas e relacoes sao
localizadas pelo contrato v2 (anchor.text_start/text_end sobre block.text, relations footnote_link, notes[].parts);
o document.md so e lido pelos itens cuja regra fala dele. Campo do contrato ausente: "campo_ausente:<nome>".
C26: o aviso de repeticao passa so por quality_signals.ocr.repetition > 0 (campo do contrato); codigos de aviso sao
diagnostico. C28: U+FFFD e procurado so em document.json, document.md e assets/ (nunca em cli-stdout.txt ou
erro.json). C15: toda ancora footnote_call nao localizada da pagina ligada a nota do negativo conta contra as
chamadas legitimas declaradas, qualquer que seja a marca.
Nenhum codigo de src/ e usado; a validade estrutural usa scripts/validar_modelo_v2.py quando existe.
"""
from __future__ import annotations

import argparse
import codecs
import difflib
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import unicodedata
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
CASOS_PADRAO_FORA = {"C1", "C9"}
LETRA_OU_DIGITO = r"0-9A-Za-zÀ-ÖØ-öø-ÿ"
# C26: o contrato v2 nao fixa o codigo do aviso de repeticao degenerada. O gate e so o campo do contrato
# quality_signals.ocr.repetition > 0 (numero); os codigos abaixo, ou parecidos, so aparecem como diagnostico no motivo.
AVISOS_REPETICAO = {"ocr_repetition", "ocr_repetition_suspect", "ocr_degenerate_repetition", "degenerate_repetition",
                    "repetition_degenerate"}
# C34: tolerancia da diferenca media absoluta (0-255, em cinza) entre o asset e a entrada transposta por EXIF;
# cobre a recompressao JPEG. "inalterada" exige pixels iguais.
TOLERANCIA_PIXELS = 4.0
AVISOS_CODIFICACAO = {"source_encoding_inferred", "encoding_mismatch_suspect", "detached_diacritics_suspect"}


class Ausente(Exception):
    """Campo do contrato ausente na saida."""


class Falha(Exception):
    """Reprovacao com motivo curto."""


def N(s) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(s))).strip()


def _curto(s, n=24):
    s = N(s)
    return s if len(s) <= n else s[:n] + "..."


def nmap(texto: str):
    """Texto com brancos colapsados e aparados, e o indice bruto de cada caractere."""
    out, idx, branco = [], [], False
    for i, c in enumerate(texto):
        if c.isspace():
            if out and not branco:
                out.append(" ")
                idx.append(i)
            branco = True
        else:
            out.append(c)
            idx.append(i)
            branco = False
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def req(d, chave, nome=None):
    if not isinstance(d, dict) or chave not in d:
        raise Ausente(nome or chave)
    return d[chave]


# ---------------------------------------------------------------------------------------------------------
# Contexto de uma fixture
# ---------------------------------------------------------------------------------------------------------
class Contexto:
    @classmethod
    def de_objetos(cls, gab, doc, md, erro=None, saida=None, fixture=None):
        """Contexto sem disco (testes): document.json, document.md e erro.json ja carregados."""
        c = cls.__new__(cls)
        c.gab, c.doc, c.md, c.erro, c.saida, c.fixture = gab, doc, md, erro, saida, fixture
        return c

    def __init__(self, gab: dict, saida: Path, fixture: Path):
        self.gab, self.saida, self.fixture = gab, saida, fixture
        self.erro = self._json(saida / "erro.json")
        self.doc = self._json(saida / "document.json")
        md = saida / "document.md"
        self.md = md.read_text(encoding="utf-8", errors="replace") if md.exists() else None

    @staticmethod
    def _json(p: Path):
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {"_invalido": True}

    # -- acesso ao contrato ---------------------------------------------------------------------------------
    def pages(self):
        return req(self.doc, "pages")

    def page(self, p):
        for pg in self.pages():
            if req(pg, "index", "page.index") == p:
                return pg
        raise Falha(f"pagina_ausente:{p}")

    def blocks(self):
        for pg in self.pages():
            for b in sorted(req(pg, "blocks", "page.blocks"), key=lambda b: b.get("ordinal", 0)):
                yield b

    def block(self, bid):
        for b in self.blocks():
            if b.get("id") == bid:
                return b
        return None

    @staticmethod
    def toca(b, p):
        if req(b, "page", "block.page") == p:
            return True
        return any(fr.get("page") == p for fr in b.get("fragments") or [])

    def blocks_pagina(self, p):
        return [b for b in self.blocks() if self.toca(b, p)]

    def com_texto(self, p, s):
        alvo = N(s)
        return [b for b in self.blocks_pagina(p) if alvo in N(req(b, "text", "block.text"))]

    def notes(self):
        return req(self.doc, "notes")

    def relations(self, tipo=None):
        rs = req(self.doc, "relations")
        return [r for r in rs if tipo is None or r.get("type") == tipo]

    def md_req(self):
        if self.md is None:
            raise Ausente("document.md")
        return self.md

    def pagina_do_offset(self, b, pos):
        for fr in b.get("fragments") or []:
            if fr["text_start"] <= pos < fr["text_end"]:
                return fr["page"]
        return b["page"]

    # -- notas e chamadas -------------------------------------------------------------------------------------
    def texto_sem_marca(self, b, marca):
        t = N(req(b, "text", "block.text"))
        if marca and t.startswith(marca):
            t = t[len(marca):].lstrip(" .):-")
        return t

    def achar_nota(self, ref):
        """Notas cuja primeira parte esta na pagina e cujo texto, sem a marca, comeca por inicio."""
        achadas = []
        for n in self.notes():
            partes = req(n, "parts", "note.parts")
            if not partes:
                continue
            b = self.block(partes[0])
            if b is None or not self.toca(b, ref["pagina"]):
                continue
            if self.texto_sem_marca(b, ref.get("marca_impressa")).startswith(N(ref["inicio"])):
                achadas.append(n)
        return achadas

    def achar_chamadas(self, ch):
        """(bloco, ancora) footnote_call localizadas na pagina, com texto = chamada e contexto a esquerda."""
        achadas = []
        for b in self.blocks_pagina(ch["pagina"]):
            texto = req(b, "text", "block.text")
            for a in b.get("anchors") or []:
                if a.get("kind") != "footnote_call" or not a.get("located"):
                    continue
                ts, te = a.get("text_start"), a.get("text_end")
                if ts is None or te is None or self.pagina_do_offset(b, ts) != ch["pagina"]:
                    continue
                if N(texto[ts:te]) != N(ch["impressa"]):
                    continue
                if N(texto[:ts]).endswith(N(ch["contexto_esq"])):
                    achadas.append((b, a))
        return achadas

    def localizar(self, p, partes, grupo):
        """Ocorrencias de partes (contexto, trecho, contexto) em blocos da pagina, com no maximo um branco entre
        elas; devolve (bloco, inicio bruto, fim bruto) do grupo indicado."""
        rx = re.compile(r"\s?".join(("(" + re.escape(N(x)) + ")") for x in partes))
        achadas = []
        for b in self.blocks_pagina(p):
            ns, idx = nmap(req(b, "text", "block.text"))
            for m in rx.finditer(ns):
                s, e = m.span(grupo)
                if e > s:
                    achadas.append((b, idx[s], idx[e - 1] + 1))
        return achadas


# ---------------------------------------------------------------------------------------------------------
# Avaliacao por tipo
# ---------------------------------------------------------------------------------------------------------
def _contem_md(ctx, s):
    return N(s) in N(ctx.md_req())


def t_ligacao(it, ctx):
    ch, ref = it["chamada"], it["nota"]
    cands = ctx.achar_chamadas(ch)
    if not cands:
        nao_loc = [a for b in ctx.blocks_pagina(ch["pagina"]) for a in b.get("anchors") or []
                   if a.get("kind") == "footnote_call" and not a.get("located")
                   and (a.get("mark") or {}).get("printed") == ch["impressa"]]
        raise Falha("ancora_nao_localizada" if nao_loc else "chamada_ausente")
    notas = ctx.achar_nota(ref)
    if not notas:
        raise Falha("nota_ausente")
    esperado = ch["mark"]
    obs = []
    for b, a in cands:
        mk = req(a, "mark", "anchor.mark")
        if mk.get("printed") != esperado["printed"] or mk.get("form") != esperado["form"]:
            obs.append(f"mark.form={mk.get('form')}")
            continue
        for r in ctx.relations("footnote_link"):
            if r.get("from_anchor") != a["id"]:
                continue
            alvo = [n for n in notas if n["id"] == r.get("to_note")]
            if not alvo:
                obs.append("ligacao_para_outra_nota")
                continue
            if r.get("from") != b["id"] or r.get("to") != alvo[0]["parts"][0]:
                obs.append("relacao_incoerente")
                continue
            if r.get("state") not in it["estados_aceitos"]:
                obs.append(f"estado:{r.get('state')}")
                continue
            extra = [f"{k}={mk.get(k)}" for k in ("presentation", "number") if mk.get(k) != esperado[k]]
            return True, "ok" + (" (obs: " + ", ".join(extra) + ")" if extra else "")
    raise Falha(obs[0] if obs else "ligacao_ausente")


def _numero(trecho):
    m = re.search(r"\d+", trecho)
    return int(m.group()) if m else None


def _nao_localizadas_excedentes(ctx, pagina, notas_ids):
    """Toda ancora footnote_call nao localizada da pagina ligada a nota do negativo, qualquer que seja mark.number ou
    mark.printed, conta contra as chamadas legitimas declaradas no gabarito (itens ligacao da pagina para essa nota):
    ha excedente se existe ao menos uma nao localizada ligada e o total de ancoras ligadas passa das legitimas."""
    if not notas_ids:
        return False
    legitimas = sum(1 for i in (ctx.gab or {}).get("itens", []) if i.get("tipo") == "ligacao"
                    and i["chamada"]["pagina"] == pagina and "nota" in i
                    and {n["id"] for n in ctx.achar_nota(i["nota"])} & notas_ids)
    ligadas, soltas = set(), set()
    for b in ctx.blocks_pagina(pagina):
        for a in b.get("anchors") or []:
            if a.get("kind") != "footnote_call":
                continue
            if not any(r.get("from_anchor") == a["id"] and r.get("to_note") in notas_ids
                       for r in ctx.relations("footnote_link")):
                continue
            if a.get("located"):
                ligadas.add(a["id"])
            elif a.get("page") == pagina:
                ligadas.add(a["id"])
                soltas.add(a["id"])
    return bool(soltas) and len(ligadas) > legitimas


def _notas_da_pagina(ctx, pagina, numero):
    ids = set()
    for n in ctx.notes():
        b = ctx.block(n["parts"][0]) if n.get("parts") else None
        if b is not None and ctx.toca(b, pagina) and ((n.get("mark") or {}).get("number") == numero or
                                                      (n.get("mark") or {}).get("printed") == str(numero)):
            ids.add(n["id"])
    return ids


def t_ligacao_proibida(it, ctx):
    ch = it["chamada"]
    if "trecho" in ch:
        ancoras = []
        for b, s, e in ctx.localizar(ch["pagina"], [ch["contexto_esq"], ch["trecho"]], 2):
            ancoras += [a["id"] for a in b.get("anchors") or [] if a.get("kind") == "footnote_call"
                        and a.get("located") and a["text_start"] < e and s < a["text_end"]]
    else:
        ancoras = [a["id"] for _, a in ctx.achar_chamadas(ch)]
    notas = ctx.achar_nota(it["nota"])
    if "trecho" in ch and notas and _nao_localizadas_excedentes(ctx, ch["pagina"], {n["id"] for n in notas}):
        raise Falha("ancora_nao_localizada_ligada")
    if not ancoras or not notas:
        return True, "ok (sem ancora ou sem nota)"
    ids = {n["id"] for n in notas}
    primeiras = {n["parts"][0] for n in notas}
    for r in ctx.relations("footnote_link"):
        if r.get("from_anchor") in ancoras and (r.get("to_note") in ids or r.get("to") in primeiras):
            raise Falha("ligacao_proibida_presente")
    return True, "ok"


def t_ancora_proibida(it, ctx):
    occ = ctx.localizar(it["pagina"], [it["contexto_esq"], it["trecho"], it["contexto_dir"]], 2)
    if len(occ) < it.get("ocorrencia", 1):
        raise Falha("trecho_ausente")
    b, s, e = occ[it.get("ocorrencia", 1) - 1]
    ids = [a["id"] for a in b.get("anchors") or [] if a.get("kind") == "footnote_call" and a.get("located")
           and a.get("text_start") is not None and a["text_start"] < e and s < a["text_end"]]
    if ids:
        ligada = any(r.get("from_anchor") in ids for r in ctx.relations("footnote_link"))
        raise Falha("ligacao_no_negativo" if ligada else "ancora_no_negativo")
    num = _numero(it["trecho"])
    if _nao_localizadas_excedentes(ctx, it["pagina"], _notas_da_pagina(ctx, it["pagina"], num)):
        raise Falha("ancora_nao_localizada_ligada")
    return True, "ok"


def t_papel(it, ctx):
    bs = ctx.com_texto(it["pagina"], it["texto"])
    if not bs:
        raise Falha("texto_ausente")
    roles = [req(b, "role", "block.role") for b in bs]
    if "role" in it and it["role"] not in roles:
        raise Falha(f"role:{roles[0]}")
    proib = set(it.get("roles_proibidos") or [])
    if proib & set(roles):
        raise Falha(f"role_proibido:{sorted(proib & set(roles))[0]}")
    return True, "ok"


def t_nao_fundido(it, ctx):
    md = ctx.md_req()
    for par in re.split(r"\n\s*\n", md):
        if N(it["texto"]) in N(par) and N(it["corpo_vizinho"]) in N(par):
            raise Falha("fundido_ao_corpo")
    return True, "ok"


def t_rotulo_pagina(it, ctx):
    lb = req(ctx.page(it["pagina"]), "labels", "page.labels")
    for k in ("declared", "observed"):
        if k in it:
            v = req(lb, k, f"labels.{k}")
            if (v is None) != (it[k] is None) or (v is not None and N(v) != N(it[k])):
                raise Falha(f"{k}:{_curto(v) if v is not None else 'null'}")
    st = req(lb, "state", "labels.state")
    if "state_aceitos" in it and st not in it["state_aceitos"]:
        raise Falha(f"state:{st}")
    if st in (it.get("state_proibidos") or []):
        raise Falha(f"state:{st}")
    if it.get("divergence") == "nao_nulo" and not lb.get("divergence"):
        raise Falha("divergence_nula")
    return True, "ok"


def t_sem_deslocamento(it, ctx):
    for p, folio in enumerate(it["folios"], start=1):
        lb = req(ctx.page(p), "labels", "page.labels")
        for k in ("declared", "observed", "inferred"):
            v = lb.get(k)
            if v is not None and N(v) != N(folio):
                raise Falha(f"deslocado:p{p}.{k}")
    return True, "ok"


def t_titulos_md(it, ctx):
    n = sum(1 for l in ctx.md_req().splitlines() if l.startswith("#") and N(it["texto"]) in N(l))
    if n != it["contagem"]:
        raise Falha(f"titulos:{n}")
    return True, "ok"


def t_texto_presente(it, ctx):
    falta = [t for t in it["textos"] if not _contem_md(ctx, t)]
    if falta:
        raise Falha(f"ausente:{_curto(falta[0])}")
    return True, "ok"


def t_celula_mesclada(it, ctx):
    tabelas = [b for b in ctx.blocks_pagina(it["pagina"]) if b.get("role") == "table"]
    if tabelas:
        for b in tabelas:
            for linha in b.get("rows") or []:
                if any(N(it["texto"]) in N(c) for c in linha):
                    return True, "ok"
        raise Falha("celula_mesclada_ausente")
    if not _contem_md(ctx, it["texto"]):
        raise Falha("celula_mesclada_ausente")
    return True, "ok (sem bloco table)"


def t_paginas(it, ctx):
    idx = [req(p, "index", "page.index") for p in ctx.pages()]
    if idx != list(range(1, it["paginas"] + 1)):
        raise Falha(f"paginas:{len(idx)}")
    return True, "ok"


def t_pagina_vazia(it, ctx):
    n = len(req(ctx.page(it["pagina"]), "blocks", "page.blocks"))
    if n:
        raise Falha(f"blocos:{n}")
    return True, "ok"


def t_palavra_integra(it, ctx):
    md = N(ctx.md_req())
    if N(it["texto"]) not in md:
        raise Falha("palavra_ausente")
    ruins = [p for p in it["proibidas"] if N(p) in md]
    if ruins:
        raise Falha(f"forma_proibida:{_curto(ruins[0])}")
    return True, "ok"


def t_pagina_escaneada(it, ctx):
    pg = ctx.page(it["pagina"])
    qs = pg.get("quality_signals") or {}
    if not (pg.get("route") == "ocr" or (qs.get("page_image") or {}).get("in_source") is True):
        raise Falha(f"rota:{pg.get('route')}")
    if "ao menos um bloco" in it.get("regra", "") and not any(N(b.get("text", "")) for b in pg.get("blocks") or []):
        raise Falha("sem_bloco_de_texto")
    return True, "ok"


def t_conversao(it, ctx):
    if ctx.erro is not None:
        raise Falha(f"erro:{_curto(ctx.erro.get('codigo'))}")
    status = req(ctx.doc, "status")
    if status not in it["status_aceitos"]:
        raise Falha(f"status:{status}")
    if len(ctx.pages()) != it["paginas"]:
        raise Falha(f"paginas:{len(ctx.pages())}")
    erros = validar_v2(ctx.doc)
    if erros:
        raise Falha(f"v2_invalido:{erros[0]}")
    for pg in ctx.pages():
        fb = (pg.get("quality_signals") or {}).get("fallback_reason")
        if fb and not (pg.get("warnings") or ctx.doc.get("warnings")):
            raise Falha(f"fallback_sem_aviso:p{pg['index']}")
    return True, "ok" + ("" if erros is not None else " (estrutura nao validada: validador indisponivel)")


def t_sem_confirmed(it, ctx):
    for pg in ctx.pages():
        if req(req(pg, "labels", "page.labels"), "state", "labels.state") == "confirmed":
            raise Falha(f"confirmed:p{pg['index']}")
    return True, "ok"


def t_cardinalidade(it, ctx):
    notas = ctx.achar_nota(it["nota"])
    if not notas:
        raise Falha("nota_ausente")
    n = sum(1 for r in ctx.relations("footnote_link") if r.get("to_note") == notas[0]["id"])
    if n != it["footnote_links"]:
        raise Falha(f"footnote_links:{n}")
    return True, "ok"


def t_nota(it, ctx):
    notas = ctx.achar_nota(it)
    if not notas:
        raise Falha("nota_ausente")
    n = notas[0]
    partes = [ctx.block(b) for b in n["parts"]]
    if None in partes:
        raise Falha("parte_inexistente")
    junto = N(" ".join(b["text"] for b in partes))
    for c in it["contem"]:
        if N(c) not in junto:
            raise Falha("paragrafo_fora_da_nota")
        for outra in ctx.notes():
            if outra["id"] != n["id"] and outra.get("parts"):
                ob = ctx.block(outra["parts"][0])
                if ob is not None and N(c) in N(ob["text"]):
                    raise Falha("paragrafo_como_nota_propria")
        if any(b.get("role") == "body" and N(c) in N(b["text"]) for b in ctx.blocks()):
            raise Falha("paragrafo_como_corpo")
    if len(n["parts"]) < it["partes_min"]:
        raise Falha(f"partes:{len(n['parts'])}")
    return True, "ok"


def t_continuacao_nota(it, ctx):
    notas = ctx.achar_nota(it["nota"])
    if not notas:
        raise Falha("nota_ausente")
    n1 = notas[0]
    cont = it["continuacao"]
    cbs = [b for b in ctx.com_texto(cont["pagina"], cont["inicio"])]
    if not cbs:
        raise Falha("continuacao_ausente")
    cb = cbs[0]
    if cb.get("role") == "body":
        raise Falha("continuacao_em_body")
    if cb["id"] == n1["parts"][0]:
        raise Falha("forma_nao_aceita:bloco_unico")
    for outra in ctx.notes():
        if outra["id"] != n1["id"] and cb["id"] in (outra.get("parts") or []):
            raise Falha("continuacao_em_outra_nota")
    conts = [r for r in ctx.relations("continuation") if r.get("to") == cb["id"]
             and r.get("from") in n1["parts"]]
    if cb["id"] in n1["parts"]:
        if any(r.get("state") == "confirmed" for r in conts):
            return True, "ok (forma A)"
        raise Falha("parte_sem_continuation_confirmed")
    if any(r.get("state") == "candidate" and r.get("from") == n1["parts"][0] for r in conts):
        return True, "ok (forma B)"
    raise Falha("sem_continuation_candidate")


def t_marca_e_ordem(it, ctx):
    md = N(ctx.md_req())
    pos = md.find(N(it["corpo_antes"]))
    if pos < 0:
        raise Falha("corpo_ausente")
    for x in it["itens"]:
        rx = re.compile(r"(?<![" + LETRA_OU_DIGITO + "])" + re.escape(N(x["marca"])) + r"[^" + LETRA_OU_DIGITO +
                        r"]*?" + re.escape(N(x["texto"])))
        m = rx.search(md, pos + 1)
        if not m:
            raise Falha(f"marca_ou_ordem:{x['marca']}")
        pos = m.start()
    return True, "ok"


def t_sem_ligacao(it, ctx):
    ref = it["nota"]
    bs = [b for b in ctx.blocks_pagina(ref["pagina"])
          if ctx.texto_sem_marca(b, ref.get("marca_impressa")).startswith(N(ref["inicio"]))
          or N(ref["inicio"]) in N(b.get("text", ""))]
    if not bs:
        raise Falha("texto_ausente")
    ids = {b["id"] for b in bs}
    notas = {n["id"] for n in ctx.notes() if ids & set(n.get("parts") or [])}
    for r in ctx.relations("footnote_link"):
        if r.get("to") in ids or r.get("to_note") in notas:
            raise Falha("ligacao_presente")
    return True, "ok"


def t_juncao(it, ctx):
    antes = it["antes"]
    for b in ctx.com_texto(it["pagina_inicio"], antes):
        frs = b.get("fragments") or []
        if len(frs) < it["fragmentos_min"]:
            continue
        paginas = {f["page"] for f in frs}
        if not {it["pagina_inicio"], it["pagina_fim"]} <= paginas:
            continue
        ok_rm = False
        for r in req(ctx.doc, "render_map"):
            if r.get("block_id") != b["id"] or r.get("transform") != "soft_hyphen_join":
                continue
            for rm in r.get("removed") or []:
                a, z = rm["text_start"], rm["text_end"]
                if N(b["text"][a:z]) == N(it["removido"]) and N(b["text"][:a]).endswith(N(antes[:-1])):
                    ok_rm = True
        if not ok_rm:
            raise Falha("hifen_fora_de_removed")
        if not _contem_md(ctx, it["unido"]):
            raise Falha("md_sem_juncao")
        return True, "ok"
    raise Falha("sem_bloco_com_fragmentos")


def t_alternativas(it, ctx):
    p = it["pagina"]
    leg = N(it["legenda"]) if it.get("legenda") else None
    com_a = ctx.com_texto(p, it["antes"])
    com_d = ctx.com_texto(p, it["depois"])
    if not com_a or not com_d:
        raise Falha("texto_ausente")
    for b in com_a:
        if b in com_d:  # forma A
            if leg and leg in N(b["text"]):
                raise Falha("legenda_no_paragrafo")
            if len(b.get("fragments") or []) < 2:
                raise Falha("forma_A_sem_fragmentos")
            ns, idx = nmap(b["text"])
            ia, idp = ns.find(N(it["antes"])), ns.find(N(it["depois"]))
            if ia < 0 or idp < 0:
                raise Falha("texto_ausente")
            fim_a, ini_d = idx[ia + len(N(it["antes"])) - 1] + 1, idx[idp]
            figuras = {x["id"] for x in ctx.blocks() if x.get("role") == "figure"}
            for a in b.get("anchors") or []:
                if a.get("kind") == "object_position" and a.get("located") and \
                        fim_a <= a["text_start"] <= ini_d and \
                        any(r.get("from_anchor") == a["id"] and r.get("to") in figuras
                            for r in ctx.relations("anchored_in")):
                    return True, "ok (forma A)"
            raise Falha("forma_A_sem_anchored_in")
    xs = [b for b in com_a if N(b["text"]).endswith(N(it["antes"]))]
    ys = [b for b in com_d if N(b["text"]).startswith(N(it["depois"]))]
    for b in xs + ys:
        if leg and leg in N(b["text"]):
            raise Falha("legenda_no_paragrafo")
    for x in xs:
        for y in ys:
            if any(r.get("from") == x["id"] and r.get("to") == y["id"] and r.get("state") == "candidate"
                   for r in ctx.relations("continuation")):
                return True, "ok (forma B)"
    raise Falha("nem_A_nem_B")


def t_fronteira(it, ctx):
    a = ctx.com_texto(it["pagina"], it["antes"])
    d = ctx.com_texto(it["pagina"], it["depois"])
    if not a or not d:
        raise Falha("texto_ausente")
    if {b["id"] for b in a} & {b["id"] for b in d}:
        raise Falha("mesmo_bloco")
    return True, "ok"


def t_ordem(it, ctx):
    md = N(ctx.md_req())
    pos = [md.find(N(s)) for s in it["sequencia"]]
    if -1 in pos:
        raise Falha(f"ausente:{pos.index(-1) + 1}")
    if pos != sorted(pos):
        raise Falha("fora_de_ordem")
    return True, "ok"


def t_texto_md_contagem(it, ctx):
    n = N(ctx.md_req()).count(N(it["texto"]))
    if n != it["contagem"]:
        raise Falha(f"contagem:{n}")
    return True, "ok"


def t_repeticao_ocr(it, ctx):
    pg = ctx.page(it["pagina"])
    avisos = list(pg.get("warnings") or []) + [w for b in pg.get("blocks") or [] for w in b.get("warnings") or []]
    rep_qs = ((pg.get("quality_signals") or {}).get("ocr") or {}).get("repetition")
    diag = [w for w in avisos if w in AVISOS_REPETICAO or re.search(r"repet|repeat|degenera", w, re.I)]
    if not (isinstance(rep_qs, (int, float)) and not isinstance(rep_qs, bool) and rep_qs > 0):
        raise Falha("sem_aviso_de_repeticao" + (f" (diagnostico: codigo {diag[0]})" if diag else ""))
    no_mapa = {r.get("block_id") for r in req(ctx.doc, "render_map")}
    alvo = N(it["texto_repetido"])
    blocos = sorted(pg.get("blocks") or [], key=lambda b: b.get("ordinal", 0))
    grupos, atual = [], []
    for b in blocos:  # um bloco com a linha >= 2 vezes, ou blocos consecutivos com a linha
        if alvo in N(b.get("text", "")):
            atual.append(b)
        else:
            grupos.append(atual)
            atual = []
    grupos.append(atual)
    proprios = [g for g in grupos if g and sum(N(b.get("text", "")).count(alvo) for b in g) >= 2]
    if not proprios:
        raise Falha("sem_bloco_da_repeticao")
    if not any(all(b["id"] not in no_mapa for b in g) for g in proprios):
        raise Falha("repeticao_no_render_map")
    n = N(ctx.md_req()).count(alvo)
    if n > it["max_ocorrencias_md"]:
        raise Falha(f"md_ocorrencias:{n}")
    return True, "ok"


def _texto_blocos(ctx, pagina=None):
    bs = ctx.blocks() if pagina is None else [b for b in ctx.blocks() if ctx.toca(b, pagina)]
    return N(" ".join(req(b, "text", "block.text") for b in bs))


def t_texto_decodificado(it, ctx):
    texto = _texto_blocos(ctx)
    if "�" in texto or (ctx.md and "�" in ctx.md):
        raise Falha("U+FFFD")
    if texto == N(it["texto"]):
        return True, "ok"
    tabelas = [b for b in ctx.blocks() if b.get("role") == "table"]
    if tabelas:
        esperado = [N(c) for c in re.split(r"[;\n]", it["texto"]) if N(c)]
        obtido = []
        for b in tabelas:
            if b.get("rows"):
                obtido += [N(c) for l in b["rows"] for c in l if N(c)]
            else:  # rows null: compara pelo block.text, celulas separadas por ; | tabulacao ou quebra de linha
                obtido += [N(c) for c in re.split(r"[;|\t\n]", b.get("text", "")) if N(c)]
        if obtido == esperado:
            return True, "ok (celulas da tabela)"
    raise Falha("texto_diverge")


def _caminho(pg, caminho):
    v = pg
    feito = []
    for parte in caminho.split("."):
        feito.append(parte)
        if not isinstance(v, dict) or parte not in v:
            raise Ausente(".".join(feito))
        v = v[parte]
    return v


def t_sinal(it, ctx):
    pg = ctx.page(it["pagina"])
    try:
        v = _caminho(pg, it["caminho"])
    except Ausente:
        if "ausente_equivale" in it:
            v = it["ausente_equivale"]
        elif it.get("regra", "").startswith("se o sinal existir"):
            return True, "ok (sinal ausente)"
        else:
            raise
    if "igual" in it:
        esp = it["igual"]
        if v != esp or (isinstance(v, bool) or isinstance(esp, bool)) and type(v) is not type(esp):
            raise Falha(f"valor:{_curto(v)}")
    elif "nulo" in it:
        if (v is None) != bool(it["nulo"]):
            raise Falha("nao_nulo" if it["nulo"] else "nulo")
    elif "maior_que" in it:
        if not isinstance(v, (int, float)) or not v > it["maior_que"]:
            raise Falha(f"valor:{_curto(v)}")
    elif "menor_que" in it:
        if not isinstance(v, (int, float)) or not v < it["menor_que"]:
            raise Falha(f"valor:{_curto(v)}")
    elif "maior_ou_igual" in it:
        if not isinstance(v, (int, float)) or not v >= it["maior_ou_igual"]:
            raise Falha(f"valor:{_curto(v)}")
    elif "aproximado" in it:
        if not isinstance(v, (int, float)) or abs(v - it["aproximado"]) > it["tolerancia"]:
            raise Falha(f"valor:{_curto(v)}")
    elif "em" in it:
        try:
            nome = codecs.lookup(str(v)).name
        except LookupError:
            raise Falha(f"codec_desconhecido:{_curto(v)}")
        if nome not in it["canonicos"]:
            raise Falha(f"codec:{nome}")
    elif "algum_maior_que" in it:
        cfg = it["algum_maior_que"]
        if not isinstance(v, dict):
            raise Ausente(it["caminho"])
        if not any(isinstance(v.get(c), (int, float)) and v[c] > cfg["valor"] for c in cfg["campos"]):
            raise Falha("nenhum_contador")
    else:
        raise Falha("condicao_desconhecida")
    return True, "ok"


def t_aviso(it, ctx):
    pg = ctx.page(it["pagina"])
    avisos = req(pg, "warnings", "page.warnings")
    if (it["codigo"] in avisos) != it["presente"]:
        raise Falha("aviso_ausente" if it["presente"] else "aviso_presente")
    return True, "ok"


def t_resultado(it, ctx):
    if ctx.erro is None:
        raise Falha("sem_erro")
    if ctx.erro.get("codigo") != it["esperado"]:
        raise Falha(f"codigo:{_curto(ctx.erro.get('codigo'))}")
    proib = it["proibido_em_saida"]
    alvos = [ctx.saida / "document.json", ctx.saida / "document.md"] + sorted((ctx.saida / "assets").rglob("*"))
    for arq in alvos:  # so as saidas do conversor; cli-stdout.txt e erro.json ficam fora
        if arq.is_file():
            b = arq.read_bytes()
            if proib.encode("utf-8") in b or b"\\ufffd" in b.lower():
                raise Falha(f"U+FFFD_em:{arq.name}")
    return True, "ok"


def t_texto_proibido(it, ctx):
    todo = N((ctx.md or "") + " " + _texto_blocos(ctx))
    if any(N(t) in todo for t in it["textos"]):
        raise Falha("reinterpretado")
    return True, "ok"


def t_sem_avisos(it, ctx):
    avisos = req(ctx.page(it["pagina"]), "warnings", "page.warnings")
    ruins = [w for w in avisos if w in AVISOS_CODIFICACAO or "encoding" in w]
    if ruins:
        raise Falha(f"aviso:{ruins[0]}")
    return True, "ok"


def t_texto_nativo(it, ctx):
    if N(it["observado"]) not in _texto_blocos(ctx, it["pagina"]):
        raise Falha("observado_ausente")
    return True, "ok"


def t_texto_bloco(it, ctx):
    if not ctx.com_texto(it["pagina"], it["texto"]):
        raise Falha("trecho_ausente_ou_alterado")
    return True, "ok"


def t_imagem(it, ctx):
    from PIL import Image, ImageChops, ImageOps, ImageStat
    assets = [b["asset"] for b in ctx.blocks() if b.get("asset")]
    if not assets:
        raise Ausente("block.asset")
    caminho = ctx.saida / assets[0]
    if not caminho.exists():
        raise Falha("arquivo_do_asset_ausente")
    with Image.open(caminho) as im, Image.open(ctx.fixture) as orig:
        if im.size != (it["largura_exibida"], it["altura_exibida"]):
            raise Falha(f"dimensoes:{im.size[0]}x{im.size[1]}")
        exibida = ImageOps.exif_transpose(orig).convert("L")
        a = im.convert("L")
        if a.size != exibida.size:
            raise Falha("dimensoes_da_entrada")
        if it["inalterada"]:
            if a.tobytes() != orig.convert("L").tobytes():
                raise Falha("pixels_alterados")
            return True, "ok"
        media = ImageStat.Stat(ImageChops.difference(a, exibida)).mean[0]
        if media > TOLERANCIA_PIXELS:
            raise Falha(f"pixels_divergem:{media:.1f}")
    return True, "ok"


def t_texto_ocr(it, ctx):
    if _texto_blocos(ctx) != N(" ".join(it["linhas"])):
        raise Falha("texto_ocr_diverge")
    return True, "ok"


def t_carimbo(it, ctx):
    bs = ctx.blocks_pagina(it["pagina"])
    girados = [b for b in bs if b.get("direction") == it["direction"] and b.get("role") == it["role"]]
    if not girados:
        raise Falha("sem_bloco_girado")
    if N(it["texto"]) not in N(" ".join(b["text"] for b in girados)):
        raise Falha("carimbo_incompleto")
    palavras = N(it["texto"]).split(" ")
    trechos = {" ".join(palavras[i:i + 3]) for i in range(len(palavras) - 2)}
    for b in bs:
        if b.get("role") != "furniture" and any(t in N(b.get("text", "")) for t in trechos):
            raise Falha("carimbo_fora_do_mobiliario")
    return True, "ok"


def t_diagnostico(it, ctx):
    return None, "diagnostico_nao_avaliado"


def t_texto_renderizado(it, ctx):
    r = difflib.SequenceMatcher(None, N(" ".join(it["linhas"])), _texto_blocos(ctx, it["pagina"]),
                                autojunk=False).ratio()
    return None, f"diagnostico:similaridade={r:.3f}"


def t_contrato_v2(it, ctx):
    erros = validar_v2(ctx.doc)
    if erros is None:
        raise Falha("validador_indisponivel")
    if erros:
        raise Falha(f"v2_invalido:{erros[0]}")
    return True, "ok"


def item_contrato_v2(gab):
    """Item gate implicito: so quando a conversao nao deve falhar (a fixture nao tem item resultado)."""
    if any(i.get("tipo") == "resultado" for i in gab.get("itens", [])):
        return None
    return {"id": f"{gab['fixture']}:contrato_v2", "tipo": "contrato_v2", "gate": True,
            "regra": "document.json valido por scripts/validar_modelo_v2.py (estrutura e invariantes)"}


TIPOS = {
    "contrato_v2": t_contrato_v2,
    "ligacao": t_ligacao, "ligacao_proibida": t_ligacao_proibida, "ancora_proibida": t_ancora_proibida,
    "papel": t_papel, "nao_fundido": t_nao_fundido, "rotulo_pagina": t_rotulo_pagina,
    "sem_deslocamento": t_sem_deslocamento, "titulos_md": t_titulos_md, "texto_presente": t_texto_presente,
    "celula_mesclada": t_celula_mesclada, "paginas": t_paginas, "pagina_vazia": t_pagina_vazia,
    "palavra_integra": t_palavra_integra, "pagina_escaneada": t_pagina_escaneada,
    "texto_renderizado": t_texto_renderizado, "conversao": t_conversao, "sem_confirmed": t_sem_confirmed,
    "cardinalidade": t_cardinalidade, "nota": t_nota, "continuacao_nota": t_continuacao_nota,
    "marca_e_ordem": t_marca_e_ordem, "sem_ligacao": t_sem_ligacao, "juncao": t_juncao,
    "alternativas": t_alternativas, "fronteira": t_fronteira, "ordem": t_ordem,
    "texto_md_contagem": t_texto_md_contagem, "repeticao_ocr": t_repeticao_ocr,
    "texto_decodificado": t_texto_decodificado, "sinal": t_sinal, "aviso": t_aviso, "resultado": t_resultado,
    "texto_proibido": t_texto_proibido, "sem_avisos": t_sem_avisos, "texto_nativo": t_texto_nativo,
    "texto_bloco": t_texto_bloco, "imagem": t_imagem, "texto_ocr": t_texto_ocr, "carimbo": t_carimbo,
    "margem_k4": t_diagnostico, "ocr_illegible": t_diagnostico, "diagnostico_intercalacao": t_diagnostico,
}

_VALIDADOR = None


def validar_v2(doc):
    """Erros do validador do contrato (estrutura e invariantes) ou None se o validador nao estiver disponivel."""
    global _VALIDADOR
    if _VALIDADOR is None:
        caminho = RAIZ / "scripts" / "validar_modelo_v2.py"
        if not caminho.exists():
            _VALIDADOR = False
        else:
            spec = importlib.util.spec_from_file_location("validar_modelo_v2", caminho)
            _VALIDADOR = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_VALIDADOR)
    if _VALIDADOR is False:
        return None
    est = _VALIDADOR.estrutura(doc) or []
    try:
        inv = _VALIDADOR.invariantes(doc) if not est else []
    except (KeyError, TypeError) as exc:
        inv = [("estrutura_incompleta", type(exc).__name__)]
    return [c for c, _ in est + inv]


def avaliar_item(it: dict, ctx: Contexto) -> tuple:
    if it["tipo"] not in TIPOS:
        return False, f"tipo_desconhecido:{it['tipo']}"
    exige_doc = it["tipo"] not in ("resultado", "margem_k4", "ocr_illegible", "diagnostico_intercalacao")
    if exige_doc:
        if ctx.erro is not None:
            return False, f"conversao_falhou:{_curto(ctx.erro.get('codigo'))}"
        if ctx.doc is None:
            return False, "saida_ausente"
        if ctx.doc.get("_invalido"):
            return False, "document_json_ilegivel"
    try:
        return TIPOS[it["tipo"]](it, ctx)
    except Ausente as e:
        return False, f"campo_ausente:{e.args[0]}"
    except Falha as e:
        return False, str(e.args[0])[:80]
    except (KeyError, TypeError, IndexError, ValueError) as e:
        return False, f"saida_malformada:{type(e).__name__}"


# ---------------------------------------------------------------------------------------------------------
# Execucao, selecao de casos e agregados
# ---------------------------------------------------------------------------------------------------------
def parse_casos(spec: str | None) -> set[str]:
    todos = {f"C{i}" for i in range(1, 38)}
    if not spec:
        return todos - CASOS_PADRAO_FORA
    sel = set()
    for parte in spec.replace(" ", "").split(","):
        m = re.fullmatch(r"C(\d+)(?:-C?(\d+))?", parte, re.I)
        if not m:
            raise SystemExit(f"--casos invalido: {parte}")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        sel |= {f"C{i}" for i in range(a, b + 1)}
    return sel


def montar_comando(cmd, cmd_json, entrada, saida, windows=None):
    windows = (sys.platform == "win32") if windows is None else windows
    if cmd_json:
        base = json.loads(cmd_json)
        if not isinstance(base, list) or not all(isinstance(x, str) for x in base):
            raise SystemExit("--executar-json exige lista JSON de cadeias")
    else:
        base = shlex.split(cmd, posix=not windows)
        if windows:
            base = [x[1:-1] if len(x) >= 2 and x[0] == x[-1] == '"' else x for x in base]
    return base + [str(entrada), str(saida)]


def _codigo_de_erro(texto):
    objs = []
    texto = (texto or "").strip()
    try:
        objs.append(json.loads(texto))
    except ValueError:
        for linha in texto.splitlines():
            try:
                objs.append(json.loads(linha))
            except ValueError:
                pass
    pilha = list(objs)
    while pilha:
        o = pilha.pop(0)
        if isinstance(o, list):
            pilha += o
        elif isinstance(o, dict):
            if o.get("status") in ("failed", "cancelled", "timeout") and o.get("error_code"):
                return o["error_code"]
            pilha += [v for k, v in o.items() if k in ("files", "results", "items") and isinstance(v, list)]
    return None


def registrar_execucao(saida: Path, rc, stdout: str, stderr: str):
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "cli-stdout.txt").write_text(stdout or "", encoding="utf-8")
    if (saida / "erro.json").exists():
        return
    for origem, texto in (("stdout", stdout), ("stderr", stderr)):
        cod = _codigo_de_erro(texto)
        if cod:
            (saida / "erro.json").write_text(json.dumps({"codigo": cod, "origem": origem}), encoding="utf-8")
            return
    if rc != 0:
        (saida / "erro.json").write_text(json.dumps({"codigo": f"exit_{rc}"}), encoding="utf-8")


def executar(cmd, entrada: Path, saida: Path, timeout: int, cmd_json=None):
    saida.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(montar_comando(cmd, cmd_json, entrada, saida), capture_output=True, timeout=timeout)
        rc, out, err = r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        rc, out, err = "timeout", "", ""
    registrar_execucao(saida, rc, out, err)


def _diretorio_saida(saidas: Path, nome: str) -> Path:
    d = saidas / nome
    if (d / "document.json").exists() or (d / "erro.json").exists() or not d.exists():
        return d
    achados = sorted(d.rglob("document.json"))
    return achados[0].parent if len(achados) == 1 else d


def avaliar(fixtures: Path, saidas: Path, casos: set[str], cmd: str | None = None, timeout: int = 900,
            cmd_json: str | None = None) -> dict:
    manifesto = json.loads((fixtures / "manifesto.json").read_text(encoding="utf-8"))
    rel = {"formato": "traslado-corpus-a/avaliacao-1", "casos_selecionados": sorted(casos, key=lambda c: int(c[1:])),
           "fixtures": [], "por_caso": {}, "total": {"aprovados": 0, "total": 0}}
    for f in manifesto["fixtures"]:
        if not set(f["casos"]) & casos:
            continue
        if cmd or cmd_json:
            executar(cmd, fixtures / f["arquivo"], saidas / f["nome"], timeout, cmd_json)
        gab = json.loads((fixtures / f["gabarito"]).read_text(encoding="utf-8"))
        ctx = Contexto(gab, _diretorio_saida(saidas, f["nome"]), fixtures / f["arquivo"])
        itens = []
        implicito = item_contrato_v2(gab)
        for it in gab["itens"] + ([implicito] if implicito else []):
            ok, motivo = avaliar_item(it, ctx)
            caso = gab["casos"][0]
            itens.append({"id": it["id"], "caso": caso, "gate": it["gate"], "aprovado": ok, "motivo": motivo})
            if it["gate"]:
                ag = rel["por_caso"].setdefault(caso, {"aprovados": 0, "total": 0})
                ag["total"] += 1
                rel["total"]["total"] += 1
                if ok is True:
                    ag["aprovados"] += 1
                    rel["total"]["aprovados"] += 1
        rel["fixtures"].append({"nome": f["nome"], "casos": f["casos"], "itens": itens})
    rel["por_caso"] = dict(sorted(rel["por_caso"].items(), key=lambda kv: int(kv[0][1:])))
    rel["aprovado"] = bool(rel["fixtures"]) and rel["total"]["aprovados"] == rel["total"]["total"]
    return rel


def relatorio_md(rel: dict) -> str:
    l = ["# Camada A: avaliacao", "", f"Casos: {', '.join(rel['casos_selecionados'])}", "",
         f"Total (itens gate): {rel['total']['aprovados']}/{rel['total']['total']} "
         f"({'APROVADO' if rel['aprovado'] else 'REPROVADO'})", "", "| Caso | Aprovados | Total |", "|---|---|---|"]
    l += [f"| {c} | {a['aprovados']} | {a['total']} |" for c, a in rel["por_caso"].items()]
    falhas = [(f["nome"], i) for f in rel["fixtures"] for i in f["itens"] if i["gate"] and i["aprovado"] is not True]
    if falhas:
        l += ["", "## Itens gate reprovados", "", "| Item | Motivo |", "|---|---|"]
        l += [f"| {i['id']} | {i['motivo']} |" for _, i in falhas]
    return "\n".join(l) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Confere saidas do conversor contra os gabaritos da Camada A.")
    ap.add_argument("--fixtures", required=True, type=Path)
    ap.add_argument("--saidas", required=True, type=Path)
    ap.add_argument("--executar", help="comando do conversor; recebe ENTRADA e SAIDA_DIR")
    ap.add_argument("--executar-json", help='comando como lista JSON, ex.: ["C:\\\\py.exe", "-m", "traslado"]')
    ap.add_argument("--casos", help="ex.: C11-C37 ou C2,C11-C26 (padrao: todos menos C1 e C9)")
    ap.add_argument("--timeout", type=int, default=900, help="segundos por fixture com --executar")
    ap.add_argument("--json", type=Path, help="grava o relatorio JSON neste arquivo (padrao: saida padrao)")
    ap.add_argument("--relatorio-md", type=Path)
    a = ap.parse_args(argv)
    rel = avaliar(a.fixtures, a.saidas, parse_casos(a.casos), a.executar, a.timeout, a.executar_json)
    texto = json.dumps(rel, ensure_ascii=False, indent=2) + "\n"
    if a.json:
        a.json.write_text(texto, encoding="utf-8")
    else:
        sys.stdout.write(texto)
    if a.relatorio_md:
        a.relatorio_md.write_text(relatorio_md(rel), encoding="utf-8")
    if not rel["fixtures"]:
        return 2
    return 0 if rel["aprovado"] else 1


if __name__ == "__main__":
    sys.exit(main())
