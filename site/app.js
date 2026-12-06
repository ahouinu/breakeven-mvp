// Renders snapshot.json. Display only: every number and string is precomputed in Python.
"use strict";

const NA = "–";

function cell(row, text, className) {
  const td = document.createElement("td");
  if (text === null || text === undefined) {
    td.textContent = NA;
    td.classList.add("na");
  } else {
    td.textContent = text;
  }
  if (className) td.classList.add(className);
  row.appendChild(td);
  return td;
}

function headerCell(row, text, className) {
  const th = document.createElement("th");
  th.scope = "col";
  th.textContent = text;
  if (className) th.className = className;
  row.appendChild(th);
}

function show(id) {
  document.getElementById(id).hidden = false;
}

function renderVerdict(snapshot) {
  const headline = snapshot.headline;
  if (!headline) return;
  document.getElementById("verdict-label").textContent = headline.verdict_text;
  document.getElementById("verdict-summary").textContent = headline.summary;
  show("verdict");
}

function renderConfigs(snapshot) {
  const body = document.querySelector("#configs tbody");
  for (const config of snapshot.configs) {
    const row = document.createElement("tr");
    const th = document.createElement("th");
    th.scope = "row";
    th.className = "label";
    th.textContent = config.label;
    row.appendChild(th);
    cell(row, String(config.tasks), "num");
    cell(row, config.display.pass_rate, "num");
    cell(row, config.display.cost_per_task, "num");
    cell(row, config.display.cost_per_success, "num");
    cell(row, config.display.price);
    body.appendChild(row);
  }
}

function renderPairs(snapshot) {
  const container = document.getElementById("pairs");
  const bands = snapshot.bands.map((b) => [b.name, b.usd_per_hour]);
  for (const [scenario, baseline] of Object.entries(snapshot.baselines)) {
    const pairs = snapshot.pairs.filter((p) => p.baseline === baseline);
    const wrap = document.createElement("div");
    wrap.className = "scroll";
    const table = document.createElement("table");
    const caption = document.createElement("caption");
    caption.textContent = `${scenario}: baseline ${baseline}`;
    table.appendChild(caption);

    const head = document.createElement("thead");
    const headRow = document.createElement("tr");
    headerCell(headRow, "Candidate");
    headerCell(headRow, "Δ pass", "num");
    headerCell(headRow, "95% CI", "num");
    headerCell(headRow, "Δ cost per task", "num");
    headerCell(headRow, "Cost per extra success", "num");
    for (const [band, rate] of bands) headerCell(headRow, `Break-even, ${band} ($${rate}/h)`, "num");
    headerCell(headRow, "Verdict");
    head.appendChild(headRow);
    table.appendChild(head);

    const body = document.createElement("tbody");
    for (const pair of pairs) {
      const d = pair.display;
      const row = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.className = "label";
      th.textContent = pair.candidate;
      row.appendChild(th);
      cell(row, d.delta_pass, "num");
      cell(row, d.ci, "num");
      cell(row, d.delta_cost, "num");
      cell(row, d.cost_per_extra_success, "num");
      for (const [band] of bands) cell(row, d.break_even[band], "num");
      cell(row, d.verdict);
      body.appendChild(row);
    }
    if (pairs.length === 0) {
      const row = document.createElement("tr");
      const td = cell(row, "No priced candidate shares tasks with this baseline.");
      td.colSpan = 6 + bands.length;
      body.appendChild(row);
    }
    table.appendChild(body);
    wrap.appendChild(table);
    container.appendChild(wrap);
  }
}

function renderChart(snapshot) {
  const note = document.getElementById("chart-note");
  note.textContent =
    "Each point is a priced configuration; the baseline of each scenario is outlined. " +
    "Points carry no error bars: the snapshot has confidence intervals for pairs only, " +
    "not for single configurations. Unpriced configurations are left out.";
  show("chart-section");
  if (typeof Chart === "undefined") {
    note.textContent += " The chart library did not load.";
    return;
  }
  const baselines = new Set(Object.values(snapshot.baselines));
  const scenarios = [...new Set(snapshot.configs.map((c) => c.scenario_id))];
  const colours = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd"];
  const style = getComputedStyle(document.documentElement);
  const fg = style.getPropertyValue("--fg").trim();
  const rule = style.getPropertyValue("--rule").trim();

  const datasets = scenarios.map((scenario, i) => {
    const configs = snapshot.configs.filter(
      (c) => c.scenario_id === scenario && c.display.plot !== null,
    );
    return {
      label: scenario,
      data: configs.map((c) => ({ x: c.display.plot.x, y: c.display.plot.y, config: c })),
      backgroundColor: colours[i % colours.length],
      borderColor: configs.map((c) => (baselines.has(c.label) ? fg : colours[i % colours.length])),
      borderWidth: configs.map((c) => (baselines.has(c.label) ? 3 : 1)),
      pointRadius: 6,
      pointHoverRadius: 8,
    };
  });

  new Chart(document.getElementById("pareto"), {
    type: "scatter",
    data: { datasets },
    options: {
      maintainAspectRatio: false,
      color: fg,
      scales: {
        x: {
          title: { display: true, text: "Cost per task (USD)", color: fg },
          ticks: { color: fg, callback: (value) => `$${value}` },
          grid: { color: rule },
        },
        y: {
          title: { display: true, text: "Pass rate", color: fg },
          ticks: { color: fg, callback: (value) => `${value}%` },
          grid: { color: rule },
        },
      },
      plugins: {
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const c = ctx.raw.config;
              return `${c.label}: ${c.display.pass_rate}, ${c.display.cost_per_task} per task`;
            },
          },
        },
      },
    },
  });
}

function renderProvenance(snapshot) {
  document.getElementById("input-hash").textContent = snapshot.inputs.input_hash;
  document.getElementById("catalogue-commit").textContent = snapshot.inputs.catalogue_commit;
  document.getElementById("seed").textContent = String(snapshot.seed);
  document.getElementById("resamples").textContent = String(snapshot.resamples);
  const list = document.getElementById("caveats");
  for (const text of [...snapshot.caveats, ...snapshot.notes]) {
    const li = document.createElement("li");
    li.textContent = text;
    list.appendChild(li);
  }
  show("provenance");
}

async function main() {
  const status = document.getElementById("status");
  let snapshot;
  try {
    const response = await fetch("snapshot.json");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    snapshot = await response.json();
  } catch (error) {
    status.textContent =
      `Could not load snapshot.json (${error.message}). Build it with \`mise run site\` ` +
      "and serve this folder over HTTP; browsers block fetch from file:// pages.";
    return;
  }
  status.hidden = true;
  renderVerdict(snapshot);
  renderConfigs(snapshot);
  renderPairs(snapshot);
  show("summary");
  renderChart(snapshot);
  renderProvenance(snapshot);
}

main();
