// Every plant -> compound -> target -> disease path, tagged hop by hop, with the
// path taking the tag of its weakest hop. One query, run by Relate.
//
// It applies the same precedence rules as evidence_graph/core.py, and verify.py
// checks that the two agree on every path and every compound-target link.
//
//   python weakest_hop.py              # run it against data/nigerian_kg.rl
//   python weakest_hop.py "Olax"       # only paths from plants matching "Olax"

MATCH (s:Species)<-[:ISOLATED_FROM]-(c:Compound)-[:HAS_EVIDENCE]->(:Evidence)
      -[:EVIDENCE_FOR_TARGET]->(t:Target)
WITH DISTINCT s, c, t

// hop 1, compound -> plant: VERIFIED only with a signed isolation row,
// otherwise the occurrence listing stands but is not reviewed
CALL {
  WITH c, s
  OPTIONAL MATCH (c)-[:HAS_EVIDENCE]->(e:Evidence)-[:EVIDENCE_FOR_SPECIES]->(s)
  WITH collect(e.assessment) AS a
  RETURN CASE WHEN 'VERIFIED' IN a THEN 'VERIFIED' ELSE 'UNASSESSED' END AS plant_hop
}

// hop 2, compound -> target: the tag is computed from the evidence rows, claims
// and hypotheses on this link. Nothing is read from a stored tag.
CALL {
  WITH c, t
  OPTIONAL MATCH (c)-[:HAS_EVIDENCE]->(e:Evidence)-[:EVIDENCE_FOR_TARGET]->(t)
  WITH c, t, collect(e) AS ev
  OPTIONAL MATCH (c)-[:HAS_CLAIM]->(cl:Claim)-[:CLAIM_ABOUT_TARGET]->(t)
  WITH c, t, ev, collect(cl.current_synthesis) AS syn
  OPTIONAL MATCH (c)-[:SUBJECT_OF]->(h:Hypothesis)-[:PREDICTS_TARGET]->(t)
  WHERE h.status = 'proposed'
  WITH ev, syn, count(h) AS proposed,
       [e IN ev WHERE NOT e.assessment IN ['REJECTED', 'SUPERSEDED_CROSS']] AS standing,
       [e IN ev WHERE e.assessment IN ['REJECTED', 'SUPERSEDED_CROSS']] AS retired
  WITH syn, proposed, standing, retired,
       [e IN standing WHERE e.assessment = 'VERIFIED'
                        AND coalesce(e.direction, '') <> 'refutes'] AS supports,
       [e IN standing WHERE e.assessment = 'VERIFIED'
                        AND e.direction = 'refutes'] AS refutes,
       [e IN standing WHERE e.assessment = 'PREDICTION'] AS predictions,
       [e IN standing WHERE e.assessment <> 'PREDICTION'] AS real
  RETURN CASE
    WHEN 'disputed' IN syn                                  THEN 'DISPUTED'
    WHEN size(supports) > 0 AND size(refutes) > 0           THEN 'DISPUTED'
    WHEN size(supports) > 0                                 THEN 'VERIFIED'
    WHEN size(refutes) > 0                                  THEN 'REJECTED'
    WHEN size(retired) > 0
         AND size(predictions) = size(standing)             THEN 'REJECTED'
    WHEN size(standing) > 0
         AND size(predictions) = size(standing)             THEN 'HYPOTHESIS'
    WHEN any(e IN standing WHERE e.assessment = 'AWAITING_SIGNOFF')
                                                            THEN 'UNASSESSED'
    WHEN size(real) > 0
         AND all(e IN real WHERE e.assessment = 'SECONDARY_ONLY')
                                                            THEN 'INCONCLUSIVE'
    WHEN size(standing) > 0
         AND (any(e IN real WHERE e.assessment = 'INCONCLUSIVE')
              OR 'weak_or_mixed' IN syn)                    THEN 'INCONCLUSIVE'
    WHEN size(standing) > 0                                 THEN 'UNASSESSED'
    WHEN proposed > 0                                       THEN 'HYPOTHESIS'
    ELSE null
  END AS target_hop
}

// hop 3, target -> disease: VERIFIED only when a primary paper and a named
// signer are recorded on the edge itself, otherwise UNASSESSED
OPTIONAL MATCH (t)-[rd:RELEVANT_TO_DISEASE]->(d:Disease)

WITH s, c, t, d, plant_hop, target_hop,
     CASE WHEN d IS NULL THEN null
          WHEN rd.signed_pmid IS NOT NULL AND rd.signed_by IS NOT NULL
               THEN 'VERIFIED'
          ELSE 'UNASSESSED' END AS disease_hop,
     {VERIFIED: 6, DISPUTED: 5, INCONCLUSIVE: 4,
      UNASSESSED: 3, HYPOTHESIS: 2, REJECTED: 1} AS strength
WITH s, c, t, d, plant_hop, target_hop, disease_hop, strength,
     [x IN [plant_hop, target_hop, disease_hop] WHERE x IS NOT NULL] AS hops
WITH s, c, t, d, plant_hop, target_hop, disease_hop, strength,
     reduce(w = hops[0], x IN hops |
            CASE WHEN strength[x] < strength[w] THEN x ELSE w END) AS path_tag
RETURN s.key AS species_key, s.name AS plant,
       c.key AS compound_key, coalesce(c.display_name, c.name) AS compound,
       t.key AS target_key, t.name AS target,
       d.key AS disease_key, d.name AS disease,
       plant_hop, target_hop, disease_hop, path_tag,
       path_tag = 'VERIFIED' AS asserted
ORDER BY strength[path_tag] DESC, plant, compound, target, disease
