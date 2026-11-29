"""Export the hackathon subgraph from the curation database (nigerian_compounds.db) to JSON.

Read-only on the main DB. Writes data/subgraph.json (nodes + edges + manifest).

Anchor set = every compound carrying a human sign-off decision
  (evidence.human_verified=1 AND target_id NOT NULL)  UNION  (evidence has a sign-off note)
  -> 22 compounds, of which beta-amyrin (compounds:1) is the disputed case,
  plus Lupeol (candidate_pool:421), the identity-dispute case, which carries no
  evidence rows and is therefore added explicitly.
"""
import sqlite3, json, re, sys, datetime

DB = sys.argv[1] if len(sys.argv) > 1 else "nigerian_compounds.db"
OUT = sys.argv[2] if len(sys.argv) > 2 else "data/subgraph.json"

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
Q = lambda s, p=(): [dict(r) for r in con.execute(s, p)]

LUPEOL = ("candidate_pool", 421)
BETA_AMYRIN = ("compounds", 1)

# ---------------------------------------------------------------- anchor set
signed = Q("""SELECT DISTINCT compound_source, compound_id FROM evidence
              WHERE (human_verified=1 AND target_id IS NOT NULL)
                 OR v13_signoff IS NOT NULL""")
anchors = {(r["compound_source"], r["compound_id"]) for r in signed}
anchors.add(LUPEOL)
anchors.add(BETA_AMYRIN)

def display_name(nm):
    """Turn an NMPPDB catalogue string into something a human can read."""
    s = re.sub(r"^NMPC[\s_-]*\d+[\s_-]*", "", nm)
    s = re.sub(r"\bPubChem\s*CID\s*\d*", "", s, flags=re.I)
    s = re.sub(r"\(\s*\d{3,}\s*\)", "", s)
    s = re.sub(r"[\s_-]*\(?\d{4,}\)?\s*$", "", s)
    s = s.replace("_", " ")
    s = re.sub(r"\bplus\s+minus\b", "(+/-)", s, flags=re.I)
    s = re.sub(r"\(\s*PLUS\s*\)", "(+)", s, flags=re.I)
    s = re.sub(r"\(\s*minus\s*\)", "(-)", s, flags=re.I)
    while s.count("(") < s.count(")") and ")" in s:
        s = s.replace(")", "", 1)
    while s.count(")") < s.count("(") and s.rstrip().endswith("("):
        s = s.rstrip()[:-1]
    s = re.sub(r"\s+", " ", s).strip(" -_,;")
    return s or nm


def ck(src, cid):
    return f"{src}:{cid}"

anchor_keys = {ck(*a) for a in anchors}

# Compounds traced to a primary source by the pipeline but NOT human-signed.
# They are carried so the gap is visible; they are never tagged VERIFIED.
awaiting = Q("""SELECT DISTINCT compound_source, compound_id FROM evidence
                WHERE ft_curation_tier='primary_confirmed' AND human_verified=0""")
awaiting_keys = {ck(r["compound_source"], r["compound_id"]) for r in awaiting} - anchor_keys
evidence_scope = anchor_keys | awaiting_keys

# ------------------------------------------------------- hypotheses in scope
hyp_all = Q("SELECT * FROM hypothesis")
hyps, hyp_dropped = [], []
for h in hyp_all:
    subj = ck(h["subject_compound_source"], h["subject_compound_id"])
    anchor_refs = set(re.findall(r'"anchor_key":\s*"([^"]+)"', h["source_path"] or ""))
    via = anchor_refs & anchor_keys
    if h["status"] != "proposed":
        hyp_dropped.append(h["hypothesis_id"])
        continue
    if subj in anchor_keys or via:
        h["_subject_key"] = subj
        h["_via_anchors"] = sorted(via)
        hyps.append(h)

hyp_subjects = {h["_subject_key"] for h in hyps} - anchor_keys

