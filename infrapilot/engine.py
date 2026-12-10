"""Evidence ranking and a closed, in-process service simulator."""

from copy import deepcopy
from dataclasses import dataclass
from math import isfinite, sqrt, tanh
from statistics import median
from uuid import uuid4


DEFAULT_SERVICES = [
    {"id": service, "name": name, "description": description, "environment": "sandbox"}
    for service, name, description in (
        ("gateway", "API Gateway", "Routes incoming requests to checkout."),
        ("checkout", "Checkout", "Creates orders and dispatches payment and fulfillment."),
        ("payments", "Payments", "Authorizes payments and records transaction state."),
        ("postgres", "PostgreSQL", "Stores orders and payment records."),
        ("queue", "Job Queue", "Buffers asynchronous order fulfillment."),
        ("worker", "Fulfillment Worker", "Consumes jobs and writes fulfillment state."),
    )
]
DEFAULT_EDGES = [
    {"source": source, "target": target}
    for source, target in (
        ("gateway", "checkout"), ("checkout", "payments"), ("checkout", "postgres"),
        ("checkout", "queue"), ("payments", "postgres"), ("worker", "queue"),
        ("worker", "postgres"),
    )
]


@dataclass(frozen=True)
class Fault:
    service: str
    knob: str
    value: float
    label: str
    description: str
    action: str


_FAULTS = {
    "database-exhaustion": Fault(
        "postgres", "connections", 110, "Database connection exhaustion",
        "Consumes more database connections than the sandbox pool can allocate.", "reset-pool",
    ),
    "deployment-regression": Fault(
        "checkout", "release_failure", .46, "Deployment regression",
        "Switches checkout to a release that rejects part of its workload.", "restore-release",
    ),
    "dependency-timeout": Fault(
        "payments", "upstream_delay", 950, "Dependency timeout",
        "Slows the sandbox payment processor beyond its request timeout.", "restore-dependency",
    ),
    "resource-saturation": Fault(
        "worker", "cpu", .99, "Resource saturation",
        "Raises CPU demand in the fulfillment worker and slows job throughput.", "restore-worker-capacity",
    ),
    "queue-backlog": Fault(
        "queue", "arrival_rate", 155, "Queue backlog",
        "Raises incoming job traffic above the queue's drain rate.", "normalize-queue-arrivals",
    ),
    "cascading-failure": Fault(
        "postgres", "capacity", 14, "Cascading service failure",
        "Reduces database capacity and propagates failures through shared dependencies.", "reset-pool",
    ),
}
SCENARIOS = {
    key: {"id": key, "label": fault.label, "name": fault.label, "description": fault.description}
    for key, fault in _FAULTS.items()
}

_DEFAULT_KNOBS = {
    "connections": 35, "capacity": 100, "release_failure": 0,
    "upstream_delay": 38, "cpu": .31, "arrival_rate": 64,
}
_ACTION_KNOBS = {
    "reset-pool": ("postgres", ("connections", "capacity")),
    "restore-release": ("checkout", ("release_failure",)),
    "restore-dependency": ("payments", ("upstream_delay",)),
    "restore-worker-capacity": ("worker", ("cpu",)),
    "normalize-queue-arrivals": ("queue", ("arrival_rate",)),
}
_ACTION_COPY = {
    "reset-pool": "Restore the sandbox database pool to its baseline capacity and connection demand.",
    "restore-release": "Route checkout requests to the last healthy sandbox release.",
    "restore-dependency": "Restore the baseline response time for the sandbox payment processor.",
    "restore-worker-capacity": "Restore CPU headroom for the sandbox fulfillment worker.",
    "normalize-queue-arrivals": "Reset the sandbox job arrival rate and clear the synthetic backlog.",
}


def initial_state():
    """Return a fresh set of simulator controls for one tenant."""
    return {"knobs": _DEFAULT_KNOBS.copy(), "changes": {}, "started_at": 0}


