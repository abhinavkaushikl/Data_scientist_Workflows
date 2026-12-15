# grocery-delivery-delays

Every result saved for this problem, recorded by the results tracker each time a stage saved one. This page is generated from [manifest.json](manifest.json); don't edit it by hand. Every update is listed in [CHANGELOG.md](CHANGELOG.md).

## Current results

| Stage | Result | Version | Recorded copy | Recorded | Status | Built from |
|--:|---|---|---|---|---|---|
| 1 | Brief | v1 of 1 | [`briefs/2026-12-09-grocery-delivery-delays.json`](versions/brief/v1/2026-12-09-grocery-delivery-delays.json) | 2026-12-11 20:14 | approved |  |
| 2 | Formulation | v1 of 1 | [`formulations/2026-12-09-grocery-delivery-delays.json`](versions/formulation/v1/2026-12-09-grocery-delivery-delays.json) | 2026-12-11 20:14 |  | Brief v1 |
| 2 | Formulation debate | v1 of 1 | [`formulations/2026-12-09-grocery-delivery-delays.debate.md`](versions/formulation-debate/v1/2026-12-09-grocery-delivery-delays.debate.md) | 2026-12-11 20:14 |  | Brief v1 (inferred) |
| 3 | Explainer report | v1 of 1 | [`explanations/2026-12-09-grocery-delivery-delays.html`](versions/explanation/v1/2026-12-09-grocery-delivery-delays.html) | 2026-12-11 20:14 |  | Formulation v1 (inferred) |
| 4 | Connection map | not recorded yet | | | | |
| 5 | EDA findings | v1 of 1 | [`eda/2026-12-11-grocery-delivery-delays.json`](versions/eda-findings/v1/2026-12-11-grocery-delivery-delays.json) | 2026-12-11 20:14 |  | Formulation v1 (inferred) |
| 5 | EDA report | v1 of 1 | [`eda/2026-12-11-grocery-delivery-delays.html`](versions/eda-report/v1/2026-12-11-grocery-delivery-delays.html) | 2026-12-11 20:14 |  | Formulation v1 (inferred) |

Each link opens the recorded copy under `versions/`, which never changes. "Inferred" means the file doesn't name its input, so the tracker took the newest version written before it.

## Summary for modelling

Copied word for word from the current versions above; nothing here is added or interpreted. Each heading names the version it comes from. Use the recorded copies for the full detail.

### Problem (brief v1, approved)

Customer complaints about late grocery deliveries have risen over roughly the last two months. The client wants to understand why delivery times feel slower and to give dispatch managers early warnings of orders likely to run late, against a target of under 45 minutes total delivery time.

**Business outcome:** Total delivery time (order placed to order delivered) under 45 minutes, with dispatch managers warned early about orders at risk of running late.

**Success measures:**

- Total delivery time from order placed to delivered under 45 minutes, per the client

### ML problems (formulation v1)

- **ML1**: Binary classification, dynamic / landmark-based (repeated scoring of open orders)
  - Target: Y_i = 1[T_i >= 45], where T_i = t_delivered_i - t_placed_i in minutes; the model outputs P(Y_i = 1 | information at tau)
  - Unit: Order x scoring time: an on-demand order that has been placed and is not yet delivered, scored at defined landmarks (at placement, at each captured status event, and on periodic refresh every few minutes while open). Eligible only while elapsed time < 45 - L minutes.
  - Horizon: From scoring time tau until the order is delivered. The outcome threshold is fixed at t_placed + 45 minutes, so the actionable horizon shrinks as the order ages. Warnings are only useful at least L minutes before the 45-minute mark; L is unknown and depends on dispatcher actions.
  - Positive label: Order delivered with total delivery time T_i >= 45 minutes (the target is 'under 45', so exactly 45 counts as a miss).
- **ML2**: Quantile regression (conditional distribution of delivery time), dynamic / landmark-based
  - Target: Conditional quantiles Q_q(T_i | information at tau) for q in {0.5, 0.9} (proposed quantile set; final set to be decided), plus derived threshold-exceedance probabilities for 45 and 60 minutes
  - Unit: Order x scoring time, same landmarks as ML1. Unlike ML1, ML2 remains eligible after 45 minutes have elapsed, to assess severe-delay risk.
  - Horizon: From scoring time tau until delivery; no fixed cut-off
  - Positive label: Not applicable (continuous target). For threshold evaluation, the derived events are T_i >= 45 and T_i > 60.
