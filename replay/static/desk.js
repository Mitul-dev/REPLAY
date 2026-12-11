"use strict";

const byId = (id) => document.getElementById(id);
const money = new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", minimumFractionDigits: 2,
});
const clock = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", hour12: true,
});
const stamp = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium",
});
let generation = 0;
let selectedSymbol = "";
let currentScreen = null;
let chartData = null;

function statusMessage(message = "", isError = false) {
  byId("status").textContent = message;
  byId("status").dataset.error = String(isError);
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(typeof problem.detail === "string" ? problem.detail : "Request failed (HTTP " + response.status + ").");
  }
  return response.json();
}

function inputs() {
  return { trading_date: byId("day").value, as_of: byId("cutoff").value + "+05:30" };
}

function markPresets() {
  for (const button of document.querySelectorAll("[data-time]")) {
    const desired = "2026-12-01T" + button.dataset.time.slice(0, 5);
    const selected = byId("day").value === "2026-12-01" &&
      [desired, desired + ":00"].includes(byId("cutoff").value);
    button.setAttribute("aria-pressed", String(selected));
  }
}

function drawChart() {
  if (!chartData) return;
  const canvas = byId("chart");
  const width = canvas.clientWidth, height = canvas.clientHeight;
  if (!width || !height) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  const { changes, cutoff } = chartData;
  const left = 14, right = width - 14, top = 13, bottom = height - 28;
  const end = Date.parse(cutoff);
  const start = Math.min(changes[0].time, end - 60_000);
  const prices = changes.map((point) => point.price);
  const low = Math.min(100, ...prices) - 0.5;
  const high = Math.max(100, ...prices) + 0.5;
  const x = (time) => left + (time - start) / (end - start) * (right - left);
  const y = (price) => bottom - (price - low) / (high - low) * (bottom - top);
  ctx.fillStyle = "#f1f5fc";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = "#8a9bb1";
  ctx.setLineDash([4, 5]);
  ctx.beginPath();
  ctx.moveTo(left, y(100));
  ctx.lineTo(right, y(100));
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.font = "13px Segoe UI, sans-serif";
  ctx.fillStyle = "#425977";
  ctx.fillText("₹100", left, y(100) - 5);
  ctx.fillText(clock.format(start), left, height - 7);
  ctx.textAlign = "right";
  ctx.fillText(clock.format(end) + " IST", right, height - 7);
  ctx.strokeStyle = "#3157af";
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  let previous = changes[0].price;
  ctx.moveTo(x(changes[0].time), y(previous));
  for (const point of changes) {
    ctx.lineTo(x(point.time), y(previous));
    ctx.lineTo(x(point.time), y(point.price));
    previous = point.price;
  }
  ctx.lineTo(right, y(previous));
  ctx.stroke();
  ctx.fillStyle = "#284ead";
  for (const point of changes) {
    ctx.beginPath();
    ctx.arc(x(point.time), y(point.price), 3.5, 0, Math.PI * 2);
    ctx.fill();
  }
}

async function inspect(revision, requestId) {
  selectedSymbol = revision.symbol;
  const screen = currentScreen;
  for (const button of byId("rows").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.textContent === selectedSymbol));
  }
  const triggered = screen.alerts.some((alert) => alert.symbol === revision.symbol);
  byId("inspection-empty").hidden = true;
  byId("inspection-data").hidden = false;
  byId("ticker").textContent = revision.symbol;
  byId("price").textContent = money.format(revision.close_price);
  byId("version").textContent = revision.source_revision;
  byId("receipt").textContent = stamp.format(Date.parse(revision.received_at));
  byId("signal").textContent = triggered ? "Alert triggered" : "No alert";
  byId("signal").dataset.alert = String(triggered);
  byId("receipts").textContent = "Loading receipts…";
  chartData = null;
  byId("chart").hidden = true;
  const params = new URLSearchParams({ trading_date: screen.trading_date, as_of: screen.as_of });
  try {
    const history = await api("/revisions/" + encodeURIComponent(revision.symbol) + "?" + params);
    if (requestId !== generation || selectedSymbol !== revision.symbol) return;
    byId("receipts").replaceChildren();
    const changes = [];
    let highest = 0;
    for (const row of history) {
      const time = Date.parse(row.received_at);
      const receipt = document.createElement("p");
      receipt.textContent = stamp.format(time) + " IST · Revision " +
        row.source_revision + " · " + money.format(row.close_price);
      byId("receipts").append(receipt);
      if (row.source_revision > highest) {
        if (changes.at(-1)?.time === time) changes.pop();
        changes.push({ time, price: Number(row.close_price) });
        highest = row.source_revision;
      }
    }
    if (changes.length) {
      chartData = { changes, cutoff: screen.as_of };
      byId("chart").hidden = false;
      byId("chart").setAttribute("aria-label", revision.symbol + " closing price through the cutoff. Exact values are in Inspect feed receipts.");
      drawChart();
    }
  } catch (error) {
    if (requestId === generation && selectedSymbol === revision.symbol) {
      byId("receipts").textContent = "Receipt history unavailable. " + error.message;
      statusMessage("Receipt history unavailable. Run the replay to retry.", true);
    }
  }
}

