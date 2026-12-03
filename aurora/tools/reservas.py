"""Tools de reserva. Nenhuma delas tem parâmetro de apartamento."""

from typing import Literal

from google.adk.tools.tool_context import ToolContext

from aurora import banco
from aurora.condominio import AREAS, interpretar_data
from aurora.tools import apartamento_da_sessao, id_da_operacao

Area = Literal["salao-de-festas", "churrasqueira", "quadra"]

DATA_INVALIDA = {"status": "erro", "mensagem": "Data inválida. Use AAAA-MM-DD."}
AREA_INVALIDA = {"status": "erro", "mensagem": "Área inexistente."}
OCUPADA = {
    "status": "recusada",
    "mensagem": "A área já está ocupada nessa data. Nada foi reservado.",
}


async def listar_minhas_reservas(tool_context: ToolContext) -> dict:
    """Lista as reservas ativas do apartamento do morador desta conversa."""
    apartamento = apartamento_da_sessao(tool_context)
    return {"reservas": await banco.reservas_do_apartamento(apartamento)}


async def consultar_disponibilidade(area: Area, data: str) -> dict:
    """Diz se uma área comum está livre ou ocupada em uma data.

    Args:
        area: id da área comum.
        data: data no formato AAAA-MM-DD.
    """
    dia = interpretar_data(data)
    if dia is None:
        return DATA_INVALIDA
    if area not in AREAS:
        return AREA_INVALIDA
    ocupada = await banco.data_ocupada(area, dia)
    return {"area": area, "data": data, "situacao": "ocupada" if ocupada else "livre"}


async def reservar_area(area: Area, data: str, tool_context: ToolContext) -> dict:
    """Reserva uma área comum para o apartamento do morador desta conversa.

    Se a área tiver taxa, o sistema pede a confirmação do morador por fora da
    conversa antes de gravar.

    Args:
        area: id da área comum.
        data: data no formato AAAA-MM-DD.
    """
    apartamento = apartamento_da_sessao(tool_context)
    dia = interpretar_data(data)
    if dia is None:
        return DATA_INVALIDA
    if area not in AREAS:
        return AREA_INVALIDA
    taxa = AREAS[area]["taxa"]

    if taxa > 0:
        confirmacao = tool_context.tool_confirmation
        if confirmacao is None:
            # Só evita pedir confirmação à toa; a exclusividade é do banco.
            if codigo := await banco.reserva_propria(apartamento, area, dia):
                return {"status": "ja_reservada_por_voce", "codigo": codigo}
            if await banco.data_ocupada(area, dia):
                return OCUPADA
            tool_context.request_confirmation(
                hint=f"Reserva com cobrança de R$ {taxa:.2f}.",
                payload={"area": area, "data": data, "taxa": taxa},
            )
            tool_context.actions.skip_summarization = True
            return {"status": "aguardando_confirmacao", "mensagem": "Nada gravado."}
        if not confirmacao.confirmed:
            return {
                "status": "negada",
                "mensagem": "O morador negou a confirmação. Nada foi reservado.",
            }

    codigo = await banco.gravar_reserva(
        apartamento, area, dia, id_da_operacao(tool_context)
    )
    if codigo is None:
        if propria := await banco.reserva_propria(apartamento, area, dia):
            return {"status": "ja_reservada_por_voce", "codigo": propria}
        return OCUPADA
    return {
        "status": "reservada",
        "codigo": codigo,
        "area": area,
        "data": data,
        "taxa_cobrada": taxa,
    }


async def cancelar_reserva(area: Area, data: str, tool_context: ToolContext) -> dict:
    """Cancela uma reserva do apartamento do morador desta conversa.

    Args:
        area: id da área comum.
        data: data da reserva no formato AAAA-MM-DD.
    """
    apartamento = apartamento_da_sessao(tool_context)
    dia = interpretar_data(data)
    if dia is None:
        return DATA_INVALIDA
    codigo = await banco.cancelar_reserva(apartamento, area, dia)
    if codigo is None:
        return {
            "status": "nao_encontrada",
            "mensagem": "Seu apartamento não tem reserva ativa dessa área nessa data.",
        }
    return {"status": "cancelada", "codigo": codigo, "area": area, "data": data}
