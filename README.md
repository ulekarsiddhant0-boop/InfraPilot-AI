# InfraPilot AI

InfraPilot helps a small engineering team go from an anomalous signal to a reviewed recovery. It ranks probable causes with supporting telemetry, checks an approved sandbox action against fresh health samples, and records what happened in a postmortem and append-only audit trail.

![InfraPilot AI landing page](docs/assets/landing.webp)

## Run the demo

Requires Python 3.13. From the repository root, start the application and open `http://127.0.0.1:8000`.

```sh
python -m infrapilot
```

Choose **Launch demo** to create an isolated workspace. In **Overview**, run **Database connection exhaustion**. Open the incident, review its ranked evidence, approve the recovery, then execute it. The incident shows the measured health checks and generated postmortem. **Roll back** restores the state from before recovery. **Reset sandbox** returns the workspace to baseline for another example.

![Verified sandbox incident with ranked causes and recovery audit](docs/assets/incident.webp)

## Product capabilities

- Workspace-scoped accounts, roles, shared comments, incident notices, and scoped telemetry keys.
- Batched metric, log, trace, and deployment-event ingestion with idempotent IDs, queue backpressure, and a live explorer. Register monitored services and link them in the topology view.
- Robust anomaly scoring, learned novelty, deployment correlation, and dependency traversal. Optional provider ranking uses bounded numeric evidence summaries and falls back to the offline investigator.
- Six interconnected sandbox failure scenarios. An operator approves an allow-listed action before executing it. Fresh verification samples support restoration or automatic rollback. Observed infrastructure has an evidence-only workflow.
- A postmortem with measured sandbox recovery time and a separately labeled manual baseline assumption. The billing and analytics views include metered usage, model spend, an input-driven ROI calculator, and optional Stripe test subscriptions.

## Architecture

```mermaid
flowchart LR
  Browser[Browser SPA] --> API[Python HTTP API]
  Emitters[Telemetry emitters] --> API
  API --> DB[(SQLite or PostgreSQL)]
  DB --> Worker[Durable investigation worker]
  Worker --> Ranker[Evidence ranker]
  Ranker -. Optional numeric ranking .-> LLM[Configured LLM]
  Worker --> DB
  API --> Sandbox[Isolated service simulator]
  Sandbox --> API
  API -. Test mode .-> Stripe[Stripe Checkout and Portal]
```

The container serves the frontend and API from one origin. SQL transactions persist telemetry, queue state, recovery state, and audit records together. Python and a browser suffice for SQLite development. PostgreSQL is available through Docker Compose or a hosted connection string. The application uses the Python standard library and Psycopg for PostgreSQL. Google Fonts supply optional web typography, and Stripe and the configured LLM are optional external services.

## Verify

```sh
python -m unittest discover -s tests -v
python -m benchmarks.evaluate
python -m benchmarks.load --url http://127.0.0.1:8000
```

The offline ranker placed the correct cause first in 138 of 144 synthetic incidents (95.83%). The symptom baseline scored 72 of 144 (50.00%). The local HTTP load run processed 100,000 unique events in 20.64 seconds and detected 500 replays. The synthetic evaluation does not estimate production accuracy or human time savings. [Benchmark methods and measured results](docs/investigation-benchmark.md)

## Deployment and competition material

Public application URL pending hosting setup. The repository includes a Render blueprint that expects an authorized PostgreSQL connection and a GitHub Actions workflow for SQLite and PostgreSQL checks. [Deployment guide](docs/deployment.md) · [Security model](docs/security.md)

[Venture blueprint](docs/venture-blueprint.md) · [Three-minute demo storyboard](docs/demo-storyboard.md)
