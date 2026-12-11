"use strict";

const $ = (id) => document.getElementById(id);
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const precise = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 8,
});
const integers = new Intl.NumberFormat("en-US");
const labels = {
  transition: "Move", keep: "Keep", insufficient_data: "Insufficient data",
  insufficient_pricing: "Insufficient pricing",
  STANDARD: "Standard", GLACIER: "Glacier Flexible Retrieval", DEEP_ARCHIVE: "Glacier Deep Archive",
  always_standard: "Always Standard", fixed_age: "Fixed age",
  fixed_inactivity: "Fixed inactivity", cost_aware: "Cost-aware",
};
const components = {
  storage: "Storage", archive_metadata: "Archive metadata", get_requests: "GET requests",
  restore_requests: "Restore requests", retrieval_bytes: "Retrieved bytes",
  restored_copy_storage: "Restored copy", transition: "Transition", total: "Total",
};
let result;
let selectedId;
let benchmark;
let loadingBenchmark = false;
let dateSuggestion;
let suggestionRequest;
let manualDates = false;
const oneDayMs = 86400000;
const utcDateFormat = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium", timeZone: "UTC",
});
let hosted = false;
let username = null;
let registering = false;
let currentScreen;

function node(tag, content, className) {
  const element = document.createElement(tag);
  if (content !== undefined) element.textContent = content;
  if (className) element.className = className;
  return element;
}
const nameOf = (value) => labels[value] ?? value ?? "—";
const asMoney = (value) => value == null ? "—" : money.format(Number(value));
const totalFor = (row, tier) => row.estimates_usd?.[tier]?.total;

