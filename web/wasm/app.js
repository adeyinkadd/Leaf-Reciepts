import init, { RelateDb } from "../vendor/relate-wasm/relate.js";

const TONE = { "#1a7f37": "#3fb86a", "#bf8700": "#e0a82e", "#cf222e": "#ef5b64", "#8250df": "#a98bf0",
  "#afb8c1": "#7f8a84", "#8c959f": "#6b7871", "#d0d7de": "#4a5a52" };
const tone = (c) => TONE[c] || c;

const $ = (s) => document.querySelector(s);
const el = (t, cls, txt) => { const n = document.createElement(t);
  if (cls) n.className = cls; if (txt !== undefined) n.textContent = txt; return n; };
const esc = (s) => String(s === null || s === undefined ? "" : s);

let DB = null, B = null;

/* ------------------------------------------------------------- engine */
function run(cypher, params) {
  const res = JSON.parse(DB.execute(cypher, params ? JSON.stringify(params) : null));
  if (res.error) throw new Error(res.error);
  return res.rows || [];
}

const BANNED = ["create ", "delete ", "merge ", "set ", "remove ", "drop ", "detach "];
const STARTS = ["match", "optional match", "with", "unwind", "return", "call"];
function guard(cypher) {
  const c = cypher.trim().toLowerCase();
  if (!STARTS.some((s) => c.startsWith(s))) return "that is not a read query";
  if (BANNED.some((b) => c.includes(b))) return "the query contains a write verb";
  return null;
}

const step = (t) => { const n = $("#ld-step"); if (n) n.textContent = t; };
const PLAIN = {
  VERIFIED: "Confirmed. A person checked this claim against a published paper.",
  DISPUTED: "Disputed. The studies disagree, so this is not settled.",
  REJECTED: "Rejected. The evidence says this claim is not true.",
  INCONCLUSIVE: "Inconclusive. It has been studied, but there is no clear answer.",
  UNASSESSED: "Not checked yet. Nobody has reviewed the evidence for this claim.",
  HYPOTHESIS: "Only a prediction. A computer suggested it, but there is no evidence behind it yet."
};
const nextPaint = () => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 0)));

async function boot() {
  const t0 = performance.now();
  await init();
  step("Reading the evidence bundle");
  B = await (await fetch("bundle.json")).json();
  const tLoad = performance.now();
  step("Building the graph in this tab");
  await nextPaint();
  DB = new RelateDb();
  for (const [cypher, params] of B.statements) {
    const res = JSON.parse(DB.execute(cypher, JSON.stringify(params)));
    if (res.error) throw new Error(res.error + " :: " + cypher.slice(0, 80));
  }
  const t1 = performance.now();
  step("Drawing the page");
  const n = run("MATCH (n) RETURN count(n) AS c")[0].c;
  const e = run("MATCH ()-[r]->() RETURN count(r) AS c")[0].c;
  $("#meta").textContent =
    `Ready. ${n} items and ${e} links loaded in your browser in ${((t1 - t0) / 1000).toFixed(1)} seconds.`;

  const lg = $("#legend");
  const styles = {};
  for (const v of Object.values(B.links)) styles[v.tag] = v.style;
  for (const v of Object.values(B.species_hops)) styles[v.tag] = v.style;
  for (const v of Object.values(B.disease_hops)) styles[v.tag] = v.style;
  for (const [tag, st] of Object.entries(styles)) {
    const c = el("span", "chip"); const sw = el("span", "swatch");
    sw.style.borderTopColor = tone(st.colour); sw.style.borderTopStyle = st.line;
    c.append(sw, el("span", null, tag)); lg.append(c);
  }
  fill("#compounds", run(
    "MATCH (c:Compound) WHERE c.role = 'anchor' " +
    "RETURN c.key AS key, coalesce(c.display_name, c.name) AS name ORDER BY name"));
  fill("#targets", run(
    "MATCH (t:Target) RETURN t.key AS key, t.name AS name ORDER BY name"));
  showGraph("compounds:2");
}

