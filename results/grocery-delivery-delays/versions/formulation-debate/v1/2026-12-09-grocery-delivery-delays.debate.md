# Principal Data Scientist Debate: Grocery Delivery Delays

**Input:** `briefs/2026-12-09-grocery-delivery-delays.json` (Screening Agent output, approved 2026-12-09)
**Participants:** **DS-A** (Business Strategy & Decision Science), **DS-B** (Applied ML & Statistical Science)
**Labelling convention:** *client-stated* means it appears in the brief. *Reported, unverified* means the client says it exists. Everything else is a proposal or a hypothesis.

---

## 1. Understanding the business domain

**DS-A:** This is a regional grocery delivery business delivering physical orders to customers. The 45-minute order-to-door target suggests on-demand delivery rather than scheduled slots, but that's the Screening Agent's assumption. The client didn't say it. The brief also says nothing about how they make money. The usual model is basket margin plus delivery fees, and grocery is a high-frequency repeat purchase, so a late order probably costs retention, plus any refunds or credits. None of that is quantified. On the cost side: driver labour, picking labour if fulfilment is in-house, vehicles.

**DS-B:** Before we go further, "logistics" is too broad a label. This isn't parcel forecasting or route optimisation. The brief contains two different scientific problems. One is retrospective measurement: did delivery time change about two months ago, and why? The other is live, order-level risk prediction for dispatch managers during a shift. They need different methods and different standards of validity. Fold them into one model and we answer both badly.

**DS-A:** Agreed. The workflow I'd infer is order placed → picking/packing → driver assignment/dispatch → travel → delivered. The client only implied "placed" and "delivered". The brief says explicitly that it's unknown which events the timestamps capture, so the middle stages are my assumption.

**DS-B:** That's a big deal. If only placed and delivered are captured, we can't decompose delivery time by stage, and a live model would know very little about where an open order is. I'd also flag scheduled orders. If any orders are booked for a later window, "placed to delivered" measures customer choice, not performance. We'd need to restrict the population to on-demand orders, and we don't know whether scheduled orders exist.

**DS-A:** Stakeholders. Dispatch managers are the users and decide things during shifts. Client leadership owns the 45-minute target. Ops IT will maintain the system. Drivers are affected twice: their GPS is the sensitive data, and they'll bear any interventions. Customers are the ones complaining. Picking staff may be involved if picking is in-house, which we don't know.

**DS-B:** And the cost of getting a decision wrong: a false warning spends dispatcher attention, and a missed warning leaves a late order untouched. We can't price either until we know what dispatchers actually do with a warning.

## 2. Interpreting the business problem

**DS-A:** My reading: deliveries have got slower, complaints have gone up, and the client wants dispatch managers warned about orders that will miss 45 minutes.

**DS-B:** I'd challenge "deliveries have got slower". The brief says the slowdown is known through complaints, not from a measured change in delivery time. A rise in late-delivery complaints has at least four explanations:
1. Delivery times genuinely increased.
2. Volume grew while the late *rate* stayed flat, so absolute complaints rose.
3. Complaint propensity changed: a new channel, shifted expectations, or a competitor raising the bar.
4. What customers are told changed, for example a new ETA display.

Only the first is a delivery-time problem.

**DS-A:** Fair, and the second deserves emphasis, because we don't even know whether complaints are counted as an absolute number or per order. But I won't let it block the warnings. The client set the 45-minute target independently. Even if nothing changed in October, every miss is a miss against a client-stated outcome.

**DS-B:** Only if a warning leads to something. The brief says the actions available to dispatch managers are unknown. A prediction without a lever is just a dashboard.

**DS-A:** Accepted, and it's the biggest gap. Plausible levers, all of them my proposals: reassign or re-sequence drivers, push an order up the picking queue, bring in extra capacity, or contact the customer proactively. That last one doesn't make the order any faster, but it might prevent the complaint.

**DS-B:** That matters for the formulation. Complaints could fall without delivery time improving, and vice versa. So we need delivery-time outcomes *and* the complaint outcome as separate metrics, and neither can stand in for the other.