function navigate() {
  const routes = hosted ? ["recommendations", "compare", "account", "signup", "history"] : ["recommendations", "compare"];
  const requested = location.hash.slice(1);
  if (requested === "main") return;
  const route = routes.includes(requested) ? requested : "new";
  for (const screen of document.querySelectorAll(".screen")) screen.hidden = screen.id !== (route === "signup" ? "account" : route);
  if ((route === "signup" || route === "account") && registering !== (route === "signup")) {
    setAccountMode(route === "signup");
  }
  if (route !== currentScreen) {
    currentScreen = route;
    window.scrollTo(0, 0);
  }
  for (const link of document.querySelectorAll("[data-route]")) {
    if (link.dataset.route === route) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (route === "compare") loadBenchmark();
  if (route === "history") loadHistory();
}

async function api(route, options = {}) {
  const token = document.cookie.split("; ").find((part) => part.startsWith("csrftoken="))?.slice(10);
  const headers = new Headers(options.headers);
  if (token) headers.set("X-CSRFToken", decodeURIComponent(token));
  const response = await fetch(route, { ...options, headers });
  const data = await response.json();
  return { response, data };
}

function setAccount(name) {
  username = name;
  $("account-nav").hidden = false;
  $("local-label").hidden = true;
  $("history-link").hidden = !username;
  $("signed-in").hidden = !username;
  $("guest-account").hidden = Boolean(username);
  $("user-name").textContent = username ?? "";
  $("upload-sign-in").hidden = Boolean(username);
  $("upload").querySelector('button[type="submit"]').disabled = !username;
  $("analysis-name").hidden = !username;
}

async function initializeAccount() {
  try {
    const { response, data } = await api("/api/session");
    if (response.ok) {
      hosted = true;
      setAccount(data.username);
      navigate();
    }
  } catch {
    // The Python preview still supports in-memory analyses.
  }
}

function setAccountMode(createAccount) {
  registering = createAccount;
  const title = registering ? "Create an account" : "Sign in";
  $("account-mode").textContent = title;
  $("account-submit").textContent = title;
  $("account-toggle").textContent = registering ? "Already registered? Sign in" : "Create an account";
  $("repeat-password").hidden = !registering;
  $("repeat-password").querySelector("input").required = registering;
  $("account-form").elements.password.autocomplete = registering ? "new-password" : "current-password";
  $("password-rules").hidden = !registering;
  const field = $("password");
  if (registering) field.maxLength = 128;
  else field.removeAttribute("maxlength");
  clearAccountErrors();
  updatePasswordRules();
}

const accountFields = {
  username: ["username", "username-error"],
  password1: ["password", "password-error"],
  password2: ["password2", "confirm-error"],
};

function clearAccountErrors() {
  $("account-error").textContent = "";
  for (const [field, message] of Object.values(accountFields)) {
    $("account-form").elements[field].removeAttribute("aria-invalid");
    $(message).hidden = true;
  }
}

function updatePasswordRules() {
  const password = $("password").value;
  $("password-length").classList.toggle("met", [...password].length >= 12);
  $("password-numeric").classList.toggle("met", /[^\p{N}]/u.test(password));
}

$("account-toggle").addEventListener("click", () => {
  location.hash = registering ? "account" : "signup";
});
$("password").addEventListener("input", updatePasswordRules);
$("show-password").addEventListener("click", (event) => {
  const field = $("password");
  const reveal = field.type === "password";
  field.type = reveal ? "text" : "password";
  event.currentTarget.textContent = reveal ? "Hide" : "Show";
});

$("account-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(event.currentTarget));
  const payload = registering ? { ...fields, password1: fields.password } : fields;
  $("account-submit").disabled = true;
  clearAccountErrors();
  try {
    const { response, data } = await api(registering ? "/api/account/register" : "/api/account/login", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (!response.ok) {
      let firstInvalid;
      for (const [field, messages] of Object.entries(data.errors ?? {})) {
        const config = accountFields[field];
        if (!config) continue;
        const [inputName, messageId] = config;
        const input = $("account-form").elements[inputName];
        input.setAttribute("aria-invalid", "true");
        $(messageId).textContent = messages.join(" ");
        $(messageId).hidden = false;
        firstInvalid ??= input;
      }
      firstInvalid?.focus();
      throw new Error(data.errors?.__all__?.join(" ") || data.message);
    }
    setAccount(data.username);
    $("account-form").reset();
    location.hash = "history";
  } catch (error) {
    $("account-error").textContent = error.message;
  } finally {
    $("account-submit").disabled = false;
  }
});

$("sign-out").addEventListener("click", async () => {
  try {
    const { response } = await api("/api/account/logout", { method: "POST" });
    if (!response.ok) throw new Error("Unable to sign out.");
    setAccount(null);
    result = undefined;
    $("objects").replaceChildren();
    $("detail").replaceChildren();
    $("history-items").replaceChildren();
    $("rec-context").textContent = "Run an analysis to see object-level recommendations.";
    $("rec-empty").hidden = false;
    $("rec-content").hidden = true;
    $("export").disabled = true;
    $("upload").reset();
    location.hash = "new";
  } catch (error) {
    window.alert(error.message);
  }
});

async function loadHistory() {
  const panel = $("history-items");
  panel.textContent = "Loading analyses…";
  try {
    const { response, data } = await api("/api/history");
    if (!response.ok) throw new Error(data.message);
    panel.replaceChildren();
    if (!data.analyses.length) {
      panel.append(node("h2", "No saved analyses yet"),
        node("p", "Upload your inventory, access events, and policy to save an analysis."));
      return;
    }
    for (const analysis of data.analyses) {
      const entry = node("div", undefined, "history-entry");
      const description = node("div");
      const title = node("button", analysis.name, "object-button");
      title.type = "button";
      const created = node("time", new Date(analysis.created_at).toLocaleString());
      created.dateTime = analysis.created_at;
      description.append(title, created);
      const remove = node("button", "Delete", "secondary");
      remove.type = "button";
      remove.setAttribute("aria-label", `Delete ${analysis.name}`);
      title.addEventListener("click", async () => {
        try {
          const { response: reply, data: saved } = await api(`/api/history/${analysis.id}`);
          if (!reply.ok) throw new Error(saved.message);
          showAnalysis(saved);
        } catch (error) {
          window.alert(error.message);
        }
      });
      remove.addEventListener("click", async () => {
        if (!window.confirm(`Delete “${analysis.name}” from your saved analyses?`)) return;
        try {
          const { response: reply, data: deleted } = await api(`/api/history/${analysis.id}`, { method: "DELETE" });
          if (!reply.ok) throw new Error(deleted.message);
          await loadHistory();
        } catch (error) {
          window.alert(error.message);
        }
      });
      entry.append(description, remove);
      panel.append(entry);
    }
  } catch (error) {
    panel.textContent = error.message;
  }
}

function showAnalysis(data) {
  result = data;
  selectedId = null;
  $("search").value = "";
  $("filter").value = "";
  renderAnalysis();
  location.hash = "recommendations";
}

function showErrors(errors) {
  const list = node("ul");
  for (const { file, row, message } of errors) {
    const location = row == null ? file : `${file} · row ${row}`;
    const entry = node("li");
    entry.append(node("strong", location), document.createTextNode(` — ${message}`));
    list.append(entry);
  }
  $("validation").replaceChildren(node("h2", "Check your inputs"), list);
  $("validation").hidden = false;
  $("validation").focus();
}

async function runAnalysis(route, prepare) {
  const buttons = [$("sample"), $("upload").querySelector('button[type="submit"]')];
  buttons.forEach((button) => { button.disabled = true; });
  $("validation").hidden = true;
  $("progress").textContent = "Running analysis…";
  try {
    const payload = await prepare?.();
    const body = payload ? JSON.stringify(payload) : undefined;
    if (body && new TextEncoder().encode(body).byteLength > 16 * 1024 * 1024) {
      throw new Error("This upload exceeds 16 MiB after encoding. Use a smaller date window or set of objects.");
    }
    const { response, data } = await api(route, {
      method: "POST", headers: payload ? { "Content-Type": "application/json" } : {},
      body,
    });
    if (data.errors) showErrors(data.errors);
    else if (!response.ok) showErrors([{ file: "Analysis", message: data.message }]);
    else showAnalysis(data);
  } catch (error) {
    showErrors([{ file: error.file ?? "Analysis", message: error.message }]);
  } finally {
    $("progress").textContent = "";
    buttons.forEach((button) => { button.disabled = false; });
    if (hosted && !username) $("upload").querySelector('button[type="submit"]').disabled = true;
  }
}

$("sample").addEventListener("click", () => runAnalysis("/api/sample"));

async function readUpload(entries) {
  const payload = {};
  let size = 0;
  for (const [name, value] of entries) {
    if (typeof value === "string") payload[name] = value.trim();
    else if (value.name) {
      size += value.size;
      if (size > 16 * 1024 * 1024) throw new Error("Combined CSV upload limit is 16 MiB.");
      try {
        payload[name] = new TextDecoder("utf-8", { fatal: true }).decode(await value.arrayBuffer());
      } catch {
        throw Object.assign(new Error("The file could not be read as UTF-8."), { file: name });
      }
    }
  }
  return payload;
}

function describeDays(start, last) {
  const firstDate = new Date(`${start}T00:00:00Z`);
  const lastDate = new Date(`${last}T00:00:00Z`);
  const days = (lastDate - firstDate) / oneDayMs + 1;
  return `${utcDateFormat.format(firstDate)} through ${utcDateFormat.format(lastDate)} UTC · ${days} ${days === 1 ? "day" : "days"}`;
}

function previewDates() {
  const start = $("first-day").value;
  const endInput = $("last-day");
  const last = endInput.value;
  endInput.min = start;
  const reversed = start && last && last < start;
  endInput.setCustomValidity(reversed ? "Last day must be on or after the first day." : "");
  $("window-preview").textContent = reversed ? endInput.validationMessage
    : start && last ? describeDays(start, last) : "Choose the first and last days to analyze. Both dates are included.";
}

function applySuggestedDates() {
  if (!dateSuggestion) return;
  $("first-day").value = dateSuggestion.start_date;
  $("last-day").value = dateSuggestion.last_date;
  manualDates = false;
  previewDates();
}

async function suggestDates() {
  suggestionRequest?.abort();
  const request = new AbortController();
  suggestionRequest = request;
  dateSuggestion = undefined;
  $("use-suggested-dates").hidden = true;
  if (!manualDates) {
    $("first-day").value = "";
    $("last-day").value = "";
    previewDates();
  }
  const entries = ["inventory.csv", "access-events.csv"].flatMap((name) => {
    const file = $("upload").elements.namedItem(name).files[0];
    return file ? [[name, file]] : [];
  });
  if (!entries.length) {
    $("window-suggestion").textContent = "Upload inventory or access events to get suggested dates.";
    return;
  }
  $("window-suggestion").textContent = "Finding dates in your CSVs…";
  try {
    const payload = await readUpload(entries);
    if (request.signal.aborted) return;
    const { response, data } = await api("/api/suggest-window", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload), signal: request.signal,
    });
    if (request.signal.aborted) return;
    if (!response.ok) throw new Error(data.message);
    dateSuggestion = data.suggestion;
    if (!dateSuggestion) {
      $("window-suggestion").textContent = "No dates could be suggested from the selected CSVs. Choose a period manually.";
      return;
    }
    if (!manualDates) applySuggestedDates();
    const source = dateSuggestion.source === "shared_coverage"
      ? "shared complete log coverage" : "the first and last logged reads";
    const period = describeDays(dateSuggestion.start_date, dateSuggestion.last_date);
    $("window-suggestion").textContent = `Suggested from ${source}: ${period}.`;
    $("use-suggested-dates").hidden = false;
  } catch {
    if (!request.signal.aborted) $("window-suggestion").textContent = "Date suggestion unavailable. Choose a period manually.";
  }
}

