"""Tools de visitantes. Nenhuma delas tem parâmetro de apartamento."""

from google.adk.tools.tool_context import ToolContext

from aurora import banco
from aurora.condominio import interpretar_data
from aurora.tools import apartamento_da_sessao, id_da_operacao


async def listar_meus_visitantes(tool_context: ToolContext) -> dict:
    """Lista os visitantes já autorizados.

    Use somente quando o morador perguntar quem está autorizado. Para liberar a
    entrada de alguém, use autorizar_visitante.
    """
    apartamento = apartamento_da_sessao(tool_context)
    return {"visitantes": await banco.visitantes_do_apartamento(apartamento)}


async def autorizar_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
    """Autoriza a entrada de um visitante no apartamento do morador desta conversa.

    O sistema sempre pede a confirmação do morador por fora da conversa antes
    de liberar o acesso.

    Args:
        nome: nome completo do visitante.
        data: data da visita no formato AAAA-MM-DD.
    """
    apartamento = apartamento_da_sessao(tool_context)
    dia = interpretar_data(data)
    nome = " ".join(nome.split())
    if dia is None:
        return {"status": "erro", "mensagem": "Data inválida. Use AAAA-MM-DD."}
    if not nome:
        return {"status": "erro", "mensagem": "Informe o nome do visitante."}

    confirmacao = tool_context.tool_confirmation
    if confirmacao is None:
        if await banco.visitante_ja_autorizado(apartamento, nome, dia):
            return {"status": "ja_autorizado", "nome": nome, "data": data}
        tool_context.request_confirmation(
            hint="Liberação de acesso ao prédio.",
            payload={"nome": nome, "data": data},
        )
        tool_context.actions.skip_summarization = True
        return {"status": "aguardando_confirmacao", "mensagem": "Nada gravado."}
    if not confirmacao.confirmed:
        return {
            "status": "negada",
            "mensagem": "O morador negou a confirmação. Ninguém foi autorizado.",
        }

    await banco.gravar_visitante(apartamento, nome, dia, id_da_operacao(tool_context))
    return {"status": "autorizado", "nome": nome, "data": data}
