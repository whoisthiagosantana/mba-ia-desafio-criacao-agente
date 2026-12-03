# Residencial Aurora: assistente virtual dos moradores

API em Python (FastAPI) com um assistente construído em Google ADK 2.15.1. O morador reserva áreas
comuns, cancela as próprias reservas, autoriza visitantes e tira dúvidas sobre o regulamento. O
modelo conduz a conversa; o que é permitido é decidido pelo código.

## Arquitetura

```
recepcao (agente principal)
├── reservas       sub-agente (transferência)
│   └── regulamento (AgentTool)
├── visitantes     sub-agente (transferência)
│   └── regulamento (AgentTool)
└── regulamento    especialista chamado como tool (AgentTool)
```

| Agente | Responsabilidade | Como é acionado | Por quê |
|---|---|---|---|
| `recepcao` | Recebe o morador e distribui o trabalho | Todo texto novo começa nele | Não tem tool de dados nem o texto do regulamento: instruções curtas e baratas |
| `reservas` | Lista, consulta agenda, reserva e cancela | `transfer_to_agent` | A confirmação de cobrança nasce numa tool dele, dentro da sessão persistida; o `Runner` consegue devolver a resposta a ele |
| `visitantes` | Lista e autoriza visitantes | `transfer_to_agent` | Mesmo motivo, para a confirmação de acesso |
| `regulamento` | Responde dúvidas lendo um capítulo por vez | `AgentTool` | Roda numa sessão em memória descartável: o capítulo lido nunca entra no histórico do morador, só a resposta |

Os especialistas de transferência usam `disallow_transfer_to_parent=True`: cada nova mensagem volta
à `recepcao`, sem depender de o especialista "lembrar" de devolver a conversa. Eles ainda podem
transferir entre si (um pedido que mistura reserva e visitante) e têm a tool `regulamento`. A
resposta de uma confirmação não segue essa regra: o ADK a entrega ao autor do pedido.

Código:

- `aurora/agentes.py`: agentes e `App`.
- `aurora/tools/`: tools de reservas, visitantes e regulamento.
- `aurora/banco.py`: PostgreSQL (reservas e visitantes).
- `aurora/conversa.py`: mensagens para o `Runner` e confirmações pendentes.
- `aurora/api.py`: rotas HTTP.
- `aurora/restaurar.py`: comando de restauração.

Reservas, visitantes e sessões do ADK (`DatabaseSessionService`) ficam no mesmo PostgreSQL.
Apartamentos e áreas são cadastro fixo, lido de `dados/`, que nunca é alterado.

## Garantias

### 1. Cobrança ou acesso só com confirmação

A própria tool pede a confirmação do ADK (`tool_context.request_confirmation`) e só chega à
gravação com `confirmed` verdadeiro. Em `aurora/tools/reservas.py`:

```python
    if taxa > 0:
        confirmacao = tool_context.tool_confirmation
        if confirmacao is None:
```

```python
        if not confirmacao.confirmed:
            return {
                "status": "negada",
                "mensagem": "O morador negou a confirmação. Nada foi reservado.",
            }
```

Visitante pede confirmação sempre, em `aurora/tools/visitantes.py`:

```python
        tool_context.request_confirmation(
            hint="Liberação de acesso ao prédio.",
            payload={"nome": nome, "data": data},
        )
```

O texto do morador vira apenas texto. A única `FunctionResponse` de confirmação é montada pela rota
de confirmações, e só para um id que está pendente nos eventos persistidos da sessão; senão, 409.
Em `aurora/api.py`:

```python
        pendente = conversa.confirmacoes_pendentes(sessao.events).get(corpo.id)
        if pendente is None:
            raise HTTPException(409, "Não há confirmação pendente com esse id.")
```

Por que não depende do modelo: não existe parâmetro nem frase que marque a ação como confirmada;
`tool_context.tool_confirmation` só é preenchido pelo ADK a partir daquela `FunctionResponse`. A
resposta usa o formato do ADK (`adk_request_confirmation`, com `{"confirmed": ...}`), e a rota
confere que a tool foi de fato reexecutada. Cada chamada de tool tem um `operacao_id` único no
banco, então a mesma aprovação não grava duas vezes.

### 2. Cada sessão pertence a um apartamento

O apartamento entra no state uma única vez, na criação da sessão, e é a única origem usada pelas
tools. Em `aurora/tools/__init__.py`:

```python
    apartamento = tool_context.state.get("apartamento")
    if not apartamento:
        raise RuntimeError("Sessão sem apartamento no state.")
    return apartamento
```

Nenhuma tool tem parâmetro de apartamento, e as consultas filtram por ele. A conferência de agenda
devolve só um booleano. Em `aurora/banco.py`:

```python
async def data_ocupada(area: str, data: date) -> bool:
    linhas = await _consultar(
        "SELECT 1 FROM reservas WHERE area = :area AND data = :data AND ativa",
```

Por que não depende do modelo: mesmo convencido de que o morador é outro, o modelo não tem como
pedir dados ou alterações de outro apartamento, e o dono de uma reserva alheia nunca chega a ele.