function fill(sel, rows) {
  const dl = $(sel);
  rows.forEach((r) => { const o = el("option"); o.value = r.name;
                        o.dataset.key = r.key; dl.append(o); });
}
function keyFor(sel, value) {
  const hit = [...$(sel).options].find((o) => o.value === value);
  if (hit) return hit.dataset.key;
  if (value.includes(":")) return value;
  const rows = run(
    "MATCH (n) WHERE (n:Compound OR n:Target OR n:Species) AND " +
    "(toLower(coalesce(n.display_name,'')) CONTAINS $t OR " +
    " toLower(coalesce(n.name,'')) CONTAINS $t OR " +
    " toLower(coalesce(n.gene_symbol,'')) CONTAINS $t) RETURN n.key AS key LIMIT 1",
    { t: value.toLowerCase() });
  return rows.length ? rows[0].key : null;
}

/* ------------------------------------------------------- claim checker */
const STRENGTH = { VERIFIED: 6, DISPUTED: 5, INCONCLUSIVE: 4, UNASSESSED: 3,
                   HYPOTHESIS: 2, REJECTED: 1 };
const tagEl = (tag) => el("span", "tag " + (tag || "UNASSESSED"), tag || "NO LINK");
function pmidLink(p) {
  if (!p) return null;
  const a = el("a", null, "PMID " + p);
  a.href = "https://pubmed.ncbi.nlm.nih.gov/" + encodeURIComponent(p) + "/";
  a.target = "_blank"; a.rel = "noopener noreferrer";
  return a;
}
const nameOf = (key) => {
  const r = run("MATCH (n {key:$k}) RETURN coalesce(n.display_name, n.name) AS n",
                { k: key });
  return r.length ? r[0].n : key;
};

const acc = (title, meta, nodes, open) => {
  const d = el("details", "acc"); if (open) d.open = true;
  const s = el("summary"); s.append(el("span", "acc-t", title));
  if (meta) s.append(el("span", "acc-m", meta));
  s.append(el("span", "chev", "")); d.append(s);
  const b = el("div", "acc-body"); nodes.forEach((n) => b.append(n)); d.append(b);
  return d;
};

