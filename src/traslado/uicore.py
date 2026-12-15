# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Ricardo Peres Freoa
"""Partes das interfaces que não dependem de Tk: rótulos de estado, leitura da configuração TOML,
texto de capacidades e leitura da prévia. Usadas pela interface Tk (gui) e pela interface web local (webui)."""
from __future__ import annotations

from pathlib import Path
import tomllib

from .model import Options

STATUS = {"complete": "Concluído", "partial": "Parcial — revisar avisos", "failed": "Falhou",
          "cancelled": "Cancelado", "timeout": "Tempo esgotado"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
PREVIEW_LIMIT = 128 * 1024
CONFIG_LIMIT = 64 * 1024


def read_configuration(path: str) -> dict:
    path = path.strip().strip('"')
    if Path(path).suffix.lower() in {".yaml", ".yml"}:
        raise ValueError("A configuração v6 usa TOML. O YAML da v5.5 não é compatível.")
    with Path(path).expanduser().open("rb") as reader:
        payload = reader.read(CONFIG_LIMIT + 1)
    if len(payload) > CONFIG_LIMIT:
        raise ValueError("Configuração excede o limite de 64 KB")
    data = tomllib.loads(payload.decode("utf-8"))
    if set(data) != {"conversion"} or not isinstance(data["conversion"], dict):
        raise ValueError("Use somente a seção [conversion] na configuração TOML")
    Options(**data["conversion"])
    return data["conversion"]


def capability_text(report: dict, language: str) -> str:
    capabilities = report.get("capabilities", {})
    names = {"fitz": "PDF", "PIL": "Imagens", "docx": "DOCX", "openpyxl": "XLSX", "pptx": "PPTX"}
    labels = [f'{label}: {"disponível" if capabilities.get(module, {}).get("available") else "instale Full"}'
              for module, label in names.items()]
    parts = [" · ".join(labels)]
    available = report.get("languages", [])
    missing = sorted(set(language.split("+")) - set(available))
    parts.append("OCR: " + ("Tesseract encontrado" if report.get("tesseract") else "Tesseract não encontrado"))
    parts.append("Idiomas OCR instalados: " + (", ".join(available) or "nenhum verificado"))
    if missing:
        parts.append("Idiomas solicitados ausentes: " + ", ".join(missing))
    parts.extend(report.get("warnings", []))
    return "\n".join(parts)


def read_preview_bytes(output: str) -> tuple[str, bool]:
    """Lê até 128 KB do document.md de uma saída. Devolve (texto, truncado). OSError sobe ao chamador."""
    with (Path(output) / "document.md").open("rb") as reader:
        payload = reader.read(PREVIEW_LIMIT + 1)
    return payload[:PREVIEW_LIMIT].decode("utf-8", errors="replace"), len(payload) > PREVIEW_LIMIT
