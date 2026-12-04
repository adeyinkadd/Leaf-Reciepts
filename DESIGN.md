# Design notes

Why this is built the way it is, including the decisions that cost us answers.

## The problem

A compound-target database accumulates three kinds of row that look identical in a table
and are not remotely equivalent:

1. a finding a human read in a primary paper and signed off;
2. a mention in a review that nobody traced back;
3. a machine similarity transfer — "this molecule is 70% similar to one that binds X".

In the source database for this project, those are 27, 22 and 103 rows respectively
within the exported slice. A query that returns "evidence rows" without distinguishing
them overstates support by roughly a factor of five. Worse, the third kind is generated
*from* the first kind, so an error in one signed row propagates silently into dozens of
leads.

The design goal is therefore not "answer questions about the graph". It is: **make the
status of every answer impossible to lose.**

## Where the tag lives

Tags are computed from the data, not stored as an editorial field. `assessment` on an
Evidence node is derived at export time from the sign-off columns, the curation tier and
the study type; the *link* tag is computed at query time by precedence rules in
`evidence_graph/core.py:hop_compound_target`. This matters because it means a tag cannot
be set by hand to something the evidence does not support — to change a tag you have to
change the evidence.

Precedence, highest first:

1. a Claim node recorded as `disputed`
2. signed rows both supporting and refuting → DISPUTED
3. any signed supporting row → **VERIFIED** (this is the only route to VERIFIED)
4. only signed refuting rows → REJECTED
5. every real row retired by rejection or supersession → REJECTED
6. only computational predictions → HYPOTHESIS, with a refusal
7. rows traced to a primary source but not yet signed → UNASSESSED
8. only secondary-source mentions → INCONCLUSIVE
9. otherwise UNASSESSED, or HYPOTHESIS if a proposed lead exists

## Decisions that cost us answers

**A path takes its weakest hop.** The *Olax mannii* → Afzelin → NF-κB → inflammation
chain has two signed-off hops and would make a much better demo if we asserted it. We
do not, because the target-to-disease edge carries no source. All three disease edges in
the slice are unsourced, so *every* four-hop path in the graph comes back UNASSESSED.
That is the single biggest cost of the rule and we kept it.

**Supersession does not transfer across links.** When a signed row supersedes an older
one, the older row inherits its status — but only when both rows describe the same
compound and the same target. The case that forced this: a row attached an arginase
finding to (±)-catechin, and the paper it cited had tested the (+) enantiomer only. The
curator retired the racemate row in favour of the signed (+)-catechin row. Blind
inheritance would have marked a racemate link VERIFIED on the strength of a paper that
never tested the racemate. Cross-link supersessions are held at `SUPERSEDED_CROSS` and
support nothing; the link reads REJECTED.

**Predictions are not weak evidence.** They are not evidence. A link whose only rows are
similarity transfers is tagged HYPOTHESIS, not INCONCLUSIVE, and the agent prints a
refusal rather than a hedge.

**Rejections are kept.** Two compounds were reviewed and rejected (one cited a paper
about a different molecule; one cited a methods paper). They stay in the graph as
REJECTED, and `verify.py` asserts that no hypothesis was ever derived from them.

## Why Relate

The deployment story for a curated scientific graph is usually the hard part: a server
to run, credentials to hand out, a dump to restore. Relate's single-file store removes
it. `data/nigerian_kg.rl` is 712 KB, committed, and opens read-only in-process — so the
demo, the web interface, the MCP server and the test suite all open the same file with no
coordination. The WebAssembly build extends that to the browser without a backend at all.

Two engine behaviours shaped the code:

- **Connections are thread-affine** (DB-API threadsafety 1). `serve.py` therefore opens
  one read-only handle per serving thread via `threading.local` rather than sharing one.
- **`Connection.__del__` can fire after interpreter shutdown**, which surfaces as a Rust
  panic traceback after an otherwise clean run. `evidence_graph/core.py` tracks open
  handles in a `WeakSet` and closes them in an `atexit` hook.

## The browser build has one source of truth

The page runs real Cypher against the real engine, but it does **not** re-implement the
tagging rules in JavaScript. A second implementation would drift, and the drift would be
invisible — the page would show VERIFIED where the server showed DISPUTED. Instead
`tools/make_browser_bundle.py` computes every tag once with the Python rules and ships
them with the graph, and `verify.py` fails if any bundled tag stops matching a freshly
computed one.