for (const name of ["inventory.csv", "access-events.csv"]) {
  $("upload").elements.namedItem(name).addEventListener("change", suggestDates);
}
for (const id of ["first-day", "last-day"]) {
  $(id).addEventListener("input", () => {
    manualDates = true;
    previewDates();
  });
}
$("use-suggested-dates").addEventListener("click", applySuggestedDates);
$("upload").addEventListener("reset", () => {
  manualDates = false;
  suggestionRequest?.abort();
  queueMicrotask(suggestDates);
});

$("upload").addEventListener("submit", (event) => {
  event.preventDefault();
  const entries = new FormData(event.currentTarget);
  runAnalysis("/api/analyze", () => readUpload(entries));
});

function renderAnalysis() {
  const rows = result.recommendations;
  $("rec-empty").hidden = true;
  $("rec-content").hidden = false;
  $("export").disabled = false;
  const { start, end } = result.window;
  const period = start.endsWith("T00:00:00Z") && end.endsWith("T00:00:00Z")
    ? describeDays(start.slice(0, 10), new Date(Date.parse(end) - oneDayMs).toISOString().slice(0, 10))
    : `${start} to ${end} (end exclusive)`;
  $("rec-context").textContent = `${period} · AWS rates ${result.price_date}${result.online_price_sources?.length ? ` · ${result.online_price_sources.length} uploaded pricing profile(s)` : ""}`;
  $("stats").replaceChildren(...[
    ["Objects analyzed", rows.length],
    ["Recommended moves", rows.filter((row) => row.status === "transition").length],
    ["Need more data", rows.filter((row) => row.status.startsWith("insufficient")).length],
  ].map(([label, value]) => {
    const card = node("div", undefined, "card stat");
    card.append(node("span", label), node("strong", integers.format(value)));
    return card;
  }));
  renderTable();
}

