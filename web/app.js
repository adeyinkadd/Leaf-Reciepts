"use strict";
const TONE = { "#1a7f37": "#3fb86a", "#bf8700": "#e0a82e", "#cf222e": "#ef5b64", "#8250df": "#a98bf0",
  "#afb8c1": "#7f8a84", "#8c959f": "#6b7871", "#d0d7de": "#4a5a52" };
const tone = (c) => TONE[c] || c;
const $ = (s) => document.querySelector(s);
const el = (t, cls, txt) => { const n = document.createElement(t);
  if (cls) n.className = cls; if (txt !== undefined) n.textContent = txt; return n; };
const esc = (s) => String(s === null || s === undefined ? "" : s);

async function api(path) {
  const r = await fetch(path);
  if (!r.ok) { let m = "request failed"; try { m = (await r.json()).error || m; }
               catch (e) {} throw new Error(m); }
  return r.json();
}

/* ---------------------------------------------------------------- meta */
let LEGEND = {};
async function boot() {
  const m = await api("/api/meta");
  LEGEND = m.legend;
  const n = m.counts.nodes, e = m.counts.edges;
  $("#meta").textContent =
    `${m.counts.total_nodes} nodes (` +
    Object.keys(n).sort().map((k) => `${k} ${n[k]}`).join(", ") +
    `), ${m.counts.total_edges} relationships — single file, ` +
    `${Math.round(m.store_bytes / 1024)} KB`;
  $("#store-name").textContent = m.store;
  const lg = $("#legend");
  for (const [tag, st] of Object.entries(LEGEND)) {
    if (tag === "null" || tag === "None") continue;
    const c = el("span", "chip");
    const sw = el("span", "swatch");
    sw.style.borderTopColor = tone(st.colour);
    sw.style.borderTopStyle = st.line;
    c.append(sw, el("span", null, tag));
    lg.append(c);
  }
  fill("#compounds", m.picks.Compound);
  fill("#targets", m.picks.Target);
  if (m.llm_enabled) $("#llm-panel").hidden = false;
}
function fill(sel, rows) {
  const dl = $(sel);
  rows.forEach((r) => { const o = el("option"); o.value = r.name; dl.append(o); });
}

/* ------------------------------------------------------- claim checker */
function tagEl(tag) { return el("span", "tag " + (tag || "UNASSESSED"), tag || "NO LINK"); }

function pmidLink(p) {
  if (!p) return null;
  const a = el("a", null, "PMID " + p);
  a.href = "https://pubmed.ncbi.nlm.nih.gov/" + encodeURIComponent(p) + "/";
  a.target = "_blank"; a.rel = "noopener noreferrer";
  return a;
}

function renderPath(p) {
  const box = el("div", "path");
  const head = el("div", "path-head");
  head.append(tagEl(p.tag), el("span", null, "  " + p.labels.join("  →  ")));
  box.append(head);
  p.hops.forEach((h) => {
    const row = el("div", "hop");
    row.append(el("span", null, h.kind), el("b", null, h.tag || "NO LINK"),
               el("span", null, h.reason));
    box.append(row);
    h.citations.forEach((c) => {
      const d = el("div", "cite");
      const a = pmidLink(c.pmid);
      if (a) { d.append(a, el("span", null, " — " + esc(c.citation))); }
      else d.append(el("span", null, esc(c.citation)));
      box.append(d);
    });
  });
  if (!p.asserted) {
    box.append(el("div", "empty",
      "Not asserted: the chain is only as good as its weakest hop."));
  }
  return box;
}

const acc = (title, meta, nodes, open) => {
  const d = el("details", "acc"); if (open) d.open = true;
  const s = el("summary"); s.append(el("span", "acc-t", title));
  if (meta) s.append(el("span", "acc-m", meta));
  s.append(el("span", "chev", "")); d.append(s);
  const b = el("div", "acc-body"); nodes.forEach((n) => b.append(n)); d.append(b);
  return d;
};

