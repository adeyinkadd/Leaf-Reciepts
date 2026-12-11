"""Evidence-aware graph access and link tagging over a Relate single-file store.

Every LINK gets exactly one of six tags:

  VERIFIED      a human signed off at least one primary-source evidence row for this
                link and no signed row refutes it. A citation is always available.
  DISPUTED      signed evidence both supports and refutes it, or the stored Claim node
                records current_synthesis = 'disputed'.
  REJECTED      reviewed and did not hold: every row was rejected at sign-off, retired
                by supersession, or the only signed row refutes the link.
  INCONCLUSIVE  real evidence exists but it is weak or mixed - typically a secondary
                source that was never traced to a primary paper.
  UNASSESSED    evidence rows exist that nobody has reviewed.
  HYPOTHESIS    no evidence: either an untested structural-analogy prediction, or only
                computational similarity transfers. Never stated as fact.

A PATH is tagged hop by hop and takes the tag of its weakest hop.
"""
from __future__ import annotations

import atexit
import os
import threading
import weakref
from pathlib import Path as _FsPath

import relate

# Relate's Connection closes itself in __del__, which can fire during interpreter
# shutdown - after the Python runtime the Rust extension needs is already gone, which
# surfaces as a panic traceback after a clean run. Closing every live handle at exit
# keeps that off the user's screen.
_OPEN = weakref.WeakSet()


@atexit.register
def _close_all():
    for g in list(_OPEN):
        try:
            g.close()
        except Exception:
            pass

__all__ = ["Graph", "Hop", "Path", "Refusal", "TAGS", "STRENGTH", "TAG_STYLE",
           "DEFAULT_STORE"]

DEFAULT_STORE = _FsPath(__file__).resolve().parent.parent / "data" / "nigerian_kg.rl"

TAGS = ("VERIFIED", "DISPUTED", "INCONCLUSIVE", "UNASSESSED", "REJECTED", "HYPOTHESIS")

# strongest -> weakest. Only VERIFIED is assertable. REJECTED is last because it is the
# one state where the link was checked and found not to hold.
STRENGTH = {"VERIFIED": 6, "DISPUTED": 5, "INCONCLUSIVE": 4,
            "UNASSESSED": 3, "HYPOTHESIS": 2, "REJECTED": 1, None: 0}

TAG_STYLE = {
    "VERIFIED":     {"colour": "#1a7f37", "line": "solid",  "label": "verified"},
    "DISPUTED":     {"colour": "#bf8700", "line": "solid",  "label": "disputed"},
    "REJECTED":     {"colour": "#cf222e", "line": "solid",  "label": "rejected"},
    "INCONCLUSIVE": {"colour": "#8250df", "line": "solid",  "label": "inconclusive"},
    "UNASSESSED":   {"colour": "#afb8c1", "line": "solid",  "label": "unassessed"},
    "HYPOTHESIS":   {"colour": "#8c959f", "line": "dashed", "label": "hypothesis"},
    None:           {"colour": "#d0d7de", "line": "dotted", "label": "no link"},
}


class Refusal(Exception):
    """Raised when the agent is asked to state something it cannot stand behind."""


