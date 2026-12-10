"""An optional, bounded OpenAI-compatible ranking tool."""

import json
import os
from dataclasses import dataclass, field
from math import isfinite
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


@dataclass(frozen=True)
class ProviderConfig:
    endpoint: str
    token: str = field(repr=False)
    model: str
    input_per_million: float = 0
    output_per_million: float = 0


def configured_provider():
    """Read trusted deployment settings. An unset model chooses the offline engine."""
    endpoint = os.getenv("INFRAPILOT_LLM_ENDPOINT", "")
    token = os.getenv("INFRAPILOT_LLM_API_KEY", "")
    model = os.getenv("INFRAPILOT_LLM_MODEL", "")
    if not endpoint or not token or not model:
        return None
    parsed = urlsplit(endpoint)
    allowed_address = parsed.scheme == "https" or (
        parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    )
    if not allowed_address or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Configure an HTTPS LLM endpoint or a loopback HTTP endpoint")
    rates = []
    for name in ("INFRAPILOT_LLM_INPUT_PER_MILLION", "INFRAPILOT_LLM_OUTPUT_PER_MILLION"):
        value = float(os.getenv(name, "0"))
        if not isfinite(value) or value < 0:
            raise ValueError(f"{name} must be a finite nonnegative number")
        rates.append(value)
    return ProviderConfig(endpoint, token, model, *rates)


class NoRedirect(HTTPRedirectHandler):
    """Keep credentials scoped to the configured destination."""

    def redirect_request(self, request, response, code, message, headers, newurl):
        return None


def _complete(config, mode, candidates):
    send = []
    for i, entry in enumerate(candidates):
        feature = {"id": i, "local_anomaly": round(entry["local"], 3),
                   "symptom_impact": round(entry["impact"], 3), "deployment": entry["deployment"],
                   "learned_novelty": round(entry["novelty"], 3), "affected_callers": entry["reach"]}
        if mode == "hybrid":
            feature["deterministic_score"] = round(entry["score"], 3)
        send.append(feature)
    tool = {"type": "function", "function": {"name": "rank_candidates",
            "description": "Return candidate IDs in order of probable causality.",
            "parameters": {"type": "object", "properties": {"ranking": {"type": "array",
            "items": {"type": "integer", "minimum": 0, "maximum": len(candidates) - 1},
            "minItems": len(candidates), "maxItems": len(candidates)}},
            "required": ["ranking"], "additionalProperties": False}}}
    payload = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": "Assess which local service anomalies could explain the affected "
             "callers. Higher local anomalies and deployment correlation strengthen causality. A high "
             "symptom rate alone can represent a downstream consequence. Return every candidate ID once."},
            {"role": "user", "content": json.dumps(send, separators=(",", ":"))},
        ],
        "tools": [tool],
        "tool_choice": {"type": "function", "function": {"name": "rank_candidates"}},
        "max_completion_tokens": 200,
    }
    request = Request(config.endpoint, data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": f"Bearer {config.token}", "Content-Type": "application/json",
    })
    with build_opener(NoRedirect()).open(request, timeout=3) as response:
        raw = response.read(20_001)
    if len(raw) > 20_000:
        raise ValueError("Provider response exceeds the byte budget")
    result = json.loads(raw)
    tool_call = result["choices"][0]["message"]["tool_calls"][0]["function"]
    if tool_call["name"] != "rank_candidates":
        raise ValueError("Unexpected ranking tool")
    usage = result.get("usage", {})
    cost = (usage.get("prompt_tokens", 0) * config.input_per_million
            + usage.get("completion_tokens", 0) * config.output_per_million) / 1_000_000
    return json.loads(tool_call["arguments"])["ranking"], cost


def rank_with_provider(candidates, mode, provider):
    """Expose only numeric features and validate a permutation of bounded candidate IDs."""
    if len(candidates) < 2:
        return candidates, 0.0, "deterministic"
    shortlist = candidates[:8] if mode == "hybrid" else sorted(
        candidates, key=lambda candidate: candidate["service"]
    )[:8]
    # LLM-only uses the same detector to select a bounded candidate set. It receives no deterministic rank.
    try:
        ranking, cost = _complete(provider, mode, shortlist)
        if (not isinstance(ranking, list) or any(type(i) is not int for i in ranking)
                or sorted(ranking) != list(range(len(shortlist))) or not isfinite(cost) or cost < 0):
            raise ValueError("Invalid provider ranking")
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return candidates, 0.0, "deterministic-fallback"
    if mode == "hybrid":
        positions = {entry: position for position, entry in enumerate(ranking)}
        ranking = sorted(range(len(shortlist)), key=lambda index: index * .65 + positions[index] * .35)
    selected = {candidate["service"] for candidate in shortlist}
    return [shortlist[i] for i in ranking] + [c for c in candidates if c["service"] not in selected], cost, mode
