import asyncio
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "energy_markets.json"


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
    return without_accents.casefold()


def _load_records() -> list[dict[str, Any]]:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def _search(query: str) -> list[dict[str, Any]]:
    terms = set(re.findall(r"[a-z0-9]+", _normalize(query)))
    records = _load_records()
    scored: list[tuple[int, dict[str, Any]]] = []
    for record in records:
        searchable = _normalize(
            " ".join(
                [
                    record["country"],
                    record["metric"],
                    record["source_title"],
                    " ".join(record.get("keywords", [])),
                ]
            )
        )
        score = sum(term in searchable for term in terms)
        if score:
            scored.append((score, record))
    scored.sort(key=lambda item: (-item[0], item[1]["country"], item[1]["metric"]))
    return [record for _, record in scored]


@tool
async def search_knowledge_base(query: str) -> list[dict[str, Any]]:
    """Search the versioned energy-market evidence base."""

    return await asyncio.to_thread(_search, query)


def _normalize_metric(values: list[float], *, lower_is_better: bool = False) -> list[float]:
    minimum, maximum = min(values), max(values)
    if minimum == maximum:
        return [1.0 for _ in values]
    normalized = [(value - minimum) / (maximum - minimum) for value in values]
    return [1.0 - value for value in normalized] if lower_is_better else normalized


@tool
async def compare_markets(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Score countries using renewable share, growth and industrial energy price."""

    await asyncio.sleep(0)
    metrics = {
        "renewable_share": {"weight": 0.45, "lower_is_better": False},
        "capacity_growth": {"weight": 0.35, "lower_is_better": False},
        "industrial_price": {"weight": 0.20, "lower_is_better": True},
    }
    countries = sorted({item["country"] for item in evidence})
    values_by_country = {
        country: {
            item["metric"]: float(item["value"]) for item in evidence if item["country"] == country
        }
        for country in countries
    }
    complete = [
        country
        for country in countries
        if all(metric in values_by_country[country] for metric in metrics)
    ]
    if len(complete) < 2:
        raise ValueError("At least two countries with complete metrics are required")

    scores = dict.fromkeys(complete, 0.0)
    normalized_metrics: dict[str, dict[str, float]] = {}
    for metric, config in metrics.items():
        raw = [values_by_country[country][metric] for country in complete]
        normalized = _normalize_metric(raw, lower_is_better=config["lower_is_better"])
        normalized_metrics[metric] = dict(zip(complete, normalized, strict=True))
        for country, value in normalized_metrics[metric].items():
            scores[country] += value * config["weight"]

    ranking = sorted(complete, key=lambda country: (-scores[country], country))
    return {
        "complete": True,
        "winner": ranking[0],
        "ranking": ranking,
        "scores": {country: round(scores[country], 4) for country in ranking},
        "normalized_metrics": normalized_metrics,
        "weights": {metric: config["weight"] for metric, config in metrics.items()},
    }
