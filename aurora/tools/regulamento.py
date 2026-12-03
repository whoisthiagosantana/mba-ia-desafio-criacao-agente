"""Consulta ao regulamento: devolve um capítulo por vez, nunca o arquivo inteiro."""

import re

from aurora.config import DIR_DADOS


def _carregar_capitulos() -> list[tuple[str, str]]:
    texto = (DIR_DADOS / "regulamento.md").read_text(encoding="utf-8")
    blocos = re.split(r"(?m)^## ", texto)[1:]  # descarta o título do documento
    capitulos = []
    for bloco in blocos:
        titulo, _, corpo = bloco.partition("\n")
        capitulos.append((titulo.strip(), corpo.strip()))
    return capitulos


CAPITULOS = _carregar_capitulos()

# Só os títulos: é o que o especialista usa para escolher o capítulo.
INDICE = "\n".join(f"{n}. {titulo}" for n, (titulo, _) in enumerate(CAPITULOS, 1))


def ler_capitulo(numero: int) -> dict:
    """Devolve o texto de um único capítulo do regulamento interno.

    Args:
        numero: posição do capítulo no índice (começa em 1).
    """
    if not 1 <= numero <= len(CAPITULOS):
        return {"erro": f"Capítulo inexistente. Escolha de 1 a {len(CAPITULOS)}."}
    titulo, corpo = CAPITULOS[numero - 1]
    return {"capitulo": titulo, "texto": corpo}
