"""Configuração por variáveis de ambiente (o .env, se existir, é carregado)."""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
DIR_DADOS = RAIZ / "dados"

load_dotenv(RAIZ / ".env")  # não sobrescreve o que já está no ambiente

APP_NAME = "aurora"
USER_ID = "morador"  # a identidade que vale é o apartamento no state da sessão

# Modelo estável confirmado na documentação do Gemini API.
MODELO_PADRAO = "gemini-3.5-flash-lite"

DATABASE_URL = (
    os.getenv("DATABASE_URL")
    or "postgresql+asyncpg://aurora:aurora@localhost:5433/aurora"
)


def nome_do_modelo(variavel: str) -> str:
    """Lê o modelo de um agente; variável vazia vale como ausente."""
    return os.getenv(variavel) or MODELO_PADRAO
