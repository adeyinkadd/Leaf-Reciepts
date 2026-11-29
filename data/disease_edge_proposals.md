# Target-to-disease edges: primary sources proposed for sign-off

Three `RELEVANT_TO_DISEASE` edges are in the exported slice. All three carry
`evidence_id = NULL`, so every plant→compound→target→disease path is capped at
UNASSESSED. **Nothing below has been applied.** These are candidates awaiting sign-off;
until a sign-off is recorded the edges stay UNASSESSED and the paths
stay uncapped-at-UNASSESSED.

Candidates were found through PubMed and the PMID, journal, year and title of each was
read back from NCBI before being written here. What has *not* been done is reading the
full text of each paper to confirm it says what its title implies — that is the pending
sign-off step.

---

## 1. NF-κB → inflammation (`target:1` → `disease:2`)

| | |
|---|---|
| **Preferred** | **PMID 7834752** — Sha WC et al., *Cell* 1995. "Targeted disruption of the p50 subunit of NF-kappa B leads to multifocal defects in immune responses." |
| Why | Knockout of the exact subunit the target node names (`gene_symbol = NFKB1`, i.e. p50). Primary, causal, not a review. |
| **Alternative** | **PMID 15294155** — Greten FR et al., *Cell* 2004. "IKKbeta links inflammation and tumorigenesis in a mouse model of colitis-associated cancer." |
| Why | Conditional knockout, speaks directly to inflammation rather than to immune development. But it targets IKKβ, one step upstream of NF-κB, not NFKB1 itself. |

**Flag before you sign.** The target node is labelled `NF-kB` with `gene_symbol NFKB1`,
but the compound evidence attached to it (Afzelin, PMID 26475120) is about NF-κB pathway
signalling in general, not p50 specifically. If you sign Sha 1995, the edge becomes
precise about p50 while the compound evidence upstream of it is not. The cleaner fix may
be to split the node, or to relabel it as the NF-κB complex and pick a source to match.
Your call — this is the kind of thing that should be decided once, not per edge.

## 2. NF-κB → chronic myelogenous leukemia (`target:1` → `disease:3`)

| | |
|---|---|
| **Preferred** | **PMID 9531535** — Reuther JY et al., *Genes & Development* 1998. "A requirement for NF-kappaB activation in Bcr-Abl-mediated transformation." |
| Why | The title is the claim: NF-κB activation is *required* for transformation by BCR-ABL, the driver lesion of CML. Primary, causal, and specific to the disease mechanism rather than to cancer generally. |

No second candidate is proposed. If you want the edge to rest on something more recent
or more clinical, say so and I will look again.

## 3. CB1 → pain (`target:3` → `disease:1`)

| | |
|---|---|
| **Preferred** | **PMID 10318961** — Zimmer A et al., *PNAS* 1999. "Increased mortality, hypoactivity, and hypoalgesia in cannabinoid CB1 receptor knockout mice." |
| Why | CB1 knockout changes nociceptive thresholds — a causal link between the receptor and pain processing, measured, in the organism. |
| **Alternative** | **PMID 9888857** — Ledent C et al., *Science* 1999. "Unresponsiveness to cannabinoids and reduced addictive effects of opiates in CB1 receptor knockout mice." |
| Why | The other 1999 CB1 knockout. Strong paper, but its pain content is secondary to cannabinoid unresponsiveness and opiate reward. |

**Flag before you sign.** This edge sits downstream of beta-amyrin → CB1, which is
**DISPUTED** — one signed row says beta-amyrin does not target cannabinoid receptors
directly. Sourcing this edge will not make that path VERIFIED; it will move the weakest
hop from the disease edge to the disputed chemistry hop. Worth knowing before you spend
sign-off effort here: the Afzelin→NF-κB path is the one where sourcing a disease edge
actually changes an answer.

---

## If you accept these

Recording a sign-off means writing an evidence row for the target-disease assertion and
pointing `target_relevant_to_disease.evidence_id` at it, the same shape as any other
signed row: PMID, citation, key finding, `verified_by`, `verification_date`. Accepted candidates are
recorded as an add-only edit, reviewed before it touches the database.
