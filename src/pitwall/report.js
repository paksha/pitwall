"use strict";
const $ = id => document.getElementById(id);
const {rows, coverage, indexed, names, timings, health, demo} = JSON.parse($("snapshot").textContent);
// Use aliases for grouping and selection even when two names are identical.
const projectLabel = key => names?.projects[key] || key;
const fmt = n => n == null ? "—" : n.toLocaleString("en-US");
const rate = t => t.input ? (100 * t.cached / t.input).toFixed(2) + "%" : "—";
const metrics = ["uncached", "cached", "output", "total", "cost"];
const money = usd => usd == null ? "—" : usd > 0 && usd < 0.000001 ? "<$0.000001"
  : usd.toLocaleString("en-US", {style: "currency", currency: "USD",
                               maximumFractionDigits: usd < 1 ? 6 : 2});
const display = (t, key) => key === "cost" ?
  money(t.cost) + (t.cost != null && t.priced < t.total ? "*" : "") : fmt(t[key]);

function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function sum(items) {
  const t = {input: 0, cached: 0, output: 0, requests: 0, day: ""};
  let nanos = null;
  t.priced = t.inferred = 0;
  for (const r of items) {
    if (r.cost_nusd != null) {
      nanos = (nanos ?? 0) + r.cost_nusd;
      t.priced += r.input + r.output;
      if (r.attribution === "inferred") t.inferred += r.input + r.output;
    }
    t.input += r.input;
    t.cached += r.cached;
    t.output += r.output;
    if (r.method === "response") t.requests++;
    if (r.day > t.day) t.day = r.day;
  }
  t.cost = nanos == null ? null : nanos / 1e9;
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
    .sort((a, b) => (b.t[metric] ?? -1) - (a.t[metric] ?? -1));
}

