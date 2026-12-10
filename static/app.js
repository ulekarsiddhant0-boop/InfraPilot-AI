import * as view from "./views.js";

const application = document.querySelector("#application");
const announcements = document.querySelector("#announcements");
document.querySelector(".skip-link").addEventListener("click", (event) => {
  event.preventDefault();
  application.querySelector("main")?.focus();
});
const state = {
  session: { user: null },
  route: "home",
  incidentId: "",
  overview: {},
  selectedService: "",
  filters: { kind: "", service: "" },
  live: true,
};
let pageRequest = 0;
let liveRequest = false;
let toastTimer;
let changingRoute = false;

class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method: options.method ?? "GET",
      headers: options.data === undefined ? {} : { "Content-Type": "application/json" },
      body: options.data === undefined ? undefined : JSON.stringify(options.data),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError("The server is unreachable. Check your connection and try again.", 0);
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload === null) {
    throw new ApiError(payload?.error ?? `The request could not be completed (HTTP ${response.status}).`, response.status);
  }
  return payload;
}

const post = (path, data = {}) => api(path, { method: "POST", data });
const patch = (path, data) => api(path, { method: "PATCH", data });
const incidentPath = (id = state.incidentId) => `/incidents/${encodeURIComponent(id)}`;

function announce(text) {
  announcements.textContent = text;
}

function toast(text) {
  clearTimeout(toastTimer);
  document.querySelector(".toast")?.remove();
  const item = document.createElement("div");
  item.className = "toast";
  item.textContent = text;
  document.body.append(item);
  announce(text);
  toastTimer = setTimeout(() => item.remove(), 6300);
}

function message(container, text, tone = "error") {
  const target = container?.querySelector("[data-message]") ?? application.querySelector("main [data-message]");
  if (target) {
    target.className = `notice ${tone}`;
    target.textContent = text;
  } else if (text) {
    toast(text);
  }
}

function readRoute() {
  if (location.hash === "#billing") return { route: "analytics", id: "" };
  if (!location.hash.startsWith("#/")) return { route: "home", id: "" };
  const [, route, id] = location.hash.split("/");
  return { route: route || "home", id: id ?? "" };
}

function navigate(hash, replace = false) {
  if (replace) history.replaceState(null, "", hash);
  if (replace || location.hash === hash) return renderPage({ focus: true });
  location.hash = hash;
}

function resetLocalState() {
  state.overview = {};
  state.filters = { kind: "", service: "" };
  state.selectedService = "";
}

function renderWorkspace(content) {
  application.innerHTML = view.workspace(state.session, state.route, content);
  chartRender();
}

function telemetryQuery() {
  const search = new URLSearchParams({ limit: "100" });
  for (const [field, value] of Object.entries(state.filters)) {
    if (value) search.set(field, value);
  }
  return `/events?${search}`;
}