class Hop:
    """One edge of an answer, with its tag and the evidence behind it."""

    def __init__(self, kind, src, dst, tag, reason, citations=None, detail=None):
        self.kind, self.src, self.dst = kind, src, dst
        self.tag, self.reason = tag, reason
        self.citations = list(citations or [])
        self.detail = list(detail or [])
        self.evidence = []
        self.claims = []
        self.hypotheses = []

    @property
    def style(self):
        return TAG_STYLE.get(self.tag, TAG_STYLE[None])

    def state_as_fact(self):
        if self.tag == "HYPOTHESIS":
            raise Refusal("%s -> %s is a HYPOTHESIS (%s). It is a prediction, not a "
                          "finding, and is not stated as fact."
                          % (self.src, self.dst, self.reason))
        if self.tag != "VERIFIED":
            raise Refusal("%s -> %s is %s (%s). Not asserted."
                          % (self.src, self.dst, self.tag, self.reason))
        return "%s -> %s" % (self.src, self.dst)

    def as_dict(self):
        return {"kind": self.kind, "src": self.src, "dst": self.dst, "tag": self.tag,
                "reason": self.reason, "style": self.style,
                "citations": [{"pmid": c.get("pmid"), "citation": c.get("citation"),
                               "key_finding": c.get("key_finding"),
                               "verified_by": c.get("verified_by"),
                               "verification_date": c.get("verification_date"),
                               "evidence_id": c.get("evidence_id")}
                              for c in self.citations],
                "detail": [d for d in self.detail if isinstance(d, str)]}


class Path:
    def __init__(self, hops, labels=None):
        self.hops = [h for h in hops if h is not None]
        self.labels = labels or []

    @property
    def weakest(self):
        return min(self.hops, key=lambda h: STRENGTH[h.tag])

    @property
    def tag(self):
        return self.weakest.tag if self.hops else None

    def state_as_fact(self):
        if self.tag != "VERIFIED":
            raise Refusal("path is %s at its weakest hop (%s: %s). Not asserted."
                          % (self.tag, self.weakest.kind, self.weakest.reason))
        return " -> ".join(self.labels)

    def as_dict(self):
        return {"tag": self.tag, "labels": self.labels,
                "style": TAG_STYLE.get(self.tag, TAG_STYLE[None]),
                "hops": [h.as_dict() for h in self.hops],
                "asserted": self.tag == "VERIFIED"}


