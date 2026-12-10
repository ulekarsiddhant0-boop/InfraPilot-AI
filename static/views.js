export const navigation = [
  ["overview", "Overview", "▤"],
  ["topology", "Services", "◇"],
  ["telemetry", "Telemetry", "⌁"],
  ["incidents", "Incidents", "⚑"],
  ["audit", "Audit trail", "◷"],
  ["analytics", "Analytics", "▥"],
  ["settings", "Settings", "⚙"],
];

export const routeNames = Object.fromEntries(navigation.map(([id, label]) => [id, label]));

const characters = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => characters[char]);
export const humanize = (value) => String(value ?? "").replace(/[_.-]/g, " ").replace(/^./, (first) => first.toUpperCase());
export const label = (value) => escape(humanize(value));
export const icon = (symbol) => `<span class="icon" aria-hidden="true">${symbol}</span>`;
export const href = (id) => `#/incidents/${encodeURIComponent(id)}`;

const integer = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const percentage = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 4 });
const clock = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" });
const formatNumber = (value) => integer.format(Number(value) || 0);
const duration = (value) => {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds < 0 || value == null) return "—";
  return seconds < 60 ? `${decimal.format(seconds)} sec` : `${decimal.format(seconds / 60)} min`;
};
export function stamp(value) {
  const date = new Date(value);
  return value && Number.isFinite(date.getTime()) ? clock.format(date) : "—";
}

const statuses = {
  awaiting_approval: ["Awaiting approval", "amber"],
  approved: ["Approved", "violet"],
  executing: ["Executing", "violet"],
  resolved: ["Resolved", "green"],
  rolled_back: ["Rolled back", "amber"],
  verification_failed: ["Verification failed", "red"],
  investigating: ["Investigating", "violet"],
  needs_review: ["Needs review", "amber"],
};

const planDefaults = [
  { id: "starter", name: "Starter", price: 29, services: 12, investigations: 100 },
  { id: "growth", name: "Growth", price: 99, services: 40, investigations: 500 },
  { id: "business", name: "Business", price: 299, services: 150, investigations: 2500 },
];

const scenarioDefaults = [
  ["database-exhaustion", "Database connection exhaustion", "Saturate the connection pool"],
  ["deployment-regression", "Deployment regression", "Release an unhealthy version"],
  ["dependency-timeout", "Dependency timeout", "Slow a downstream call"],
  ["resource-saturation", "Resource saturation", "Constrain a worker resource"],
  ["queue-backlog", "Queue backlog", "Let incoming work accumulate"],
  ["cascading-failure", "Cascading service failure", "Trace an upstream failure across services"],
].map(([id, name, description]) => ({ id, name, description }));

export const badge = (text, tone = "", dot = false) =>
  `<span class="pill ${tone}">${dot ? '<span class="dot"></span>' : ""}${escape(text)}</span>`;

function statusBadge(status) {
  const [name, tone] = statuses[status] ?? [humanize(status), ""];
  return badge(name, tone, true);
}

function severityBadge(value) {
  const severity = String(value ?? "").toUpperCase();
  const tone = ["CRITICAL", "P0", "SEV-0", "SEV-1"].includes(severity) ? "red" : ["HIGH", "P1", "SEV-2"].includes(severity) ? "amber" : "";
  return badge(severity || "Unclassified", tone);
}

export function button(text, action, { tone = "", data = "", symbol = "" } = {}) {
  return `<button type="button" class="button ${tone && `button-${tone}`}" data-action="${escape(action)}" ${data}>${symbol && icon(symbol)}${escape(text)}</button>`;
}

const link = (text, target, style = "") => `<a class="button ${style}" href="${target}">${escape(text)}</a>`;
const brand = (target = "#/") => `<a class="brand" href="${target}"><span class="brand-mark" aria-hidden="true"></span>InfraPilot AI</a>`;
const notice = '<div class="notice" data-message role="status" aria-live="polite"></div>';

function header(title, detail, action = "") {
  return `<div class="heading"><div><h1>${escape(title)}</h1><p>${escape(detail)}</p></div>${action}</div>`;
}

function panel(title, contents, { action = "", description = "", padded = true } = {}) {
  return `<section class="panel"><div class="panel-heading"><div><h2>${escape(title)}</h2>${description ? `<p class="muted small">${escape(description)}</p>` : ""}</div>${action}</div>${padded ? `<div class="panel-body">${contents}</div>` : contents}</section>`;
}

function blank(title, description = "", action = "") {
  return `<div class="blank"><h3>${escape(title)}</h3>${description ? `<p class="small">${escape(description)}</p>` : ""}${action}</div>`;
}

