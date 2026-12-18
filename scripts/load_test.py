import argparse
import asyncio
import json
import math
import time
from pathlib import Path
from typing import Any

import httpx

TASKS = [
    "Compará Argentina y Chile para inversión en energía renovable.",
    "Compará Chile y Uruguay según crecimiento, precio y renovables.",
    "Analizá Argentina y Uruguay y recomendá el mercado más atractivo.",
    "Evaluá Argentina, Chile y Uruguay con una recomendación justificada.",
    "Contrastá Chile y Argentina y explicá las métricas determinantes.",
]
TERMINAL = {"DONE", "FAILED", "REJECTED"}


async def wait_for_api(
    client: httpx.AsyncClient,
    base_url: str,
    timeout_seconds: float,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            response = await client.get(f"{base_url}/health", timeout=2)
            if response.is_success and response.json().get("status") == "ok":
                return
        except (httpx.RequestError, ValueError):
            pass
        await asyncio.sleep(0.5)
    raise TimeoutError(f"API did not become healthy within {timeout_seconds} seconds")


async def wait_for_completion(
    client: httpx.AsyncClient,
    status_url: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        response = await client.get(status_url)
        response.raise_for_status()
        record = response.json()
        if record["status"] in TERMINAL:
            return record
        await asyncio.sleep(0.25)
    raise TimeoutError(f"Task did not finish within {timeout_seconds} seconds")


async def submit_one(
    client: httpx.AsyncClient,
    base_url: str,
    task: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    started = time.perf_counter()
    response = await client.post(f"{base_url}/tasks", json={"task": task})
    response.raise_for_status()
    accepted = response.json()
    record = await wait_for_completion(client, accepted["status_url"], timeout_seconds)
    return {
        "job_id": accepted["job_id"],
        "status": record["status"],
        "latency_ms": round((time.perf_counter() - started) * 1_000, 2),
        "error": record.get("error"),
    }


def percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


async def run(base_url: str, output: Path, timeout_seconds: float) -> None:
    async with httpx.AsyncClient(timeout=30) as client:
        await wait_for_api(client, base_url, timeout_seconds=30)
        results = await asyncio.gather(
            *(submit_one(client, base_url, task, timeout_seconds) for task in TASKS)
        )
    latencies = [result["latency_ms"] for result in results]
    report = {
        "requests": len(results),
        "concurrent": True,
        "client_p95_latency_ms": percentile_95(latencies),
        "results": results,
        "phoenix_dashboard": "Use Phoenix as the authoritative source for cost and p95.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description="Send five concurrent tasks to the API")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--output", type=Path, default=Path("artifacts/load-test-results.json"))
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    asyncio.run(run(args.base_url.rstrip("/"), args.output, args.timeout))


if __name__ == "__main__":
    main()