async function renderPage({ focus = false } = {}) {
  const request = ++pageRequest;
  const locationState = readRoute();
  if (!state.session.user) {
    changingRoute = false;
    const route = locationState.route;
    document.title = route === "home" ? "InfraPilot AI – Incident operations" : "InfraPilot AI – Workspace access";
    if (route === "home") {
      application.innerHTML = view.landing();
      if (location.hash === "#pricing") document.querySelector("#pricing")?.scrollIntoView();
    } else {
      application.innerHTML = view.authentication(route === "signup" ? "signup" : "login");
    }
    if (focus && location.hash !== "#pricing") application.querySelector("main")?.focus();
    return;
  }

  const route = Object.hasOwn(view.routeNames, locationState.route) ? locationState.route : "overview";
  changingRoute = true;
  state.route = route;
  try {
    state.incidentId = decodeURIComponent(locationState.id);
  } catch {
    state.incidentId = "";
  }
  const id = state.incidentId;
  document.title = `${view.routeNames[route]} · InfraPilot AI`;
  renderWorkspace(view.loading());

  try {
    const tasks = [api("/overview")];
    if (route === "telemetry") tasks.push(api(telemetryQuery()));
    if (route === "incidents" && id) tasks.push(api(incidentPath(id)));
    if (route === "audit") tasks.push(api("/audit"));
    if (route === "settings" || route === "analytics") tasks.push(api("/settings"));
    const [overview, extra] = await Promise.all(tasks);
    if (request !== pageRequest) return;
    state.overview = overview;

    let content;
    switch (route) {
      case "topology":
        content = view.topology(overview, state.session, state.selectedService);
        break;
      case "telemetry":
        content = view.telemetry(overview, extra.events ?? [], state.filters, state.live);
        break;
      case "incidents":
        content = id ? view.incidentDetail(extra, state.session, overview) : view.incidents(overview, state.session);
        break;
      case "audit":
        content = view.audit(extra.entries ?? [], extra.verified);
        break;
      case "analytics": {
        const history = (overview.incidents ?? []).filter(({ status }) => status === "resolved").slice(0, 12);
        const reports = await Promise.allSettled(history.map(({ id: reportId }) => api(incidentPath(reportId))));
        if (request !== pageRequest) return;
        content = view.analytics(overview, reports.filter(({ status }) => status === "fulfilled").map(({ value }) => value), extra, state.session);
        break;
      }
      case "settings":
        content = view.settings(extra, state.session);
        break;
      default:
        content = view.overview(overview, state.session);
    }
    renderWorkspace(content);
    if (route === "analytics" && new URLSearchParams(location.search).get("billing") === "complete") {
      history.replaceState(null, "", "/#/analytics");
      message(null, "Test checkout completed. The subscription updates after Stripe confirms the event.", "success");
    }
    if (focus) {
      application.querySelector("main")?.focus();
      window.scrollTo(0, 0);
    }
  } catch (error) {
    if (request !== pageRequest) return;
    if (error.status === 401) {
      state.session = { user: null };
      resetLocalState();
      navigate("#/login", true);
      toast("Your session has expired. Sign in to continue.");
      return;
    }
    renderWorkspace(view.errorView(error.message));
  } finally {
    if (request === pageRequest) changingRoute = false;
  }
}