# ------------------------------------------------------------ compound nodes
compound_keys = sorted(anchor_keys | awaiting_keys | hyp_subjects)
compounds = {}
for key in compound_keys:
    src, cid = key.split(":")[0], int(key.split(":")[1])
    if src == "compounds":
        r = Q("SELECT * FROM compounds WHERE id=?", (cid,))[0]
        node = dict(
            key=key, name=r["name"], display_name=r["name"], nmpc_id=None,
            inchikey=r["inchikey"], smiles=r["smiles"], pubchem_cid=r["pubchem_cid"],
            molecular_formula=r["molecular_formula"], compound_class=r["compound_class"],
            identity_status="curated_compounds_table", identity_note=None,
            common_name=None,
        )
    else:
        r = Q("SELECT * FROM candidate_pool WHERE id=?", (cid,))[0]
        nm = r["name"]
        disp = display_name(nm)
        node = dict(
            key=key, name=nm, display_name=disp, nmpc_id=r["nmppdb_nmpc_id"],
            inchikey=r["inchikey"], smiles=r["smiles"], pubchem_cid=r["pubchem_cid"],
            molecular_formula=None, compound_class=r["classyfire_class"],
            identity_status=r["identity_status"] or "not_reviewed",
            identity_note=r["identity_correction_note"] or r["v4_corrected_note"],
            common_name=r["nmppdb_ref_lead"],
        )
    node["role"] = ("anchor" if key in anchor_keys
                    else "awaiting_signoff" if key in awaiting_keys
                    else "hypothesis_subject")
    node["role_note"] = None
    node["is_dispute_case"] = key in {ck(*BETA_AMYRIN), ck(*LUPEOL)}
    compounds[key] = node

# ---------------------------------------------- evidence for anchor compounds
ev_rows = [r for r in Q("SELECT * FROM evidence")
           if ck(r["compound_source"], r["compound_id"]) in evidence_scope]
ev_ids = {r["evidence_id"] for r in ev_rows}
superseded_ids = {r["supersedes_evidence_id"] for r in ev_rows if r["supersedes_evidence_id"]}

by_id = {r["evidence_id"]: r for r in ev_rows}
supersedes_map = {r["supersedes_evidence_id"]: r["evidence_id"]
                  for r in ev_rows if r["supersedes_evidence_id"]}

def _base(r):
    sign = (r["v13_signoff"] or "").strip()
    if sign.startswith("REJECTED"):
        return "REJECTED"
    if r["human_verified"] == 1 and r["verified_by"]:
        return "VERIFIED"
    if r["study_type"] == "computational_predicted":
        return "PREDICTION"          # machine similarity transfer, never a finding
    if r["ft_curation_tier"] == "primary_confirmed":
        return "AWAITING_SIGNOFF"    # traced to primary, no human sign-off yet
    if r["study_type"] == "review_secondary":
        return "SECONDARY_ONLY"      # mentioned in a review/secondary source only
    if (r["direction"] or "") == "inconclusive":
        return "INCONCLUSIVE"
    return "UNASSESSED"

def _same_link(a, b):
    return (a["compound_source"] == b["compound_source"]
            and a["compound_id"] == b["compound_id"]
            and a["target_id"] == b["target_id"])

def assess(r, _seen=None):
    """Evidence-level assessment. VERIFIED only ever means human-signed.

    A superseded row inherits the status of the row that superseded it ONLY when
    both rows describe the same compound->target link. When the superseding row sits
    on a different compound or target, inheriting would move a sign-off onto a link
    nobody signed, so the row is marked SUPERSEDED_CROSS and supports nothing.
    """
    eid = r["evidence_id"]
    _seen = _seen or set()
    if eid in supersedes_map and eid not in _seen:
        nxt = by_id.get(supersedes_map[eid])
        if nxt is not None:
            if not _same_link(r, nxt):
                return "SUPERSEDED_CROSS"
            return assess(nxt, _seen | {eid})
    return _base(r)

