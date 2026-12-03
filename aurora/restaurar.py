"""uv run restaurar: reservas e visitantes voltam aos arquivos de dados/."""

import asyncio

from aurora import banco


async def _executar() -> None:
    try:
        await banco.restaurar()
    finally:
        await banco.fechar()


def main() -> None:
    asyncio.run(_executar())
    print("Reservas e visitantes restaurados a partir de dados/.")


if __name__ == "__main__":
    main()