function chartRender() {
  for (const canvas of application.querySelectorAll("[data-chart]")) {
    const values = JSON.parse(canvas.dataset.chart);
    const { width, height } = canvas.getBoundingClientRect();
    if (width < 1 || !values.length) continue;
    const dpi = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpi);
    canvas.height = Math.round(height * dpi);
    const context = canvas.getContext("2d");
    if (!context) continue;
    context.scale(dpi, dpi);

    const pad = 8;
    const low = Math.min(...values);
    const high = Math.max(...values);
    const spread = high - low || 1;
    const innerWidth = width - 2 * pad;
    const innerHeight = height - 2 * pad;
    const position = (value, index) => [
      pad + (values.length === 1 ? innerWidth / 2 : (index / (values.length - 1)) * innerWidth),
      pad + innerHeight * (high === low ? .5 : (high - value) / spread),
    ];

    context.strokeStyle = "#e2e5ee";
    context.lineWidth = 1;
    for (let row = 0; row < 5; row += 1) {
      const y = pad + (innerHeight * row) / 4;
      context.beginPath();
      context.moveTo(pad, y);
      context.lineTo(width - pad, y);
      context.stroke();
    }
    context.beginPath();
    values.forEach((value, index) => {
      const [x, y] = position(value, index);
      if (index === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
    context.lineJoin = "round";
    context.lineCap = "round";
    context.strokeStyle = "#6345d7";
    context.lineWidth = 2.5;
    context.stroke();
    const [x, y] = position(values.at(-1), values.length - 1);
    context.beginPath();
    context.arc(x, y, 4, 0, Math.PI * 2);
    context.fillStyle = "#6345d7";
    context.fill();
  }
}

function revealDialog(html) {
  const previous = application.querySelector("dialog");
  previous?.close();
  previous?.remove();
  application.insertAdjacentHTML("beforeend", html);
  const dialog = application.querySelector("dialog");
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.showModal();
}

const closeDialog = () => application.querySelector("dialog")?.close();

async function busy(control, operation, container) {
  if (control?.disabled) return;
  if (control) control.disabled = true;
  try {
    await operation();
  } catch (error) {
    message(container, error.message);
  } finally {
    if (control?.isConnected) control.disabled = false;
  }
}

async function showScenario() {
  const data = await api("/overview");
  state.overview = data;
  revealDialog(view.simulator(data));
}

function chooseScenario(control) {
  const dialog = control.closest("dialog");
  const submit = dialog.querySelector("button[type=submit]");
  if (!submit) return;
  for (const item of dialog.querySelectorAll("[data-action='scenario']")) {
    item.setAttribute("aria-pressed", String(item === control));
  }
  const form = dialog.querySelector("form");
  form.elements.scenario.value = control.dataset.id;
  submit.disabled = false;
  message(form, "");
}

async function resetSandbox() {
  await post("/sandbox/reset");
  closeDialog();
  await renderPage();
  toast("Sandbox reset to baseline.");
}

async function openDemo() {
  state.session = await post("/auth/demo");
  resetLocalState();
  navigate("#/overview");
  toast("Your isolated sandbox is ready.");
}

async function copyKey(control) {
  const value = control.closest("[data-key]").querySelector("[data-key-value]").value;
  try {
    await navigator.clipboard.writeText(value);
    toast("Ingestion key copied.");
  } catch {
    control.closest("[data-key]").querySelector("[data-key-value]").select();
    toast("Key selected. Use your keyboard to copy it.");
  }
}

async function createKey() {
  const result = await post("/keys");
  const slot = application.querySelector("[data-key]");
  if (!slot) return;
  slot.innerHTML = `<div class="stack"><label class="field">New ingestion key
    <input data-key-value readonly spellcheck="false" autocomplete="off" value="${view.escape(result.key)}">
    <small>The previous key is revoked.</small></label><div>
    ${view.button("Copy key", "copy-key", { tone: "secondary" })}</div></div>`;
  slot.querySelector("input").focus();
}

application.addEventListener("click", (event) => {
  const control = event.target.closest("[data-action]");
  if (!control) return;
  const scope = control.closest("form") ?? control.closest("dialog") ?? control.closest("main");
  switch (control.dataset.action) {
    case "demo":
      void busy(control, openDemo, scope);
      break;
    case "logout":
      void busy(control, async () => {
        await post("/auth/logout");
        state.session = { user: null };
        resetLocalState();
        document.title = "InfraPilot AI – Incident operations";
        navigate("#/");
      }, scope);
      break;
    case "refresh":
      void renderPage({ focus: true });
      break;
    case "simulator":
      void busy(control, showScenario, scope);
      break;
    case "scenario":
      chooseScenario(control);
      break;
    case "reset":
      revealDialog(view.resetDialog());
      break;
    case "close-dialog":
      closeDialog();
      break;
    case "recovery":
      revealDialog(view.recoveryDialog(control.dataset.operation));
      break;
    case "service":
      state.selectedService = control.dataset.id;
      renderWorkspace(view.topology(state.overview, state.session, state.selectedService));
      application.querySelector("[data-action='service'][aria-pressed='true']")?.focus();
      break;
    case "evidence":
      application.querySelector(`#evidence-${Number(control.dataset.id)}`)?.focus();
      break;
    case "live":
      state.live = !state.live;
      control.setAttribute("aria-pressed", String(state.live));
      control.textContent = state.live ? "Pause live updates" : "Start live updates";
      if (state.live) void refreshLive();
      else {
        const status = application.querySelector("[data-live-description]");
        if (status) status.textContent = "Live updates paused.";
      }
      break;
    case "key":
      revealDialog(view.keyDialog());
      break;
    case "copy-key":
      void busy(control, () => copyKey(control), scope);
      break;
  }
});

function calculateRoi(form, data) {
  const incidents = Number(data.incidents);
  const minutes = Number(data.minutes);
  const hourly = Number(data.hourly);
  const subscription = Number(data.subscription);
  const benefit = (incidents * minutes * hourly) / 60;
  const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
  form.querySelector("[data-roi]").textContent =
    `Estimated savings ${dollars.format(benefit)} per month. Estimated net value ${dollars.format(benefit - subscription)} per month.`;
}

async function injectScenario(data) {
  const previous = new Set((state.overview.incidents ?? []).map(({ id }) => id));
  const result = await post("/sandbox/inject", data);
  if (result.incident_id) {
    closeDialog();
    navigate(`#/incidents/${encodeURIComponent(result.incident_id)}`);
    toast("Sandbox failure injected. Investigation evidence is ready.");
    return;
  }
  closeDialog();
  navigate("#/incidents");
  toast("Sandbox failure queued. Investigating telemetry…");
  const workspaceId = state.session.workspace?.id;
  for (let attempt = 0; attempt < 10; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1100));
    if (state.session.workspace?.id !== workspaceId || readRoute().route !== "incidents") return;
    const latest = await api("/overview");
    const incident = latest.incidents?.find(({ id, source }) => source === "sandbox" && !previous.has(id));
    if (incident) {
      if (readRoute().id) return;
      navigate(`#/incidents/${encodeURIComponent(incident.id)}`);
      return;
    }
  }
  await renderPage();
  toast("New incidents will appear here as telemetry processing completes.");
}