evidence = []
for r in ev_rows:
    evidence.append(dict(
        evidence_id=r["evidence_id"], compound_key=ck(r["compound_source"], r["compound_id"]),
        target_id=r["target_id"], relationship_type=r["relationship_type"],
        study_type=r["study_type"], direction=r["direction"],
        mechanism_claimed=r["mechanism_claimed"], key_finding=r["key_finding"],
        quantitative_value=r["quantitative_value"], unit=r["unit"],
        assay_system=r["assay_system"], citation_full=r["citation_full"],
        pmid=r["pmid"], doi=r["doi"], publication_year=r["publication_year"],
        journal_name=r["journal_name"], extraction_method=r["extraction_method"],
        extraction_confidence=r["extraction_confidence"],
        human_verified=bool(r["human_verified"]), verified_by=r["verified_by"],
        verification_date=r["verification_date"], signoff_primary=r["v13_signoff"],
        signoff_followup=r["v14_signoff"],
        ft_curation_tier=r["ft_curation_tier"],
        contradicts_evidence_id=r["contradicts_evidence_id"],
        supports_evidence_id=r["supports_evidence_id"],
        supersedes_evidence_id=r["supersedes_evidence_id"],
        assessment=assess(r),
        assessment_own=_base(r),
        superseded_by=supersedes_map.get(r["evidence_id"]),
    ))

# ------------------------------------------------- claims for anchor compounds
claims = [dict(r) for r in Q("SELECT * FROM claim")
          if ck(r["compound_source"], r["compound_id"]) in evidence_scope]
for c in claims:
    c["compound_key"] = ck(c["compound_source"], c["compound_id"])

# ------------------------------------------------------------- target nodes
tids = set()
tids |= {r["target_id"] for r in ev_rows if r["target_id"]}
tids |= {c["target_id"] for c in claims if c["target_id"]}
tids |= {h["object_target_id"] for h in hyps if h["object_target_id"]}
targets = Q("SELECT * FROM target WHERE target_id IN (%s)" % ",".join("?" * len(tids)),
            tuple(sorted(tids))) if tids else []

# ------------------------------------------------------------ disease nodes
trd = Q("SELECT * FROM target_relevant_to_disease WHERE target_id IN (%s)"
        % ",".join("?" * len(tids)), tuple(sorted(tids))) if tids else []
did = sorted({r["disease_id"] for r in trd})
diseases = Q("SELECT * FROM disease WHERE disease_id IN (%s)" % ",".join("?" * len(did)),
             tuple(did)) if did else []

# ------------------------------------------------------------- species nodes
sp_rows = Q("SELECT * FROM species")
def norm(s):
    s = (s or "").strip().strip(".,;").lower()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s+(spp?\.?|var\.?|subsp\.?)\s+.*$", "", s)
    s = re.sub(r"\s+[a-zü]+\.$", "", s)
    return s.strip()
sp_by_norm = {}
for r in sp_rows:
    sp_by_norm.setdefault(norm(r["name"]), r)

isolated_from, compounds_without_species = [], []
minted = {}            # norm name -> species node dict
def species_node(raw):
    n = norm(raw)
    if n in minted:
        return minted[n]
    hit = sp_by_norm.get(n)
    if hit:
        node = {"key": f"species:{hit['species_id']}", "species_id": hit["species_id"],
                "name": hit["name"], "family": hit["family"],
                "common_name": hit["common_name"], "in_main_species_table": 1}
    else:
        node = {"key": "species:nmppdb:" + n.replace(" ", "_"), "species_id": None,
                "name": raw.strip().strip(".,"), "family": None, "common_name": None,
                "in_main_species_table": 0}
    minted[n] = node
    return node

for key, node in compounds.items():
    src, cid = key.split(":")[0], int(key.split(":")[1])
    names, provenance = [], None
    if src == "compounds":
        rows = Q("SELECT * FROM sources WHERE compound_id=?", (cid,))
        names = [(r["species"], r["plant_part"], r["region_country"], r["traditional_use"]) for r in rows]
        provenance = "sources table (curated)"
    else:
        r = Q("SELECT nmppdb_species_all, nmppdb_species_primary FROM candidate_pool WHERE id=?", (cid,))[0]
        raw = r["nmppdb_species_all"] or r["nmppdb_species_primary"] or ""
        names = [(n.strip(), None, None, None) for n in raw.split(";") if n.strip()]
        provenance = "NMPPDB species listing"
    if not names:
        compounds_without_species.append(key)
        continue
    for nm, part, country, use in names:
        sn = species_node(nm)
        isolated_from.append(dict(compound_key=key, species_key=sn["key"],
                                  plant_part=part, region_country=country,
                                  traditional_use=use, provenance=provenance,
                                  raw_name=nm.strip().strip(".,")))