- **ML3**: Statistical change-point detection and delivery-time decomposition (retrospective diagnostic analysis; not predictive ML)
  - Target: Not a prediction target. Estimands: change-point location(s) with uncertainty; magnitude of change in P50/P90/mean T, Attainment45, Severe60, ComplaintRate and Propensity60 with confidence intervals; stage and segment contributions to the change in mean T; mix vs rate components.
  - Unit: Aggregated time series: daily and zone-day / hour-of-week aggregates of delivery time, stage durations, order volume, demand-to-capacity ratio and complaints
  - Horizon: Retrospective; no forward horizon
  - Positive label: Not applicable (unsupervised / descriptive analysis)

### Business metrics (formulation v1)

- **BM1** 45-minute delivery attainment rate (primary_outcome)
- **BM2** Severe-delay rate (total delivery time over 60 minutes) (primary_outcome)
- **BM3** Late-delivery complaint rate (primary_outcome)
- **BM4** Total delivery time distribution and change versus baseline (diagnostic)
- **BM5** Stage-level duration decomposition (diagnostic)
- **BM6** Demand-to-capacity ratio (diagnostic)
- **BM7** Complaint propensity among late orders (diagnostic)
- **BM8** Late-order warning coverage at actionable lead time (operational)
- **BM9** Dispatcher alert load (operational)
- **BM10** Warning action rate (operational)
- **BM11** Lateness displacement onto non-warned orders (guardrail)
- **BM12** Post-placement order cancellation rate (guardrail)
- **BM13** Delivery operations cost per delivered order (guardrail)

### Data quality (EDA findings v1)

**Missing values** (5)

- `orders` (slot_start, slot_end): Missing for 51,091 orders (84.9%). Not applicable to on-demand orders
- `complaints` (order_id): No order id on 175 complaints (9.3%). Propensity measured on linked complaints over-represents app and email; linkage improves as the app share grows
- `dispatch_assignments` (picked_up_at, completed_at): 77 and 78 missing (0.1%). No pickup or delivery took place
- `drivers` (partner_company, left_on): 19 missing each (63.3%). True absence, not missing data
- `order_events` (picking_started, picked, driver_assigned): Intermediate events absent only for cancelled orders; 0 delivered orders lack any stage event (41.4%). Stage decomposition is complete for every delivered order

**Duplicates** (3)

- `all approved tables` (primary keys): No exact duplicate rows and no duplicated keys in orders, order_events, dispatch_assignments, cancellations, complaints, shifts, customers or weather_daily (0). No deduplication needed
- `order_events` (order_id, event_type): No order has the same event type twice (0). Each status is recorded once; first-occurrence logic is not needed but is harmless
- `drivers` (phone): 29 distinct values for 30 drivers. Minor master-data issue; irrelevant to the analyses

**Invalid values** (6)

- `order_events` (event_type, source_system): out_for_delivery (dispatch_legacy) stops and en_route (dispatch_v2) starts in October 2026. A stage definition using only one code silently loses every order on the other side of the change
- `order_events` (event_at): No negative stage durations in any of the six stages; no non-positive T (0). Events are in order; durations are trustworthy
- `order_events` (event_at): 1,213 same-driver delivery pairs less than a minute apart (918 at baseline, before batching existed). Possible bulk confirmation of deliveries by drivers; adds noise to the delivered timestamp. Seconds are not heaped at zero (1.7%)
- `dispatch_assignments` (assigned_at, driver_id): 98.3% of assignments fall inside a worked shift of the same driver; 0 during a no-show shift. Roster and dispatch agree closely; the small remainder may be shift overruns
- `cancellations` (cancelled_at): No cancellation is recorded later than 55 minutes after placement (4.2%). Probably a product rule; the competing outcome is truncated
- `holidays` (holiday_date): Calendar ends 2026-08-31. Christmas 2026 would be treated as a normal day

**Outliers** (3)

- `order_events` (T (placed to delivered)): IQR 1.5x flags 3,696 orders above 53.6 min; z-score flags 742; 295 orders exceed three hours (max 1,074 min) (0.60%). Rare real events (backlogs), not errors; the tail the complaints describe
- `orders` (distance_km): IQR 3x flags 295 orders above 8.9 km; max 13.8 km (0.6%). Different population (new district), not errors
- `orders` (basket_value_gbp): IQR 3x flags 323 baskets above GBP 188; max GBP 367 (0.6%). Rare real large orders

