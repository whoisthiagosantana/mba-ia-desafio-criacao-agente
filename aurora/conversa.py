"""Execução pelo Runner e controle das confirmações pelos eventos persistidos."""

import logging

from google.adk.events import Event
from google.adk.flows.llm_flows.functions import (
    REQUEST_CONFIRMATION_FUNCTION_CALL_NAME as PEDIDO_DE_CONFIRMACAO,
)
from google.genai import types

log = logging.getLogger("aurora")


def confirmacoes_pendentes(eventos: list[Event]) -> dict[str, dict]:
    """Pedidos de confirmação gravados na sessão que ainda não têm resposta.

    Devolve {id do pedido: {"acao", "detalhes", "chamada_original"}}.
    """
    pendentes: dict[str, dict] = {}
    for evento in eventos:
        for chamada in evento.get_function_calls():
            if chamada.name != PEDIDO_DE_CONFIRMACAO or evento.author == "user":
                continue
            original = chamada.args.get("originalFunctionCall") or {}
            confirmacao = chamada.args.get("toolConfirmation") or {}
            pendentes[chamada.id] = {
                "acao": original.get("name", ""),
                "detalhes": confirmacao.get("payload") or original.get("args") or {},
                "chamada_original": original.get("id"),
            }
        if evento.author == "user":
            for resposta in evento.get_function_responses():
                if resposta.name == PEDIDO_DE_CONFIRMACAO:
                    pendentes.pop(resposta.id, None)
    return pendentes


def mensagem_de_texto(texto: str) -> types.Content:
    """O texto do morador só vira texto: nunca uma resposta de confirmação."""
    return types.Content(role="user", parts=[types.Part(text=texto)])


def resposta_de_confirmacao(id_pedido: str, confirmado: bool) -> types.Content:
    """Formato definido pelo ADK para o cliente responder um pedido."""
    return types.Content(
        role="user",
        parts=[
            types.Part(
                function_response=types.FunctionResponse(
                    id=id_pedido,
                    name=PEDIDO_DE_CONFIRMACAO,
                    response={"confirmed": confirmado},
                )
            )
        ],
    )


def texto_dos_eventos(eventos: list[Event]) -> str:
    trechos = []
    for evento in eventos:
        if evento.partial or evento.author == "user" or not evento.content:
            continue
        for parte in evento.content.parts or []:
            if parte.text and not parte.thought and parte.text.strip():
                trechos.append(parte.text.strip())
    return "\n".join(trechos)


def tool_reexecutada(eventos: list[Event], id_chamada: str) -> bool:
    return any(
        resposta.id == id_chamada
        for evento in eventos
        if evento.author != "user"
        for resposta in evento.get_function_responses()
    )
