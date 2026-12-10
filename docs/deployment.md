# Running and deploying InfraPilot AI

## Local SQLite

Run from the repository root with Python 3.13. The server applies database migrations on startup and creates the SQLite file in `data/`. Use environment variables to override defaults from [.env.example](../.env.example). The Python server reads its process environment.

```sh
python -m infrapilot --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080` and start a demo workspace for an isolated incident exercise. `/healthz` reports service availability. `/metrics` is intended for local Prometheus scraping or for a configured authenticated scraper when hosted.

## Docker Compose with PostgreSQL

```sh
docker compose up --build --wait
docker compose ps
```

The browser and API share `http://127.0.0.1:8080`. PostgreSQL is on the Compose network and stores data in the `postgres_data` volume. `docker compose down` stops both services and retains the database volume. Compose interpolates `POSTGRES_PASSWORD` and `INFRAPILOT_LOCAL_PORT` from its process environment or `.env`. The default password is for local development. If you override it, use URL-safe characters because the same value is used in the PostgreSQL URI.

## Render and an external database

1. Provision a PostgreSQL database in an authorized account. Use a separate database and an application role that owns its schema and has permission to create tables, functions, and triggers during migration. Use the provider's TLS-enabled connection string and keep it in a secret manager.
2. Create a Render Blueprint from this repository and use `render.yaml`. Enter the PostgreSQL connection string when prompted for `DATABASE_URL`. The blueprint builds the Dockerfile, sets secure browser cookies, and configures `/healthz` as the health check.
3. Use the generated public HTTPS URL or an authorized custom domain. Render provides `RENDER_EXTERNAL_URL` for the generated origin. Set `INFRAPILOT_ORIGIN` to the public origin if users access a custom domain. Set `INFRAPILOT_METRICS_TOKEN` in the hosting secret manager for authenticated Prometheus scraping.
4. Run the deployment checks below and add the verified URL to the README.

Render Free is suitable for a demo. It idles after 15 minutes, has an ephemeral filesystem, and its separate free PostgreSQL offering expires after 30 days. Use an external PostgreSQL database when the demo has to retain state across web service restarts over a longer period. An account on Neon is one option for a free external database within its project limits. [Render free service limits](https://render.com/docs/free), [Render Blueprint reference](https://render.com/docs/blueprint-spec), [Neon Free plan](https://neon.com/blog/neon-free-plan-1-gb-per-project)

## Optional provider and billing setup

The default investigation path runs offline. To enable provider ranking for applicable investigations, set `INFRAPILOT_LLM_ENDPOINT`, `INFRAPILOT_LLM_API_KEY`, and `INFRAPILOT_LLM_MODEL` in the deployment secret manager. The API endpoint must accept OpenAI-compatible tool calls. Set the two `INFRAPILOT_LLM_*_PER_MILLION` variables to the model's configured USD rates for cost reporting.

Stripe checkout is optional and uses a test-mode secret key. Configure a test recurring price for each plan and the three `STRIPE_PRICE_*` variables. Configure the public `/api/billing/webhook` endpoint for `checkout.session.completed`, `customer.subscription.updated`, and `customer.subscription.deleted`. Enter the webhook signing secret as `STRIPE_WEBHOOK_SECRET`. Configure the public origin before exercising checkout. The billing screen offers test Checkout when the service has all required Stripe credentials.

In the Stripe test environment, configure the Customer Portal with subscription updates and cancellation enabled. Add the three test product prices to the portal's list of allowed options. After a signed successful checkout records the customer, the workspace billing screen can open the Stripe portal. Use the hosted test workflow to verify that subsequent update and cancellation webhooks update the workspace plan. Local automated tests exercise signed webhook handling with fixture events. [Stripe Customer Portal configuration](https://docs.stripe.com/customer-management/configure-portal)

## Verification and state retention

1. Request `/healthz` over the deployed HTTPS URL and open the landing page in a browser.
2. Start a demo workspace and inject a fault. Inspect the evidence, approve and execute the recommended sandbox action, and check health verification, the postmortem, and the audit timeline. Exercise rollback in a fresh demo run if you need to preserve the first run for recording.
3. To check persistence, create a trial account using a test mailbox, sign in, create an incident in that workspace, restart the app, and sign back in to confirm the same incident remains.
4. Exercise separate test workspaces and verify that a user without membership cannot read the other workspace's incident. If Stripe is configured, verify test checkout and confirm the authenticated workspace changes plan only after the signed webhook is processed.

The CI workflow builds and checks the container and runs the same HTTP suite against SQLite and a disposable PostgreSQL service. To run that suite against a local PostgreSQL instance, set `INFRAPILOT_TEST_DATABASE_URL` to a disposable database URL before running `python -m unittest discover -s tests -p test_http.py -v`. The suite creates test accounts and incident data in that database. Leave the variable unset to use an automatically cleaned temporary SQLite file.