### Recommended data treatments, not applied (EDA findings v1)

- **Extreme delivery times (over three hours)** (`order_events`): Keep and flag next-day deliveries; never cap or exclude the label; report ML2 tail metrics with and without them
- **Cancelled on-demand orders (competing outcome)** (`orders, cancellations`): Exclude from the primary label as the formulation states; report the cancellation-inclusive BM1 alongside; ask the client to decide
- **Scheduled-slot orders** (`orders`): Exclude from ML1/ML2 labels; track slot lateness separately (0.9% delivered after slot end)
- **Event code rename out_for_delivery → en_route** (`order_events`): Map both codes to one stage in feature pipelines; keep source_system as a regime flag
- **Outcome copies in dispatch_assignments and orders** (`dispatch_assignments, orders`): Exclude as features; use only to cross-check the label
- **Complaints without order id** (`complaints`): Keep in volume counts, exclude from linked propensity, ask the client whether phone and social complaints can be linked
- **Deliveries by the same driver under a minute apart** (`order_events, dispatch_assignments`): Flag and ask the client whether drivers confirm deliveries in bulk
- **Incomplete holiday calendar and daily-only weather** (`holidays, weather_daily`): Complete the holiday calendar upstream; use forecast or hourly weather if weather becomes a live feature

### Key findings (EDA findings v1)

- **F1** (impact high, confidence high): Delivery time rose abruptly in October 2026: 45-minute miss rate 9.4% at baseline, 32.6% in P2, 21.2% in P3
- **F2** (impact high, confidence high): The added time is waiting for a driver: 82% of the P2 rise in mean T
- **F3** (impact high, confidence medium): Worked driver-hours fell from 94 to 61 a day as the QuickWheels partnership ended, while orders rose
- **F4** (impact high, confidence high): The slowdown is within zones, not a mix shift; every zone slowed, East most
- **F5** (impact high, confidence high): Complaints per order rose 4.1-fold, more than severe delays, partly through the new in-app channel
- **F6** (impact medium, confidence high): Cancellations hide part of the lateness: rate 3.7% → 8.9%
- **F7** (impact medium, confidence medium): Rostered drivers and driver backlog in the zone are the strongest point-in-time signals
- **F8** (impact medium, confidence high): The rule 'no driver at minute 20' is a strong baseline for ML1
- **F9** (impact medium, confidence high): A recording change on 2026-10-05 renamed an event code and introduced batching
- **F10** (impact medium, confidence high): dispatch_assignments.completed_at, picked_up_at and orders.status copy the outcome

### Leakage risks: check before using as features (EDA findings v1)

- `dispatch_assignments.completed_at` (leakage): Equals the delivered event for 57,960 of 57,960 rows. Never a feature; label cross-check only
- `dispatch_assignments.picked_up_at` (leakage): Equals the out_for_delivery/en_route event for 57,961 rows; unknown before that event. Use the event log as of the scoring time instead
- `orders.status` (leakage): Only delivered or cancelled; encodes the outcome. Exclude; derive status as of the scoring time from events
- `dispatch_assignments.driver_id, stop_number` (risky): Known only after assignment; second stops late 55% vs 16%. Use only at landmarks after driver_assigned
- `shifts.status` (risky): No-show is known only once the shift begins. Use the published roster; confirm publication time with the client
- `rostered drivers in zone (shift_start, shift_end)` (risky): Safe if the roster is published before the shift and not edited afterwards; not verifiable from the extract. Confirm roster publication and edit history
- `weather_daily.*` (risky): 22% of orders are placed before noon, when most of the day's weather lies in the future. Use forecasts or hourly observations up to the scoring time
- `complaints.*` (leakage): Post-outcome information. Never a feature or label (formulation rule)
- `cancellations.reason, cancelled_by` (leakage): Competing outcome itself. Exclude as features
- `drivers.left_on` (risky): Future information if read from the current table. Use only as of the scoring date

### Limitations (EDA findings v1)

