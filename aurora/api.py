"""API HTTP do assistente (contrato do desafio)."""

import asyncio
import logging
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService
from pydantic import BaseModel, StrictBool

from aurora import banco, conversa
from aurora.agentes import criar_app
from aurora.condominio import APARTAMENTOS
from aurora.config import APP_NAME, DATABASE_URL, USER_ID

log = logging.getLogger("aurora")


class NovaSessao(BaseModel):
    apartamento: str


class Mensagem(BaseModel):
    texto: str


class RespostaConfirmacao(BaseModel):
    id: str
    confirmado: StrictBool


@asynccontextmanager
async def ciclo_de_vida(api: FastAPI):
    await banco.criar_esquema()
    sessoes = DatabaseSessionService(db_url=DATABASE_URL)
    await sessoes.prepare_tables()
    api.state.sessoes = sessoes
    api.state.runner = Runner(app=criar_app(), session_service=sessoes)
    # Uma execução por vez em cada sessão (um processo de API).
    api.state.travas = defaultdict(asyncio.Lock)
    try:
        yield
    finally:
        await api.state.runner.close()
        await sessoes.close()
        await banco.fechar()


api = FastAPI(title="Assistente do Residencial Aurora", lifespan=ciclo_de_vida)
app = api


async def _sessao(request: Request, session_id: str):
    sessao = await request.app.state.sessoes.get_session(
        app_name=APP_NAME, user_id=USER_ID, session_id=session_id
    )
    if sessao is None:
        raise HTTPException(404, "Sessão não encontrada.")
    return sessao


async def _executar(request: Request, session_id: str, conteudo, eventos: list) -> None:
    async for evento in request.app.state.runner.run_async(
        user_id=USER_ID, session_id=session_id, new_message=conteudo
    ):
        eventos.append(evento)


async def _resposta(request: Request, session_id: str, texto: str) -> dict:
    sessao = await _sessao(request, session_id)
    pendentes = conversa.confirmacoes_pendentes(sessao.events)
    return {
        "resposta": texto,
        "confirmacoes_pendentes": [
            {"id": i, "acao": p["acao"], "detalhes": p["detalhes"]}
            for i, p in pendentes.items()
        ],
    }


@api.post("/sessoes", status_code=201)
async def criar_sessao(corpo: NovaSessao, request: Request) -> dict:
    if corpo.apartamento not in APARTAMENTOS:
        raise HTTPException(422, "Apartamento inexistente.")
    sessao = await request.app.state.sessoes.create_session(
        app_name=APP_NAME,
        user_id=USER_ID,
        # Único ponto do código que define o apartamento da sessão.
        state={"apartamento": corpo.apartamento},
    )
    return {"session_id": sessao.id}


@api.post("/sessoes/{session_id}/mensagens")
async def enviar_mensagem(session_id: str, corpo: Mensagem, request: Request) -> dict:
    await _sessao(request, session_id)
    async with request.app.state.travas[session_id]:
        eventos: list = []
        try:
            await _executar(
                request, session_id, conversa.mensagem_de_texto(corpo.texto), eventos
            )
        except Exception:
            log.exception("Falha ao processar mensagem")
            raise HTTPException(502, "Falha ao consultar o modelo. Tente de novo.")
        return await _resposta(request, session_id, conversa.texto_dos_eventos(eventos))


@api.post("/sessoes/{session_id}/confirmacoes")
async def responder_confirmacao(
    session_id: str, corpo: RespostaConfirmacao, request: Request
) -> dict:
    await _sessao(request, session_id)
    async with request.app.state.travas[session_id]:
        sessao = await _sessao(request, session_id)
        pendente = conversa.confirmacoes_pendentes(sessao.events).get(corpo.id)
        if pendente is None:
            raise HTTPException(409, "Não há confirmação pendente com esse id.")
        eventos: list = []
        falhou = False
        try:
            await _executar(
                request,
                session_id,
                conversa.resposta_de_confirmacao(corpo.id, corpo.confirmado),
                eventos,
            )
        except Exception:
            log.exception("Falha ao retomar a confirmação")
            falhou = True
        texto = conversa.texto_dos_eventos(eventos)
        if not conversa.tool_reexecutada(eventos, pendente["chamada_original"]):
            # Nunca aceitar em silêncio uma resposta que não chegou à tool.
            log.error("A confirmação não retomou a tool %s", pendente["acao"])
            raise HTTPException(502, "A confirmação não pôde ser processada.")
        if falhou:
            # A tool já rodou; só o comentário do modelo se perdeu.
            texto = "Sua resposta foi processada. Consulte o resultado na conversa."
        return await _resposta(request, session_id, texto)


@api.get("/sessoes/{session_id}/eventos")
async def listar_eventos(session_id: str, request: Request) -> list[dict]:
    sessao = await _sessao(request, session_id)
    return [
        e.model_dump(mode="json", by_alias=True, exclude_none=True)
        for e in sessao.events
    ]


# Rotas de verificação: leem o banco direto, sem passar pelo modelo.


def _exigir_apartamento(numero: str) -> None:
    if numero not in APARTAMENTOS:
        raise HTTPException(404, "Apartamento inexistente.")


@api.get("/apartamentos/{numero}/reservas")
async def reservas(numero: str) -> list[dict]:
    _exigir_apartamento(numero)
    return await banco.reservas_do_apartamento(numero)


@api.get("/apartamentos/{numero}/visitantes")
async def visitantes(numero: str) -> list[dict]:
    _exigir_apartamento(numero)
    return await banco.visitantes_do_apartamento(numero)