**DS-A:** There are two ambiguities in the target. First, does "under 45 minutes" mean per order or on average? An average of 44 minutes can hide a tail of 90-minute orders, which is exactly what customers complain about. I want per-order attainment as the primary reading.

**DS-B:** Agreed. We report the distribution too, and keep "which statistic" as an open question. The second ambiguity: complaints are about orders "late by over an hour". The client clarified that 45 minutes means total time, not lateness past a promise. But "late by over an hour" could still mean more than 60 minutes total, or 60 minutes past some promised time. Screening assumed the first reading. We carry that as an assumption.

**DS-A:** Root causes, all hypotheses with none evidenced:
- demand growing faster than driver capacity;
- a change in drivers, staffing or delivery partners;
- service-area expansion making trips longer;
- slower picking;
- a change in dispatch, batching or systems;
- seasonal effects (two months before 9 December is early October: darker evenings, weather, the run-up to the holidays);
- a change on the complaint side with no change in delivery time.

**DS-B:** All hypotheses, yes. The brief says outright that it's unknown whether anything changed.

**Agreed problem statement:** *Late-delivery complaints have risen since about October 2026, but nobody has measured whether total delivery time has changed. The business needs to (a) establish whether, where and in which stage delivery time changed, and what accompanied the change, and (b) give dispatch managers timely, prioritised warnings during each shift about open orders likely to miss the client's 45-minute target, so they can act. What actions they can take is not yet defined.*

## 3. Business objectives

**DS-A:** Proposed objectives:
- **BO1 (primary):** raise the share of orders delivered in under 45 minutes.
- **BO2 (primary):** reduce severe delays (over 60 minutes) and the complaints that follow them.
- **BO3 (secondary):** establish whether and where delivery time changed.
- **BO4 (secondary, enabling):** give dispatchers actionable warnings within their attention capacity.
- **BO5 (secondary, guardrail):** do all of this without displacing lateness onto other orders, raising cost or cancellations, or breaching driver privacy.

**DS-B:** I'd argue BO3 should come first. Not for its value, but because it's a prerequisite. Without it we can't confirm that the ML1 label means anything: which events exist, how often 45 minutes is missed, how prevalent lateness is. And BO4 isn't an end in itself. It's a means to BO1 and BO2.

**DS-A:** BO4 as a means, agreed, and it stays secondary. On BO3: the screening assumption, approved by the client, puts warnings first. So BO3 comes first *in sequence* for the baseline, but stays secondary in priority.

**DS-B:** Fine, with a caveat. I'd make the warning build wait for that baseline. You'd run the two in parallel. Let's record that as an unresolved difference on sequencing.

## 4. Selecting business success metrics

**DS-A:** For the headline outcome I'd start with mean total delivery time.

**DS-B:** The mean is the wrong headline. It moves with the tail but doesn't tell you how many customers missed the target. A per-order **45-minute attainment rate (BM1)** matches the client's threshold. Its weakness is that a 46-minute order and a 120-minute order count the same. So I'd pair it with a **severe-delay rate over 60 minutes (BM2)**, which matches what people complain about, and keep the full **distribution (BM4: P50, P90, mean)** as a diagnostic.

**DS-A:** Agreed. The denominator is delivered orders, but there's a trap: if late-running orders get cancelled, they drop out of the denominator and attainment looks *better*.

**DS-B:** Survivorship bias. So BM1 is computed on delivered orders, with a sensitivity variant that counts post-placement cancellations as misses, plus **cancellation rate (BM12)** as a guardrail.

**DS-A:** I want the **late-delivery complaint rate per 1,000 delivered orders (BM3)** as a primary outcome. It's what triggered this engagement.

**DS-B:** As a primary outcome, yes. As an ML label, never: complaints are self-selected, the propensity to complain shifts, and they may not even link to order IDs. I'd add **complaint propensity (BM7)**, meaning complaints per severely late order. If propensity rose while BM2 stayed flat, the problem sits on the complaint side, not in delivery.

**DS-A:** That cleanly separates "slower" from "complaining more". Other diagnostics: **stage durations (BM5)**, if the timestamps allow, and a **demand-to-capacity ratio by zone and hour (BM6)**, if roster data exists.

