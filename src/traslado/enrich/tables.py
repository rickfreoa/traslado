# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Tabelas (E3): só reconcilia com o v2 as tabelas que o `classic` já detecta; nenhum detector novo nesta etapa.

Bloco `table` sai com `rows` em lista (vazia quando o motor não observou células); bloco de texto com `rows` não
nulo é inconsistência do motor e fica como está, com aviso no bloco. C5 (tabela sem borda) segue sob
não-regressão: as células chegam ao Markdown pelo texto do `classic`.
"""
from __future__ import annotations

from .fatos import Contexto


def aplicar(ctx: Contexto) -> None:
    for _, bf in ctx.blocos():
        b = bf.v2
        if b["role"] == "table":
            if b.get("rows") is None and b["text"] == "":
                b["rows"] = []
        elif b.get("rows") and "table_rows_outside_table" not in b["warnings"]:
            b["warnings"].append("table_rows_outside_table")
