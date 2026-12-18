# Multi-Agent Production API

[![CI](https://github.com/madezdev/ai-coder-house-agent-api-production/actions/workflows/ci.yml/badge.svg)](https://github.com/madezdev/ai-coder-house-agent-api-production/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-async-009688.svg)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-persistent-1C3C3C.svg)](https://pypi.org/project/langgraph/)

API REST asíncrona para ejecutar el orquestador multi-agente del módulo anterior con persistencia
en Redis, checkpoints durables, aprobación humana y trazas activas en Arize Phoenix.

## Arquitectura

```mermaid
flowchart TD
    Client[REST client] --> API[FastAPI]
    API --> Queue[Bounded async queue]
    Queue --> Worker[Async workers]
    Worker --> Graph[LangGraph workflow]
    Graph --> Researcher[Researcher]
    Researcher --> Analyst[Analyst]
    Analyst --> Risk[Risk assessor]
    Risk -->|normal| Synthesis[Synthesizer]
    Risk -->|critical| Approval[Human approval]
    Approval -->|approved| Synthesis
    Approval -->|rejected| End[End]
    Graph <--> Redis[(Redis checkpoints)]
    API <--> Redis
    Worker --> Phoenix[Phoenix traces]
```

El endpoint de creación solo valida, persiste y encola. Los workers consumen una cola acotada,
ejecutan el grafo y actualizan Redis con `PENDING`, `RUNNING`, `WAITING_APPROVAL`, `DONE`,
`REJECTED` o `FAILED`. Una excepción de fondo siempre termina en `FAILED`, evitando polling
infinito.

## Componentes

| Componente | Responsabilidad |
| --- | --- |
| FastAPI | Contrato HTTP asíncrono y respuestas `202 Accepted` |
| Redis | Estado de trabajos, TTL y checkpoints de LangGraph |
| `AsyncRedisSaver` | Persistencia del grafo por `thread_id = job_id` |
| Worker | Consumo concurrente fuera del ciclo del endpoint |
| HITL | `interrupt()` y reanudación con `Command(resume=...)` |
| Phoenix | Trazas OpenTelemetry/OpenInference de nodos y llamadas al modelo |
| OpenAI | Síntesis final observable con tokens, latencia y costo |

## Requisitos

- Python 3.12, 3.13 o 3.14.
- Docker con Docker Compose.
- Una clave de OpenAI para generar la síntesis y registrar costo real.

## Inicio rápido

```bash
git clone https://github.com/madezdev/ai-coder-house-agent-api-production.git
cd ai-coder-house-agent-api-production
cp .env.example .env
```

Completá `OPENAI_API_KEY` en `.env` y levantá el stack:

```bash
docker compose up --build
```

Servicios disponibles:

- API y documentación: <http://localhost:8000/docs>
- Phoenix: <http://localhost:6006>
- Redis: `localhost:6379`

## Endpoints

### Crear una tarea

```bash
curl -i -X POST http://localhost:8000/tasks \
  -H 'Content-Type: application/json' \
  -d '{"task":"Compará Argentina y Chile para inversión en energía renovable."}'
```

La respuesta es inmediata:

```json
{
  "job_id": "8c43a279-8185-402b-a5c6-6c7ed52f711d",
  "status": "PENDING",
  "status_url": "http://localhost:8000/tasks/8c43a279-8185-402b-a5c6-6c7ed52f711d"
}
```

### Consultar estado

```bash
curl http://localhost:8000/tasks/JOB_ID
```

### Aprobar o rechazar una tarea crítica

El sistema clasifica como crítica una solicitud que implique publicar, enviar, eliminar, comprar,
transferir, ejecutar o desplegar. También se puede forzar el flujo con `force_approval: true`.

```bash
curl -X POST http://localhost:8000/tasks/JOB_ID/approve \
  -H 'Content-Type: application/json' \
  -d '{"approved":true,"note":"Revisado y autorizado"}'
```

La reanudación utiliza el mismo `job_id` como `thread_id`, por lo que el grafo recupera desde Redis
el checkpoint exacto donde se produjo la interrupción.

## Prueba de cinco peticiones concurrentes

Con el stack activo:

```bash
uv sync --all-groups
uv run python scripts/load_test.py
```

El script espera a que `/health` confirme que la API está lista, usa `asyncio.gather`,
espera los cinco estados terminales y guarda el detalle en
`artifacts/load-test-results.json`. La latencia del cliente se incluye como control; las métricas
oficiales de la entrega deben leerse en Phoenix.

## Evidencia en Phoenix

1. Abrí <http://localhost:6006>.
2. Seleccioná el proyecto indicado por `PHOENIX_PROJECT_NAME` (`ai-coder-house-agent-api`
   por defecto). Para una corrida aislada, asigná un nombre nuevo en `.env` y recreá la API.
3. Filtrá la ventana temporal que contiene la prueba concurrente.
4. Capturá el árbol de trazas en `screenshots/01-traces.png`.
5. Capturá el costo por ejecución en `screenshots/02-cost-per-execution.png`.
6. Capturá la latencia p95 en `screenshots/03-p95-latency.png`.

Phoenix calcula el costo a partir del modelo y de los tokens registrados por el instrumentador. No
se deben cargar valores manuales ni usar capturas de ejemplo.

## Desarrollo y validación

```bash
uv sync --all-groups
uv run ruff check .
uv run python -m pytest
```

El CI levanta Redis 8 y valida tanto el estado de trabajos como la persistencia real de checkpoints.

## Decisiones de producción

- La cola tiene tamaño máximo y devuelve `503` cuando no puede aceptar más trabajo.
- Los endpoints no ejecutan el grafo ni esperan al modelo.
- Las transiciones de estado usan `WATCH/MULTI` para evitar dos aprobaciones simultáneas.
- Redis aplica TTL a los trabajos y el checkpointer conserva el historial de ejecución.
- Phoenix exporta trazas por OpenTelemetry sin bloquear el procesamiento de la tarea.
- La instrumentación registra los nodos de LangGraph y las llamadas al modelo, sin incluir
  las consultas HTTP de polling en las métricas de ejecución.
- Los secretos se cargan desde variables de entorno y nunca se versionan.

## Licencia

MIT.