function renderTable() {
  if (!result) return;
  const query = $("search").value.trim().toLowerCase();
  const status = $("filter").value;
  const rows = result.recommendations.filter((row) =>
    row.object_id.toLowerCase().includes(query) && (!status || row.status === status));
  const selected = rows.find((row) => row.object_id === selectedId) ?? rows[0];
  selectedId = selected?.object_id;
  const fragment = document.createDocumentFragment();
  for (const row of rows) {
    const tr = node("tr", undefined, row === selected ? "selected" : "");
    const button = node("button", row.object_id, "object-button");
    button.type = "button";
    button.setAttribute("aria-pressed", String(row === selected));
    button.addEventListener("click", () => {
      selectedId = row.object_id;
      for (const previous of $("objects").querySelectorAll("[aria-pressed]")) {
        const active = previous === button;
        previous.setAttribute("aria-pressed", String(active));
        previous.closest("tr").classList.toggle("selected", active);
      }
      renderDetail(row);
    });
    const idCell = node("td");
    idCell.append(button);
    const decision = node("td");
    decision.append(node("span", nameOf(row.status), `status ${row.status}`));
    tr.append(idCell, decision, node("td", nameOf(row.recommended_storage_class)),
      node("td", asMoney(totalFor(row, row.recommended_storage_class)), "number"));
    fragment.append(tr);
  }
  $("objects").replaceChildren(fragment);
  $("row-count").textContent = `${rows.length} of ${result.recommendations.length} objects`;
  renderDetail(selected);
}

