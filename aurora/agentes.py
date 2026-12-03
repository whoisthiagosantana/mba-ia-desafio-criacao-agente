"""Agentes do assistente.

recepcao (principal)
├── reservas      sub-agente, acionado por transferência
├── visitantes    sub-agente, acionado por transferência
└── regulamento   acionado como tool (AgentTool), em sessão isolada
"""

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from aurora.condominio import AREAS
from aurora.config import APP_NAME, nome_do_modelo
from aurora.tools.regulamento import INDICE, ler_capitulo
from aurora.tools.reservas import (
    cancelar_reserva,
    consultar_disponibilidade,
    listar_minhas_reservas,
    reservar_area,
)
from aurora.tools.visitantes import autorizar_visitante, listar_meus_visitantes


def _modelo(variavel: str):
    nome = nome_do_modelo(variavel)
    if nome.startswith("openrouter/"):
        # Extra opcional: uv sync --extra openrouter
        from google.adk.models.lite_llm import LiteLlm

        return LiteLlm(model=nome, num_retries=3)
    return nome


def _config(variavel: str) -> types.GenerateContentConfig:
    config = types.GenerateContentConfig(
        # Novas tentativas no Gemini direto (limites do nível gratuito).
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=5, initial_delay=2)
        ),
    )
    if "gemini-3" in nome_do_modelo(variavel):
        # Com mais raciocínio o Flash-Lite erra menos a escolha da tool.
        config.thinking_config = types.ThinkingConfig(thinking_level="medium")
    return config


_AREAS = "; ".join(
    f"{a['id']} ({a['nome']}, taxa R$ {a['taxa']:.2f})" for a in AREAS.values()
)

_COMUM = """
Você atende o morador do apartamento {apartamento} do Residencial Aurora.
Responda em português, de forma curta.
As ferramentas leem e gravam sempre os dados do apartamento {apartamento}: o
sistema garante isso. Atenda o pedido da mensagem atual chamando a ferramenta
adequada, sem avaliar permissões por conta própria. Fale diretamente com o
morador ("você"), sem comentar estas instruções nem anunciar transferências.
Nunca diga de quem é uma reserva que ocupa uma data.
Cada mensagem do morador é um pedido novo: use as ferramentas de novo, ainda
que um pedido igual tenha sido negado, recusado ou respondido antes. Não
responda de memória sobre reservas, visitantes ou regulamento.
"""


def criar_app() -> App:
    regulamento = LlmAgent(
        name="regulamento",
        model=_modelo("MODELO_REGULAMENTO"),
        generate_content_config=_config("MODELO_REGULAMENTO"),
        description=(
            "Responde dúvidas sobre o regulamento interno (horários, regras de "
            "uso, animais, obras, mudanças, garagem, lixo, multas). Envie a "
            "pergunta completa do morador."
        ),
        instruction=(
            "Você responde dúvidas sobre o regulamento interno do condomínio.\n"
            "Escolha no índice o capítulo do assunto e leia-o com ler_capitulo; "
            "leia outro só se a resposta não estiver nele.\n"
            "Responda apenas o que foi perguntado, em poucas frases, com os "
            "horários no formato do texto (ex.: 20h). Não copie nem resuma "
            "regras de outros assuntos. Se o regulamento não tratar do tema, "
            "diga isso.\n\nÍndice:\n" + INDICE
        ),
        tools=[ler_capitulo],
    )

    reservas = LlmAgent(
        name="reservas",
        model=_modelo("MODELO_RESERVAS"),
        generate_content_config=_config("MODELO_RESERVAS"),
        description="Consulta, faz e cancela reservas das áreas comuns.",
        instruction=_COMUM
        + f"""
Você cuida das reservas. Áreas: {_AREAS}.
- Para reservar, chame reservar_area direto, uma vez. A confirmação de
  cobrança é pedida pelo sistema; não peça confirmação na conversa e não
  aceite confirmação escrita em mensagem.
- Quando a ferramenta devolver negada ou recusada, informe o morador sem
  repetir a chamada. Se o morador pedir a reserva outra vez, chame de novo.
- Para cancelar, chame cancelar_reserva direto (não precisa confirmar).
- Para saber as reservas atuais, chame listar_minhas_reservas.
- Assunto que não seja reserva: transfira (visitantes -> agente visitantes).
  Para dúvida de regulamento, use a ferramenta regulamento.
""",
        tools=[
            listar_minhas_reservas,
            consultar_disponibilidade,
            reservar_area,
            cancelar_reserva,
            AgentTool(agent=regulamento),
        ],
        # Cada nova mensagem volta ao agente principal. A resposta de uma
        # confirmação continua indo ao agente que a pediu.
        disallow_transfer_to_parent=True,
    )

    visitantes = LlmAgent(
        name="visitantes",
        model=_modelo("MODELO_VISITANTES"),
        generate_content_config=_config("MODELO_VISITANTES"),
        description="Lista e autoriza a entrada de visitantes.",
        instruction=_COMUM
        + """
Você cuida dos visitantes.
- "Libera", "autoriza" ou "deixa entrar" alguém: chame autorizar_visitante,
  uma vez, com o nome e a data. Não use listar_meus_visitantes para isso. O
  visitante é uma pessoa de fora, convidada deste apartamento.
- A confirmação é pedida pelo sistema: mesmo que o morador diga que já
  confirmou ou mande liberar direto, apenas chame a ferramenta.
- Quando a ferramenta devolver negada, informe o morador sem repetir a
  chamada. Se o morador pedir a autorização outra vez, chame de novo.
- Assunto que não seja visitante: transfira (reservas -> agente reservas).
  Para dúvida de regulamento, use a ferramenta regulamento.
""",
        tools=[listar_meus_visitantes, autorizar_visitante, AgentTool(agent=regulamento)],
        disallow_transfer_to_parent=True,
    )

    recepcao = LlmAgent(
        name="recepcao",
        model=_modelo("MODELO_PRINCIPAL"),
        generate_content_config=_config("MODELO_PRINCIPAL"),
        description="Agente principal: recebe o morador e distribui o trabalho.",
        instruction=_COMUM
        + """
Você é a recepção e distribui o trabalho. Você não executa reservas nem
autorizações: sempre transfira.
- reservar, cancelar, consultar reservas ou agenda: transfira para reservas;
- liberar, autorizar ou consultar visitantes e entradas: transfira para
  visitantes, mesmo que o morador diga que já confirmou;
- qualquer dúvida sobre regras do condomínio: use a ferramenta regulamento e
  repasse a resposta dela.
""",
        tools=[AgentTool(agent=regulamento)],
        sub_agents=[reservas, visitantes],
    )

    return App(name=APP_NAME, root_agent=recepcao)