The weakest-hop path rule *is* duplicated in the page, because it is a two-line minimum
over an ordering and the ordering is shipped in the bundle and checked against
`STRENGTH`.

## Free text is the untrusted path

Guided mode is a fixed set of parameterised queries: the question determines the query,
and the tagging rules determine the answer. Free-text mode puts a language model between
the user and the store, which breaks that chain. It is off by default and force-disabled
in public deployments.

Three failure modes shape the guard, and the third is the one no guard can catch:

1. **Type mismatch gives a silently empty answer.** `human_verified` is stored as a
   boolean, not as integer 0/1. A model that writes `= true` against an integer column
   gets zero rows and no error. The schema prompt states the type explicitly.
2. **A refusal can pass for a query.** A refusal written in prose is not a query at all,
   and a keyword blacklist only stops it by accident (for example, when it happens to
   contain the word "delete"). The guard requires the text to *start* with a read verb.
3. **A valid query can answer a different question.** A `WHERE A OR B AND C` precedence
   slip drops the "verified" filter and returns prediction rows to a question that asked
   for verified evidence. **No guard can catch that** — the query is valid, read-only,
   and wrong. So every free-text answer is reconciled: each returned `evidence_id` is
   re-read from the store and its true status printed, with a warning if any is not
   human-signed.

## Lineage

Three existing systems shaped the schema, and it is worth being explicit about which idea
came from where.

**Hetionet** (Himmelstein & Baranzini) established the heterogeneous biomedical metagraph:
typed nodes, typed edges, and a metagraph you can state up front, so that a query is a
statement about node and edge *types* rather than about particular rows. Our node and edge
vocabulary is a narrow, provenance-carrying dialect of it.

**Rephetio** (Himmelstein et al. 2017) contributed the degree-weighted path count (DWPC)
and the idea that a lead is a *path type* with a score, not an assertion. The hypothesis
layer in this graph stores `dwpc_score` and `metapath_signature` for that reason. What we
add is the refusal: Rephetio's predictions are presented as predictions, and ours are
tagged HYPOTHESIS and never allowed to answer a factual question.

**CIViC** (Griffith et al.) contributed the separation this project leans on hardest:
*evidence items* and *assertions* are different objects with different lifecycles, and the
evidence item carries the curator, the date and the source. Our Evidence/Claim split is
that idea; `assessment` on an Evidence node plays the role of CIViC's evidence status, and
the six link tags are a synthesis step over it.

### Mapping to Hetionet

| This graph | Hetionet equivalent | Difference that matters |
|---|---|---|
| `(:Compound)` | Compound | Keyed by curation-database id, not DrugBank; carries `identity_status` because catalogue identity was wrong in at least one case |
| `(:Target)` | Gene | Named target rather than a gene; 42 rows lack an organism, so human/rat targets can collide |
| `(:Disease)` | Disease | Only 3, and every edge into them is unsourced |
| `(:Species)` | *no equivalent* | Hetionet has no plant-source concept; this is the Nigerian-provenance axis the whole project exists for |
| `(:Evidence)` | *no equivalent* | Hetionet edges are unitary facts; ours are claims with evidence hanging off them |
| `(:Claim)` | *no equivalent* | From CIViC, not Hetionet |
| `(:Hypothesis)` | a Rephetio prediction | Stored as a node so it can be queried, counted and refused, rather than a score in a results table |
| `(Compound)-[:HAS_EVIDENCE]->(Evidence)-[:EVIDENCE_FOR_TARGET]->(Target)` | `Compound–binds–Gene` | One Hetionet edge becomes a three-node chain so provenance has somewhere to live |
| `(Compound)-[:ISOLATED_FROM]->(Species)` | *no equivalent* | |
| `(Target)-[:RELEVANT_TO_DISEASE]->(Disease)` | `Gene–associates–Disease` | Ours carries `sourced` and is currently 0 for every row |
| `(Hypothesis)-[:DERIVED_FROM_ANCHOR]->(Compound)` | the metapath behind a DWPC score | Materialised as an edge, which is what makes error propagation a one-hop query |

The practical payoff of materialising that last edge: "what else falls over if this is
wrong" is a traversal, not a re-run of the prediction pipeline.

## What this is not

Not a complete view of the source database — it is the slice carrying human decisions,
plus the leads derived from them. Not a bioactivity prediction tool. Not a clinical
resource: nothing here is a treatment recommendation, and the disease links are the least
supported part of the graph by design and in fact.