function renderDetail(row) {
  const detail = $("detail");
  const heading = node("h2", row?.object_id ?? "No matching objects");
  heading.id = "detail-heading";
  detail.replaceChildren(heading);
  if (!row) return;
  detail.append(node("p", row.reason));
  const fields = node("dl");
  for (const [label, value] of [
    ["Current class", nameOf(row.current_storage_class)],
    ["Coverage", row.window_coverage === "complete" ? "Complete" : "Unknown"],
    ["Verified reads", row.verified_read_count ?? "Unknown"],
  ]) fields.append(node("dt", label), node("dd", value));
  detail.append(fields);
  const current = row.estimates_usd?.[row.current_storage_class];
  const chosen = row.estimates_usd?.[row.recommended_storage_class];
  detail.append(node("h3", "First-month cost breakdown"));
  if (current && chosen) {
    const table = node("table");
    const head = node("tr");
    head.append(node("th", "USD"), node("th", "Current", "number"), node("th", "Recommended", "number"));
    const header = node("thead");
    header.append(head);
    const body = node("tbody");
    for (const [key, label] of Object.entries(components)) {
      const tr = node("tr");
      tr.append(node("th", label), node("td", precise.format(Number(current[key])), "number"),
        node("td", precise.format(Number(chosen[key])), "number"));
      body.append(tr);
    }
    table.append(header, body);
    detail.append(table);
  } else detail.append(node("p", "A verified cost comparison is unavailable."));
  const reasons = [...(row.blocked_transitions ?? [])];
  for (const [tier, pricing] of Object.entries(row.candidate_pricing ?? {})) {
    if (pricing.status === "pricing_unverified") {
      reasons.push(`${nameOf(tier)} pricing unverified: ${pricing.missing_rates.map((issue) => issue.rate.split("/").at(-1).replaceAll("_", " ")).join(", ")}.`);
    }
  }
  detail.append(node("h3", "Blocked or excluded classes"));
  if (reasons.length) {
    const entries = node("ul");
    reasons.forEach((reason) => entries.append(node("li", reason)));
    detail.append(entries);
  } else detail.append(node("p", "No additional class restrictions reported."));
}

function csvCell(input) {
  const text = String(input ?? "");
  const safe = /^[\s\uFEFF]*[=+\-@]/.test(text) ? "'" + text : text;
  return "\"" + safe.replaceAll("\"", "\"\"") + "\"";
}

