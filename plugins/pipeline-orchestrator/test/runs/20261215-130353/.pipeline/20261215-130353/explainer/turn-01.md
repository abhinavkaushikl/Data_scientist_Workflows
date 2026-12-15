**Checkpoint 1 of 2 · before I start**

I've read `formulations/2026-12-09-grocery-delivery-delays.json` in full, along with the content schema and the report template.

- **The problem:** complaints about late grocery deliveries have risen over about two months. The client's goal is a total delivery time under 45 minutes.
- **The ML problems:** four.
  - ML3, change-point diagnosis, comes first.
  - ML1, live late-order risk scoring, is the core.
  - ML2, remaining-time quantiles, and ML4, causal attribution, are conditional.
- **The metrics:** 10 business metrics, with BM1 (45-minute attainment) and BM2 (complaint rate) as the primary ones. There are 13 links from business metrics to ML metrics, and none of them has an established causal link.
- **Carried from the formulation stage:** your requirement UR1 says any model must beat the best tuned rule (R1 to R3) by a margin agreed in advance. That margin hasn't been set yet. One disagreement is still open: should the best tuned rule ship first, or should rule and model be compared offline first?

Before I write the explanation, is there anything about who will read it, or what it should emphasise, simplify or leave out, that I should know?