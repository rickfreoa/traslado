# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Interface de motor de layout (E3; D-M1): `classic` é o padrão; `pymupdf2` é opt-in experimental.

O `pymupdf2` só existe se o pacote o declarar (módulo `traslado.motor_pymupdf2` com `extrair`); nesta etapa ele não
é declarado. Motor pedido e indisponível, ou que falhe, cai no `classic` com aviso (C9), sem impedir a conversão.
Nada aqui muda a interface pública: o worker continua a chamar o `classic`.
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib
from typing import Callable

PADRAO = "classic"


@dataclass(frozen=True)
class Motor:
    nome: str
    experimental: bool
    extrair: Callable | None


def _classic() -> Motor:
    from ..formats import extract
    return Motor("classic", False, extract)


def disponiveis() -> dict[str, Motor]:
    motores = {"classic": _classic()}
    try:
        mod = importlib.import_module("traslado.motor_pymupdf2")
        if callable(getattr(mod, "extrair", None)):
            motores["pymupdf2"] = Motor("pymupdf2", True, mod.extrair)
    except ImportError:
        pass
    return motores


def escolher(nome: str | None) -> tuple[Motor, list[str]]:
    """O motor pedido, ou o `classic` com o aviso `layout_engine_fallback` quando o pedido não está disponível."""
    motores = disponiveis()
    if nome in (None, PADRAO):
        return motores[PADRAO], []
    if nome in motores:
        return motores[nome], []
    return motores[PADRAO], [f"layout_engine_fallback: {nome} indisponível"]


def executar(nome: str | None, *args) -> list[str]:
    """Roda o motor escolhido; falha de motor experimental recai no `classic` com aviso (C9)."""
    motor, avisos = escolher(nome)
    if motor.nome == PADRAO:
        motor.extrair(*args)
        return avisos
    try:
        motor.extrair(*args)
        return avisos
    except Exception as exc:  # o fallback é o contrato do opt-in: o erro vira aviso
        _classic().extrair(*args)
        return avisos + [f"layout_engine_fallback: {type(exc).__name__}"]
