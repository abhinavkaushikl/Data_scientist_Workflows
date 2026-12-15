# Deliverable A: Principal Data Scientist debate

**Brief:** `briefs/2026-12-09-grocery-delivery-delays.json`, approved by the client 2026-12-09. It carries no upstream `human_feedback` record.
**Checkpoint 1 input:** U1, *"Please have the scientists challenge whether a model is needed at all, or whether a simple rule would do."*

---

## 1. Understanding of the business domain

**DS-A:** This is a regional grocery business that delivers on demand. Our working assumption is that customers order now and expect delivery the same hour; the brief assumes this, it is unconfirmed, and it follows from the 45-minute order-to-door figure. Revenue comes from basket margin and delivery fees. Costs come from picking labour, driver time and the number of drivers on shift. Lateness hurts in three ways: complaints, refunds or credits (not mentioned in the brief, so I won't assume them), and customers who stop ordering. Dispatch managers decide things during each shift: which driver takes which order, in what sequence, and whether to escalate. Store and workforce planners make slower decisions such as shift staffing, and those sit outside the stated users.

**DS-B:** The sub-domain is last-mile delivery-time risk, together with diagnosing a performance regression. That differs from parcel logistics in ways that matter for the formulation. An order lives about 30 to 60 minutes, not days. Its total time is a chain of stages: placement, picking, waiting for a driver, travel. And the state changes minute by minute while the order is live. So "predict lateness" is not a single prediction. It depends heavily on *when* in the order's life we predict.

**DS-A:** There is also a second, slower question in scope, "why does it feel slower?", which is a diagnostic question about the business, not a per-order prediction.

## 2. Interpretation of the business problem

**DS-A:** Here is my statement of the problem. Customers complaining about orders more than an hour late have increased over about two months. The business wants total delivery time back under 45 minutes, and wants dispatch managers warned during the shift about orders at risk.

**DS-B:** I'd challenge the screening on three points before we accept that.
1. **The slowdown has not been measured.** The brief says plainly that it is "known through complaints rather than a measured change in delivery times." Complaints can rise for reasons other than delivery time: higher order volume, a new complaint channel, or a change in customer mix. The first deliverable has to measure whether delivery times actually shifted, when, and where.
2. **There are two thresholds, and they are not the same.** The target is 45 minutes. The complaints are about "over an hour." The screener assumed these may be the same quantity, and that is unconfirmed. The complaint symptom is a tail phenomenon (>60 min); the target is a 45-minute threshold. The tail could have grown while the median stayed the same, or the other way round.
3. **Warnings do not reduce lateness by themselves.** The brief says outright that the actions available after a warning are unknown. If managers cannot reassign, expedite or tell the customer, a perfect warning changes nothing in delivery time.

**DS-A:** Agreed on all three. On point 3, I'd add that one useful action may be telling the customer proactively. That could reduce complaints without changing delivery time at all. So we keep delivery time and complaint rate as separate outcomes.

**DS-B:** Then root causes. The brief has **no evidence** for any cause. Everything we list is a hypothesis:
- demand outgrew driver or picker capacity;
- a change in zones or service area that made travel distances longer;
- staffing, driver or partner changes;
- a systems or dispatch-logic change;
- seasonality or weather (two months before December puts it around October and November);
- a change in measurement or complaint channels.

**DS-A:** And the current decision process is essentially reactive. Managers see trouble when an order is visibly overdue or when a customer complains. The process we want is proactive: during the shift, managers see a short, prioritised list of live orders at risk, early enough to act.

## 3. Business objectives

**DS-A:** I propose three objectives:
- **BO1 (primary):** restore total delivery time against the 45-minute target, and reduce late-delivery complaints.
- **BO2 (primary):** give dispatch managers live, early warnings of at-risk orders. The brief treats this as the priority.
- **BO3 (secondary):** explain the slowdown: whether it happened, when, where, at which stage, and alongside which business changes.

**DS-B:** I'd argue BO3 is a *prerequisite* in sequence, even if it ranks second in priority. If the cause is one structural break, such as a third fewer drivers in one zone since October, then the right intervention is staffing, not an alerting model. The diagnosis also tells us whether training data from before the break represents the present.

**DS-A:** Fair. We'll keep the client's priority (warnings first) but sequence the diagnosis first. I'll record that as a decision, not a change of priority.

## 4. Selecting business success metrics

**DS-A:** Primary outcomes:
- **BM1, 45-minute attainment rate:** delivered orders with (delivered_ts − placed_ts) ≤ 45 min, divided by delivered orders. The client gave the 45-minute threshold. They gave no attainment-rate target, so the target is null.
- **BM2, late-delivery complaint rate:** lateness complaints per 1,000 delivered orders. This is the symptom the client actually sees.

**DS-B:** BM1 has a survivorship hole. If late orders get cancelled, they drop out of the denominator and attainment *improves*. Cancellations have to be a guardrail (BM6). Also, should BM1 count orders cancelled after 45 minutes without delivery as failures?

**DS-A:** Yes. I'd define a companion version that counts them as failures, and report both.

**DS-B:** For diagnostics:
- **BM3:** the distribution of total delivery time (median, P90, and the share above 60 minutes), by period and segment. This is the measurement we are currently missing, and the >60 share links directly to the complaints.
- **BM9:** time spent in each stage, if the timestamps capture the stages. That is an open question.
- **BM10:** orders per active driver-hour by zone and hour, for the capacity hypothesis.

**DS-A:** Operational metrics:
- **BM4:** alerts per dispatch manager per shift. This is alert load, and it sets the operating threshold.
- **BM5:** late-order warning coverage, the share of orders that turned out late and received a warning at least L minutes before the 45-minute mark. L is a business parameter we do not know.

**DS-B:** Guardrails:
- **BM6:** cancellation rate.
- **BM7:** 45-minute attainment among orders that were *not* alerted. If managers move drivers toward alerted orders, other orders can become late, and the overall figure hides that displacement.
- **BM8:** the share of alerts dismissed without action, which measures alert fatigue.

**DS-A:** I don't want "model precision" presented as a business metric. BM8 is the business-side reflection of precision, and it can move for reasons the model doesn't control, such as managers being too busy.

**DS-B:** Agreed. No numeric targets anywhere except the client's 45-minute threshold.

## 5. Challenge (from U1): is a model needed at all, or would a simple rule do?

**DS-A:** I'll make the case for the rule. Dispatch managers already have a sense of "this one's taking too long." Here are three candidate rules any Ops IT team could maintain:
- **R1, stage-age rule:** alert if an order is not picked by minute *a*, or not with a driver by minute *b*.
- **R2, segment-rate rule:** alert at placement if the order's zone × hour slot had a recent late rate above *p*.
- **R3, load rule:** alert at placement if open orders per available driver in the zone exceeds *k*.

They are transparent, cheap, and need no retraining. If the slowdown is one capacity shock in two zones, R3 might catch most of it.

**DS-B:** That's a serious contender, and I won't dismiss it. But each rule has a structural weakness that is worth stating before anyone runs the comparison.
- R1 is precise but **late**. By the time an order is unpicked at minute 25, little lead time is left before the 45-minute mark. It does well on recall and poorly on lead time.
- R2 gives lead time but **no discrimination within a segment**. Every order in a bad zone-hour gets the same flag, so at a fixed alert budget it spends alerts on the segment, not on the order.
- R3 reacts to load, but only to load. It misses lateness that comes from distance, basket size or store-specific picking delays.

A model's possible advantage is combining these signals at the same scoring time. Whether that advantage exists is an **empirical question**. I can't answer it from the brief, and I won't claim it.

**DS-A:** Then let's make the comparison fair and decisive. I propose:
1. **The rules are mandatory baselines, not straw men.** Their parameters are tuned on the same training window as any model.
2. **Comparison at the same operating point.** That means the same alert budget (alerts per manager per shift, BM4), the same scoring times, and the same minimum lead time L. Comparing a model's PR-AUC with a rule's single threshold point is not a fair comparison.
3. **A model is adopted only if it beats the best tuned rule by a margin agreed in advance,** on recall at budget with lead time (and on PR-AUC). The margin is not something we can set. It goes to the client as an open question.
4. If the gain is small, **the rule wins on maintainability.** Ops IT will maintain this, according to the brief.

**DS-B:** I'd add a fourth possible outcome: neither the rule nor the model. If the diagnosis shows a single structural cause and managers have no effective action, the right recommendation is operational (staffing, zones), and warnings mostly help customer communication. That outcome must stay possible.

**DS-A:** Agreed. That is how we handle U1: a real comparison at an agreed operating point, with the rule able to win.

## 6. ML problem formulations

**DS-B:**
- **ML1, late-order risk classification (binary). This is the core formulation.**
  - **Unit:** an order snapshot, meaning an order at a scoring time τ. τ is placement, then each state change or a fixed interval, while the order is live and less than 45 minutes have passed.
  - **Target:** whether total delivery time will exceed 45 minutes.
  - **Horizon:** from τ to placement + 45 min.
- **ML2, remaining-delivery-time quantile regression.** It predicts quantiles (for example the median and the P90) of time to delivery from τ.

**DS-A:** Why both? The decision is a threshold decision, so ML1 matches it directly.

**DS-B:** Because "45 min" might be an internal goal and not the customer promise. That is an open question in the brief. If the business has promised windows, or the threshold moves, ML2 gives P(>T) for any T and also gives ETA ranges. My position is that ML1 is recommended and ML2 is a conditional alternative, built only if the threshold question resolves toward promised windows. We should not build two models before we know which one the decision needs.

**DS-A:** Accepted. For BO3:
- **ML3, change-point and segment decomposition of delivery-time and complaint series.** This is time-series change-point detection, applied to daily and zone-level BM3, BM2, BM9 and BM10. It answers whether the change was gradual or sudden, when it started, and where.
- **ML4, causal attribution of the slowdown to business changes.** This is causal inference, for example difference-in-differences across zones with staggered changes. It is conditional on a dated log of business changes existing.

**DS-B:** I want ML3 and ML4 kept clearly apart from prediction. ML3 finds *when and where*. It does not find *why*. If several changes happened at once, ML4 may not be able to separate them, and we must say so rather than name a cause.

## 7. Prediction targets and conceptual labels

**DS-B:** The ML1 label:
- **Positive:** a delivered order with delivered_ts − placed_ts > 45 min, or an order cancelled after 45 minutes had passed without delivery.
- **Negative:** a delivered order with total time ≤ 45 min.
- **Excluded:** orders cancelled before minute 45, because the outcome is never observed. These are reported separately, never silently dropped. Scheduled or future-slot orders, if they exist, are also excluded until their reference point is defined.

**DS-A:** And snapshots taken after minute 45 aren't scored, because the outcome is already known.

**DS-B:** Right. Because each order has many snapshots, evaluation must count **alerts per order**, using the first alert time. Otherwise long-running orders get counted many times.

**DS-A:** For ML2, the label is delivered_ts − τ, and cancellations are right-censored. For ML3 and ML4 there are no labels in the supervised sense. Their outputs are judged against a dated record of business changes and by plausibility.

## 8. ML evaluation metrics

**DS-B:** For ML1:
- **Recall at a fixed alert budget, with a minimum lead time L:** late orders whose first alert came at least L minutes before the 45-minute mark, out of all late orders, when the threshold is set so that alerts per manager per shift equal the budget. This is the primary metric, it is threshold-dependent, and it matches BM5.
- **Precision at the same budget:** this matches BM8, alert fatigue.
- **PR-AUC:** independent of the threshold and suited to an imbalanced late class, but it ignores lead time.
- **ROC-AUC:** secondary only, because it is misleading under imbalance.
- **Brier score and calibration curve:** these matter if managers are shown probabilities, or if the threshold has to be translated into alert volume when the base rate shifts.
- **All metrics broken down by** zone, hour, month (before and after the shift), and the snapshot stage.

**DS-A:** I'd add **lead-time distribution of true alerts**. A model that catches late orders only at minute 40 meets "recall" and fails the manager.

**DS-B:** Included as a reported curve: recall as a function of L.

For ML2:
- pinball loss at each quantile;
- empirical coverage of the P90;
- MAE of the median;
- signed bias.

For ML3:
- detection delay and location error against dated change events, where they exist;
- the false-alarm rate on periods known to be stable.

For ML4:
- no predictive metric applies;
- validity comes from parallel pre-trends, placebo dates and placebo zones, and sensitivity to overlapping changes.

## 9. Business-to-ML mapping

**DS-A:** The chain is: ML1 recall at budget with lead time → alerts in time (BM5) → manager acts → fewer late orders (BM1) and fewer complaints (BM2). Every arrow after the first is unproven. The middle one depends on actions we don't know.

**DS-B:** So:
- **BM4 and BM5 → ML1:** a *direct* relationship. BM5 is essentially the online version of the offline metric.
- **BM1 and BM2 → ML1:** *indirect*, and it has to be validated with a controlled rollout. For example, randomise by zone-shift or by order, alerts versus no alerts, rule versus model.
- **BM3, BM9 and BM10 → ML3, and BM10 → ML4:** diagnostic.
- **BM6 → ML1:** indirect, as a guardrail.
- **BM7 → no ML mapping.** It measures displacement from interventions, which no offline metric captures. Only a controlled rollout reveals it.
- **BM8 → ML1 precision at budget:** indirect, because fatigue also depends on workload.

**DS-A:** No causal claim is established, because the brief reports no experiment.

## 10. Conceptual data requirements

**DS-B:** All of these are *proposed*. The only thing the client reports is that order timestamps exist (which events, unknown) and that driver GPS exists (use unconfirmed). Neither has been verified.

For ML1:
- **Orders and their events:** placed, accepted, picking start and end, driver assigned, picked up, delivered, cancelled.
- **Stores and zones.**
- **Driver shifts and availability over time.**
- **Dispatch assignments.**
- **Calendar, holidays and weather.**
- **GPS, possibly:** only after privacy approval. The first formulation must work without it.
- **History:** pre-shift and post-shift periods, at least several weeks after the shift for validation, covering weekday and hour cycles.

**DS-A:** For ML3 and ML4, add:
- complaints with timestamps, category and channel;
- a log of dated business changes, which may not exist;
- order volume per zone.

**DS-B:** Leakage risks:
- delivered and cancel timestamps;
- complaints;
- any event after τ;
- driver assignment, if it is not yet made at τ;
- zone aggregates computed over the full day rather than up to τ.

Selection biases:
- survivorship through cancellations;
- labels shaped by dispatchers' existing interventions;
- complaint reporting bias.

## 11. Scientific risks

**DS-B:** The main risks:
1. **Base-rate and concept shift** at the slowdown. Data from before the shift misrepresents the present, so validation must be temporal and must cover the period after the shift.
2. **Feedback loop.** Once alerts drive interventions, future labels reflect those interventions. A small holdout that gets no alerts is needed for clean retraining labels and for measuring impact.
3. **Ambiguous labels:** 45 minutes versus a promised window, and how scheduled orders are handled.
4. **Unknown timestamp semantics.**
5. **Complaint lag and channel changes,** which affect BM2 and ML3.
6. **Overlapping changes** confound ML4.
7. **Evaluation population:** snapshots versus orders.
8. **GPS privacy.**

**DS-A:** Also an **unknown operating point**. Without an alert budget and a minimum lead time L from managers, we can't tune even the rule.

## 12. Final agreement and unresolved questions

**Both agree:**
- **Sequence:** BO3 diagnosis first (BM3 measurement, ML3), then the warning work.
- **Recommended formulation:** ML1, scored on live order snapshots, set against tuned rule baselines R1 to R3 at the same alert budget and lead time.
- **Primary business metrics:** BM1 and BM2.
- **Conditional formulations:** ML2, only if the threshold turns out to be a promised window, and ML4, only if a change log exists.
- **Business impact:** claimed only through a controlled rollout.

**Unresolved:**
- the alert budget;
- the minimum useful lead time;
- the margin a model must exceed the rule by;
- the manager actions available;
- whether 45 minutes is a promise or a goal;
- how scheduled and cancelled orders are handled;
- GPS use;
- what the timestamps capture;
- whether a log of business changes exists.

**Remaining disagreement:**
- DS-A would ship the best tuned rule first while the model is built.
- DS-B wants the rule and the model compared offline first, so the first rollout's control arm is clean.

The client decides; both options are recorded.

## 13. What the user added and how it was used

- **U1** (checkpoint 1): *"Please have the scientists challenge whether a model is needed at all, or whether a simple rule would do."* I classified it as a hypothesis to test, and it became topic 5.
  - **The outcome:** rules R1 to R3 are mandatory tuned baselines. Rules and models are compared at the same alert budget and lead time. A model is adopted only if it beats the best rule by a margin agreed in advance. The rule wins ties because Ops IT maintains the system. "Neither" is kept as a possible outcome.
  - **Requirement passed downstream:** UR1.
- **Checkpoint 2:** pending.

---

**Checkpoint 2 of 2 · before I finalize**

- **What we investigated:** the client-approved brief. We checked the screener's framing (unmeasured slowdown, the 45-minute versus 60-minute mismatch, unknown actions) and your rule-versus-model challenge.
- **Key findings:**
  - The slowdown is real only according to complaints so far, so measuring it comes first.
  - Warnings can't improve delivery time unless managers have actions.
  - Every root cause is a hypothesis.
  - Cancellations can make attainment look better than it is.
- **Key decisions:**
  - ML1, late-order classification on live snapshots, is the core formulation.
  - ML3, change-point diagnosis, comes first.
  - ML2 and ML4 are conditional.
  - BM1 (45-minute attainment) and BM2 (late-complaint rate) are the primary metrics.
  - Recall at a fixed alert budget with minimum lead time is the primary ML metric.
- **Recommendations:**
  - Tuned rules R1 to R3 are mandatory baselines.
  - A model must beat the best rule by an agreed margin, and the rule wins ties.
  - Business impact is claimed only through a controlled rollout with a no-alert holdout.
- **Unresolved:**
  - the alert budget, lead time L and the model-over-rule margin;
  - the manager actions available;
  - whether 45 minutes is a promise or a goal;
  - scheduled and cancelled orders;
  - GPS use;
  - timestamp events;
  - whether a change log exists;
  - rule-first rollout versus offline comparison first.
- **Further analysis that would help:** the Data Investigation Agent should check which events the timestamps capture and whether a business change log exists, and measure BM3 before and after the shift.

Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?