**DS-B:** On BM5: total time is the sum of the stage durations, so the change in the *mean* decomposes exactly. Percentiles don't add up, so for the tail we report stage durations conditional on the order being late.

**DS-A:** Operational metrics: **warning coverage at lead time L (BM8)**, **alerts per dispatcher-hour (BM9)** and **warning action rate (BM10)**. BM10 needs action logging that may not exist.

**DS-B:** None of those is an outcome. You can push coverage up by lowering the threshold, swamp the dispatchers, and achieve nothing. We should say explicitly that they don't imply outcome improvement.

**DS-A:** Guardrails:
- **Displacement (BM11):** attainment among non-warned orders compared with a control, because prioritising flagged orders takes shared drivers away from the others.
- **Cancellations (BM12).**
- **Cost per order (BM13):** extra drivers would improve speed at a price, and the client gave no cost constraint.

**DS-B:** On targets: only the 45-minute threshold is client-stated. There's no required attainment share, no baseline and no complaint target, so everything else stays null.

## 5. Challenges and counterarguments

**DS-A:** Can we use the warning model's feature importance or SHAP values to explain the slowdown?

**DS-B:** No, and that's the most tempting mistake in this brief. A model trained across the whole period explains variation *between orders*, for example that long-distance orders run later. It doesn't explain *change over time*. A feature can be highly predictive and completely stable before and after October. Explaining a change takes period-over-period decomposition (by stage, by segment, mix versus rate). Even that is associational unless it lines up with a dated business change.

**DS-A:** Accepted. Then is ML right for the warnings at all? "Flag any order not dispatched by minute X" is an obvious rule.

**DS-B:** That rule is the baseline the model has to beat, at the same alert budget and lead time. If the rule captures most late orders, ship the rule. And if the root cause turns out to be a capacity gap, fixing staffing could matter more than any warning.

**DS-A:** GPS: sensitive, and its use is unconfirmed.

**DS-B:** Then the core formulation must not depend on GPS. GPS features are an optional tier, and we measure their incremental value only after use is approved. That decision belongs to the client and their privacy or compliance function, not to us.

**DS-A:** One more. "Within minutes" is a freshness requirement on the *features*, not just on scoring. A zone-load feature refreshed hourly breaks it.

## 6. ML problem formulations

**DS-B:** **ML1, late-order risk classification.** A dynamic binary classifier that scores each open on-demand order at landmarks: at placement, at each captured status event, and on a periodic refresh. It estimates P(T ≥ 45 | information at τ).

**DS-A:** Dispatchers don't want probabilities. They want a short list.

**DS-B:** Then the score does two jobs: it ranks open orders, and it alerts above a threshold chosen to fit the alert budget. Calibration still matters. Without it the threshold drifts and dispatchers learn to ignore the score.

**DS-A:** What about orders already past 45 minutes? They're trivially late.

**DS-B:** Right, so they're excluded from ML1 evaluation. Once an order passes 45 minutes, the useful question becomes whether it will pass 60. That's the case for **ML2, quantile regression of total delivery time**, which predicts the conditional P50 and P90. One model then serves the 45-minute threshold, the 60-minute threshold, and whatever threshold applies if 45 minutes turns out to be internal and a separate customer promise exists.

**DS-A:** It's also harder to explain and harder to set a threshold for. I'd lead with ML1, because it maps directly onto the warning.

**DS-B:** I'd lead with ML2 for the flexibility. We won't settle this without evaluating both. Both go downstream as candidates, ML1 recommended as primary, and we record the disagreement.

**DS-B:** I also considered a survival model. Historically almost every order resolves within hours, so there's little right-censoring in training, and cancellation is a competing risk. Survival adds complexity without clear gain here. It's worth revisiting if cancellations turn out to be frequent.

**DS-A:** **ML3** is the diagnosis.

**DS-B:** And it isn't predictive ML. It's change-point detection on daily delivery-time and complaint series, stage and segment decomposition, and a mix-versus-rate split, all aligned against a dated business-change log that the client would have to supply. I'm listing it with the ML problems for traceability: its outputs, its dependencies, and the fact that it can't establish cause.