function renderCard(card) {
  const out = $("#card");
  out.textContent = "";
  if (card.error) { out.append(el("p", "empty", card.error)); return; }
  const h = el("div", "claim");
  h.append(tagEl(card.tag), el("span", null,
    `  ${card.compound.name}  →  ${card.target.name}`));
  out.append(h, el("div", "reason", card.reason));

  const src = [];
  card.citations.forEach((c) => {
    const d = el("div", "cite");
    const a = pmidLink(c.pmid);
    if (a) d.append(a, el("span", null, " — " + esc(c.citation)));
    else d.append(el("span", null, esc(c.citation)));
    if (c.key_finding) d.append(el("div", null, esc(c.key_finding)));
    if (c.verified_by) d.append(el("div", "empty",
      `signed off by ${esc(c.verified_by)} on ${esc(c.verification_date)}`));
    src.push(d);
  });
  card.detail.forEach((t) => src.push(el("div", "empty", t)));
  if (card.refusal) out.append(el("div", "refusal", "Refusal: " + card.refusal));
  if (src.length) out.append(acc("Source", card.citations.length ? card.citations.length + " cited" : "", src, true));

  if (card.evidence.length) {
    const t = el("table");
    t.innerHTML = "<tr><th>row</th><th>status</th><th>study</th><th>PMID</th>" +
                  "<th>finding</th></tr>";
    card.evidence.forEach((e) => {
      const tr = el("tr");
      tr.append(el("td", null, "ev" + e.evidence_id));
      const td = el("td"); td.append(tagEl(e.assessment)); tr.append(td);
      tr.append(el("td", null, esc(e.study_type) || "—"));
      const p = el("td"); const a = pmidLink(e.pmid); p.append(a || el("span", null, "—"));
      tr.append(p);
      tr.append(el("td", null, esc(e.key_finding).slice(0, 160)));
      t.append(tr);
    });
    out.append(acc("Evidence rows", String(card.evidence.length), [t]));
  }
  if (card.paths.length) {
    out.append(acc("Path, hop by hop", card.paths.length + (card.paths.length > 1 ? " paths" : " path"),
      card.paths.map((p) => renderPath(p))));
  }
  if (card.dependents.length) {
    const d = el("div", "warn");
    d.textContent = `${card.dependents.length} proposed lead(s) depend on this link: ` +
      card.dependents.map((x) => `hyp ${x.hypothesis_id} (${x.subject})`).join(", ") +
      ". If this link were wrong, every one of them would lose its basis.";
    out.append(acc("Leads that depend on this link", String(card.dependents.length), [d]));
  }
  drawGraph(card.compound.key);
}

$("#check-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#card").textContent = "checking…";
  try {
    renderCard(await api("/api/check?compound=" +
      encodeURIComponent($("#c-in").value) + "&target=" +
      encodeURIComponent($("#t-in").value)));
  } catch (err) { $("#card").textContent = err.message; }
});
document.querySelectorAll(".ex").forEach((b) => b.addEventListener("click", () => {
  $("#c-in").value = b.dataset.c; $("#t-in").value = b.dataset.t;
  $("#check-form").dispatchEvent(new Event("submit"));
}));

/* ------------------------------------------------------------- explore */
$("#search-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const box = $("#results"); box.textContent = "";
  let res;
  try { res = (await api("/api/search?q=" +
        encodeURIComponent($("#q-in").value))).results; }
  catch (err) { box.append(el("span", "empty", err.message)); return; }
  if (!res.length) { box.append(el("span", "empty", "nothing matched")); return; }
  res.forEach((r) => {
    const b = el("button", "result", r.name);
    b.append(el("span", "lab", r.label + (r.gene_symbol ? " · " + r.gene_symbol : "")));
    b.addEventListener("click", () => showPaths(r.key));
    box.append(b);
  });
});

async function showPaths(key) {
  const box = $("#paths"); box.textContent = "loading…";
  const data = await api("/api/paths?key=" + encodeURIComponent(key));
  box.textContent = "";
  if (!data.paths.length) box.append(el("p", "empty",
    "no plant → compound → target path through this node"));
  data.paths.slice(0, 25).forEach((p) => box.append(renderPath(p)));
  drawGraph(key);
}

