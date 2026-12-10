"""Reproducible diagnosis fixtures independent of the interactive simulator."""

from random import Random


SEED = 8_407_263
SERVICES = ("postgres", "payments", "queue", "worker", "checkout", "gateway")
TOPOLOGY = tuple({"source": parent, "target": child} for parent, child in (
    ("gateway", "checkout"), ("checkout", "postgres"), ("checkout", "payments"),
    ("checkout", "queue"), ("payments", "postgres"), ("worker", "queue"), ("worker", "postgres"),
))
GENERATOR = {
    "database-exhaustion": ("postgres", "pool_utilization", (.26, .63), (.94, 1.26),
                            {"postgres": 1, "checkout": .88, "worker": .56, "gateway": .61}),
    "deployment-regression": ("checkout", "release_error_ratio", (0, .02), (.17, .59),
                              {"checkout": 1, "gateway": .88}),
    "dependency-timeout": ("payments", "upstream_timeout_ratio", (0, .025), (.27, .91),
                           {"payments": .66, "checkout": 1, "gateway": .83}),
    "resource-saturation": ("worker", "cpu_utilization", (.25, .64), (.95, .995),
                            {"worker": 1, "queue": .46}),
    "queue-backlog": ("queue", "queue_depth", (10, 44), (430, 1520),
                      {"queue": .29, "worker": 1, "checkout": .67, "gateway": .40}),
    "cascading-failure": ("postgres", "pool_wait_ms", (2, 42), (195, 670),
                          {"postgres": .56, "payments": .89, "checkout": 1, "gateway": .87, "worker": .72}),
    "healthy": (None, None, (0, 0), (0, 0), {}),
}


def cases(count, seed=SEED):
    """Draw disjoint traces with independently distributed demand, missing data and decoy symptoms."""
    rng = Random(seed)
    order = list(GENERATOR) * count
    rng.shuffle(order)
    for index, scenario in enumerate(order):
        root, metric, baseline, shift, weights = GENERATOR[scenario]
        start = 1_767_225_600_000 + 60_000 * index
        onset = rng.randint(12, 16)
        duration = rng.randint(8, 12)
        initial_load = rng.uniform(.4, 1.5)
        impact = rng.uniform(.18, .65)
        decoy = rng.choice(SERVICES)
        omit_signal = rng.random() < .12
        root_reading = rng.uniform(*shift)
        events = []
        sequence = 0

        def add(service, kind, name, ts, **fields):
            nonlocal sequence
            sequence += 1
            events.append({"id": f"{index}-{sequence}", "service": service, "kind": kind,
                           "name": name, "ts": ts, **fields})

        for tick in range(onset + duration):
            ts = start + tick * 1000 + rng.randint(-120, 120)
            lag = max(0, tick - onset)
            is_active = tick >= onset
            for i, service in enumerate(SERVICES):
                weight = weights.get(service, 0)
                propagated = is_active and (service == root or lag > i % 3)
                pressure = weight * impact * min(1, (lag + 1) / 3) if propagated else 0
                latency = (23 + i * 7) * initial_load + pressure * 640 + rng.gauss(0, 5.0)
                rate = min(.95, max(0, rng.gauss(.009 + i / 2500, .008) + pressure))
                if service == decoy and rng.random() < .09:
                    latency += rng.uniform(75, 200)
                    rate += rng.uniform(.03, .13)
                if rng.random() >= .05:
                    add(service, "metric", "error_rate", ts, value=round(rate, 5))
                if rng.random() >= .05:
                    add(service, "metric", "latency_ms", ts, value=round(latency, 2))
                if rate >= .10 and rng.random() < .55:
                    add(service, "log", "request-error", ts, level="error", message="Timeout under test load.")
                if service == root and not omit_signal and rng.random() >= .14:
                    reading = root_reading + rng.gauss(0, root_reading * .035) if is_active else rng.uniform(*baseline)
                    add(service, "metric", metric, ts, value=round(max(0, reading), 5))
            if is_active and lag <= 1 and scenario == "deployment-regression" and rng.random() < .75:
                add(root, "deploy", "release", ts, message="A release window starts.")

        yield scenario, root, events