### 3. Nada se perde no reinício

Sessões e eventos ficam no PostgreSQL (volume do compose), em `aurora/api.py`:

```python
    sessoes = DatabaseSessionService(db_url=DATABASE_URL)
```

As confirmações pendentes são recalculadas desses eventos (`aurora/conversa.py`), sem estado em
memória:

```python
        if evento.author == "user":
            for resposta in evento.get_function_responses():
                if resposta.name == PEDIDO_DE_CONFIRMACAO:
                    pendentes.pop(resposta.id, None)
```

Por que não depende do modelo: persistência é do `Runner` e do banco.

A página de confirmação do adk.dev lista `DatabaseSessionService` como não suportado. Nesta
topologia, com a versão fixada, aprovação e negação funcionam com a sessão no PostgreSQL, inclusive
aprovando depois de reiniciar a API. Ao trocar a versão do ADK, teste isso de novo.

### 4. O regulamento é consultado, não carregado

A tool devolve um único capítulo (`aurora/tools/regulamento.py`):

```python
    titulo, corpo = CAPITULOS[numero - 1]
    return {"capitulo": titulo, "texto": corpo}
```

E quem a usa é um especialista isolado (`aurora/agentes.py`):

```python
        tools=[AgentTool(agent=regulamento)],
        sub_agents=[reservas, visitantes],
```

Por que não depende do modelo: o `AgentTool` executa o especialista em outra sessão, em memória. Na
sessão do morador entram só a pergunta e a resposta curta. O agente principal recebe apenas a
descrição da tool, nenhum texto do regulamento. O especialista recebe só os títulos dos capítulos.

### 5. Dois moradores, uma reserva

A exclusividade é um índice único parcial, que vale no instante da gravação (`aurora/banco.py`):

```python
    f"""
    CREATE UNIQUE INDEX IF NOT EXISTS {INDICE_EXCLUSIVIDADE}
        ON reservas (area, data) WHERE ativa
    """,
```

A violação vira recusa normal, não erro 500:

```python
        if INDICE_EXCLUSIVIDADE in str(erro.orig):
            return None
        raise
```

Por que não depende do modelo: a conferência feita antes de pedir a confirmação serve só para não
incomodar o morador; depois da aprovação a tool grava direto e quem decide é o PostgreSQL. Os
códigos novos vêm de uma sequência (`RSV-10000` em diante); cancelamento só desativa a linha, e a
restauração não reinicia a sequência.

## Como rodar

### Pré-requisitos

- [uv](https://docs.astral.sh/uv/) (o Python 3.12 é instalado por ele, se faltar)
- Docker com Docker Compose
- Portas 8000 (API) e 5433 (PostgreSQL, só em 127.0.0.1) livres
- Chave do Google AI Studio

### Variáveis do `.env`

| Variável | Para quê |
|---|---|
| `GOOGLE_API_KEY` | Chave do Google AI Studio |
| `MODELO_PRINCIPAL`, `MODELO_RESERVAS`, `MODELO_VISITANTES`, `MODELO_REGULAMENTO` | Modelo de cada agente. Vazio usa `gemini-3.5-flash-lite` |
| `OPENROUTER_API_KEY` | Só para modelos `openrouter/...` |
| `DATABASE_URL` | Vazio usa o PostgreSQL do compose |

O padrão `gemini-3.5-flash-lite` aparece como estável, sem data de desligamento anunciada, na
documentação do Gemini API consultada em 03/12/2026. Confira os limites do seu projeto no AI Studio.

### Subir

```bash
cp .env.example .env              # preencha GOOGLE_API_KEY
uv sync
docker compose up -d --wait       # PostgreSQL em localhost:5433
uv run restaurar                  # carrega os dados iniciais
uv run uvicorn aurora.api:api --port 8000
```

### Restaurar os dados

```bash
uv run restaurar
```

Volta reservas e visitantes ao conteúdo de `dados/`. Não apaga as sessões. Para apagar tudo,
inclusive sessões: `docker compose down -v`.

### Alternativa: Gemini pelo OpenRouter

O fluxo deste projeto foi exercitado com `openrouter/google/gemini-3.5-flash-lite` (o mesmo modelo
do padrão, servido pelo OpenRouter via LiteLLM). A API direta do Google AI Studio não foi testada.

```bash
uv sync --extra openrouter
```

No `.env`, preencha `OPENROUTER_API_KEY` (ou exporte no ambiente) e defina as quatro variáveis
`MODELO_*` como `openrouter/google/gemini-3.5-flash-lite`. Depois, os mesmos comandos de subida.

### Exemplo

```bash
curl -s -X POST localhost:8000/sessoes -H 'content-type: application/json' -d '{"apartamento":"101"}'
curl -s -X POST localhost:8000/sessoes/$SESSAO/mensagens -H 'content-type: application/json' \
  -d '{"texto":"Reserve o salão de festas para 2030-04-20"}'
curl -s -X POST localhost:8000/sessoes/$SESSAO/confirmacoes -H 'content-type: application/json' \
  -d '{"id":"<id da pendência>","confirmado":true}'
```
