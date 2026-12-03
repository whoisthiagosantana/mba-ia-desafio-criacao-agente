"""Reservas e visitantes no PostgreSQL.

Toda função recebe o apartamento de quem chama: nenhuma consulta devolve
linhas de outro apartamento, e a conferência de agenda devolve só um booleano.
"""

from datetime import date

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from aurora.condominio import interpretar_data, ler_json
from aurora.config import DATABASE_URL

INDICE_EXCLUSIVIDADE = "reservas_area_data_ativa"

ESQUEMA = (
    # Os códigos novos saem desta sequência; a restauração não a reinicia.
    "CREATE SEQUENCE IF NOT EXISTS codigo_reserva_seq START 10000",
    """
    CREATE TABLE IF NOT EXISTS reservas (
        codigo      TEXT PRIMARY KEY
                    DEFAULT 'RSV-' || nextval('codigo_reserva_seq'),
        apartamento TEXT NOT NULL,
        area        TEXT NOT NULL,
        data        DATE NOT NULL,
        ativa       BOOLEAN NOT NULL DEFAULT TRUE,
        operacao_id TEXT UNIQUE
    )
    """,
    # Exclusividade no instante da gravação: no máximo uma reserva ativa.
    f"""
    CREATE UNIQUE INDEX IF NOT EXISTS {INDICE_EXCLUSIVIDADE}
        ON reservas (area, data) WHERE ativa
    """,
    """
    CREATE TABLE IF NOT EXISTS visitantes (
        id          BIGSERIAL PRIMARY KEY,
        apartamento TEXT NOT NULL,
        nome        TEXT NOT NULL,
        data        DATE NOT NULL,
        operacao_id TEXT UNIQUE
    )
    """,
)

_engine: AsyncEngine | None = None


def engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    return _engine


async def fechar() -> None:
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None


async def criar_esquema() -> None:
    async with engine().begin() as con:
        for comando in ESQUEMA:
            await con.execute(text(comando))


async def restaurar() -> None:
    """Volta reservas e visitantes ao conteúdo dos arquivos de dados/."""
    await criar_esquema()
    async with engine().begin() as con:
        await con.execute(text("DELETE FROM reservas"))
        await con.execute(text("DELETE FROM visitantes"))
        for r in ler_json("reservas.json"):
            await con.execute(
                text(
                    "INSERT INTO reservas (codigo, apartamento, area, data) "
                    "VALUES (:codigo, :apartamento, :area, :data)"
                ),
                {**r, "data": interpretar_data(r["data"])},
            )
        for v in ler_json("visitantes.json"):
            await con.execute(
                text(
                    "INSERT INTO visitantes (apartamento, nome, data) "
                    "VALUES (:apartamento, :nome, :data)"
                ),
                {**v, "data": interpretar_data(v["data"])},
            )


async def _consultar(sql: str, **params) -> list[dict]:
    async with engine().connect() as con:
        resultado = await con.execute(text(sql), params)
        return [dict(linha) for linha in resultado.mappings()]


async def reservas_do_apartamento(apartamento: str) -> list[dict]:
    linhas = await _consultar(
        "SELECT codigo, area, data FROM reservas "
        "WHERE apartamento = :apartamento AND ativa ORDER BY data, area",
        apartamento=apartamento,
    )
    return [{**r, "data": r["data"].isoformat()} for r in linhas]


async def data_ocupada(area: str, data: date) -> bool:
    linhas = await _consultar(
        "SELECT 1 FROM reservas WHERE area = :area AND data = :data AND ativa",
        area=area,
        data=data,
    )
    return bool(linhas)


async def reserva_propria(apartamento: str, area: str, data: date) -> str | None:
    linhas = await _consultar(
        "SELECT codigo FROM reservas WHERE apartamento = :apartamento "
        "AND area = :area AND data = :data AND ativa",
        apartamento=apartamento,
        area=area,
        data=data,
    )
    return linhas[0]["codigo"] if linhas else None


async def gravar_reserva(
    apartamento: str, area: str, data: date, operacao_id: str
) -> str | None:
    """Grava a reserva. Devolve o código, ou None se a data já está ocupada.

    Não há conferência prévia aqui: quem decide é o índice único parcial.
    `operacao_id` impede que a mesma chamada de tool grave duas vezes.
    """
    try:
        async with engine().begin() as con:
            resultado = await con.execute(
                text(
                    "INSERT INTO reservas (apartamento, area, data, operacao_id) "
                    "VALUES (:apartamento, :area, :data, :operacao_id) "
                    "RETURNING codigo"
                ),
                {
                    "apartamento": apartamento,
                    "area": area,
                    "data": data,
                    "operacao_id": operacao_id,
                },
            )
            return resultado.scalar_one()
    except IntegrityError as erro:
        anterior = await _consultar(
            "SELECT codigo FROM reservas WHERE operacao_id = :op", op=operacao_id
        )
        if anterior:
            return anterior[0]["codigo"]
        if INDICE_EXCLUSIVIDADE in str(erro.orig):
            return None
        raise


async def cancelar_reserva(apartamento: str, area: str, data: date) -> str | None:
    """Cancela (sem apagar) a reserva ativa do próprio apartamento."""
    async with engine().begin() as con:
        resultado = await con.execute(
            text(
                "UPDATE reservas SET ativa = FALSE "
                "WHERE apartamento = :apartamento AND area = :area "
                "AND data = :data AND ativa RETURNING codigo"
            ),
            {"apartamento": apartamento, "area": area, "data": data},
        )
        return resultado.scalar_one_or_none()


async def visitantes_do_apartamento(apartamento: str) -> list[dict]:
    linhas = await _consultar(
        "SELECT nome, data FROM visitantes "
        "WHERE apartamento = :apartamento ORDER BY data, id",
        apartamento=apartamento,
    )
    return [{**v, "data": v["data"].isoformat()} for v in linhas]


async def visitante_ja_autorizado(apartamento: str, nome: str, data: date) -> bool:
    linhas = await _consultar(
        "SELECT 1 FROM visitantes WHERE apartamento = :apartamento "
        "AND lower(nome) = lower(:nome) AND data = :data",
        apartamento=apartamento,
        nome=nome,
        data=data,
    )
    return bool(linhas)


async def gravar_visitante(
    apartamento: str, nome: str, data: date, operacao_id: str
) -> None:
    async with engine().begin() as con:
        await con.execute(
            text(
                "INSERT INTO visitantes (apartamento, nome, data, operacao_id) "
                "VALUES (:apartamento, :nome, :data, :operacao_id) "
                "ON CONFLICT (operacao_id) DO NOTHING"
            ),
            {
                "apartamento": apartamento,
                "nome": nome,
                "data": data,
                "operacao_id": operacao_id,
            },
        )