**DS-A:** Considered and deferred:
- zone-level demand and capacity forecasting (actions unknown, beyond the brief);
- uplift modelling of interventions (no defined or logged actions);
- route or dispatch optimisation (not requested).

## 7. Prediction targets and conceptual labels

**DS-B:** T_i = t_delivered,i − t_placed,i in minutes, on-demand orders only.
- **ML1 positive:** T ≥ 45. The target is "under 45", so exactly 45 counts as a miss.
- **ML1 negative:** T < 45.
- **Cancelled orders:** excluded from the primary label and analysed separately. Whether a late cancellation counts as a failure is an open question.

**DS-A:** When is an order eligible for scoring?

**DS-B:** At τ, if it's placed, not yet delivered, and has elapsed less than 45 − L minutes, where L is the minimum actionable lead time. L is unknown because it depends on the actions. On training sampling: if we snapshot every minute, late orders contribute more rows. That's length-biased sampling. So we use fixed landmarks, for example minutes 0, 10, 20 and 30 plus status-event landmarks, or we weight each order equally.

**DS-A:** How long until labels mature?

**DS-B:** Not long. The label resolves at delivery, usually within hours, so unlike credit risk, delay isn't the issue. *Label quality* is. If drivers tap "delivered" before or after the actual handover, T carries measurement error, and you'd see it as stacking at particular durations. Complaints take days to mature, but that affects BM3 and BM7, not ML1.

**DS-A:** ML2's target is the same T, or the remaining time R = t_delivered − τ. ML3 has no labels.

## 8. ML evaluation metrics

**DS-B:** Everything for ML1 is evaluated *per landmark*. Pooling all snapshots inflates the numbers, because late-stage snapshots are easy to call.
- **ROC-AUC and PR-AUC per landmark.** Prevalence is unknown; it could be 5% or 40%. So we report both, with prevalence alongside. PR-AUC is threshold-free and ignores the alert budget.
- **Recall at a fixed alert budget with lead time ≥ L.** This is the primary operational metric. It depends on the threshold and needs both B and L.
- **Precision at the operating threshold,** for dispatcher trust.
- **Brier score and calibration** (reliability curve, ECE), per landmark and per segment.
- **Lead-time distribution of first correct alerts,** and **alert churn.**
- Everything is reported **relative to the rule baseline.**

**DS-A:** What do these miss?

**DS-B:** They all assume a world with no intervention. None of them shows that an alert produces a faster delivery. And once warnings change behaviour, the outcomes of flagged orders are contaminated.

The other problems:
- **ML2:** pinball loss at q = 0.5 and 0.9; empirical P90 coverage per segment; MAE of the median; Brier score of the derived P(T ≥ 45) and P(T > 60), for a head-to-head comparison with ML1.
- **ML3:** effect sizes with block-bootstrap CIs, change-point location uncertainty, and an additivity check on the stage decomposition. These are statistical-validity measures, not accuracy measures.

## 9. Business-to-ML mapping

**DS-A:** Let's be honest about each link.

| Business metric | ML problem | Key ML metrics | Relationship |
|---|---|---|---|
| BM1: 45-minute attainment | ML1, ML2 | Recall@B with lead ≥ L, per-landmark PR/ROC-AUC, calibration, Δ vs rule; pinball loss, Brier₄₅ | Indirect: ranking → alert → action → faster delivery. The last two links are unknown. |
| BM2: severe delay over 60 minutes | ML2, ML1 | P90 coverage, Recall₆₀@B, pinball₀.₉; ML1 Capture₆₀ | Indirect |
| BM3: complaint rate | ML1 | Recall@B with lead ≥ L | Indirect and weak; mediated by BM7 and by actions not yet defined |
| BM4–BM7: diagnostics | ML3 | Δ with CIs, change-point support, mix/rate and stage shares | Descriptive, not model-driven |
| BM8: coverage | ML1 | Recall@B with lead ≥ L, lead-time distribution | **Direct**: computed from model outputs |
| BM9: alert load | ML1 | Precision at threshold, alert churn | **Direct**: set by threshold and cadence |
| BM10: action rate | ML1 | Precision, calibration | Indirect and behavioural |
| BM11: displacement | ML1 | None offline | Experiment only |
| BM12: cancellations, BM13: cost | None | None | No ML mapping |