species = list({s["key"]: s for s in minted.values()}.values())

# --------------------------------------------------------------------- build
nodes, edges = [], []
for n in compounds.values():
    nodes.append({"label": "Compound", "key": n["key"], "props": n})
for s in species:
    nodes.append({"label": "Species", "key": s["key"], "props": s})
for t in targets:
    nodes.append({"label": "Target", "key": f"target:{t['target_id']}",
                  "props": {"key": f"target:{t['target_id']}", "target_id": t["target_id"],
                            "name": t["name"], "gene_symbol": t["gene_symbol"],
                            "target_type": t["target_type"], "uniprot_id": t["uniprot_id"],
                            "chembl_target_id": t["chembl_target_id"],
                            "organism": t["organism"]}})
for d in diseases:
    nodes.append({"label": "Disease", "key": f"disease:{d['disease_id']}",
                  "props": {"key": f"disease:{d['disease_id']}", "disease_id": d["disease_id"],
                            "name": d["name"], "category": d["category"],
                            "mondo_id": d["mondo_id"]}})
for e in evidence:
    p = dict(e); p["key"] = f"evidence:{e['evidence_id']}"
    nodes.append({"label": "Evidence", "key": p["key"], "props": p})
for c in claims:
    p = {k: c[k] for k in ("claim_id", "compound_key", "target_id", "relationship_type",
                           "current_synthesis", "evidence_count",
                           "contradicting_evidence_count", "last_synthesized_date",
                           "weighted_support_pct", "weighted_support_basis_n",
                           "weighted_support_note", "v10_reclass_note")}
    p["reclass_note"] = p.pop("v10_reclass_note")
    p["key"] = f"claim:{c['claim_id']}"
    nodes.append({"label": "Claim", "key": p["key"], "props": p})
for h in hyps:
    p = {k: h[k] for k in ("hypothesis_id", "pattern_type", "metapath_signature",
                           "source_path", "object_target_id", "confidence_score",
                           "status", "dwpc_score", "dwpc_new_rank", "date_added")}
    p["key"] = f"hypothesis:{h['hypothesis_id']}"
    p["subject_compound_key"] = h["_subject_key"]
    p["via_anchors"] = ";".join(h["_via_anchors"])
    p["is_tested"] = False
    nodes.append({"label": "Hypothesis", "key": p["key"], "props": p})

def E(t, a, b, **props):
    edges.append({"type": t, "from": a, "to": b, "props": props})

for r in isolated_from:
    E("ISOLATED_FROM", r["compound_key"], r["species_key"],
      plant_part=r["plant_part"], region_country=r["region_country"],
      traditional_use=r["traditional_use"], provenance=r["provenance"],
      raw_name=r["raw_name"])
ev_species = {r["evidence_id"]: r["species_id"] for r in ev_rows if r["species_id"]}
for e in evidence:
    E("HAS_EVIDENCE", e["compound_key"], f"evidence:{e['evidence_id']}",
      relationship_type=e["relationship_type"], assessment=e["assessment"])
    if e["target_id"]:
        E("EVIDENCE_FOR_TARGET", f"evidence:{e['evidence_id']}", f"target:{e['target_id']}",
          direction=e["direction"], assessment=e["assessment"])
    sp = ev_species.get(e["evidence_id"])
    if sp is not None:
        sn = next((n for n in species if n["species_id"] == sp), None)
        if sn:
            E("EVIDENCE_FOR_SPECIES", f"evidence:{e['evidence_id']}", sn["key"],
              assessment=e["assessment"], relationship_type=e["relationship_type"])
    for rel, col in (("CONTRADICTS", "contradicts_evidence_id"),
                     ("SUPPORTS", "supports_evidence_id"),
                     ("SUPERSEDES", "supersedes_evidence_id")):
        tgt = e[col]
        if tgt and tgt in ev_ids:
            E(rel, f"evidence:{e['evidence_id']}", f"evidence:{int(tgt)}")