function check(ckey, tkey) {
  const out = $("#card"); out.textContent = "";
  const link = B.links[ckey + "|" + tkey];
  if (!link) {
    out.append(el("p", "empty", "no link of any kind between these two in the graph"));
    return;
  }
  const h = el("div", "claim");
  h.append(tagEl(link.tag), el("span", null, `  ${nameOf(ckey)}  →  ${nameOf(tkey)}`));
  out.append(h);
  if (PLAIN[link.tag]) out.append(el("p", "plain", PLAIN[link.tag]));
  out.append(el("div", "reason", link.reason));
  const src = [];
  link.citations.forEach((c) => {
    const d = el("div", "cite"); const a = pmidLink(c.pmid);
    if (a) d.append(a, el("span", null, " — " + esc(c.citation)));
    else d.append(el("span", null, esc(c.citation)));
    if (c.key_finding) d.append(el("div", null, esc(c.key_finding)));
    if (c.verified_by) d.append(el("div", "empty",
      `signed off by ${esc(c.verified_by)} on ${esc(c.verification_date)}`));
    src.push(d);
  });
  link.detail.forEach((t) => src.push(el("div", "empty", t)));
  if (link.tag === "HYPOTHESIS") out.append(el("div", "refusal",
    "This is a prediction, not a finding, so the page will not state it as fact."));
  if (src.length) out.append(acc("Published source", link.citations.length ? link.citations.length + " cited" : "", src, true));

  const rows = run(
    "MATCH (c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)-[:EVIDENCE_FOR_TARGET]->(t:Target) " +
    "WHERE c.key = $c AND t.key = $t " +
    "RETURN e.evidence_id AS id, e.assessment AS assessment, e.study_type AS study, " +
    "e.pmid AS pmid, e.key_finding AS finding", { c: ckey, t: tkey });
  if (rows.length) {
    const tb = el("table");
    tb.innerHTML = "<tr><th>row</th><th>status</th><th>study</th><th>PMID</th>" +
                   "<th>finding</th></tr>";
    rows.sort((a, b) => (STRENGTH[b.assessment] || 0) - (STRENGTH[a.assessment] || 0));
    rows.forEach((r) => {
      const tr = el("tr");
      tr.append(el("td", null, "ev" + r.id));
      const td = el("td"); td.append(tagEl(r.assessment)); tr.append(td);
      tr.append(el("td", null, esc(r.study) || "—"));
      const p = el("td"); p.append(pmidLink(r.pmid) || el("span", null, "—"));
      tr.append(p);
      tr.append(el("td", null, esc(r.finding).slice(0, 160)));
      tb.append(tr);
    });
    out.append(acc("Individual studies", String(rows.length), [tb]));
  }

  // paths: plant -> compound -> target -> disease, weakest hop wins
  const plants = run("MATCH (c:Compound)-[:ISOLATED_FROM]->(s:Species) WHERE c.key=$k " +
                     "RETURN s.key AS key, s.name AS name ORDER BY name", { k: ckey });
  const dis = run("MATCH (t:Target)-[:RELEVANT_TO_DISEASE]->(d:Disease) WHERE t.key=$k " +
                  "RETURN d.key AS key, d.name AS name", { k: tkey });
  const pathBoxes = [];
  plants.forEach((s) => {
    (dis.length ? dis : [null]).forEach((d) => {
      const hops = [], labels = [s.name];
      hops.push({ kind: "compound->species",
                  ...(B.species_hops[ckey + "|" + s.key] || { tag: null, reason: "—" }) });
      labels.push(nameOf(ckey), nameOf(tkey));
      hops.push({ kind: "compound->target", tag: link.tag, reason: link.reason });
      if (d) {
        hops.push({ kind: "target->disease",
                    ...(B.disease_hops[tkey + "|" + d.key] || { tag: null, reason: "—" }) });
        labels.push(d.name);
      }
      const weakest = hops.reduce((a, b) =>
        (STRENGTH[a.tag] || 0) <= (STRENGTH[b.tag] || 0) ? a : b);
      const box = el("div", "path");
      const head = el("div", "path-head");
      head.append(tagEl(weakest.tag), el("span", null, "  " + labels.join("  →  ")));
      box.append(head);
      hops.forEach((h) => {
        const row = el("div", "hop");
        row.append(el("span", null, h.kind), el("b", null, h.tag || "NO LINK"),
                   el("span", null, h.reason));
        box.append(row);
      });
      if (weakest.tag !== "VERIFIED") box.append(el("div", "empty",
        `Not asserted: weakest hop is ${weakest.tag} (${weakest.kind}).`));
      pathBoxes.push(box);
    });
  });
  if (pathBoxes.length) out.append(acc("How the plant connects to the disease", pathBoxes.length + (pathBoxes.length > 1 ? " paths" : " path"), pathBoxes));

  const dep = B.dependents[ckey + "|" + tkey];
  if (dep) out.append(acc("Other claims that rely on this one", String(dep.length), [el("div", "warn",
    `${dep.length} proposed lead(s) depend on this link: ` +
    dep.map((d) => `hyp ${d.hypothesis_id} (${d.subject})`).join(", ") +
    ". If this link were wrong, every one of them would lose its basis.")]));
  showGraph(ckey);
}

$("#check-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const ck = keyFor("#compounds", $("#c-in").value);
  const tk = keyFor("#targets", $("#t-in").value);
  if (!ck || !tk) { $("#card").textContent = "could not find that in the graph"; return; }
  try { check(ck, tk); } catch (err) { $("#card").textContent = err.message; }
});
document.querySelectorAll(".ex").forEach((b) => b.addEventListener("click", () => {
  $("#c-in").value = nameOf(b.dataset.c); $("#t-in").value = nameOf(b.dataset.t);
  check(b.dataset.c, b.dataset.t);
}));

