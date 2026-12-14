"use strict";
const $ = id => document.getElementById(id);
const {rows, coverage, indexed, names} = JSON.parse($("snapshot").textContent);
// Use aliases for grouping and selection even when two names are identical.
const projectLabel = key => names?.projects[key] || key;
const fmt = n => n == null ? "—" : n.toLocaleString("en-US");
const rate = t => t.input ? (100 * t.cached / t.input).toFixed(2) + "%" : "—";
const metrics = ["uncached", "cached", "output", "total"];

function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function sum(items) {
  const t = {input: 0, cached: 0, output: 0, requests: 0, day: ""};
  for (const r of items) {
    t.input += r.input;
    t.cached += r.cached;
    t.output += r.output;
    if (r.method === "response") t.requests++;
    if (r.day > t.day) t.day = r.day;
  }
  t.total = t.input + t.output;
  t.uncached = t.input - t.cached;
  return t;
}

function groups(items, key) {
  const map = new Map();
  for (const r of items) {
    if (!map.has(r[key])) map.set(r[key], []);
    map.get(r[key]).push(r);
  }
  const metric = $("metric").value;
  return Array.from(map, ([name, entries]) => ({name, entries, t: sum(entries)}))
    .sort((a, b) => b.t[metric] - a.t[metric]);
}

function showStats(items) {
  const t = sum(items);
  const stats = [["Uncached input", t.uncached], ["Output", t.output],
                 ["Total processed", t.total], ["Input cache rate", rate(t)]];
  $("stats").replaceChildren(...stats.map(([label, value]) => {
    const box = element("div");
    box.append(element("span", label), element("strong", items.length ? fmt(value) : "—"));
    return box;
  }));
}

function showChart(items, metric) {
  const plot = $("chart");
  const days = groups(items.filter(r => r.day), "day").sort((a,b) => a.name.localeCompare(b.name));
  if (!days.length) {
    Plotly.purge(plot);
    plot.replaceChildren(element("div", "No dated measurements", "empty"));
    return;
  }
  if (!plot.data) plot.replaceChildren();
  const axis = {fixedrange: true, zeroline: false, tickfont: {size: 11, color: "#526576"}};
  const start = Date.parse($("from").value || days[0].name);
  const end = Date.parse($("to").value || days.at(-1).name);
  // Plotly interprets numeric date ranges differently across local time zones.
  const axisDate = ms => new Date(ms).toISOString().slice(0, 19);
  const range = [axisDate(start - 43200000), axisDate(end + 43200000)];
  const ticks = end - start < 7 * 86400000 ? {dtick: 86400000} : {nticks: 7};
  Plotly.react(plot, [{
    type: "bar", x: days.map(d => d.name), y: days.map(d => d.t[metric]),
    width: 64000000, marker: {color: "#00877b", cornerradius: 4},
    hovertemplate: "%{x|%b %d, %Y}<br>%{y:,d} tokens<extra></extra>"
  }], {
    margin: {l: 55, r: 20, b: 46, t: 12}, showlegend: false,
    xaxis: {...axis, range, type: "date", tickformat: "%b %d", ...ticks, showgrid: false},
    yaxis: {...axis, gridcolor: "#e4ebee", rangemode: "tozero", tickformat: "~s", nticks: 5},
    font: {family: "system-ui"}
  }, {responsive: true, displayModeBar: false});
}

function showModels(items, metric) {
  const total = sum(items)[metric];
  $("metricLabel").textContent = $("metric").selectedOptions[0].text + " · Select a model to filter";
  const list = $("models");
  list.replaceChildren();
  if (!items.length) list.append(element("div", "No matching models", "empty"));
  for (const {name, t} of groups(items, "model")) {
    const button = element("button", null, "model");
    const label = element("div", null, "row");
    label.append(element("span", name), element("b", fmt(t[metric])));
    const track = element("span", null, "track");
    const fill = element("span", null, "fill");
    fill.style.width = (total ? 100 * t[metric] / total : 0) + "%";
    track.append(fill);
    button.append(label, track);
    button.onclick = () => {
      $("model").value = $("model").value === name ? "" : name;
      render();
    };
    list.append(button);
  }
}

