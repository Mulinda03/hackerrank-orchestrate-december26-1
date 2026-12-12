"""Aggregate per-call model usage into evaluation/usage_report.md."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


def write_usage_report(
    usage_records: Iterable[dict[str, Any]],
    request_count: int,
    report_path: str | Path,
    rates_per_million_tokens: dict[str, dict[str, float]] | None = None,
) -> dict[str, Any]:
    """Aggregate model calls and write the required token/cost report.

    Each record must contain provider, model, input_tokens, and output_tokens.
    Optional rates are USD per million tokens, keyed by model, e.g.
    {"model-name": {"input": 3.0, "output": 15.0}}. Prices are caller-supplied
    so they can be kept current and tied to the report date.
    """
    if request_count <= 0:
        raise ValueError("request_count must be positive")

    rates = rates_per_million_tokens or {}
    totals: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    )
    unpriced_models: set[tuple[str, str]] = set()

    for index, record in enumerate(usage_records):
        if not isinstance(record, dict):
            raise ValueError(f"usage record {index} is not an object")
        provider = record.get("provider")
        model = record.get("model")
        if not provider or not model:
            raise ValueError(f"usage record {index} needs provider and model")

        input_tokens = record.get("input_tokens")
        output_tokens = record.get("output_tokens")
        if (
            isinstance(input_tokens, bool)
            or not isinstance(input_tokens, int)
            or input_tokens < 0
        ):
            raise ValueError(f"usage record {index} has invalid input_tokens")
        if (
            isinstance(output_tokens, bool)
            or not isinstance(output_tokens, int)
            or output_tokens < 0
        ):
            raise ValueError(f"usage record {index} has invalid output_tokens")

        key = (str(provider), str(model))
        totals[key]["calls"] += 1
        totals[key]["input_tokens"] += input_tokens
        totals[key]["output_tokens"] += output_tokens

        model_rates = rates.get(str(model))
        if not isinstance(model_rates, dict):
            unpriced_models.add(key)
            continue
        input_rate = model_rates.get("input")
        output_rate = model_rates.get("output")
        if input_rate is None or output_rate is None:
            unpriced_models.add(key)
            continue
        try:
            cost = (
                input_tokens * float(input_rate) + output_tokens * float(output_rate)
            ) / 1_000_000
        except (TypeError, ValueError):
            unpriced_models.add(key)
            continue
        totals[key]["cost_usd"] += cost

    total_calls = sum(int(item["calls"]) for item in totals.values())
    total_input = sum(int(item["input_tokens"]) for item in totals.values())
    total_output = sum(int(item["output_tokens"]) for item in totals.values())
    total_tokens = total_input + total_output
    full_cost_known = not unpriced_models
    total_cost = (
        sum(item["cost_usd"] for item in totals.values()) if full_cost_known else None
    )

    lines = [
        "# Model Token Usage and Cost",
        "",
        f"Requests in final run: {request_count}",
        f"Model calls: {total_calls}",
        f"Total input tokens: {total_input}",
        f"Total output tokens: {total_output}",
        f"Total tokens: {total_tokens}",
        f"Average tokens per request: {total_tokens / request_count:.2f}",
        "",
        "## Provider and model breakdown",
        "",
        "| Provider | Model | Calls | Input tokens | Output tokens | Total tokens | Estimated cost (USD) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]

    for (provider, model), item in sorted(totals.items()):
        model_total = int(item["input_tokens"] + item["output_tokens"])
        cost_text = (
            f"{item['cost_usd']:.6f}"
            if (provider, model) not in unpriced_models
            else "not estimated: rate missing"
        )
        lines.append(
            f"| {provider} | {model} | {int(item['calls'])} | "
            f"{int(item['input_tokens'])} | {int(item['output_tokens'])} | "
            f"{model_total} | {cost_text} |"
        )

    lines.extend(["", "## Overall estimate", ""])
    if total_cost is None:
        missing = ", ".join(
            f"{provider}/{model}" for provider, model in sorted(unpriced_models)
        )
        lines.extend(
            [
                "Estimated total cost: unavailable because pricing rates are missing for: "
                + missing,
                "Estimated cost per request: unavailable until all model rates are supplied.",
            ]
        )
    else:
        lines.extend(
            [
                f"Estimated total cost (USD): {total_cost:.6f}",
                f"Estimated cost per request (USD): {total_cost / request_count:.6f}",
            ]
        )
    lines.append("")

    destination = Path(report_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines), encoding="utf-8")
    return {
        "request_count": request_count,
        "model_calls": total_calls,
        "input_tokens": total_input,
        "output_tokens": total_output,
        "total_tokens": total_tokens,
        "total_cost_usd": total_cost,
        "cost_rates_missing_for": sorted(unpriced_models),
    }
