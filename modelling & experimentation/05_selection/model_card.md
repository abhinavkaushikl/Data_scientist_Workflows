# Model card: Logistic Regression EXP_002

- **Problem:** Y = 1 if total delivery time (placed to delivered) is 45 minutes or more, else 0 (one on-demand order, scored once at the moment it is placed).
- **Training data:** 2025-09-01 to 2026-08-31 (37522 orders). Dataset version: grocery_delivery.db sha256:0e46f887efa0 / ml1_at_placement features v1 sha256:5203dd3ea85d.
- **Hyperparameters:** `{"C": 1.0, "penalty": "l2", "solver": "lbfgs", "max_iter": 2000}`, feature set `interactions` (42 features).
- **Validation (2026-09-01 to 2026-10-31 (6827 orders; spans the October 2026 change)):** PR-AUC 0.588, ROC-AUC 0.8555, Brier 0.1119, recall at 10% alert budget 0.3602, precision 0.6603.
- **Test (2026-11-01 to 2026-12-07 (4597 orders; scored once, for the selected model and the baseline)):** PR-AUC 0.5606, ROC-AUC 0.8259, Brier 0.1306, recall at 10% alert budget 0.3108, precision 0.65. Rule baseline on the same test set: PR-AUC 0.3457, recall 0.2058.
- **Intended use:** ranking newly placed on-demand orders by risk of taking 45 minutes or more, for dispatch managers.
- **Not for:** scheduled-slot orders, judging individual drivers, or deciding on refunds.
- **Limitations:**
  - Test PR-AUC is 0.5606 vs validation 0.5880; test prevalence is 0.2093 vs 0.1834 in validation, after the October 2026 change.
  - Scores only at placement; it cannot react to what happens after the order is placed.
  - Trained only on orders placed before September 2026. The late share was 0.0942 in training, 0.1834 in validation and 0.2093 in test, so retrain or recalibrate before use.
  - The 10% alert budget is an assumption; the client hasn't set one.
  - Cancelled orders are excluded from the label; the client hasn't decided how to treat them.
- **Business success:** unverified. A model score doesn't shorten deliveries by itself; this needs the formulation's shadow-mode pilot with defined dispatcher actions.