function detail(entries) {
  const row = element("tr", null, "detail");
  const cell = row.insertCell();
  cell.colSpan = 9;
  const table = element("table");
  const head = table.createTHead().insertRow();
  for (const label of ["Source line", "Time (UTC)", "Model", "Attribution", "Method",
                       "Input", "Cached", "Uncached", "Output", "Total"]) {
    head.append(element("th", label));
  }
  const body = table.createTBody();
  for (const r of entries) {
    const tr = body.insertRow();
    for (const value of [r.line, r.day ? r.day + " " + r.clock : "Unknown", r.model,
                         r.attribution, r.method === "response" ? "Response" : "Counter delta",
                         fmt(r.input), fmt(r.cached), fmt(r.input - r.cached), fmt(r.output),
                         fmt(r.input + r.output)]) {
      tr.insertCell().textContent = value;
    }
  }
  cell.append(table);
  return row;
}

function summary({name, entries, t}, level) {
  const session = level === "session";
  const row = element("tr", null, level);
  const label = session && names?.sessions[name];
  const title = session ? label || "Session " + name : name == null ? "Unknown turn" : "Turn " + name;
  const toggle = element("button", title);
  toggle.setAttribute("aria-expanded", "false");
  const first = row.insertCell();
  first.append(toggle);
  if (session && entries[0].coverage === "partial") {
    first.append(" ", element("span", "Partial", "badge"));
  }
  if (label) first.append(element("small", "Session " + name));
  const project = row.insertCell();
  if (session) {
    const key = entries[0].project;
    project.textContent = projectLabel(key);
    if (names?.projects[key]) project.append(element("small", key));
  }
  row.insertCell().textContent = t.day || "Unknown";
  row.insertCell().textContent = fmt(t.requests);
  for (const key of metrics) {
    row.append(element("td", fmt(t[key]), key === $("metric").value ? "active" : ""));
  }
  row.insertCell().textContent = rate(t);
  toggle.onclick = () => {
    const open = row.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
    if (open) {
      if (session) row.after(...groups(entries, "turn").map(g => summary(g, "turn")));
      else row.after(detail(entries));
    } else {
      // Remove this subtree, stopping at the next sibling or parent.
      while (row.nextElementSibling?.matches(session ? ".turn,.detail" : ".detail")) {
        row.nextElementSibling.remove();
      }
    }
  };
  return row;
}

function render() {
  const from = $("from").value, to = $("to").value;
  const items = rows.filter(r =>
    (!$("project").value || r.project === $("project").value) &&
    (!$("model").value || r.model === $("model").value) &&
    (!from || (r.day && r.day >= from)) && (!to || (r.day && r.day <= to)));
  const sessions = groups(items, "session");
  showStats(items);
  showChart(items, $("metric").value);
  showModels(items, $("metric").value);
  $("sessions").replaceChildren(...sessions.map(g => summary(g, "session")));
  const partial = sessions.filter(g => g.entries[0].coverage === "partial").length;
  $("matches").textContent = sessions.length + " sessions · " + partial + " partial";
  $("empty").hidden = items.length > 0;
  $("empty").textContent = from && to && from > to ? "Start date is after end date."
    : "No measurements match. Try All history or reset the filters.";
}

function period() {
  if ($("period").value === "week") {
    const end = indexed.slice(0, 10);
    $("to").value = end;
    $("from").value = new Date(Date.parse(end) - 6 * 86400000).toISOString().slice(0, 10);
  } else if ($("period").value === "all") {
    $("from").value = $("to").value = "";
  }
  render();
}

$("stamp").textContent = (names ? "Private · " : "") + "Indexed " + indexed;
if (names) document.title = "Private · " + document.title;
$("coverage").textContent = coverage.usable + " of " + coverage.sessions +
  " sessions with usage · " + coverage.partial + " partial";
for (const key of ["model", "project"]) {
  $(key).add(new Option("All " + key + "s", ""));
  const options = [...new Set(rows.map(r => r[key]))].map(value => {
    const label = key === "project" && names?.projects[value]
      ? projectLabel(value) + " · " + value : value;
    return {label, value};
  });
  options.sort((a, b) => a.label.localeCompare(b.label));
  for (const {label, value} of options) $(key).add(new Option(label, value));
  $(key).onchange = render;
}
$("from").onchange = $("to").onchange = () => { $("period").value = "custom"; render(); };
$("period").onchange = period;
$("metric").onchange = render;
$("reset").onclick = () => {
  $("project").value = $("model").value = "";
  $("metric").value = "uncached";
  $("period").value = "week";
  period();
};
period();
