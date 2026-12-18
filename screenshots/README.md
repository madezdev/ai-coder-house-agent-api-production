# Evidencia de observabilidad

Prueba real del 18/12/2026, proyecto `ai-coder-house-agent-api-load-test` en Arize Phoenix 23.0.0.

| Evidencia | Descripción |
| --- | --- |
| [01-traces.jpg](01-traces.jpg) | Árbol de ejecución de LangGraph, especialistas, tools y llamada a `ChatOpenAI`. |
| [02-cost-per-execution.jpg](02-cost-per-execution.jpg) | Cinco trazas exitosas, latencia, tokens acumulados y costo estimado por ejecución (< USD 0,01 en cada una, según la precisión de la interfaz). |
| [03-p95-latency.jpg](03-p95-latency.jpg) | Consulta GraphQL en Phoenix: cinco ejecuciones y p95 de 5.930,3162 ms. |
| [04-project-dashboard.jpg](04-project-dashboard.jpg) | Dashboard de tráfico y percentiles del proyecto completo; incluye polling HTTP, por lo que no se utiliza como p95 de ejecución. |
| [load-test-results.json](load-test-results.json) | Salida original del script de carga: cinco trabajos `DONE`, p95 del cliente de 14.470,77 ms. |

El costo lo calcula Phoenix con los tokens de entrada y salida y el modelo registrado. El nodo
`synthesizer` contiene la llamada `ChatOpenAI` y concentra el consumo de tokens y la mayor parte
de la latencia del grafo, como se observa en la traza individual.