/* ---------------------------------------------------------- raw Cypher */
$("#cy-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const out = $("#cy-out"); out.textContent = "";
  const cypher = $("#cy-in").value;
  const bad = guard(cypher);
  if (bad) { out.append(el("div", "warn", "Refused to run — " + bad)); return; }
  let rows;
  try { rows = run(cypher); }
  catch (err) { out.append(el("div", "warn", err.message)); return; }
  out.append(el("div", "empty", rows.length + " row(s)"));
  out.append(Object.assign(el("pre"),
    { textContent: JSON.stringify(rows.slice(0, 60), null, 1) }));
  const ids = rows.flatMap((r) => Object.entries(r)
    .filter(([k, v]) => k.toLowerCase().includes("evidence_id") && Number.isInteger(v))
    .map(([, v]) => v));
  if (ids.length) {
    const counts = {};
    [...new Set(ids)].forEach((i) => {
      const a = run("MATCH (e:Evidence {evidence_id:$i}) RETURN e.assessment AS a",
                    { i });
      if (a.length) counts[a[0].a] = (counts[a[0].a] || 0) + 1;
    });
    const all = Object.keys(counts).length === 1 && counts.VERIFIED;
    out.append(el("div", all ? "cite" : "warn",
      "Independent re-read of the evidence rows in this answer: " +
      Object.entries(counts).map(([k, v]) => `${k} ${v}`).join(", ") +
      (all ? "" : " — only VERIFIED rows carry a human sign-off.")));
  }
});