/* ---------------------------------------------------------- graph view */
const COLS = ["Species", "Compound", "Target", "Disease"];
async function drawGraph(key) {
  const svg = $("#graph");
  svg.textContent = "";
  let data;
  try { data = await api("/api/graph?key=" + encodeURIComponent(key)); }
  catch (e) { return; }
  if (!data.nodes.length) return;

  const byCol = COLS.map((c) => data.nodes.filter((n) => n.label === c));
  const rowH = 34, boxW = 190, colGap = 110, padX = 20, padY = 40;
  const height = padY + Math.max(1, ...byCol.map((c) => c.length)) * rowH + 20;
  const width = padX * 2 + COLS.length * boxW + (COLS.length - 1) * colGap;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  const NS = "http://www.w3.org/2000/svg";
  const pos = {};
  byCol.forEach((col, ci) => {
    const x = padX + ci * (boxW + colGap);
    const t = document.createElementNS(NS, "text");
    t.setAttribute("x", x); t.setAttribute("y", 20);
    t.setAttribute("class", "col-label");
    t.textContent = COLS[ci];
    if (col.length) svg.append(t);
    col.forEach((n, i) => {
      const y = padY + i * rowH;
      pos[n.key] = { x, y, w: boxW, h: 24 };
      const r = document.createElementNS(NS, "rect");
      r.setAttribute("x", x); r.setAttribute("y", y);
      r.setAttribute("width", boxW); r.setAttribute("height", 24);
      r.setAttribute("rx", 6); r.setAttribute("class", "node-box");
      if (n.key === data.focus) r.setAttribute("stroke-width", "2");
      svg.append(r);
      const lab = document.createElementNS(NS, "text");
      lab.setAttribute("x", x + 8); lab.setAttribute("y", y + 16);
      lab.setAttribute("class", "node-label");
      lab.textContent = (n.name || n.key).slice(0, 28);
      svg.append(lab);
    });
  });
  data.edges.forEach((e) => {
    const a = pos[e.src], b = pos[e.dst];
    if (!a || !b) return;
    const line = document.createElementNS(NS, "path");
    const x1 = a.x + a.w, y1 = a.y + 12, x2 = b.x, y2 = b.y + 12;
    const mx = (x1 + x2) / 2;
    line.setAttribute("d", `M ${x1} ${y1} C ${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`);
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", tone(e.style.colour));
    line.setAttribute("stroke-width", e.tag === "VERIFIED" ? 3 : 2);
    if (e.style.line === "dashed") line.setAttribute("stroke-dasharray", "6 4");
    if (e.style.line === "dotted") line.setAttribute("stroke-dasharray", "2 4");
    line.setAttribute("class", "edge");
    line.addEventListener("mouseenter", () => {
      $("#edge-detail").textContent =
        `${e.kind}: ${e.tag || "no link"} — ${e.reason}`;
    });
    svg.append(line);
  });
  $("#edge-detail").textContent = "hover an edge to see why it carries that tag";
}

/* --------------------------------------------------------- free text */
const askForm = $("#ask-form");
if (askForm) askForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const out = $("#ask-out"); out.textContent = "thinking…";
  const r = await fetch("/api/ask", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: $("#ask-in").value }) });
  const d = await r.json();
  out.textContent = "";
  if (d.error) { out.append(el("div", "warn", d.error)); return; }
  if (d.refused) {
    out.append(el("div", "warn", "Refused to run: " + d.refused));
    out.append(Object.assign(el("pre"), { textContent: d.cypher })); return;
  }
  out.append(Object.assign(el("pre"), { textContent: d.cypher }));
  out.append(Object.assign(el("pre"),
    { textContent: JSON.stringify(d.rows.slice(0, 40), null, 1) }));
  const rec = d.reconciliation;
  if (rec && rec.checked) {
    const line = `Independent re-read of the ${rec.checked} evidence row(s) in this ` +
      `answer: ` + Object.entries(rec.counts).map(([k, v]) => `${k} ${v}`).join(", ");
    out.append(el("div", rec.all_verified ? "cite" : "warn", line +
      (rec.all_verified ? "" :
        " — only rows marked VERIFIED carry a sign-off; the rest are not findings.")));
  }
  if (d.hypothesis_warning) out.append(el("div", "refusal",
    "Rows backed only by a Hypothesis node are untested predictions, not facts."));
});

boot().catch((e) => { $("#meta").textContent = "could not reach the server: " + e.message; });
