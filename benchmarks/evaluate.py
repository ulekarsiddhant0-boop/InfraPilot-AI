"""Measure diagnosis accuracy and decision compute time on held-out synthetic fixtures."""

import argparse
import json
import platform
from collections import Counter, defaultdict
from math import ceil
from statistics import mean, median
from time import perf_counter

from infrapilot.engine import investigate
from infrapilot.provider import configured_provider

from .fixtures import SEED, TOPOLOGY, cases


def symptom_baseline(events):
    error_rates = defaultdict(list)
    for event in sorted(events, key=lambda event: event["ts"]):
        if event["name"] == "error_rate":
            error_rates[event["service"]].append(event["value"])
    scores = [(median(values[-5:]), service) for service, values in error_rates.items()]
    score, service = max(scores, default=(0, None))
    return service if score >= .07 else None


def measure(fixtures, mode, provider=None):
    durations, costs, results = [], [], Counter()
    breakdown = defaultdict(Counter)
    for scenario, expected, events in fixtures:
        start = perf_counter()
        if mode == "symptom-baseline":
            candidate, actual_method, cost = symptom_baseline(events), mode, 0.0
        else:
            report = investigate(events, TOPOLOGY, mode=mode, provider=provider)
            candidate = report["causes"][0]["service"] if report else None
            actual_method = report["method"] if report else "clear"
            cost = report["cost_usd"] if report else 0.0
        durations.append(1000 * (perf_counter() - start))
        costs.append(cost)
        results[actual_method] += 1
        breakdown[scenario]["cases"] += 1
        breakdown[scenario]["correct"] += candidate == expected
        breakdown[scenario]["abstained"] += candidate is None and expected is not None

    incidents = [row for scenario, row in breakdown.items() if scenario != "healthy"]
    correct, total = [sum(row[key] for row in incidents) for key in ("correct", "cases")]
    healthy = breakdown["healthy"]
    return {
        "incident_top1": round(correct / total, 4), "incident_correct": correct, "incident_count": total,
        "incident_abstentions": sum(row["abstained"] for row in incidents),
        "healthy_false_alarms": healthy["cases"] - healthy["correct"], "healthy_cases": healthy["cases"],
        "median_decision_ms": round(median(durations), 3),
        "p95_decision_ms": round(sorted(durations)[ceil(.95 * len(durations)) - 1], 3),
        "mean_estimated_model_cost_usd": round(mean(costs), 8),
        "methods": dict(results), "breakdown": {name: dict(breakdown[name]) for name in sorted(breakdown)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases-per-class", type=int, choices=range(1, 101), default=24, metavar="1..100")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--llm", action="store_true", help="Measure the configured model modes using actual API calls.")
    args = parser.parse_args()
    fixtures = list(cases(args.cases_per_class, args.seed))
    tests = {mode: measure(fixtures, mode) for mode in ("symptom-baseline", "deterministic")}
    provider = configured_provider() if args.llm else None
    if args.llm and provider is None:
        parser.error("--llm requires INFRAPILOT_LLM_ENDPOINT, INFRAPILOT_LLM_API_KEY and INFRAPILOT_LLM_MODEL")
    if provider:
        tests.update({mode: measure(fixtures, mode, provider) for mode in ("llm-only", "hybrid")})
    result = {"seed": args.seed, "cases_per_class": args.cases_per_class, "fixtures": len(fixtures),
              "python": platform.python_version(), "platform": platform.system(), "results": tests}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