for c in claims:
    E("HAS_CLAIM", c["compound_key"], f"claim:{c['claim_id']}",
      current_synthesis=c["current_synthesis"])
    if c["target_id"]:
        E("CLAIM_ABOUT_TARGET", f"claim:{c['claim_id']}", f"target:{int(c['target_id'])}",
          relationship_type=c["relationship_type"], current_synthesis=c["current_synthesis"])
    for e in evidence:
        if (e["compound_key"] == c["compound_key"]
                and e["relationship_type"] == c["relationship_type"]
                and (e["target_id"] or None) == (c["target_id"] or None)):
            E("SUPPORTED_BY", f"claim:{c['claim_id']}", f"evidence:{e['evidence_id']}",
              direction=e["direction"], assessment=e["assessment"])
for r in trd:
    E("RELEVANT_TO_DISEASE", f"target:{r['target_id']}", f"disease:{r['disease_id']}",
      source_table="target_relevant_to_disease",
      source_evidence_id=r["evidence_id"],
      sourced=1 if r["evidence_id"] else 0)
for h in hyps:
    E("SUBJECT_OF", h["_subject_key"], f"hypothesis:{h['hypothesis_id']}",
      status=h["status"])
    if h["object_target_id"]:
        E("PREDICTS_TARGET", f"hypothesis:{h['hypothesis_id']}",
          f"target:{int(h['object_target_id'])}",
          confidence_score=h["confidence_score"], status=h["status"], tested=0)
    for a in h["_via_anchors"]:
        if a in compounds:
            E("DERIVED_FROM_ANCHOR", f"hypothesis:{h['hypothesis_id']}", a,
              pattern_type=h["pattern_type"])

# a compound whose every row is retired is not "awaiting" anything
for key in awaiting_keys:
    rows = [e for e in evidence if e["compound_key"] == key]
    if rows and not any(e["assessment"] == "AWAITING_SIGNOFF" for e in rows):
        compounds[key]["role"] = "retired_link"
        compounds[key]["role_note"] = "every evidence row for this compound was "\
                                      "superseded or rejected at sign-off"
for n in nodes:
    if n["label"] == "Compound":
        n["props"] = compounds[n["key"]]

manifest = {
    "source_db": DB,
    "source_artifact_version": "nigerian_compounds.db (sign-offs of 2026-11-29)",
    "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "anchor_compounds_signed_off": len(anchor_keys - {ck(*BETA_AMYRIN), ck(*LUPEOL)}),
    "dispute_cases": [ck(*BETA_AMYRIN), ck(*LUPEOL)],
    "hypothesis_only_subjects": sorted(hyp_subjects),
    "awaiting_signoff_compounds": sorted(awaiting_keys),
    "hypotheses_dropped_not_proposed": len(hyp_dropped),
    "unsourced_target_disease_edges": sum(1 for r in trd if not r["evidence_id"]),
    "compounds_without_species_link": sorted(compounds_without_species),
    "species_in_main_table": sum(1 for s in species if s["in_main_species_table"]), "species_name_only_from_nmppdb": sum(1 for s in species if not s["in_main_species_table"]),
    "node_counts": {},
    "edge_counts": {},
}
for n in nodes:
    manifest["node_counts"][n["label"]] = manifest["node_counts"].get(n["label"], 0) + 1
for e in edges:
    manifest["edge_counts"][e["type"]] = manifest["edge_counts"].get(e["type"], 0) + 1
manifest["total_nodes"] = len(nodes)
manifest["total_edges"] = len(edges)

keys = [n["key"] for n in nodes]
assert len(keys) == len(set(keys)), "duplicate node keys"
known = set(keys)
missing = {e["from"] for e in edges if e["from"] not in known} | {e["to"] for e in edges if e["to"] not in known}
assert not missing, f"dangling edge endpoints: {sorted(missing)[:10]}"

with open(OUT, "w") as f:
    json.dump({"manifest": manifest, "nodes": nodes, "edges": edges}, f, indent=1, default=str)
print(json.dumps(manifest, indent=1, default=str))