function table(title, columns, rows) {
  return `<div class="table-wrap"><table aria-label="${escape(title)}"><thead><tr>${columns.map((name) => `<th scope="col">${escape(name)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((row) => `<tr>${row.map((cell) => `<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

const stats = (cards) => `<div class="cards">${cards.map(([name, value, detail]) => `<div class="stat"><span>${escape(name)}</span><strong>${escape(value)}</strong><small>${escape(detail)}</small></div>`).join("")}</div>`;

function field(text, name, { type = "text", attributes = "", value = "", help = "" } = {}) {
  return `<label class="field"><span>${escape(text)}</span><input name="${escape(name)}" type="${type}" value="${escape(value)}" ${attributes}>${help ? `<small>${escape(help)}</small>` : ""}</label>`;
}

function select(text, name, values, selected) {
  return `<label class="field"><span>${escape(text)}</span><select name="${escape(name)}">${values.map(([key, title]) => `<option value="${escape(key)}" ${key === selected ? "selected" : ""}>${escape(title)}</option>`).join("")}</select></label>`;
}

const submit = (name, secondary = false) => `<button class="button ${secondary ? "button-secondary" : ""}" type="submit">${escape(name)}</button>`;

function publicHeader() {
  return `<header class="public-header">${brand()}<nav aria-label="Site">
    ${link("Pricing", "#pricing", "button-ghost")}
    ${link("Sign in", "#/login", "button-ghost")}
    ${link("Get started", "#/signup")}
  </nav></header>`;
}

function pricingCards(plans) {
  return `<div class="price-grid">${plans.map((plan) => `<article class="price-card"><h3>${escape(plan.name)}</h3><div><strong>$${escape(plan.price)}</strong> <span class="muted small">/ month</span></div>
    ${plan.services && plan.investigations ? `<p>${formatNumber(plan.services)} services · ${formatNumber(plan.investigations)} investigations</p>` : ""}
  </article>`).join("")}</div>`;
}

export function landing(plans) {
  const visiblePlans = plans?.length ? plans : planDefaults.map(({ id, name, price }) => ({ id, name, price }));
  return `<div class="public">${publicHeader()}
    <main id="main" tabindex="-1">
      <section class="public-hero">
        <div class="hero-copy">
          <div class="eyebrow">Incident operations for SaaS teams</div>
          <h1>Find the cause.<br><span class="accent">Approve the fix.</span></h1>
          <p>InfraPilot AI connects service telemetry, ranks probable causes, and brings evidence and recovery approvals into a single workspace.</p>
          <div class="hero-actions">${button("Open incident sandbox", "demo", {symbol: "↗"})}${link("Create workspace", "#/signup", "button-secondary")}<div class="notice error" data-message role="status"></div></div>
        </div>
        <div class="hero-art">
          <div class="art-head"><span class="mono">infra / incident workflow</span>${badge("Sandbox architecture", "violet")}</div>
          <ol class="art-workflow">
            <li>${icon("⌁")}<div><strong>Detect a change</strong><small>Metrics, logs and distributed traces</small></div></li>
            <li>${icon("◇")}<div><strong>Trace the cause</strong><small>Deployment signals and service dependencies</small></div></li>
            <li>${icon("◆")}<div><strong>Approve a recovery</strong><small>Explicit approval and a restricted action catalog</small></div></li>
            <li>${icon("✓")}<div><strong>Verify restoration</strong><small>Fresh health evidence and a recorded outcome</small></div></li>
          </ol>
        </div>
      </section>
      <div class="public-band"><section class="public-section">
        <h2>From first alert to postmortem</h2>
        <div class="value-grid">
          <article class="value-card">${icon("⌁")}<h3>Evidence you can follow</h3><p>Explore the metrics, log entries and traces behind each ranked cause.</p></article>
          <article class="value-card">${icon("◇")}<h3>Recovery your team controls</h3><p>Authorize a predefined sandbox action, verify its effect, and inspect its audit trail.</p></article>
          <article class="value-card">${icon("▥")}<h3>Costs you can account for</h3><p>Track investigation usage and estimate the value of shorter incidents with your own numbers.</p></article>
        </div>
      </section></div>
      <section id="pricing" class="public-section">
        <h2>Plans</h2>${pricingCards(visiblePlans)}
      </section>
    </main>
    <footer class="public-footer"><div>${brand()}<span class="small">Evidence-driven incident response</span></div></footer>
  </div>`;
}

export function authentication(mode) {
  const signup = mode === "signup";
  return `<div class="public">${publicHeader()}<main id="main" class="auth-main" tabindex="-1">
    <section class="auth-card">
      <div class="eyebrow">InfraPilot AI</div>
      <h1>${signup ? "Create your workspace" : "Sign in"}</h1>
      <p class="muted small">${signup ? "Set up a private workspace for your operations team." : "Open your service inventory and incident history."}</p>
      <form data-form="${mode}" class="stack">
        ${signup ? field("Workspace name", "workspace", { attributes: 'required maxlength="70" autocomplete="organization"' }) : ""}
        ${field("Email", "email", { type: "email", attributes: 'required autocomplete="email" maxlength="254"' })}
        ${field("Password", "password", { type: "password", attributes: signup ? 'required minlength="12" maxlength="128" autocomplete="new-password"' : 'required autocomplete="current-password"', help: signup ? "Use at least 12 characters." : "" })}
        ${notice}${submit(signup ? "Create workspace" : "Sign in")}
      </form>
      <div class="toolbar">${link(signup ? "Sign in instead" : "Create workspace", signup ? "#/login" : "#/signup", "button-ghost")}
        ${button("Open sandbox", "demo", { tone: "ghost" })}</div>
    </section>
  </main></div>`;
}

export function workspace(session, route, content) {
  const { user, workspace: current } = session;
  const selected = routeNames[route] ?? routeNames.overview;
  const tenantName = current?.name ?? "Workspace";
  const account = user.email?.endsWith("@sandbox.invalid") ? "Sandbox session" : user.email;
  return `<div class="workspace">
    <aside class="sidebar">
      ${brand("#/overview")}
      <div class="tenant"><div aria-hidden="true" class="tenant-avatar">${escape(tenantName.slice(0, 2).toUpperCase())}</div><div class="tenant-name">${escape(tenantName)}</div></div>
      <nav class="navigation" aria-label="Workspace">${navigation.map(([id, title, glyph]) => `<a href="#/${id}" ${id === route ? 'aria-current="page"' : ""}>${icon(glyph)}${escape(title)}</a>`).join("")}</nav>
      <div class="sidebar-foot">
        <div class="identity mono muted">${escape(account)}</div>
        ${button("Sign out", "logout", { tone: "ghost", symbol: "↪" })}
      </div>
    </aside>
    <div class="workspace-area">
      <header class="topbar">
        <div class="crumb">Workspace <span aria-hidden="true">/</span> <strong>${escape(selected)}</strong></div>
        <div class="topbar-actions">${button("Refresh", "refresh", { tone: "ghost", symbol: "↻" })}${canOperate(session) ? button("Run simulator", "simulator", { symbol: "▶" }) : ""}</div>
      </header>
      <main id="main" class="workspace-main" tabindex="-1">${notice}${content}</main>
    </div>
  </div>`;
}

export function canOperate(session) {
  return ["owner", "admin", "approver"].includes(session.workspace?.role);
}

function canManage(session) {
  return ["owner", "admin"].includes(session.workspace?.role);
}

const isOpen = (incident) => !["resolved", "rolled_back"].includes(incident.status);
const incidentRows = (incidents) => incidents.map((incident) => [
  `<a href="${href(incident.id)}">${escape(incident.title)}</a>`,
  severityBadge(incident.severity),
  statusBadge(incident.status),
  label(incident.source),
  `<span class="nowrap muted">${stamp(incident.updated_at ?? incident.created_at)}</span>`,
]);

function incidentTable(incidents) {
  return table("Incidents", ["Incident", "Severity", "Status", "Source", "Updated"], incidentRows(incidents));
}

function chart(events) {
  const points = events.filter((event) => event.kind === "metric" && Number.isFinite(event.value));
  if (!points.length) return blank("Waiting for metrics", "Run a sandbox scenario or send metrics to this workspace.");
  const latest = [...points].sort((left, right) => right.ts - left.ts)[0];
  const series = points.filter((event) => event.name === latest.name && event.service === latest.service)
    .sort((left, right) => left.ts - right.ts).slice(-28);
  const values = series.map(({ value }) => value);
  return `<div class="stack">
    <div class="data-pair"><span class="mono">${escape(latest.service)} / ${escape(latest.name)}</span><strong>${escape(decimal.format(latest.value))}</strong></div>
    <div class="chart"><canvas role="img" aria-label="${escape(latest.name)} recent values: ${escape(values.join(", "))}" data-chart="${escape(JSON.stringify(values))}"></canvas></div>
    <div class="data-pair small muted"><span>${stamp(series[0].ts)}</span><span>${stamp(latest.ts)}</span></div>
  </div>`;
}

export function overview(data, session) {
  const { incidents = [], events = [], services = [], sandbox = {} } = data;
  const active = incidents.filter(isOpen);
  const activeScenario = data.scenarios?.find((scenario) => scenario.id === sandbox.active);
  const overviewStatus = activeScenario ? badge(activeScenario.name, "amber", true) : badge("Sandbox ready", "green", true);
  return `${header("Infrastructure overview", "Service health, recent telemetry, and active investigations.", overviewStatus)}
    ${stats([
      ["Registered services", formatNumber(services.length), "Services in this workspace"],
      ["Open incidents", formatNumber(active.length), "Investigating, awaiting action, or under review"],
      ["Events received", formatNumber(data.usage?.events), "Usage recorded for the current period"],
    ])}
    <div class="layout">
      <div class="layout layout-split">
        ${panel("Latest metric", chart(events), { action: link("Explore telemetry", "#/telemetry", "button-ghost") })}
        ${panel("Service registry", services.length ? `<div class="stack">${services.slice(0, 6).map((service) => `<div class="data-pair"><strong class="small">${escape(service.name)}</strong>${badge(humanize(service.status ?? "registered"), service.status === "healthy" ? "green" : "")}</div>`).join("")}</div>`
          : blank("No services yet", "Register a service or open an isolated workspace."), { action: link("View services", "#/topology", "button-ghost") })}
      </div>
      ${panel("Recent incidents", incidents.length ? incidentTable(incidents.slice(0, 8)) : blank("No incidents yet", "Run a sandbox scenario or wait for new telemetry.", canOperate(session) ? button("Choose a scenario", "simulator", { tone: "secondary" }) : ""), { padded: false, action: link("View incidents", "#/incidents", "button-ghost") })}
    </div>`;
}

function serviceNode(service, selected) {
  return `<button type="button" data-action="service" data-id="${escape(service.id)}" aria-pressed="${service.id === selected}">
    <strong><span class="dot" aria-hidden="true"></span>${escape(service.name)}</strong>
    <span class="small muted mono">${escape(service.id)}</span></button>`;
}

export function topology(data, session, selectedId) {
  const { services = [], edges = [] } = data;
  const selected = services.find((service) => service.id === selectedId) ?? services[0];
  const serviceName = (id) => services.find((service) => service.id === id)?.name ?? id;
  const callers = selected ? edges.filter(({ target }) => target === selected.id).map(({ source }) => serviceName(source)) : [];
  const dependencies = selected ? edges.filter(({ source }) => source === selected.id).map(({ target }) => serviceName(target)) : [];
  const options = services.map(({ id, name }) => [id, name]);
  return `${header("Service topology", "Register services and inspect the calls between them.")}
    <div class="layout layout-split">
      ${panel("Workspace topology", selected ? `
        <div class="topology">${services.map((service) => serviceNode(service, selected.id)).join("")}</div>
        <section class="topology-detail stack" aria-label="Selected service">
          <div class="data-pair"><h3>${escape(selected.name)}</h3>${badge(humanize(selected.environment ?? "registered"))}</div>
          ${selected.description ? `<p class="small muted">${escape(selected.description)}</p>` : ""}
          <div class="topology-map">
            ${callers.length ? `<div class="map-row">${badge(callers.join(", "))}</div><div class="map-connector" aria-label="calls">↓</div>` : ""}
            <div class="map-row">${badge(selected.name, "violet")}</div>
            ${dependencies.length ? `<div class="map-connector" aria-label="calls">↓</div><div class="map-row">${badge(dependencies.join(", "))}</div>` : ""}
            ${!callers.length && !dependencies.length ? '<p class="muted small map-empty">No dependency routes recorded.</p>' : ""}
          </div>
        </section>` : blank("No registered services", "Register a service to open the topology."))}
      <div class="layout">
        ${canManage(session) ? panel("Register service", `<form class="stack" data-form="service">${field("Service ID", "id", { attributes: 'required pattern="[a-z][a-z0-9]*(?:-[a-z0-9]+)*" maxlength="48"', help: "Start with a lowercase letter. Use letters, numbers and single hyphens." })}
          ${field("Display name", "name", { attributes: 'required maxlength="60"' })}${field("Description", "description", { attributes: 'maxlength="240"' })}${notice}<div>${submit("Register service")}</div></form>`) : ""}
        ${canManage(session) && services.length > 1 ? panel("Add dependency", `<form class="stack" data-form="edge">
          ${select("Caller", "source", options, options[0][0])}${select("Dependency", "target", options, options[1][0])}
          ${notice}<div>${submit("Add dependency")}</div></form>`) : ""}
      </div>
    </div>`;
}

function eventValue(event) {
  if (event.value != null) return decimal.format(event.value);
  if (event.message) return event.message;
  if (event.parent_service) return `Parent ${event.parent_service}`;
  return "—";
}

export function telemetry(data, events, filters, live) {
  const kindOptions = [["", "All signals"], ["metric", "Metrics"], ["log", "Logs"], ["trace", "Traces"], ["deploy", "Deployments"]];
  const serviceOptions = [["", "All services"], ...(data.services ?? []).map(({ id, name }) => [id, name])];
  return `${header("Telemetry explorer", "Inspect recent metrics, structured logs, and distributed traces.")}
    <div class="layout">
      ${panel("Search telemetry", `<form class="filter-bar" data-form="filters">${select("Signal", "kind", kindOptions, filters.kind)}
        ${select("Service", "service", serviceOptions, filters.service)}${submit("Apply filters", true)}
        ${button(live ? "Pause live updates" : "Start live updates", "live", { tone: "ghost", data: `aria-pressed="${live}"` })}
      </form>`)}
      <section class="panel" data-live-events>${telemetryResults(events, live)}</section>
    </div>`;
}

export function telemetryResults(events, live) {
  return `<div class="panel-heading"><div><h2>Recent events</h2><p class="muted small" data-live-description>${live ? "Live updates every five seconds while this tab is visible." : "Live updates paused."}</p></div></div>
    ${events.length ? table("Telemetry events", ["Time", "Service", "Signal", "Source", "Name", "Value or message", "Trace ID"], events.map((event) => [
      `<span class="nowrap muted">${stamp(event.ts)}</span>`, `<span class="mono">${escape(event.service)}</span>`,
      badge(humanize(event.kind)), badge(event.simulated ? "Sandbox" : "Observed", event.simulated ? "violet" : ""),
      `<span class="mono">${escape(event.name)}</span>`, escape(eventValue(event)),
      `<span class="mono muted">${escape(event.trace_id ?? "")}</span>`,
    ])) : blank("No matching events", "Select a wider filter, run a sandbox scenario, or send telemetry.")}`;
}

export function incidents(data, session) {
  const rows = data.incidents ?? [];
  return `${header("Incident command center", "Review detections, follow evidence, and coordinate recovery.")}
    ${panel("Incidents", rows.length ? incidentTable(rows) : blank("No incidents", "New incidents appear when a monitored service behaves unexpectedly.", canOperate(session) ? button("Run simulator", "simulator", { tone: "secondary" }) : ""), {
      padded: false, description: `${formatNumber(rows.filter(isOpen).length)} open · ${formatNumber(rows.length)} recent`,
    })}`;
}

function rankCauses(causes, evidence) {
  if (!causes.length) return blank("Causes are unavailable", "Refresh to check for new investigation evidence.");
  const eventIndex = new Map(evidence.map(({ id }, index) => [String(id), index + 1]));
  return `<ol class="ranking">${causes.map((cause) => {
    const confidence = Math.round(Math.min(1, Math.max(0, Number(cause.confidence) || 0)) * 100);
    const refs = (cause.evidence ?? []).map((id) => eventIndex.get(String(id))).filter(Boolean);
    return `<li><div class="data-pair"><strong>${escape(cause.service)}</strong>${badge(`${confidence}% confidence`, "violet")}</div>
      <progress max="100" value="${confidence}" aria-label="Confidence in ${escape(cause.service)}"></progress>
      <p class="small muted">${escape(cause.reason)}</p>
      ${refs.length ? `<p class="small">Evidence ${refs.map((index) => `<button type="button" class="text-button" data-action="evidence" data-id="${index}">#${index}</button>`).join(" ")}</p>` : ""}</li>`;
  }).join("")}</ol>`;
}

function evidenceList(events) {
  if (!events.length) return blank("No evidence yet", "Investigation signals will appear here.");
  return `<ol class="evidence-list">${events.map((event, index) => `<li id="evidence-${index + 1}" tabindex="-1">
    <div class="data-pair"><strong class="mono">#${index + 1} ${escape(event.service)} / ${escape(event.name)}</strong>${badge(humanize(event.kind))}</div>
    <p class="small">${escape(eventValue(event))}</p>
    <span class="small muted">${stamp(event.ts)}${event.trace_id ? ` · Trace ${escape(event.trace_id)}` : ""}</span>
  </li>`).join("")}</ol>`;
}

function recovery(incident, session, overviewData) {
  const recommendation = incident.recommendation;
  if (!recommendation) return blank("No recovery recommendation", "Review the evidence and update the team as more signals arrive.");
  const operand = [recommendation.action, recommendation.service].filter(Boolean).join(" · ");
  const state = {
    awaiting_approval: ["Approve recovery", "approve", ""],
    approved: ["Execute approved recovery", "execute", ""],
  }[incident.status];
  const latestSandbox = overviewData.incidents?.find(({ source }) => source === "sandbox");
  const rollbackAvailable = incident.rollback_available ?? (!overviewData.sandbox?.active && latestSandbox?.id === incident.id);
  const sandboxAction = state ?? (incident.status === "resolved" && rollbackAvailable ? ["Rollback recovery", "rollback", "danger"] : null);
  const observedAction = incident.status === "needs_review" ? ["Close incident", "close", "secondary"] : null;
  const choice = incident.source === "sandbox" ? sandboxAction : observedAction;
  const action = choice && canOperate(session)
    ? button(choice[0], "recovery", { tone: choice[2], data: `data-operation="${choice[1]}"` }) : "";
  const verification = incident.verification;
  const checks = verification?.checks ?? [];
  return `<div class="stack">
    <div class="data-pair"><strong>${label(recommendation.action || "Review with service owner")}</strong>${badge(humanize(recommendation.service), "violet")}</div>
    <p class="small muted">${escape(recommendation.description ?? operand)}</p>
    ${incident.status === "rolled_back" ? '<div class="notice">Recovery is no longer active. See the timeline for the rollback or reset.</div>' :
    verification ? `<div class="notice ${verification.healthy ? "success" : "error"}"><strong>${verification.healthy ? "Health verified" : "Health check did not pass"}</strong><p class="small">${escape(verification.summary)}</p></div>` : ""}
    ${checks.length && incident.status !== "rolled_back" ? `<details class="verification-detail small"><summary>Service health checks</summary>
      ${table("Service health checks", ["Service", "Samples", "Peak errors", "Peak latency", "Result"], checks.map((check) => [
        escape(check.service), formatNumber(check.samples), check.error_rate == null ? "—" : percentage.format(check.error_rate),
        check.latency_ms == null ? "—" : `${decimal.format(check.latency_ms)} ms`, badge(check.passed ? "Pass" : "Fail", check.passed ? "green" : "red"),
      ]))}</details>` : ""}
    ${action ? `<div>${action}</div>` : ""}
  </div>`;
}

function timeline(entries) {
  if (!entries.length) return blank("No timeline entries");
  return `<ol class="timeline">${entries.map((entry) => `<li><span class="dot" aria-hidden="true"></span><div>
    <div class="data-pair"><strong class="small">${label(entry.action)}</strong><time class="small muted">${stamp(entry.at)}</time></div>
    <p class="small">${escape(eventDetail(entry.detail))}</p><p class="mono muted">${escape(entry.actor)}</p>
  </div></li>`).join("")}</ol>`;
}

function eventDetail(detail) {
  return detail && typeof detail === "object" ? JSON.stringify(detail) : detail ?? "";
}

function postmortem(report) {
  if (!report) return blank("Postmortem pending", "The report is generated after the recovery passes verification.");
  const followUp = Array.isArray(report.follow_up) ? report.follow_up.join("\n") : report.follow_up;
  return `<div class="stack"><p class="postmortem">${escape(report.summary)}</p>
    <p class="postmortem small"><strong>Impact</strong> ${escape(report.impact)}</p>
    <div class="data-pair small"><span>Recorded downtime</span><strong>${duration(report.downtime_seconds)}</strong></div>
    <div class="data-pair small"><span>Estimated time saved</span><strong>${duration(report.estimated_saved_seconds)}</strong></div>
    ${followUp ? `<p class="postmortem small"><strong>Follow-up work</strong>\n${escape(followUp)}</p>` : ""}
  </div>`;
}

export function incidentDetail(incident, session, overviewData) {
  const events = incident.evidence ?? [];
  const comments = (incident.comments ?? []).map((entry) => `<li><div class="data-pair"><strong class="small">${escape(entry.author)}</strong>
    <time class="small muted">${stamp(entry.at)}</time></div><p class="postmortem small">${escape(entry.body)}</p></li>`).join("");
  return `<div class="toolbar"><a class="button button-ghost" href="#/incidents">← All incidents</a></div>
    ${header(incident.title, `Opened ${stamp(incident.created_at)} · ${humanize(incident.source)}`,
      `<div class="toolbar">${severityBadge(incident.severity)}${statusBadge(incident.status)}</div>`)}
    <div class="layout">
      <div class="layout layout-split">
        ${panel("Ranked causes", rankCauses(incident.causes ?? [], events), { description: incident.method ? `${humanize(incident.method)} investigation · ${usd.format(incident.cost_usd ?? 0)} model spend · Evidence-based estimates` : "" })}
        ${panel("Controlled recovery", recovery(incident, session, overviewData))}
      </div><div class="layout layout-split">
        ${panel("Supporting evidence", evidenceList(events))}
        ${panel("Investigation timeline", timeline(incident.timeline ?? []))}
      </div><div class="layout layout-split">
        ${panel("Postmortem", postmortem(incident.postmortem))}
        ${panel("Team comments", `<div class="stack">${comments ? `<ul class="evidence-list">${comments}</ul>` : '<p class="muted small">No comments yet.</p>'}
          <form class="stack" data-form="comment"><label class="field">Add an incident note<textarea name="body" required maxlength="1000" rows="3"></textarea></label>
          ${notice}<div>${submit("Post comment")}</div></form></div>`)}
      </div>
    </div>`;
}

export function audit(entries, verified) {
  return `${header("Audit trail", "Inspect recorded workspace and recovery events.", badge(verified ? "Audit chain verified" : "Audit chain verification failed", verified ? "green" : "red", true))}
    ${panel("Audit entries", entries.length ? table("Audit entries", ["Recorded", "Action", "Actor", "Incident", "Details", "Hash"], entries.map((entry) => [
      `<span class="nowrap muted">${stamp(entry.at)}</span>`,
      label(entry.action), escape(entry.actor),
      entry.incident_id ? `<a href="${href(entry.incident_id)}">Open</a>` : "—",
      `<span class="audit-detail">${escape(eventDetail(entry.detail))}</span>`,
      `<code class="mono" title="${escape(entry.hash)}">${escape(entry.hash?.slice(0, 12) ?? "")}</code>`,
    ])) : blank("No audit entries", "Audited actions will appear here."), { padded: false })}`;
}

export function analytics(overviewData, details, settingsData, session) {
  const usage = settingsData.usage ?? overviewData.usage ?? {};
  const finished = details.map(({ postmortem: report }) => report).filter(Boolean);
  const estimatedReports = finished.filter((report) => Number.isFinite(report.estimated_saved_seconds));
  const estimate = estimatedReports.reduce((total, report) => total + report.estimated_saved_seconds, 0);
  const investigations = Number(usage.investigations) || 0;
  const modelSpend = Number(usage.cost_usd) || 0;
  const otherPlans = (settingsData.plans ?? planDefaults).filter((plan) => plan.id !== settingsData.workspace?.plan);
  const planOptions = otherPlans.map((plan) => [plan.id, `${plan.name} · $${plan.price}/month`]);
  const canCheckout = settingsData.billing_enabled && canManage(session) && !session.user.email.endsWith("@sandbox.invalid");
  return `${header("Usage and analytics", "Review recorded usage and estimate the cost of downtime.")}
    ${stats([
      ["Investigations", formatNumber(investigations), "Current usage period"],
      ["Model cost per investigation", investigations ? usd.format(modelSpend / investigations) : "—", `${usd.format(modelSpend)} total recorded model spend`],
      ["Estimated time saved", estimatedReports.length ? duration(estimate) : "—", estimatedReports.length ? `Across ${formatNumber(estimatedReports.length)} recent verified recoveries` : "Requires a measured comparison baseline"],
    ])}
    <div class="layout layout-split">
      ${panel("Monthly ROI estimate", `<form class="field-grid" data-form="roi">
        ${field("Incidents per month", "incidents", { type: "number", value: 4, attributes: 'required min="0" max="10000" step="1"' })}
        ${field("Minutes saved per incident", "minutes", { type: "number", value: 20, attributes: 'required min="0" max="1440" step="any"' })}
        ${field("Downtime cost per hour (USD)", "hourly", { type: "number", value: 250, attributes: 'required min="0" max="10000000" step="any"' })}
        ${field("Subscription per month (USD)", "subscription", { type: "number", value: 29, attributes: 'required min="0" max="10000000" step="any"' })}
        <div class="full form-actions">${submit("Calculate estimate", true)}</div>
        <p class="notice full" role="status" data-roi></p>
        <p class="small muted full">Savings multiply incidents by time saved and hourly downtime cost. Net value subtracts the monthly subscription. Inputs are estimates.</p>
      </form>`)}
      ${panel("Subscription", `<div class="stack"><div class="data-pair"><span>Current plan</span>${badge(humanize(settingsData.workspace?.plan ?? "starter"), "violet")}</div>
        ${(settingsData.plans ?? []).map((plan) => `<div class="small data-pair"><strong>${escape(plan.name)} · $${escape(plan.price)}/mo</strong><span class="muted">${formatNumber(plan.services)} services · ${formatNumber(plan.investigations)} investigations</span></div>`).join("")}
        ${canCheckout ? `<form class="stack" data-form="billing">${select("Change plan in test checkout", "plan", planOptions, planOptions[0]?.[0])}
          ${notice}<div>${submit("Open test checkout")}</div></form>` : ""}
        ${settingsData.billing_portal ? `<form class="stack" data-form="billing-portal">${notice}<div>${submit("Manage test subscription", true)}</div></form>` : ""}
        ${!canCheckout && !settingsData.billing_portal ? '<p class="small muted">Test checkout is unavailable for this workspace.</p>' : ""}
      </div>`)}
    </div>`;
}

export function settings(data, session) {
  const workspaces = session.workspaces ?? [];
  const role = session.workspace?.role;
  const roles = [["viewer", "Viewer"], ["approver", "Approver"]];
  if (role === "owner") roles.push(["admin", "Admin"]);
  const members = data.members ?? [];
  const notifications = data.notifications ?? [];
  return `${header("Workspace settings", "Manage team access, ingestion credentials, and incident notices.")}
    <div class="layout">
      <div class="layout layout-split">
        ${panel("Workspace", `<div class="stack"><div class="data-pair"><strong>${escape(data.workspace?.name)}</strong>${badge(humanize(role), "violet")}</div>
          ${workspaces.length > 1 ? `<form class="stack" data-form="workspace">${select("Active workspace", "workspace_id", workspaces.map(({ id, name }) => [id, name]), session.workspace.id)}${notice}<div>${submit("Switch workspace", true)}</div></form>` : ""}
          ${canManage(session) ? `<form class="stack" data-form="rename">${field("Workspace name", "name", { attributes: 'required maxlength="70"', value: data.workspace?.name })}
            ${notice}<div>${submit("Save workspace name", true)}</div></form>` : ""}
        </div>`)}
        ${panel("Ingestion credentials", `<div class="stack"><p class="small muted">Use the workspace key to send telemetry from your collector. Copy a new key before leaving this page.</p>
          ${canManage(session) ? `<div>${button("Rotate ingestion key", "key", { tone: "secondary" })}</div>
            <div data-key></div>` : ""}
        </div>`)}
      </div>
      <div class="layout layout-split">
        ${panel("Team members", `<div class="stack">
          ${members.length ? members.map((member) => `<div class="data-pair"><span class="small member-email">${escape(member.email.endsWith("@sandbox.invalid") ? "Sandbox session" : member.email)}</span>${badge(humanize(member.role))}</div>`).join("") : '<p class="muted small">No workspace members are listed.</p>'}
          ${canManage(session) ? `<form class="stack" data-form="member">
            ${field("Existing InfraPilot account email", "email", { type: "email", attributes: 'required maxlength="254"' })}
            ${select("Role", "role", roles, "viewer")}
            ${notice}<div>${submit("Add member", true)}</div></form>` : ""}
        </div>`)}
        ${panel("Incident notifications", notifications.length ? `<ol class="timeline">${notifications.map((item) => `<li><span class="dot" aria-hidden="true"></span>
          <div>${item.incident_id ? `<a href="${href(item.incident_id)}">${escape(item.title)}</a>` : escape(item.title)}<div class="small muted">${stamp(item.at)}</div></div></li>`).join("")}</ol>` : blank("No notifications"))}
      </div>
    </div>`;
}

export function dialog(title, contents) {
  return `<dialog aria-labelledby="dialog-heading">
    <div class="dialog-title"><h2 id="dialog-heading">${escape(title)}</h2>${button("Close", "close-dialog", { tone: "ghost" })}</div>
    <div class="dialog-body stack">${contents}</div>
  </dialog>`;
}

export function simulator(data) {
  const scenarios = data.scenarios?.length ? data.scenarios : scenarioDefaults;
  if (data.sandbox?.active) {
    return dialog("Incident simulator", `<p class="small muted">A sandbox scenario is active. Finish its recovery or reset the sandbox before starting a new scenario.</p><div class="form-actions">
      ${link("Open incidents", "#/incidents", "")}${button("Reset sandbox", "reset", { tone: "secondary" })}</div>`);
  }
  return dialog("Incident simulator", `
    <p class="small muted">Choose a scenario to change the state of isolated demo services and generate investigation evidence.</p>
    <div class="scenario-grid" aria-label="Simulator scenarios">
      ${scenarios.map(({ id, name, description }) => `<button type="button" class="scenario" aria-pressed="false" data-action="scenario" data-id="${escape(id)}">
        <strong>${escape(name)}</strong><small>${escape(description)}</small></button>`).join("")}
    </div>
    <form class="stack" data-form="scenario"><input type="hidden" name="scenario">${notice}
      <div class="form-actions"><button class="button" type="submit" disabled>Inject scenario</button></div>
    </form>`);
}

const operations = {
  approve: ["Approve recovery", "Record approval for this specific sandbox recovery action."],
  execute: ["Execute recovery", "Apply the approved action to the sandbox and check whether health returns."],
  rollback: ["Rollback recovery", "Reverse the recovery action in the sandbox. This can restore the earlier failure state."],
  close: ["Close incident", "Mark the observed incident as reviewed and close it."],
};

export function recoveryDialog(operation) {
  const [title, detail] = operations[operation];
  return dialog(title, `<p class="small muted">${detail}</p>
    <form class="stack" data-form="recovery"><input type="hidden" name="operation" value="${operation}">
      ${notice}<div class="form-actions">${submit(title)}${button("Cancel", "close-dialog", { tone: "ghost" })}</div>
    </form>`);
}

export function resetDialog() {
  return dialog("Reset sandbox", `<p class="small muted">Restore the baseline service state and revoke pending sandbox approvals. The audit trail remains available.</p>
    <form class="stack" data-form="reset">${notice}<div class="form-actions">${submit("Reset sandbox")}${button("Cancel", "close-dialog", { tone: "ghost" })}</div></form>`);
}

export function keyDialog() {
  return dialog("Rotate ingestion key", `<p class="small muted">Rotating the key revokes the current credential. Update any collectors using that key after you copy the replacement.</p>
    <form class="stack" data-form="key">${notice}<div class="form-actions">${submit("Rotate key")}${button("Cancel", "close-dialog", { tone: "ghost" })}</div></form>`);
}

export function errorView(message) {
  return `<div class="panel">${blank("Couldn’t load this view", message, button("Try again", "refresh", { tone: "secondary" }))}</div>`;
}

export function loading() {
  return '<div class="notice" aria-busy="true" role="status">Loading workspace…</div>';
}