async function display(screen, requestId) {
  currentScreen = screen;
  selectedSymbol = "";
  chartData = null;
  byId("rows").replaceChildren();
  byId("counts").textContent = screen.decisions.length + " screened · " + screen.alerts.length +
    (screen.alerts.length === 1 ? " alert" : " alerts");
  byId("screen-time").textContent = "Trading date " + screen.trading_date + " · As of " +
    stamp.format(Date.parse(screen.as_of)) + " IST";
  const symbols = new Set(screen.alerts.map((row) => row.symbol));
  for (const row of screen.decisions) {
    const tr = byId("rows").insertRow();
    const select = document.createElement("button");
    select.className = "stock";
    select.textContent = row.symbol;
    select.setAttribute("aria-label", "Inspect " + row.symbol);
    select.addEventListener("click", () => inspect(row, requestId));
    tr.insertCell().append(select);
    tr.insertCell().textContent = money.format(row.close_price);
    tr.insertCell().textContent = row.source_revision;
    const verdict = tr.insertCell();
    verdict.textContent = symbols.has(row.symbol) ? "Alert" : "No alert";
    if (symbols.has(row.symbol)) verdict.className = "alert-text";
  }
  const first = screen.alerts[0] || screen.decisions[0];
  byId("no-rows").hidden = Boolean(first);
  byId("inspection-data").hidden = !first;
  byId("inspection-empty").hidden = Boolean(first);
  if (first) await inspect(first, requestId);
  else byId("inspection-empty").textContent = "No revision was visible at this cutoff.";
}

async function run(background = false) {
  if (!byId("controls").reportValidity()) return;
  const requestId = ++generation;
  const params = inputs();
  byId("job-link").hidden = true;
  statusMessage(background ? "Submitting job…" : "Running replay…");
  try {
    let screen;
    if (background) {
      let job = await api("/jobs", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(params),
      });
      if (requestId !== generation) return;
      const jobUrl = "/jobs/" + encodeURIComponent(job.id);
      byId("job-link").href = jobUrl;
      byId("job-link").hidden = false;
      const deadline = Date.now() + 60_000;
      while (["queued", "running"].includes(job.status)) {
        statusMessage("Background replay " + job.status + "…");
        if (Date.now() >= deadline) throw new Error("Still waiting for the worker. Check the job record for updates.");
        await new Promise((resolve) => setTimeout(resolve, 500));
        if (requestId !== generation) return;
        job = await api(jobUrl);
        if (requestId !== generation) return;
      }
      if (job.status !== "succeeded") throw new Error(job.error || "The replay job failed.");
      screen = job.result;
    } else {
      screen = await api("/replay?" + new URLSearchParams(params));
    }
    if (requestId !== generation) return;
    statusMessage(background ? "Background replay completed." : "Replay completed.");
    await display(screen, requestId);
  } catch (error) {
    if (requestId === generation) statusMessage(error.message, true);
  }
}

byId("controls").addEventListener("submit", (event) => {
  event.preventDefault();
  run();
});
byId("controls").addEventListener("input", markPresets);
for (const button of document.querySelectorAll("[data-time]")) {
  button.addEventListener("click", () => {
    byId("day").value = "2026-12-01";
    byId("cutoff").value = "2026-12-01T" + button.dataset.time;
    markPresets();
    run();
  });
}
byId("queue").addEventListener("click", () => run(true));
window.addEventListener("resize", drawChart);
api("/capabilities").then((config) => { byId("queue").hidden = config.write_mode !== "open"; })
  .catch(() => { byId("queue").hidden = true; });
markPresets();
run();