const recoveryMessages = {
  approve: "Recovery approved.",
  execute: "Recovery completed. Review verification and the timeline.",
  rollback: "Sandbox rollback recorded.",
  close: "Incident closed.",
};

async function openStripe(mode, data) {
  const { url } = await post(`/billing/${mode}`, data);
  const destination = typeof url === "string" ? URL.parse(url) : null;
  const expectedHost = mode === "portal" ? "billing.stripe.com" : "checkout.stripe.com";
  if (destination?.origin !== `https://${expectedHost}` || destination.username || destination.password) {
    throw new ApiError("The server did not return a valid Stripe link.", 0);
  }
  location.assign(destination.href);
}

async function submitForm(form, data) {
  switch (form.dataset.form) {
    case "signup":
    case "login":
      state.session = await post(`/auth/${form.dataset.form}`, data);
      resetLocalState();
      navigate("#/overview");
      break;
    case "workspace":
      state.session = await patch("/session", data);
      resetLocalState();
      navigate("#/overview");
      toast("Workspace switched.");
      break;
    case "service":
      await post("/services", data);
      state.selectedService = data.id;
      await renderPage();
      toast("Service registered.");
      break;
    case "edge":
      await post("/edges", data);
      await renderPage();
      toast("Service dependency added.");
      break;
    case "filters":
      state.filters = data;
      await renderPage();
      break;
    case "scenario":
      await injectScenario(data);
      break;
    case "reset":
      await resetSandbox();
      break;
    case "recovery":
      await post(`${incidentPath()}/${data.operation}`);
      closeDialog();
      await renderPage();
      toast(recoveryMessages[data.operation]);
      break;
    case "comment":
      await post(`${incidentPath()}/comments`, data);
      await renderPage();
      toast("Comment posted.");
      break;
    case "key":
      await createKey();
      closeDialog();
      application.querySelector("[data-key-value]")?.focus();
      break;
    case "rename":
      await patch("/settings", data);
      state.session = await api("/session");
      await renderPage();
      toast("Workspace name saved.");
      break;
    case "member":
      await post("/settings/members", data);
      await renderPage();
      toast("Workspace member added.");
      break;
    case "roi":
      calculateRoi(form, data);
      break;
    case "billing":
      await openStripe("checkout", data);
      break;
    case "billing-portal":
      await openStripe("portal", data);
      break;
  }
}

application.addEventListener("submit", (event) => {
  const form = event.target;
  if (!form.matches("form[data-form]")) return;
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  void busy(event.submitter, () => submitForm(form, data), form);
});

async function refreshLive() {
  if (!state.session.user || !state.live || liveRequest || changingRoute || document.hidden || state.route !== "telemetry") return;
  const request = pageRequest;
  liveRequest = true;
  try {
    const { events } = await api(telemetryQuery());
    if (pageRequest === request && state.live) {
      const target = application.querySelector("[data-live-events]");
      if (target && !target.contains(document.activeElement)) target.innerHTML = view.telemetryResults(events, true);
    }
  } catch (error) {
    if (pageRequest !== request) return;
    if (error.status === 401) {
      await renderPage();
      return;
    }
    const status = application.querySelector("[data-live-description]");
    if (status) status.textContent = "Live refresh failed. Retrying automatically.";
  } finally {
    liveRequest = false;
  }
}

async function start() {
  try {
    state.session = await api("/session");
  } catch {
    state.session = { user: null };
  }
  addEventListener("hashchange", () => { void renderPage({ focus: true }); });
  addEventListener("resize", chartRender);
  document.addEventListener("visibilitychange", () => { void refreshLive(); });
  setInterval(() => { void refreshLive(); }, 5000);
  await renderPage();
}

void start();
