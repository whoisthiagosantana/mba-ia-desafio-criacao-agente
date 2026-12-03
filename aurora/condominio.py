"""Cadastro fixo do condomínio (apartamentos e áreas), lido de dados/."""

import json
from datetime import date

from aurora.config import DIR_DADOS


def ler_json(nome: str) -> list[dict]:
    return json.loads((DIR_DADOS / nome).read_text(encoding="utf-8"))


APARTAMENTOS: dict[str, str] = {
    a["numero"]: a["morador"] for a in ler_json("apartamentos.json")
}
AREAS: dict[str, dict] = {a["id"]: a for a in ler_json("areas.json")}


def interpretar_data(texto: str) -> date | None:
    """Aceita só AAAA-MM-DD."""
    try:
        data = date.fromisoformat(texto.strip())
    except (ValueError, AttributeError):
        return None
    return data if data.isoformat() == texto.strip() else None