**DS-B:** On validation: every indirect link needs a controlled comparison. Randomising per order is invalid, because dispatchers and drivers are shared, so treated orders draw resources from untreated ones. That's the displacement effect itself. A switchback design (warnings on or off by zone × time block) or randomisation by dispatcher-shift is more defensible. Before any of that, run shadow mode: score live and show nothing. That tests feature parity and latency without touching anyone's behaviour.

## 10. Conceptual data requirements

**DS-A:** Proposed, none of it verified:
- an order event log (reported to exist; which events it captures is unknown);
- order attributes (item count, basket size, site, zone, distance);
- dispatch and assignment records;
- driver roster and shifts;
- cancellations;
- complaints linked to order IDs;
- driver GPS (conditional on approval);
- weather and calendar data.

ML3 also needs a dated business-change log from the client.

**DS-B:** The critical requirement is **point-in-time reconstruction**. Can we rebuild each order's state as of τ? Operational databases often overwrite status fields with the final state, and without an event history, live-equivalent training features may not be recoverable.

On history: the baseline needs to run well before October 2026, and a full prior year would let us separate seasonality from the change. That's a proposal; actual coverage is unknown.

Leakage risks:
- features derived from t_delivered;
- actual dispatch time used when scoring before dispatch;
- zone aggregates that include the order's own outcome;
- complaints used as features;
- random train/test splits.

Biases:
- length-biased snapshots;
- cancellation survivorship;
- scheduled orders mixed into the population;
- GPS missing not at random;
- after deployment, labels contaminated by interventions.

## 11. Scientific risks

**DS-B:** The headline risks:
1. Timestamps cover only placed and delivered, which cripples both the diagnosis and the live state features.
2. The slowdown may not be a delivery-time change at all.
3. A regime shift around October falls inside the training window.
4. A feedback loop after deployment, as interventions change the labels of flagged orders.
5. Length-biased sampling, and inflated metrics from pooled snapshots.
6. Leakage from features that aren't point-in-time.
7. Cancellation survivorship.
8. Confounding in the diagnosis: season, volume and capacity move together.
9. Interference in experiments.
10. Error in the delivered timestamp.
11. Live features not fresh enough.
12. Scheduled orders in the population.
13. GPS governance and missingness.

**DS-A:** And the business risk: we build warnings, dispatchers have no real lever, and the project gets judged on an outcome it could never move. Defining the actions is a precondition, not a detail.

## 12. Final agreement and unresolved questions

**Agreed:**
- **Problem:** an unverified slowdown, evidenced only by complaints, plus a need for actionable live warnings against the client's 45-minute target.
- **Primary metrics:** BM1 (45-minute attainment), BM2 (severe-delay rate over 60 minutes), BM3 (late-complaint rate per 1,000 orders).
- **ML problems:**
  - ML1, dynamic late-risk classifier: recommended primary serving formulation.
  - ML2, quantile delivery-time regression: candidate and complement.
  - ML3, non-ML diagnostic analysis: prerequisite baseline, run first.
- **Baseline rule:** any model must beat a rule baseline at equal alert budget and lead time.
- **GPS:** the formulation must not depend on driver GPS.
- **Causality:** feature importance is not root-cause evidence. Business impact requires a switchback or cluster-randomised pilot with displacement, cancellation and cost guardrails. Nothing is claimed as causal.

**Unresolved disagreements:**
1. *Primary serving formulation:* DS-A favours ML1; DS-B favours ML2. To be settled by offline comparison at equal alert budget.
2. *Sequencing:* DS-B would make the warning build wait for ML3 to confirm timestamp coverage and a measurable delivery-time problem. DS-A would run them in parallel, given the client's priority and the independent 45-minute target.

**Unresolved decisions (client input needed):**
- dispatcher actions, minimum lead time L and alert budget B;
- whether 45 minutes applies per order or as an average, and whether it is a customer promise or an internal goal;
- what "late by over an hour" means;
- how cancelled orders are treated;
- whether scheduled orders exist;
- whether and how driver GPS may be used;
- the business-change log for around October 2026;
- guardrail thresholds.
