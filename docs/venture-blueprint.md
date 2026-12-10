# InfraPilot AI venture blueprint

InfraPilot AI helps small SaaS engineering teams work out what broke, decide whether a recovery is safe, and verify that service recovered. The first product is an incident investigation workspace with a reproducible sandbox for practicing the complete response.

## Customer and problem

The initial buyer is a founder CTO or engineering lead at a SaaS company with roughly 5–30 engineers, several dependent services, and a rotating on-call team. The primary user is the engineer responding to an outage. A second engineer or team lead reviews the proposed recovery and the evidence behind it.

A customer-facing alert rarely identifies its cause. The responder has to reconstruct what changed, follow dependencies, and decide whether an intervention is worth the risk. InfraPilot brings those signals into one incident record. It ranks candidate causes, makes the uncertainty visible, and records approval and recovery verification alongside the evidence. The initial adoption path is a sandbox exercise followed by read-only telemetry ingest. Recovery execution in the MVP is confined to the sandbox.

## Market and positioning

The table records publicly documented product capabilities and pricing mechanics as checked on December 10, 2026. They establish that buyers can already purchase AI-assisted incident investigation. InfraPilot demand, price acceptance, and comparative outcomes still need direct measurement.

| Product | Publicly documented offering | Source |
| --- | --- | --- |
| Datadog Bits AI | Uses Datadog telemetry and dependencies to investigate, run approved fixes, and verify recovery. AI usage is priced in credits. | [Datadog Bits AI](https://www.datadoghq.com/products/ai/), [Datadog pricing](https://www.datadoghq.com/pricing/?product=bits-ai-sre) |
| incident.io | Combines incident coordination with an investigation product that correlates telemetry, changes, and history. It can draft a fix as a pull request for review. Incident response uses seat-based plans, with Investigations sold as an add-on. | [incident.io AI SRE](https://incident.io/solution/ai-sre), [incident.io pricing](https://incident.io/pricing), [investigation plan details](https://incident.io/blog/what-is-a-software-reliability-platform) |
| Rootly | Offers incident response and on-call products plus a dedicated AI SRE product with evidence-backed hypotheses, human sign-off, and proposed fixes. Incident Response has a public per-seat price and AI SRE is quoted. | [Rootly AI SRE](https://rootly.com/ai-sre), [Rootly pricing](https://rootly.com/pricing) |
| PagerDuty Paige | Uses event data, runbooks, and logs to build an incident diagnosis and recommend remediation. Availability depends on the plan and AI access. | [Paige documentation](https://docs.pagerduty.com/ai-automation/advance/sre-agent), [PagerDuty pricing](https://www.pagerduty.com/pricing/incident-management/) |

InfraPilot's proposed entry point is a predictable workspace price and a self-serve incident drill that shows investigation, approval, recovery, and verification together. A deterministic investigation path makes replay possible with the same input, including when a model provider is unavailable. Sandbox adoption could produce valuable labeled practice cases and a set of approved recovery policies tailored to each team's dependencies. This is a prospective source of retention. Its value depends on integration quality, evidence accuracy, and whether teams repeat the exercises.

## Monetization and evidence

| Plan | Proposed monthly workspace price | Default services | Default monthly investigations | Proposed fit |
| --- | ---: | ---: | ---: | --- |
| Starter | $29 | 12 | 100 | One small team trying evidence-led incident response on its critical services. |
| Growth | $99 | 40 | 500 | Teams with more services, incidents, and engineers rotating on call. |
| Business | $299 | 150 | 2,500 | Teams with broader service coverage and higher investigation volume. |

Plan limits use registered services and investigations during the billing period. The business model assumes shared usage across a workspace improves response participation. The product should meter completed investigations, record provider cost when available, and show plan usage before a limit is reached. Stripe Checkout in test mode can demonstrate the purchase flow using simulated payments.

The ROI calculator uses customer estimates. Avoided downtime value equals monthly incidents × minutes saved ÷ 60 × estimated impact per hour. Engineer time value equals monthly incidents × response hours saved × affected responders × loaded hourly rate. Monthly net value is their sum minus the subscription cost. Estimate the two inputs separately and omit overlapping costs. At three incidents per month, ten minutes of downtime saved per incident and $200 per downtime hour imply $100 per month in avoided downtime, before labor or subscription cost. This figure is illustrative.

Key assumptions to validate with design partners include incident frequency, the effort required to connect telemetry, the ability to find comparable historical incidents, and willingness to pay for approval and audit features. Record setup time, time to first evidence-backed hypothesis, reviewer agreement, acceptance of the proposed price, and usage after the drill. Track cost per investigation across model calls, compute, storage, and support before projecting margin. Vendor descriptions demonstrate category competition. InfraPilot has no commercial outcomes to report in this blueprint.

## System architecture

The deployment design serves the static browser application and threaded Python HTTP API from one origin. Telemetry producers send bounded logs, metrics, traces, and deployment events. An ingest boundary authenticates the caller, resolves tenant context, validates and deduplicates events, then persists them. A periodic worker processes the persisted queue transactionally. SQLite supports local runs and PostgreSQL is the intended shared deployment store. An optional OpenAI-compatible provider receives numeric evidence features with local candidate IDs and returns a validated candidate ranking. Provider failure falls back to deterministic ranking.

```mermaid
flowchart LR
    UI[Browser workspace] --> API[Python application API]
    Customer[Customer telemetry producers] --> Intake[Authenticated ingestion]
    Demo[Workspace sandbox] --> Intake
    Intake --> DB[(Tenant data and work queue)]
    API --> DB
    DB --> Worker[Detection and investigation worker]
    Worker --> Evidence[Bounded evidence and dependency analysis]
    Evidence -.-> Model[Optional model provider]
    Evidence --> DB
    API --> Policy[Role and recovery policy checks]
    Policy --> Demo
    Demo --> Verify[Verification samples]
    Verify --> DB
```

The investigation scores timing, metric changes, dependency paths, and recent deployments. Each supported hypothesis cites evidence. A confidence score expresses relative support for a candidate and needs calibration before it can be interpreted as a probability. Insufficient evidence leads to a low-confidence or inconclusive result. Candidate recovery actions come from named application functions with server-defined inputs and targets.

```mermaid
stateDiagram-v2
    [*] --> Detected
    Detected --> Investigated
    Investigated --> AwaitingApproval
    AwaitingApproval --> Approved
    Approved --> Executed
    Executed --> Verified
    Verified --> Postmortem
    Executed --> RolledBack
    Verified --> RolledBack
```

Tenant isolation applies at the API and data lookup layers. The recovery boundary requires recorded approval before invoking a named sandbox operation. The audit design uses a SHA-256 chain to make edits detectable. Capture the pre-action state and record execution, verification, and rollback in the incident timeline. Attach the relevant time window, evidence, and outcome to the postmortem.

## Execution roadmap

1. **Working vertical slice.** Prove one workspace and one isolated fault can go from ingested telemetry to a deduplicated incident, diagnosis, approval, action, verification, and postmortem.
2. **Reliability and coverage.** Add six scenario classes, repeated message handling, tenant and role tests, and failure paths for recovery and rollback. Publish measured replay and load results with a reproducible command and a description of the test environment.
3. **Self-serve evaluation.** Polish onboarding, the topology, evidence views, authority boundaries, the audit trail, and transparent plan usage. Verify the deployed product with fresh state and rehearse the full demonstration.
4. **Commercial validation.** Run structured drills with design partners and ask them to connect a read-only source. Use observed setup friction, evidence quality, and purchasing decisions to prioritize integrations before expanding the product's recovery scope.

The benchmark targets are at least 90% top-ranked root-cause accuracy on held-out incidents, a 60% reduction in investigation time against a defined baseline, 100,000 processed telemetry events, audit coverage of all recovery transitions, and average provider cost below $0.10 where feasible. These are project targets. Synthetic evaluation supports repeatable comparisons on its own scenario distribution, while production validity requires incident traces and human response measurements from real teams.

## Competition submission

Round 1 is the venture blueprint and system architecture. Round 2 requires a publicly accessible repository, a live deployed application, and a three-minute recorded walkthrough. The organizer's published originality rule covers the official competition window. The listing describes the rounds' deliverables and does not separately state that implementation begins only in Round 2. The public listing directs participants to its Discord and LinkedIn for compliance updates. [Galuxium Nexus V3 rules and submission requirements](https://api.unstop.com/hackathons/galuxium-nexus-v3-the-global-ai-autonomous-systems-venture-saas-championship-galuxium-1800395)
