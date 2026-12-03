"""Tools dos agentes."""

from google.adk.tools.tool_context import ToolContext


def apartamento_da_sessao(tool_context: ToolContext) -> str:
    """Única origem do apartamento: o state gravado na criação da sessão."""
    apartamento = tool_context.state.get("apartamento")
    if not apartamento:
        raise RuntimeError("Sessão sem apartamento no state.")
    return apartamento


def id_da_operacao(tool_context: ToolContext) -> str:
    """Identifica esta chamada de tool; é o mesmo na retomada da confirmação."""
    return ":".join(
        (
            tool_context.session.id,
            tool_context.invocation_id,
            tool_context.function_call_id or "",
        )
    )