class Graph:
    """Read-only access to the Relate store, plus the tagging rules."""

    def __init__(self, path=None, read_only=True):
        path = str(path or os.environ.get("RELATE_STORE") or DEFAULT_STORE)
        if not os.path.exists(path):
            raise FileNotFoundError(
                "Relate store not found at %s. Rebuild it with:\n"
                "    python tools/load_relate.py" % path)
        self.path = path
        self._lock = threading.RLock()
        self.conn = relate.connect(path, read_only=read_only)
        _OPEN.add(self)

    def close(self):
        conn, self.conn = getattr(self, "conn", None), None
        _OPEN.discard(self)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def q(self, cypher, params=None):
        with self._lock:
            return [dict(r) for r in self.conn.execute(cypher, params or {})]

    def counts(self):
        nodes = {r["l"]: r["c"] for r in
                 self.q("MATCH (n) RETURN labels(n)[0] AS l, count(n) AS c")}
        edges = {r["t"]: r["c"] for r in
                 self.q("MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS c")}
        return {"nodes": nodes, "edges": edges,
                "total_nodes": sum(nodes.values()), "total_edges": sum(edges.values())}

    def node(self, key):
        r = self.q("MATCH (n {key:$k}) RETURN n, labels(n)[0] AS label", {"k": key})
        if not r:
            return None
        n = r[0]["n"]
        d = dict(n) if not isinstance(n, dict) else dict(n)
        d["label"] = r[0]["label"]
        return d

    def label_of(self, key):
        n = self.node(key)
        if not n:
            return key
        return n.get("display_name") or n.get("name") or key

    def search(self, term, limit=25):
        t = (term or "").strip().lower()
        if not t:
            return []
        rows = self.q("""
            MATCH (n)
            WHERE (n:Compound OR n:Species OR n:Target OR n:Disease)
              AND (toLower(coalesce(n.display_name,'')) CONTAINS $t
                OR toLower(coalesce(n.name,'')) CONTAINS $t
                OR toLower(coalesce(n.common_name,'')) CONTAINS $t
                OR toLower(coalesce(n.gene_symbol,'')) CONTAINS $t
                OR toLower(coalesce(n.nmpc_id,'')) CONTAINS $t)
            RETURN n.key AS key, labels(n)[0] AS label,
                   coalesce(n.display_name, n.name) AS name,
                   n.gene_symbol AS gene_symbol, n.role AS role
        """, {"t": t})
        rows.sort(key=lambda r: ((r["name"] or "").lower() != t,
                                 not (r["name"] or "").lower().startswith(t),
                                 len(r["name"] or "")))
        if not rows:
            rows = self._search_loose(t)
        return rows[:limit]

    # Common spellings people use that differ from the stored names.
    ALIASES = {"maob": "monoamine oxidase b", "maoa": "monoamine oxidase",
               "cb1": "cnr1", "cb2": "cnr2"}

    @staticmethod
    def _norm(x):
        return "".join(ch for ch in (x or "").lower() if ch.isalnum())

    def _search_loose(self, t):
        """Fallback when a plain substring search finds nothing: ignore case,
        spaces and punctuation ('MAO-B' = 'MAOB'), accept a one-letter suffix on a
        compound name ('Biochanin A' = 'Biochanin'), and a few well-known aliases."""
        q = self._norm(t)
        alias = self.ALIASES.get(q)
        q = self._norm(alias or q)
        if not q:
            return []
        rows = self.q("""
            MATCH (n)
            WHERE (n:Compound OR n:Species OR n:Target OR n:Disease)
            RETURN n.key AS key, labels(n)[0] AS label,
                   coalesce(n.display_name, n.name) AS name,
                   n.gene_symbol AS gene_symbol, n.role AS role
        """)
        hits = []
        for r in rows:
            names = [self._norm(r["name"]), self._norm(r["gene_symbol"])]
            for nm in names:
                if not nm:
                    continue
                if alias:
                    # an alias names one specific protein: exact match only, so
                    # MAO-A can never fall through to MAO-B
                    if nm == q or nm == self._norm(t):
                        hits.append(r)
                        break
                    continue
                if nm == q or q in nm or (r["label"] == "Compound" and len(nm) >= 5
                                          and q.startswith(nm) and len(q) - len(nm) <= 1):
                    hits.append(r)
                    break
        hits.sort(key=lambda r: (self._norm(r["name"]) != q, len(r["name"] or "")))
        return hits

    def resolve(self, term, label=None):
        if not term:
            return None
        if self.node(term):
            return term
        hits = [h for h in self.search(term, limit=50)
                if label is None or h["label"] == label]
        return hits[0]["key"] if hits else None

    def list_nodes(self, label):
        return self.q("""MATCH (n:%s) RETURN n.key AS key,
                         coalesce(n.display_name, n.name) AS name,
                         n.gene_symbol AS gene_symbol, n.role AS role
                         ORDER BY name""" % label)

    EVIDENCE_FOR_LINK = """
    MATCH (c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)-[:EVIDENCE_FOR_TARGET]->(t:Target)
    WHERE c.key = $compound AND t.key = $target
    RETURN e.evidence_id AS evidence_id, e.assessment AS assessment,
           e.assessment_own AS assessment_own, e.superseded_by AS superseded_by,
           e.direction AS direction, e.study_type AS study_type,
           e.pmid AS pmid, e.citation_full AS citation, e.key_finding AS key_finding,
           e.verified_by AS verified_by, e.verification_date AS verification_date,
           e.signoff_primary AS signoff, e.signoff_followup AS signoff_followup,
           e.ft_curation_tier AS curation_tier
    """
    CLAIM_FOR_LINK = """
    MATCH (c:Compound)-[:HAS_CLAIM]->(cl:Claim)-[:CLAIM_ABOUT_TARGET]->(t:Target)
    WHERE c.key = $compound AND t.key = $target
    RETURN cl.claim_id AS claim_id, cl.current_synthesis AS current_synthesis,
           cl.evidence_count AS evidence_count,
           cl.contradicting_evidence_count AS contradicting,
           cl.weighted_support_pct AS weighted_support_pct
    """
    HYPOTHESIS_FOR_LINK = """
    MATCH (c:Compound)-[:SUBJECT_OF]->(h:Hypothesis)-[:PREDICTS_TARGET]->(t:Target)
    WHERE c.key = $compound AND t.key = $target AND h.status = 'proposed'
    RETURN h.hypothesis_id AS hypothesis_id, h.pattern_type AS pattern_type,
           h.confidence_score AS confidence, h.status AS status,
           h.via_anchors AS via_anchors, h.dwpc_score AS dwpc_score
    """

    def hop_compound_target(self, compound, target):
        p = {"compound": compound, "target": target}
        ev = self.q(self.EVIDENCE_FOR_LINK, p)
        claims = self.q(self.CLAIM_FOR_LINK, p)
        hyps = self.q(self.HYPOTHESIS_FOR_LINK, p)

        def H(tag, reason, cits=(), detail=()):
            h = Hop("compound->target", compound, target, tag, reason, cits, detail)
            h.evidence, h.claims, h.hypotheses = ev, claims, hyps
            return h

        retired = [e for e in ev if e["assessment"] in ("REJECTED", "SUPERSEDED_CROSS")]
        standing = [e for e in ev
                    if e["assessment"] not in ("REJECTED", "SUPERSEDED_CROSS")]
        verified = [e for e in standing if e["assessment"] == "VERIFIED"]
        refuting = [e for e in verified if (e["direction"] or "") == "refutes"]
        supporting = [e for e in verified if (e["direction"] or "") != "refutes"]
        disputed_claim = [c for c in claims if c["current_synthesis"] == "disputed"]
        mixed_claim = [c for c in claims if c["current_synthesis"] == "weak_or_mixed"]

        if disputed_claim:
            c = disputed_claim[0]
            det = []
            if c["weighted_support_pct"] is not None:
                det.append("weighted support %s%% (claim %s)"
                           % (c["weighted_support_pct"], c["claim_id"]))
            return H("DISPUTED",
                     "claim %s is recorded as disputed (%s evidence rows, "
                     "%s contradicting)"
                     % (c["claim_id"], c["evidence_count"], c["contradicting"]),
                     detail=det)
        if supporting and refuting:
            return H("DISPUTED", "%d signed-off row(s) support and %d refute this link"
                     % (len(supporting), len(refuting)))
        if supporting:
            return H("VERIFIED", "signed off by %s on %s"
                     % (supporting[0]["verified_by"],
                        supporting[0]["verification_date"]), cits=supporting)
        if refuting:
            return H("REJECTED", "the only signed-off evidence refutes this link",
                     cits=refuting)
        preds_standing = [e for e in standing if e["assessment"] == "PREDICTION"]
        if retired and len(preds_standing) == len(standing):
            # every real row was reviewed and retired; what is left is machine noise
            why = "; ".join(sorted({
                (e["signoff_followup"] or e["signoff"] or e["assessment"]).strip(" |")
                for e in retired}))
            extra = ([" The remaining %d row(s) are computational predictions, not "
                      "evidence." % len(preds_standing)] if preds_standing else [])
            return H("REJECTED", "reviewed and retired: %s" % why, detail=extra)
        if standing:
            preds = [e for e in standing if e["assessment"] == "PREDICTION"]
            if len(preds) == len(standing):
                return H("HYPOTHESIS",
                         "only %d computational prediction row(s) - similarity "
                         "transfer, no literature evidence and no human review"
                         % len(preds),
                         detail=["ev%s: %s" % (e["evidence_id"],
                                               (e["key_finding"] or "")[:140])
                                 for e in preds])
            awaiting = [e for e in standing if e["assessment"] == "AWAITING_SIGNOFF"]
            if awaiting:
                return H("UNASSESSED",
                         "%d row(s) traced to a primary source by the pipeline, "
                         "awaiting human sign-off" % len(awaiting),
                         detail=["ev%s (%s), PMID %s"
                                 % (e["evidence_id"], e["curation_tier"], e["pmid"])
                                 for e in awaiting])
            real = [e for e in standing if e["assessment"] != "PREDICTION"]
            sec = [e for e in real if e["assessment"] == "SECONDARY_ONLY"]
            if sec and len(sec) == len(real):
                return H("INCONCLUSIVE",
                         "mentioned in %d secondary source(s) only, never traced to a "
                         "primary paper" % len(sec))
            if any(e["assessment"] == "INCONCLUSIVE" for e in real) or mixed_claim:
                return H("INCONCLUSIVE",
                         "evidence exists but is weak or mixed (%d row(s)%s)"
                         % (len(real),
                            ", claim recorded weak_or_mixed" if mixed_claim else ""))
            return H("UNASSESSED",
                     "%d evidence row(s) on file, none human-reviewed" % len(real))
        if hyps:
            h = max(hyps, key=lambda x: x["confidence"] or 0)
            return H("HYPOTHESIS",
                     "hypothesis %s (%s, confidence %s, status %s) - untested, no "
                     "evidence row exists" % (h["hypothesis_id"], h["pattern_type"],
                                              h["confidence"], h["status"]))
        return H(None, "no link of any kind in the graph")

    def hop_compound_species(self, compound, species):
        ev = self.q("""
            MATCH (c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)
                 -[:EVIDENCE_FOR_SPECIES]->(s:Species)
            WHERE c.key=$c AND s.key=$s
            RETURN e.evidence_id AS evidence_id, e.assessment AS assessment,
                   e.citation_full AS citation, e.pmid AS pmid,
                   e.verified_by AS verified_by, e.verification_date AS verification_date
        """, {"c": compound, "s": species})
        prov = self.q("""MATCH (c:Compound)-[r:ISOLATED_FROM]->(s:Species)
                         WHERE c.key=$c AND s.key=$s
                         RETURN r.provenance AS provenance, r.plant_part AS plant_part,
                                r.region_country AS region_country""",
                      {"c": compound, "s": species})
        verified = [e for e in ev if e["assessment"] == "VERIFIED"]
        if verified:
            return Hop("compound->species", compound, species, "VERIFIED",
                       "isolation signed off by %s on %s"
                       % (verified[0]["verified_by"],
                          verified[0]["verification_date"]), citations=verified)
        if prov:
            return Hop("compound->species", compound, species, "UNASSESSED",
                       "occurrence listed in %s, not independently reviewed"
                       % prov[0]["provenance"])
        return Hop("compound->species", compound, species, None, "no occurrence edge")

    def hop_target_disease(self, target, disease):
        r = self.q("""MATCH (t:Target)-[r:RELEVANT_TO_DISEASE]->(d:Disease)
                      WHERE t.key=$t AND d.key=$d
                      RETURN r.sourced AS sourced, r.source_evidence_id AS src,
                             r.source_table AS tbl, r.signed_pmid AS pmid,
                             r.signed_by AS verified_by,
                             r.signed_date AS verification_date,
                             r.signed_citation AS citation,
                             r.signed_finding AS key_finding""",
                   {"t": target, "d": disease})
        if not r:
            return Hop("target->disease", target, disease, None, "no edge")
        e = r[0]
        if e["pmid"] and e["verified_by"]:
            # only a primary paper with a named signer makes this edge VERIFIED
            return Hop("target->disease", target, disease, "VERIFIED",
                       "signed off by %s on %s" % (e["verified_by"],
                                                   e["verification_date"]),
                       citations=[e])
        if not e["sourced"]:
            return Hop("target->disease", target, disease, "UNASSESSED",
                       "target-to-disease edge carries no evidence_id (unsourced row "
                       "in %s)" % e["tbl"])
        return Hop("target->disease", target, disease, "UNASSESSED",
                   "sourced to evidence %s, source not yet signed off" % e["src"])

    def check_link(self, compound, target):
        """F: one card - tag, reason, evidence rows, citations, hop-by-hop paths."""
        ckey = self.resolve(compound, "Compound")
        tkey = self.resolve(target, "Target")
        if ckey and tkey and not self.node(target):
            # Several nodes can share one name or gene symbol (e.g. MAO-B). Use the
            # one that actually has the strongest link to this compound.
            rank = {"VERIFIED": 6, "DISPUTED": 5, "INCONCLUSIVE": 4, "REJECTED": 3,
                    "UNASSESSED": 2, "HYPOTHESIS": 1}
            qn = self._norm(target)
            same = {qn, self._norm(self.ALIASES.get(qn, ""))} - {""}
            cands = [tkey]
            for h in self.search(target, limit=50) + self._search_loose(target):
                # only nodes that are the same protein under this name or gene symbol
                if (h["label"] == "Target" and h["key"] not in cands
                        and (self._norm(h["name"]) in same or self._norm(h["gene_symbol"]) in same)):
                    cands.append(h["key"])
            if len(cands) > 1:
                tkey = max(cands, key=lambda k: rank.get(self.hop_compound_target(ckey, k).tag, 0))
        if not ckey or not tkey:
            missing = ("compound %r" % compound) if not ckey else ("target %r" % target)
            return {"error": "could not find %s in the graph" % missing}
        hop = self.hop_compound_target(ckey, tkey)
        plants = self.q("""MATCH (c:Compound)-[:ISOLATED_FROM]->(s:Species)
                           WHERE c.key=$c RETURN s.key AS k, s.name AS n ORDER BY n""",
                        {"c": ckey})
        diseases = self.q("""MATCH (t:Target)-[:RELEVANT_TO_DISEASE]->(d:Disease)
                             WHERE t.key=$t RETURN d.key AS k, d.name AS n""",
                          {"t": tkey})
        paths = []
        for sp in plants or [None]:
            for ds in diseases or [None]:
                hops, labels = [], []
                if sp:
                    hops.append(self.hop_compound_species(ckey, sp["k"]))
                    labels.append(sp["n"])
                labels += [self.label_of(ckey), self.label_of(tkey)]
                hops.append(hop)
                if ds:
                    hops.append(self.hop_target_disease(tkey, ds["k"]))
                    labels.append(ds["n"])
                paths.append(Path(hops, labels).as_dict())
        rows = sorted(hop.evidence,
                      key=lambda e: (-STRENGTH.get(e["assessment"], 0), e["evidence_id"]))
        return {
            "compound": {"key": ckey, "name": self.label_of(ckey)},
            "target": {"key": tkey, "name": self.label_of(tkey)},
            "tag": hop.tag, "reason": hop.reason, "style": hop.style,
            "asserted": hop.tag == "VERIFIED",
            "refusal": None if hop.tag != "HYPOTHESIS" else
                       "This is a prediction, not a finding. It is not stated as fact.",
            "citations": hop.as_dict()["citations"],
            "detail": hop.as_dict()["detail"],
            "evidence": rows,
            "claims": hop.claims,
            "hypotheses": hop.hypotheses,
            "paths": paths,
            "dependents": self.dependents(ckey, tkey),
        }

    def paths_from(self, key, limit=60):
        node = self.node(key)
        if not node:
            return []
        label = node["label"]
        where = {"Species": "s.key = $k", "Compound": "c.key = $k",
                 "Target": "t.key = $k"}.get(label)
        if not where:
            return []
        rows = self.q("""
            MATCH (s:Species)<-[:ISOLATED_FROM]-(c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)
                 -[:EVIDENCE_FOR_TARGET]->(t:Target)
            WHERE %s
            RETURN DISTINCT s.key AS sk, s.name AS plant, c.key AS ck,
                   coalesce(c.display_name, c.name) AS compound,
                   t.key AS tk, t.name AS target
        """ % where, {"k": key})
        out, seen = [], set()
        for r in rows:
            sig = (r["sk"], r["ck"], r["tk"])
            if sig in seen:
                continue
            seen.add(sig)
            base = [self.hop_compound_species(r["ck"], r["sk"]),
                    self.hop_compound_target(r["ck"], r["tk"])]
            dis = self.q("""MATCH (t:Target)-[:RELEVANT_TO_DISEASE]->(d:Disease)
                            WHERE t.key=$t RETURN d.key AS k, d.name AS n""",
                         {"t": r["tk"]})
            if dis:
                for d in dis:
                    out.append(Path(base + [self.hop_target_disease(r["tk"], d["k"])],
                                    [r["plant"], r["compound"], r["target"], d["n"]]))
            else:
                out.append(Path(list(base), [r["plant"], r["compound"], r["target"]]))
        out.sort(key=lambda p: -STRENGTH[p.tag])
        return out[:limit]

    def dependents(self, compound, target):
        """O: every proposed hypothesis that leans on this compound->target link."""
        return self.q("""
            MATCH (h:Hypothesis)-[:DERIVED_FROM_ANCHOR]->(a:Compound)
            MATCH (h)-[:PREDICTS_TARGET]->(t:Target)
            MATCH (subj:Compound)-[:SUBJECT_OF]->(h)
            WHERE a.key = $c AND t.key = $t AND h.status = 'proposed'
            RETURN h.hypothesis_id AS hypothesis_id, h.pattern_type AS pattern_type,
                   h.confidence_score AS confidence, h.dwpc_score AS dwpc_score,
                   subj.key AS subject_key,
                   coalesce(subj.display_name, subj.name) AS subject,
                   t.key AS target_key, t.name AS target
            ORDER BY h.confidence_score DESC
        """, {"c": compound, "t": target})

    def load_bearing_links(self, min_dependents=2):
        rows = self.q("""
            MATCH (h:Hypothesis)-[:DERIVED_FROM_ANCHOR]->(a:Compound)
            MATCH (h)-[:PREDICTS_TARGET]->(t:Target)
            WHERE h.status = 'proposed'
            RETURN a.key AS ckey, coalesce(a.display_name, a.name) AS compound,
                   t.key AS tkey, t.name AS target, count(h) AS n
        """)
        out = []
        for r in rows:
            if r["n"] < min_dependents:
                continue
            hop = self.hop_compound_target(r["ckey"], r["tkey"])
            if hop.tag == "VERIFIED":
                out.append(dict(r, tag=hop.tag, reason=hop.reason))
        out.sort(key=lambda r: -r["n"])
        return out

    def neighbourhood(self, key):
        node = self.node(key)
        if not node:
            return {"nodes": [], "edges": [], "focus": key, "legend": TAG_STYLE}
        nodes, edges, seen_e = {}, [], set()

        def add(k):
            if k and k not in nodes:
                n = self.node(k)
                if n:
                    nodes[k] = {"key": k, "label": n["label"],
                                "name": n.get("display_name") or n.get("name") or k,
                                "role": n.get("role"),
                                "gene_symbol": n.get("gene_symbol")}

        def edge(a, b, hop, kind):
            sig = (a, b, kind)
            if sig in seen_e:
                return
            seen_e.add(sig)
            add(a)
            add(b)
            edges.append({"src": a, "dst": b, "kind": kind, "tag": hop.tag,
                          "reason": hop.reason, "style": hop.style})

        add(key)
        label = node["label"]
        if label == "Compound":
            cks = [key]
        elif label == "Species":
            cks = [r["k"] for r in self.q(
                "MATCH (c:Compound)-[:ISOLATED_FROM]->(s:Species) WHERE s.key=$k "
                "RETURN c.key AS k", {"k": key})]
        elif label == "Target":
            cks = [r["k"] for r in self.q(
                "MATCH (c:Compound)-[:HAS_EVIDENCE]->(:Evidence)-[:EVIDENCE_FOR_TARGET]"
                "->(t:Target) WHERE t.key=$k RETURN DISTINCT c.key AS k", {"k": key})]
            cks += [r["k"] for r in self.q(
                "MATCH (c:Compound)-[:SUBJECT_OF]->(h:Hypothesis)-[:PREDICTS_TARGET]->"
                "(t:Target) WHERE t.key=$k AND h.status='proposed' "
                "RETURN DISTINCT c.key AS k", {"k": key})]
        else:
            cks = []

        for ck in list(dict.fromkeys(cks))[:40]:
            for s in self.q("MATCH (c:Compound)-[:ISOLATED_FROM]->(s:Species) "
                            "WHERE c.key=$k RETURN s.key AS k", {"k": ck}):
                edge(s["k"], ck, self.hop_compound_species(ck, s["k"]), "ISOLATED_FROM")
            tks = [r["k"] for r in self.q(
                "MATCH (c:Compound)-[:HAS_EVIDENCE]->(:Evidence)-[:EVIDENCE_FOR_TARGET]"
                "->(t:Target) WHERE c.key=$k RETURN DISTINCT t.key AS k", {"k": ck})]
            tks += [r["k"] for r in self.q(
                "MATCH (c:Compound)-[:SUBJECT_OF]->(h:Hypothesis)-[:PREDICTS_TARGET]->"
                "(t:Target) WHERE c.key=$k AND h.status='proposed' "
                "RETURN DISTINCT t.key AS k", {"k": ck})]
            if label == "Target":
                tks = [t for t in tks if t == key]
            for tk in list(dict.fromkeys(tks))[:40]:
                edge(ck, tk, self.hop_compound_target(ck, tk), "ACTS_ON")
                for d in self.q("MATCH (t:Target)-[:RELEVANT_TO_DISEASE]->(d:Disease) "
                                "WHERE t.key=$k RETURN d.key AS k", {"k": tk}):
                    edge(tk, d["k"], self.hop_target_disease(tk, d["k"]),
                         "RELEVANT_TO_DISEASE")
        return {"nodes": list(nodes.values()), "edges": edges,
                "focus": key, "legend": TAG_STYLE}

    def explain_hypothesis(self, hid):
        rows = self.q("""
            MATCH (subj:Compound)-[:SUBJECT_OF]->(h:Hypothesis)
                 -[:PREDICTS_TARGET]->(t:Target)
            WHERE h.hypothesis_id = $i
            RETURN h.hypothesis_id AS hypothesis_id, h.pattern_type AS pattern_type,
                   h.confidence_score AS confidence, h.dwpc_score AS dwpc_score,
                   h.status AS status, h.source_path AS source_path,
                   h.metapath_signature AS metapath, h.via_anchors AS via_anchors,
                   subj.key AS subject_key,
                   coalesce(subj.display_name, subj.name) AS subject,
                   t.key AS target_key, t.name AS target
        """, {"i": int(hid)})
        if not rows:
            return {"error": "no proposed hypothesis with id %s" % hid}
        h = rows[0]
        basis = []
        for a in (h["via_anchors"] or "").split(";"):
            a = a.strip()
            if not a:
                continue
            hop = self.hop_compound_target(a, h["target_key"])
            basis.append({"anchor_key": a, "anchor": self.label_of(a),
                          "anchor_link_tag": hop.tag, "anchor_link_reason": hop.reason,
                          "citations": hop.as_dict()["citations"]})
        own = self.hop_compound_target(h["subject_key"], h["target_key"])
        return {"hypothesis": h, "established": False,
                "not_established": ("This is an untested prediction generated by "
                                    "structural analogy. No experiment supports it and "
                                    "it must not be reported as a finding."),
                "basis": basis,
                "subject_link_tag": own.tag, "subject_link_reason": own.reason}