$("export").addEventListener("click", () => {
  if (!result) return;
  const rows = [["object_id", "status", "current_class", "recommended_class", "coverage",
    "verified_reads", "current_first_month_usd", "recommended_first_month_usd", "reason",
    "blocked_transitions", "unverified_rates"]];
  for (const row of result.recommendations) {
    rows.push([row.object_id, row.status, row.current_storage_class, row.recommended_storage_class,
      row.window_coverage, row.verified_read_count, totalFor(row, row.current_storage_class),
      totalFor(row, row.recommended_storage_class), row.reason,
      (row.blocked_transitions ?? []).join(" | "),
      Object.values(row.candidate_pricing ?? {}).flatMap((tier) => tier.missing_rates ?? [])
        .map((item) => item.rate).join(" | ")]);
  }
  const url = URL.createObjectURL(new Blob([rows.map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n"],
    { type: "text/csv;charset=utf-8" }));
  const link = node("a");
  link.href = url;
  link.download = "archival-recommendations.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

async function loadBenchmark() {
  if (benchmark) return renderBenchmark();
  if (loadingBenchmark) return;
  loadingBenchmark = true;
  $("benchmark").textContent = "Loading benchmark…";
  try {
    const response = await fetch("/api/benchmark");
    const data = await response.json();
    if (!response.ok) throw new Error(data.message);
    benchmark = data.rows;
    renderBenchmark();
  } catch (error) {
    $("benchmark").textContent = error.message;
  } finally {
    loadingBenchmark = false;
  }
}

function renderBenchmark() {
  if (!benchmark) return;
  const rows = benchmark.filter((row) => row.scenario === $("scenario").value);
  if (!rows.length) {
    $("benchmark").textContent = "No benchmark results for this workload.";
    return;
  }
  const savingsKey = "median_savings_vs_always_standard_usd";
  const waitKey = "median_total_restore_wait_minutes";
  const maxSavings = Math.max(1, ...rows.map((row) => Math.abs(Number(row[savingsKey]))));
  const maxWait = Math.max(1, ...rows.map((row) => Number(row[waitKey])));
  const table = node("table");
  const header = node("thead");
  const headers = node("tr");
  for (const label of ["Policy", "Estimated savings", "Modeled restore wait", "Cheapest runs"]) {
    const th = node("th", label);
    th.scope = "col";
    headers.append(th);
  }
  header.append(headers);
  const body = node("tbody");
  function bar(fraction, variant) {
    const track = node("div", undefined, "chart-bar");
    track.setAttribute("aria-hidden", "true");
    const fill = node("span", undefined, variant);
    fill.style.width = `${fraction * 100}%`;
    track.append(fill);
    return track;
  }
  for (const row of rows) {
    const tr = node("tr");
    const savings = Number(row[savingsKey]);
    const wait = Number(row[waitKey]);
    const policy = node("th", nameOf(row.method));
    policy.scope = "row";
    const cost = node("td");
    cost.append(node("strong", money.format(savings)),
      bar(Math.abs(savings) / maxSavings, savings < 0 ? "loss" : ""));
    const delay = node("td");
    delay.append(node("strong", `${integers.format(wait)} min`), bar(wait / maxWait, "wait"));
    tr.append(policy, cost, delay, node("td", `${row.cheapest_runs} / ${row.runs} (ties included)`));
    body.append(tr);
  }
  table.append(header, body);
  const wrap = node("div", undefined, "scroller");
  wrap.append(table);
  $("benchmark").replaceChildren(wrap);
}

$("search").addEventListener("input", renderTable);
$("filter").addEventListener("change", renderTable);
$("scenario").addEventListener("change", renderBenchmark);
window.addEventListener("hashchange", navigate);
navigate();
initializeAccount();


for (const input of document.querySelectorAll(".file-tile input")) {
  input.addEventListener("change", () => {
    input.closest(".file-tile").classList.toggle("has-file", input.files.length > 0);
  });
}
