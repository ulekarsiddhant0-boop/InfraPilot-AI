# Incident investigation benchmark

Run `python -m benchmarks.evaluate` from the project root. The runner prints its fixture seed, per-class counts, accuracy, abstentions, false alarms, model cost and decision latency as JSON.

## Method

The default run draws 24 cases from each of six incident families and one healthy control family, for a total of 168 traces. Seed `8407263` fixes the draw. The fixture generator does not call the interactive simulator. It varies load, onset, duration, propagation, missing readings and transient decoy symptoms. Some incident traces omit the local cause metric entirely. Each incident's source service is assigned when the trace is generated and withheld from the ranking function.

- The symptom baseline ranks the five most recent error-rate readings per service by median and opens a case at 7%.
- The deterministic engine ranks candidate services using robust deviations, nearest-neighbor novelty, deployment evidence and dependency reach.
- The optional LLM-only mode ranks bounded numeric candidates with provider tool calling. Hybrid mode blends provider and deterministic order. Run `python -m benchmarks.evaluate --llm` with configured provider credentials to measure both on the same fixtures. Use `--cases-per-class` to control API volume.

## Measured results

Local run on Windows with Python 3.13.17. Timing measures the decision function after fixture generation.

| Method | Incident top-1 | Healthy false alarms | Median | p95 | Model cost per trace |
| --- | ---: | ---: | ---: | ---: | ---: |
| Symptom baseline | 72/144 (50.00%) | 0/24 | 0.183 ms | 0.222 ms | $0.00 |
| Deterministic | 138/144 (95.83%) | 0/24 | 1.525 ms | 2.591 ms | $0.00 |

The deterministic failures were three cascading failures, two queue backlogs and one dependency timeout. Both paths returned a candidate for every incident trace. Hosted LLM-only and hybrid results require a configured provider and were unmeasured in this run.

These traces cover the demo's failure families and share its known service topology. The accuracy estimate applies to this synthetic distribution. Production accuracy, calibrated confidence, human investigation time, estimated downtime savings and actual provider costs need separate measurement with operational data. The 60% human investigation-time reduction target is unverified.

## HTTP ingestion load

Start a local test instance with an isolated database, then run `python -m benchmarks.load --url http://127.0.0.1:8000`. The runner creates a demo workspace and scoped ingestion key, submits 100,000 unique healthy metrics with six concurrent clients, replays the first 500 event IDs and waits for the usage meter to count worker processing. It prints acceptance, replay, retry, processing and latency results as JSON.

The Windows loopback run with SQLite and Python 3.13.17 accepted and processed all **100,000** events after subtracting the initial seed count. It rejected all **500** replayed IDs as duplicates. Six concurrent clients sent batches of 500 and retried 21 requests. Submission took 20.227 s. The run reached the target count in 20.640 s, for 4,845.0 processed events/s. Batch latency including retry waits was 227.82 ms at p50 and 2,821.25 ms at p95. Healthy telemetry tests persistence, accounting and queue throughput on this host. Anomaly-heavy workloads and PostgreSQL capacity require their own load runs.