def inject(state, scenario, now_ms):
    fault = _FAULTS.get(scenario)
    if fault is None:
        raise ValueError("Unknown sandbox scenario")
    updated = deepcopy(state)
    updated["knobs"][fault.knob] = fault.value
    updated["changes"][fault.knob] = now_ms
    updated["started_at"] = now_ms
    return updated


def recover(state, action, service=None):
    """Apply an allow-listed state transition to the in-memory sandbox."""
    if isinstance(action, dict):
        service = action.get("service")
        action = action.get("action")
    allowed = _ACTION_KNOBS.get(action)
    if allowed is None or (service is not None and service != allowed[0]):
        raise ValueError("The action is not allowed for this sandbox target")
    updated = deepcopy(state)
    for knob in allowed[1]:
        updated["knobs"][knob] = _DEFAULT_KNOBS[knob]
        updated["changes"].pop(knob, None)
    return updated


def _own_metrics(state, now_ms):
    knobs = state["knobs"]
    tick = now_ms // 1000
    jitter = (tick % 9 - 4) / 4
    utilization = knobs["connections"] / knobs["capacity"]
    timeout_share = max(0, min(.9, (knobs["upstream_delay"] - 200) / 850))
    cpu = min(1.0, knobs["cpu"] + jitter * .025)
    worker_capacity = 90 * (1 - max(0, cpu - .75))
    net_jobs = knobs["arrival_rate"] - worker_capacity
    duration = (now_ms - state["changes"].get("arrival_rate", now_ms)) / 1000
    backlog = max(0, 14 + net_jobs * (3 + max(0, min(25, duration))))
    return {
        "postgres": {
            "pool_utilization": utilization,
            "pool_wait_ms": 6 + 480 * min(1.5, max(0, utilization - .68)),
        },
        "payments": {"upstream_timeout_ratio": timeout_share},
        "queue": {"queue_depth": backlog, "arrivals_per_sec": knobs["arrival_rate"], "drain_per_sec": worker_capacity},
        "worker": {"cpu_utilization": cpu},
        "checkout": {"release_error_ratio": knobs["release_failure"]},
        "gateway": {},
    }