/* ---------------------------------------------------------- graph view */
const COLS = ["Species", "Compound", "Target", "Disease"];
function showGraph(key) {
  const svg = $("#graph"); svg.textContent = "";
  const nodes = {}, edges = [];
  const add = (k) => {
    if (k && !nodes[k]) {
      const r = run("MATCH (n {key:$k}) RETURN labels(n)[0] AS label, " +
                    "coalesce(n.display_name, n.name) AS name", { k });
      if (r.length) nodes[k] = { key: k, label: r[0].label, name: r[0].name };
    }
  };
  const focus = run("MATCH (n {key:$k}) RETURN labels(n)[0] AS label", { k: key });
  if (!focus.length) return;
  add(key);
  let cks = [];
  if (focus[0].label === "Compound") cks = [key];
  else if (focus[0].label === "Species")
    cks = run("MATCH (c:Compound)-[:ISOLATED_FROM]->(s:Species) WHERE s.key=$k " +
              "RETURN c.key AS k", { k: key }).map((r) => r.k);
  else if (focus[0].label === "Target")
    cks = run("MATCH (c:Compound)-[:HAS_EVIDENCE]->(:Evidence)-[:EVIDENCE_FOR_TARGET]" +
              "->(t:Target) WHERE t.key=$k RETURN DISTINCT c.key AS k",
              { k: key }).map((r) => r.k);
  cks.slice(0, 25).forEach((ck) => {
    add(ck);
    run("MATCH (c:Compound)-[:ISOLATED_FROM]->(s:Species) WHERE c.key=$k " +
        "RETURN s.key AS k", { k: ck }).forEach((s) => {
      add(s.k);
      const h = B.species_hops[ck + "|" + s.k] || { tag: null, reason: "—",
                                                    style: { colour: "#d0d7de", line: "dotted" } };
      edges.push({ src: s.k, dst: ck, kind: "ISOLATED_FROM", ...h });
    });
    run("MATCH (c:Compound)-[:HAS_EVIDENCE]->(:Evidence)-[:EVIDENCE_FOR_TARGET]->(t:Target) " +
        "WHERE c.key=$k RETURN DISTINCT t.key AS k", { k: ck })
      .concat(run("MATCH (c:Compound)-[:SUBJECT_OF]->(h:Hypothesis)-[:PREDICTS_TARGET]" +
                  "->(t:Target) WHERE c.key=$k AND h.status='proposed' " +
                  "RETURN DISTINCT t.key AS k", { k: ck }))
      .forEach((t) => {
        const link = B.links[ck + "|" + t.k];
        if (!link) return;
        add(t.k);
        edges.push({ src: ck, dst: t.k, kind: "ACTS_ON", ...link });
        run("MATCH (t:Target)-[:RELEVANT_TO_DISEASE]->(d:Disease) WHERE t.key=$k " +
            "RETURN d.key AS k", { k: t.k }).forEach((d) => {
          add(d.k);
          const h = B.disease_hops[t.k + "|" + d.k];
          if (h) edges.push({ src: t.k, dst: d.k, kind: "RELEVANT_TO_DISEASE", ...h });
        });
      });
  });

  const list = Object.values(nodes);
  const byCol = COLS.map((c) => list.filter((n) => n.label === c));
  const rowH = 34, boxW = 190, colGap = 110, padX = 20, padY = 40;
  const height = padY + Math.max(1, ...byCol.map((c) => c.length)) * rowH + 20;
  const width = padX * 2 + COLS.length * boxW + (COLS.length - 1) * colGap;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", width); svg.setAttribute("height", height);
  const NS = "http://www.w3.org/2000/svg";
  const pos = {};
  byCol.forEach((col, ci) => {
    const x = padX + ci * (boxW + colGap);
    if (col.length) {
      const t = document.createElementNS(NS, "text");
      t.setAttribute("x", x); t.setAttribute("y", 20);
      t.setAttribute("class", "col-label"); t.textContent = COLS[ci];
      svg.append(t);
    }
    col.forEach((n, i) => {
      const y = padY + i * rowH;
      pos[n.key] = { x, y, w: boxW };
      const r = document.createElementNS(NS, "rect");
      r.setAttribute("x", x); r.setAttribute("y", y);
      r.setAttribute("width", boxW); r.setAttribute("height", 24);
      r.setAttribute("rx", 6); r.setAttribute("class", "node-box");
      if (n.key === key) r.setAttribute("stroke-width", "2");
      svg.append(r);
      const lab = document.createElementNS(NS, "text");
      lab.setAttribute("x", x + 8); lab.setAttribute("y", y + 16);
      lab.setAttribute("class", "node-label");
      lab.textContent = (n.name || n.key).slice(0, 28);
      svg.append(lab);
    });
  });
  edges.forEach((e) => {
    const a = pos[e.src], b = pos[e.dst];
    if (!a || !b) return;
    const p = document.createElementNS(NS, "path");
    const x1 = a.x + a.w, y1 = a.y + 12, x2 = b.x, y2 = b.y + 12, mx = (x1 + x2) / 2;
    p.setAttribute("d", `M ${x1} ${y1} C ${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`);
    p.setAttribute("fill", "none");
    p.setAttribute("stroke", tone((e.style && e.style.colour) || "#d0d7de"));
    p.setAttribute("stroke-width", e.tag === "VERIFIED" ? 3 : 2);
    if (e.style && e.style.line === "dashed") p.setAttribute("stroke-dasharray", "6 4");
    if (e.style && e.style.line === "dotted") p.setAttribute("stroke-dasharray", "2 4");
    p.setAttribute("class", "edge");
    p.addEventListener("mouseenter", () => {
      $("#edge-detail").textContent = `${e.kind}: ${e.tag || "no link"} — ${e.reason}`;
    });
    svg.append(p);
  });
  $("#edge-detail").textContent = "hover an edge to see why it carries that tag";
}

$("#focus-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const k = keyFor("#compounds", $("#focus-in").value) ||
            keyFor("#targets", $("#focus-in").value);
  if (k) showGraph(k);
});

boot().then(() => {
  const l = $("#loader");
  if (l) { l.classList.add("done"); setTimeout(() => l.remove(), 400); }
}).catch((e) => {
  $("#meta").textContent = "could not start the engine: " + e.message;
  const l = $("#loader");
  if (l) {
    l.classList.add("failed");
    $(".ld-title").textContent = "The engine could not start";
    step(e.message + ". Try a hard refresh, or use a current Chrome, Edge, Firefox or Safari.");
    $(".ld-ring").style.display = "none";
  }
});