- Driver GPS was not analysed: The optional GPS tier and its missingness are untested
- Live feature freshness cannot be measured from a historical extract: The 'within minutes' requirement is unverified
- No customer promise or ETA field: Cannot test whether 'late by over an hour' means past a promise
- No warning, action or dispatcher-staffing logs: BM8 to BM11 cannot be baselined
- No delivery cost data: BM13 cannot be measured
- Overlapping business changes between 2026-09-28 and 2026-10-26: Effects of the dispatch change and the partner exit cannot be separated; all attributions are associations
- Short post-change regime: P2 has 1,682 and P3 5,207 labelled orders; tail estimates per zone are noisy
- Only one prior season: Year-on-year comparison rests on a single October–December 2025
- Timestamps assumed local time (connection map): Hour profile is stable, but the time zone itself is not confirmed
- Shift-level segmentation not analysed separately: Hour of day and rostered drivers were used as proxies for shift
- The most recent days have immature complaints: Complaint analyses stop at 2026-11-30 to allow a three-day buffer

### Recommendations (EDA findings v1)

- **RC1** (client_question, high): Ask the client whether the QuickWheels capacity was meant to be replaced, and when rosters are published and edited
- **RC2** (client_question, high): Ask the client whether cancellations count as misses, whether a customer promise time exists, and why no cancellation is recorded after 55 minutes
- **RC3** (client_question, medium): Ask whether drivers confirm deliveries in bulk (1,213 same-driver pairs under a minute apart)
- **RC4** (client_question, medium): Ask whether phone and social complaints can be linked to orders, and whether GPS may be used
- **RC5** (data_fix, high): Map out_for_delivery and en_route to one stage; complete the holiday calendar; supply hourly or forecast weather
- **RC6** (investigation, medium): Estimate the wait-for-driver vs orders-per-driver-hour relationship within zone and hour, before and after 2026-10-05, including batched vs single trips
- **RC7** (investigation, low): If possible, a short switchback disabling batching in one zone
- **RC8** (validation, high): Use rolling-origin time splits, report metrics by regime and landmark, and compare against the 'no driver at minute X' rule
- **RC9** (validation, medium): Read BM3 only with BM2 and BM7, and use a three-day complaint maturity buffer

### Hand-off to the ML Solution Agent (EDA findings v1)

**Recommended investigations**

- Stratified analysis of wait-for-driver against orders per driver-hour by zone and hour, before and after 2026-10-05 (RC6, F3)
- Per-landmark comparison of any model with the 'no driver at minute X' rule at equal alert budget and lead time (F8)
- ML2 tail calibration per zone in the post-2026-10-12 regime, where only 336 P2 orders exceed 60 min (R24)

**Data quality risks**

- dispatch_assignments.completed_at, picked_up_at and orders.status are outcome copies (F10)
- Event code renamed out_for_delivery → en_route on 2026-10-05 (F9)
- Cancellation survivorship and the 55-minute cancellation ceiling (F6)
- Complaint channel shift from 2026-10-01 (F5)
- Holiday calendar ends 2026-08-31; weather is daily only
- Same-driver deliveries under a minute apart may be bulk confirmations

**Feature candidates for investigation**

- feature: rostered drivers in zone at scoring time; source: shifts; evidence: FI4; caveat: confirm roster publication time
- feature: orders awaiting a driver and open orders in zone at scoring time; source: order_events; evidence: FI3; caveat: strictly before the scoring time, excluding the scored order
- feature: elapsed time, current stage, time in stage; source: order_events; evidence: FI1; caveat: harmonise the 2026-10-05 code rename
- feature: distance_km, zone_id, store_id, hour of day; source: orders; evidence: FI2, FI5; caveat: item_count and basket_value_gbp are redundant
- feature: mean T of zone orders delivered in the previous hour; source: order_events; evidence: FI6; caveat: missing at the start of day
- feature: stop_number (batched second stop); source: dispatch_assignments; evidence: B5; caveat: post-assignment landmarks only

**Validation requirements**

- Rolling-origin, time-ordered splits; no random splits (leakage_investigation)
- Report metrics separately for baseline, P2 (2026-10-12 to 2026-10-26) and P3 (from 2026-10-27) (P1)
- Final test on the latest weeks, which contain only post-change data (R20)
- Per-landmark evaluation weighted by order; late orders are 18% of five-minute snapshots but 12% of orders (P7)
- Exclude scheduled orders and report the cancellation-inclusive BM1 beside delivered-only figures (T5, T7)