def _service_health(metrics, now_ms):
    jitter = (now_ms // 1000 % 9 - 4) / 4
    base = {
        "postgres": (17, min(.65, max(0, metrics["postgres"]["pool_utilization"] - .69) * .8),
                     metrics["postgres"]["pool_wait_ms"]),
        "payments": (36, metrics["payments"]["upstream_timeout_ratio"] * .58,
                     metrics["payments"]["upstream_timeout_ratio"] * 540),
        "queue": (13, min(.42, max(0, metrics["queue"]["queue_depth"] - 100) / 1600),
                  min(900, metrics["queue"]["queue_depth"] * .85)),
        "worker": (35, max(0, metrics["worker"]["cpu_utilization"] - .75) * 1.35,
                   max(0, metrics["worker"]["cpu_utilization"] - .75) * 1500),
        "checkout": (29, metrics["checkout"]["release_error_ratio"],
                     metrics["checkout"]["release_error_ratio"] * 520),
        "gateway": (15, 0, 0),
    }
    health = {}
    for service, (latency, error, penalty) in base.items():
        downstream = [health[e["target"]] for e in DEFAULT_EDGES if e["source"] == service]
        dependency_error = max((dep["error_rate"] for dep in downstream), default=0)
        success = (1 - error) * (1 - dependency_error * .86)
        total_latency = latency + penalty + jitter * 2
        total_latency += max((dep["latency_ms"] for dep in downstream), default=0)
        health[service] = {
            "error_rate": round(max(.001, min(.99, 1 - success + .002)), 5),
            "latency_ms": round(total_latency, 2),
            "requests_per_sec": round(72 + jitter * 5, 2),
        }
    return health


def sample(state, now_ms):
    """Exercise one tick of sandbox traffic and emit correlated telemetry."""
    metrics = _own_metrics(state, now_ms)
    health = _service_health(metrics, now_ms)
    events = []
    trace_id = uuid4().hex

    def emit(service, kind, name, **fields):
        events.append({"id": uuid4().hex, "service": service, "ts": now_ms, "kind": kind,
                       "name": name, **fields})

    for service, readings in health.items():
        for metric, value in (readings | metrics[service]).items():
            emit(service, "metric", metric, value=round(value, 5))
        if readings["error_rate"] >= .08:
            emit(service, "log", "request-errors", level="error", trace_id=trace_id,
                 message=f"{readings['error_rate']:.1%} of sandbox requests failed in this window.")
    for edge in DEFAULT_EDGES:
        parent, child = edge["source"], edge["target"]
        emit(child, "trace", "dependency-call", trace_id=trace_id, parent_service=parent,
             value=health[child]["latency_ms"], level="error" if health[child]["error_rate"] >= .08 else "info")
    deployed_at = state["changes"].get("release_failure")
    if deployed_at is not None and 0 <= now_ms - deployed_at <= 1000:
        emit("checkout", "deploy", "release-change", message="Sandbox checkout release activated.")
    return events


@dataclass(frozen=True)
class Signal:
    threshold: float
    scale: float
    label: str
    action: str = ""


_SIGNALS = {
    "error_rate": Signal(.07, .06, "Request error rate"),
    "latency_ms": Signal(245, 100, "Request latency"),
    "pool_utilization": Signal(.78, .12, "Connection pool utilization", "reset-pool"),
    "pool_wait_ms": Signal(110, 75, "Connection wait time", "reset-pool"),
    "upstream_timeout_ratio": Signal(.12, .12, "Upstream timeout rate", "restore-dependency"),
    "release_error_ratio": Signal(.08, .09, "Release rejection rate", "restore-release"),
    "cpu_utilization": Signal(.82, .12, "CPU utilization", "restore-worker-capacity"),
    "queue_depth": Signal(150, 135, "Queue depth", "normalize-queue-arrivals"),
}
_ALIASES = {"http.error_rate": "error_rate", "http.server.request.duration": "latency_ms",
            "cpu": "cpu_utilization", "http.latency_ms": "latency_ms"}
MAX_EVENTS = 12_000


def _numeric(event):
    value = event.get("value")
    return isinstance(value, (float, int)) and not isinstance(value, bool) and isfinite(value)


def _reading(series, signal):
    recent = series[-5:]
    history = series[-40:-9]
    midpoint = median(entry["value"] for entry in recent)
    residual = max(0.0, (midpoint - signal.threshold) / signal.scale)
    if len(history) >= 5:
        typical = median(entry["value"] for entry in history)
        mad = median(abs(entry["value"] - typical) for entry in history)
        if midpoint > signal.threshold * .60 and midpoint - typical >= signal.scale * .35:
            departure = (midpoint - typical) / max(mad * 1.4826, signal.scale * .28)
            residual = max(residual, min(2.0, departure / 4))
    evidence = sorted(recent, key=lambda entry: entry["value"], reverse=True)[:2]
    return midpoint, residual, evidence


def _deployment_match(release, series):
    """A release corroborates the onset of the abnormal run close to that change."""
    if not release or not series:
        return False
    name = _ALIASES.get(series[0]["name"], series[0]["name"])
    threshold = _SIGNALS[name].threshold
    onsets = [current["ts"] for previous, current in zip(series, series[1:])
              if previous["value"] < threshold <= current["value"]]
    if not onsets:
        onsets = [series[0]["ts"]]
    return -2_500 <= onsets[-1] - release["ts"] <= 15_000


def _novelty(by_signal):
    """Fit a nearest-neighbor detector to pre-incident readings for this service."""
    names = sorted(name for name, values in by_signal.items() if len(values) >= 14)
    if len(names) < 2:
        return 0.0
    baseline, current = {}, []
    for name in names:
        series = by_signal[name]
        scale = _SIGNALS[name].scale
        current.append(median(event["value"] for event in series[-5:]) / scale)
        for event in series[-40:-9]:
            baseline.setdefault(event["ts"], {})[name] = event["value"] / scale
    points = [[row[name] for name in names] for row in baseline.values() if len(row) == len(names)]
    if len(points) < 5:
        return 0.0
    distances = sorted(sqrt(sum((sample - observed) ** 2 for sample, observed in zip(point, current))
                            / len(names)) for point in points)
    return min(2.0, max(0.0, median(distances[:3]) - .7))


def _downstream_graph(edges, active):
    # Bounded transitive reach counts let shared dependencies outrank secondary symptoms.
    callers = {service: set() for service in active}
    for edge in edges:
        caller, callee = edge.get("source"), edge.get("target")
        if caller in active and callee in active and caller != callee:
            callers[callee].add(caller)
    reach = {}
    for service in active:
        visited = {service}
        pending = list(callers[service])
        while pending and len(visited) < 65:
            caller = pending.pop()
            if caller not in visited:
                visited.add(caller)
                pending.extend(callers[caller] - visited)
        reach[service] = len(visited) - 1
    return reach


def investigate(events, edges=DEFAULT_EDGES, *, mode="deterministic", provider=None):
    """Rank candidate causes by local anomalies, timeline and topology."""
    if mode not in {"deterministic", "llm-only", "hybrid"}:
        raise ValueError("Unknown investigation method")
    latest = sorted(events[-MAX_EVENTS:], key=lambda event: event["ts"])
    if not latest:
        return None
    cutoff = latest[-1]["ts"] - 120_000
    latest = [event for event in latest if event["ts"] >= cutoff]
    groups, releases, logs, traces = {}, {}, {}, {}
    for event in latest:
        service = event["service"]
        kind = event.get("kind")
        name = _ALIASES.get(event.get("name"), event.get("name"))
        if kind == "metric" and name in _SIGNALS and _numeric(event):
            groups.setdefault(service, {}).setdefault(name, []).append(event)
        elif kind == "deploy":
            releases[service] = event
        elif kind == "log" and event.get("level") in {"error", "critical", "fatal"}:
            logs[service] = event
        elif kind == "trace" and event.get("level") == "error":
            traces[service] = event

    candidates = []
    for service, by_signal in groups.items():
        observations = []
        for signal_name, series in by_signal.items():
            signal = _SIGNALS[signal_name]
            midpoint, weight, evidence = _reading(series, signal)
            if weight >= .20 and series[-1]["ts"] >= latest[-1]["ts"] - 30_000:
                observations.append({"reason": signal.label, "value": midpoint, "weight": min(4, weight),
                                     "evidence": evidence, "action": signal.action, "series": series})
        local = sorted((o for o in observations if o["action"]), key=lambda o: -o["weight"])
        symptoms = sorted((o for o in observations if not o["action"]), key=lambda o: -o["weight"])
        if not observations:
            continue
        top = (local or symptoms)[0]
        supporting = list(top["evidence"])
        relevant_release = _deployment_match(releases.get(service), top["series"])
        if relevant_release:
            supporting.append(releases[service])
        for ancillary in (logs, traces):
            event = ancillary.get(service)
            if event and event["ts"] >= latest[-1]["ts"] - 30_000:
                supporting.append(event)
        context = f"{top['reason']} reached {top['value']:.3g}."
        symptom_score = sum(o["weight"] for o in symptoms)
        root_score = top["weight"] * 2.1 + 1.5 if local else 0
        deploy_score = .65 if relevant_release else 0
        candidates.append({"service": service, "reason": context, "action": top["action"],
                           "local": root_score, "impact": symptom_score, "deployment": deploy_score,
                           "novelty": _novelty(by_signal), "evidence": supporting})
    if not candidates:
        return None

    active = {candidate["service"] for candidate in candidates}
    edge_identifiers = {(edge.get("source"), edge.get("target")) for edge in edges}
    edge_identifiers.update((event["parent_service"], event["service"]) for event in traces.values()
                            if event.get("parent_service"))
    linked_edges = [{"source": source, "target": target} for source, target in edge_identifiers]
    reach = _downstream_graph(linked_edges, active)
    for candidate in candidates:
        candidate["reach"] = reach[candidate["service"]]
        candidate["score"] = (candidate["local"] + .45 * candidate["impact"] + candidate["deployment"]
                              + .32 * candidate["reach"] + .25 * candidate["novelty"])
    ordered = sorted(candidates, key=lambda candidate: (-candidate["score"], candidate["service"]))
    method, cost = "deterministic", 0.0
    if mode != "deterministic" and provider is not None:
        from .provider import rank_with_provider

        ordered, cost, method = rank_with_provider(ordered, mode, provider)

    top = ordered[0]
    affected = sum(candidate["impact"] > .65 for candidate in ordered)
    severity = "SEV-1" if affected >= 4 else "SEV-2" if affected >= 2 else "SEV-3"
    action = top["action"]
    # Requiring both a recognized signal and its native sandbox target prevents arbitrary dispatch.
    if action and _ACTION_KNOBS[action][0] != top["service"]:
        action = ""
    evidence = {}
    causes = []
    for index, candidate in enumerate(ordered[:4]):
        references = []
        for event in candidate["evidence"]:
            if event["id"] not in evidence:
                evidence[event["id"]] = {**event, "reason": candidate["reason"]}
            references.append(event["id"])
        next_score = ordered[index + 1]["score"] if index + 1 < len(ordered) else 0
        margin = max(0, candidate["score"] - next_score)
        confidence = min(.96, .35 + .34 * tanh(candidate["score"] / 6) + .24 * tanh(margin / 5))
        causes.append({"service": candidate["service"], "reason": candidate["reason"],
                       "confidence": round(confidence, 3), "evidence": references})
    return {
        "causes": causes,
        "recommendation": {"action": action, "service": top["service"], "description": _ACTION_COPY.get(
            action, "Review the supporting evidence and confirm the affected dependency with the service owner."
        )},
        "severity": severity,
        "fingerprint": f"{top['service']}:{action or 'service-health'}",
        "evidence": list(evidence.values()),
        "method": method,
        "cost_usd": cost,
    }


def verify(events, service=None):
    """Check independently sampled request and latency measurements."""
    metrics = [event for event in events if event.get("kind") == "metric" and _numeric(event)
               and (service is None or event["service"] == service)]
    by_service = {}
    for event in metrics:
        name = event["name"]
        if name in {"error_rate", "latency_ms"}:
            by_service.setdefault(event["service"], {}).setdefault(name, []).append(event)
    checks = []
    for service_id, readings in sorted(by_service.items()):
        errors = readings.get("error_rate", [])
        latency = readings.get("latency_ms", [])
        samples = min(len({event["ts"] for event in errors}), len({event["ts"] for event in latency}))
        max_error = max((event["value"] for event in errors), default=None)
        max_latency = max((event["value"] for event in latency), default=None)
        passed = samples >= 3 and max_error < .05 and max_latency < 245
        checks.append({"service": service_id, "samples": samples, "error_rate": max_error,
                       "latency_ms": max_latency, "passed": passed})
    expected = {service} if service else {entry["id"] for entry in DEFAULT_SERVICES}
    observed = {check["service"] for check in checks if check["passed"]}
    return {"passed": expected <= observed,
            "healthy": expected <= observed,
            "sample_count": min((check["samples"] for check in checks), default=0),
            "checks": checks,
            "thresholds": {"error_rate": .05, "latency_ms": 245, "minimum_samples": 3}}