function showStats(items) {
  const t = sum(items);
  const stats = [["Uncached input", t.uncached], ["Output", t.output],
                 ["Total processed", t.total], ["Input cache rate", rate(t)],
                 ["Est. API subtotal", display(t, "cost")]];
  $("pricing").textContent = "Priced " + fmt(t.priced) + " of " + fmt(t.total) +
    " tokens (" + fmt(t.inferred) + " with inferred model). Standard USD rates by UTC date. " +
    "Excludes cache-write premiums, tools and subscriptions. * Partial subtotal. — Unpriced.";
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
    text: days.map(d => display(d.t, metric)),
    textposition: "none",
    hovertemplate: "%{x|%b %d, %Y}<br>%{text}" + (metric === "cost" ? "" : " tokens") + "<extra></extra>"
  }], {
    margin: {l: 55, r: 20, b: 46, t: 12}, showlegend: false,
    xaxis: {...axis, range, type: "date", tickformat: "%b %d", ...ticks, showgrid: false},
    yaxis: {...axis, tickprefix: metric === "cost" ? "$" : "", gridcolor: "#e4ebee", rangemode: "tozero", tickformat: "~s", nticks: 5},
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
    label.append(element("span", name), element("b", display(t, metric)));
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

function elapsed(ms) {
  if (ms == null) return "Unknown";
  return Math.abs(ms) < 1000 ? ms + " ms" : (ms / 1000).toFixed(3) + " s";
}

function turnTiming(entry) {
  return timings[entry.session]?.[entry.turn];
}

function timeline(turn) {
  const box = element("section", null, "timeline");
  if (!turn) {
    box.append(element("p", "Timing unavailable for this turn."));
    return box;
  }
  const heading = element("div", null, "row");
  heading.append(element("h2", "Turn timeline"), element("span", "Full turn · " + turn.status));
  const summary = element("div", null, "durations");
  for (const [label, value] of [
    ["Elapsed", elapsed(turn.duration)], ["Summed tool time", elapsed(turn.summed)],
    ["Tool coverage", elapsed(turn.covered)], ["Unaccounted", elapsed(turn.remaining)],
    ["Peak concurrency", turn.peak ?? "Unknown"]
  ]) {
    const item = element("div");
    item.append(element("small", label), element("strong", value));
    summary.append(item);
  }
  box.append(heading, summary);
  if (turn.covered == null) {
    box.append(element("p", "Coverage unavailable · incomplete or inconsistent timing evidence."));
  }
  if (!turn.spans.length) {
    box.append(element("p", "No tool intervals recorded."));
    return box;
  }
  const viewport = element("div", null, "lanes");
  const chart = element("div");
  const info = element("p", "Select a tool to inspect its timestamps and source line.");
  info.setAttribute("role", "status");
  const zoom = element("select");
  zoom.setAttribute("aria-label", "Timeline zoom");
  for (const scale of [1, 2, 4, 8, 16]) zoom.add(new Option(scale + "×", scale));
  zoom.onchange = () => { chart.style.width = Number(zoom.value) * 100 + "%"; };
  heading.append(zoom);
  const extent = Math.max(1, turn.duration ?? 0, ...turn.spans.map(s => s.end ?? 0));
  const axis = element("div", null, "lane axis");
  const ticks = element("div", null, "row");
  for (let i = 0; i <= 4; i++) ticks.append(element("small", elapsed(Math.round(extent * i / 4))));
  axis.append(element("small", "Turn offset"), ticks);
  chart.append(axis);
  for (const s of turn.spans) {
    const label = s.category === "Command" ? "Shell command" : s.category;
    const lane = element("button", null, "lane");
    const track = element("span", null, "interval");
    if (s.start != null && s.end != null && s.end >= s.start && s.start >= 0) {
      const bar = element("span", null, "bar");
      bar.style.left = 100 * s.start / extent + "%";
      bar.style.width = 100 * (s.end - s.start) / extent + "%";
      if (s.category !== "Command") bar.classList.add("other");
      track.append(bar);
    } else {
      track.textContent = "Interval unavailable";
    }
    const evidence = label + " · line " + s.line + " · start " + elapsed(s.start)
      + " · end " + elapsed(s.end) + " · duration " + elapsed(s.duration);
    lane.title = evidence;
    lane.onclick = () => {
      chart.querySelector(".selected")?.classList.remove("selected");
      lane.classList.add("selected");
      info.textContent = evidence;
    };
    lane.append(element("span", label), track, element("span", elapsed(s.duration)));
    chart.append(lane);
  }
  viewport.append(chart);
  box.append(viewport, info);
  return box;
}

function detail(entries) {
  const row = element("tr", null, "detail");
  const cell = row.insertCell();
  cell.colSpan = 10;
  const table = element("table");
  const head = table.createTHead().insertRow();
  for (const label of ["Source line", "Time (UTC)", "Model", "Attribution", "Method",
                       "Input", "Cached", "Uncached", "Output", "Total", "Est. USD"]) {
    head.append(element("th", label));
  }
  const body = table.createTBody();
  for (const r of entries) {
    const tr = body.insertRow();
    for (const value of [r.line, r.day ? r.day + " " + r.clock : "Unknown", r.model,
                         r.attribution, r.method === "response" ? "Response" : "Counter delta",
                         fmt(r.input), fmt(r.cached), fmt(r.input - r.cached), fmt(r.output),
                         fmt(r.input + r.output), money(r.cost_nusd == null ? null : r.cost_nusd / 1e9)]) {
      tr.insertCell().textContent = value;
    }
  }
  cell.append(timeline(turnTiming(entries[0])), table);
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
  if (!session) {
    const timing = turnTiming(entries[0]);
    if (timing) first.append(element("small", elapsed(timing.duration) + " · " +
      timing.spans.length + " tool intervals"));
  }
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
    row.append(element("td", display(t, key), key === $("metric").value ? "active" : ""));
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

const prefix = demo ? "Synthetic demo · " : names ? "Private · " : "";
$("stamp").textContent = prefix + "Indexed " + indexed;
document.title = prefix + document.title;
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


function healthSection(title, counts) {
  const section = element("section");
  section.append(element("h2", title));
  if (!counts.length) section.append(element("p", "No discrepancies recorded"));
  for (const [label, count] of counts) {
    const row = element("div", null, "row");
    row.append(element("span", label), element("strong", fmt(count)));
    section.append(row);
  }
  $("health").querySelector(".breakdown").append(section);
}

healthSection("Index v" + health.version, [
  ["Files", health.files], ["Unidentified files", health.unidentified],
  ["Sessions without usage", coverage.sessions - coverage.usable],
  ["Partial sessions", coverage.partial]
]);
healthSection("Records across all files", [
  ["Unknown events", health.records.unknown], ["Malformed lines", health.records.malformed],
  ["Pending lines", health.records.pending], ["Rejected usage records", health.records.rejected]
]);
healthSection("Sessions by issue", health.issues);
