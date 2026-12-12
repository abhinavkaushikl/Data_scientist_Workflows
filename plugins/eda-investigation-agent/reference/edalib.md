# edalib reference

`scripts/edalib.py`: read-only statistics on numpy and the standard library. Every analysis script
you write imports it, reads data only through it, and writes only through `Results.save()`.

```python
import sys; sys.path.insert(0, "<plugin>/scripts")      # or run with PYTHONPATH=<plugin>/scripts
import numpy as np
import edalib as E

M  = E.ConnectionMap("connections/<file>.json")
db = M.open("S1")                                      # read-only; objects not approved are refused
R  = E.Results("eda/<name>/results")

F = E.query(db, "SELECT order_id, zone_id, placed_at, item_count FROM orders")
R.save("orders_profile", E.table_profile(db, "orders", sensitive=M.sensitive_columns("orders")))
```

`R.save()` prints `[saved key] <brief>`: read that line instead of opening the file. Keys are
lower-case letters, digits and underscores. Saved values are cleaned (numpy to Python, 6 significant
figures, NaN to null) and refused if they look like e-mail addresses, phone numbers or postcodes.
`EdaError` explains every refusal.

## Access

| call | returns |
|---|---|
| `ConnectionMap(path)` | `.sources()`, `.source(sid)`, `.blocked_objects()` (sensitive and not approved), `.sensitive_columns(obj=None)`, `.open(sid)` (connected SQLite sources) |
| `query(db, sql, params=())` | `Frame`: a dict of numpy columns; numbers are float with NaN, the rest object with None. `.n` rows, `.filter(mask)` |
| `scalar(db, sql)` | the first value of the first row |
| `read_csv(path, columns=None, limit=None)` | `Frame` from a CSV file (for file sources in the connection map) |
| `db.tables()`, `db.columns(table)` | table names (blocked ones hidden), `[(name, declared_type)]` |

Only one `SELECT`, `WITH`, `PRAGMA table_info` or `EXPLAIN` statement per `query()`. Aggregate in
SQL where you can (`GROUP BY`, `COUNT`, `AVG`): it is faster and keeps row-level data out of results.

## Time

| call | returns |
|---|---|
| `ts(strings)` | seconds since 1970 (float, NaN when missing or unparseable) |
| `minutes(start_s, end_s)` | elapsed minutes |
| `to_date(s)`, `to_datetime(s)`, `month_label(s)` | ISO strings (`YYYY-MM-DD`, `YYYY-MM`) |
| `day_index(s)`, `hour_of_day(s)`, `day_of_week(s)` | integers; day of week 0 = Monday |

Times are taken as written (no time-zone conversion). Check the source's time zone in the connection map.

## One variable

| call | returns |
|---|---|
| `describe(x)` | `n, missing, mean, sd, min, p1, p5, p25, median, p75, p95, p99, max, iqr, n_zero, n_negative, skew, kurtosis_excess` |
| `histogram(x, bins=40, range=None)` | `bins` (edges), `counts`, `n`, `below`, `above` (counts outside `range`) → `hist` chart |
| `box(x, name)` | `name, n, q1, median, q3, mean, whisker_lo, whisker_hi, min, max, n_out_lo, n_out_hi` → `box` chart (`{"groups": [...]}`) |
| `outliers(x)` | `n`, `rules: [{rule, lo, hi, n_lo, n_hi, pct}]` for IQR 1.5×, IQR 3×, \|z\| > 3, robust z (MAD) > 3.5 and outside P0.5-P99.5; `pct` is a percentage. Measures only |
| `freq(values, top=15, sensitive=False)` | `n, missing, distinct, categories, counts, pct` (a percentage), `other` → `bar` chart. `sensitive=True` gives counts only |
| `rate_ci(k, n)` | `k, n, rate, lo, hi` (Wilson 95%) |
| `bootstrap_ci(x, stat=np.median)` | `estimate, lo, hi, n, n_boot` |
| `bootstrap_diff(x, y, stat=np.median)` | `stat(y) - stat(x)`: `estimate, lo, hi, n_x, n_y, n_boot` |

## Tables and quality

| call | returns |
|---|---|
| `table_profile(db, table, sensitive=())` | `table, rows, columns: [{column, declared_type, missing, pct_missing, blank_strings, distinct, storage_types, role?, summary?, top?, min?, max?}]`. `min`/`max` only for time columns; sensitive columns get `sensitive: true, values_withheld: true` and counts only |
| `missing_by_period(db, table, time_col, columns, period="month")` | heatmap of % missing per column per month (`rows, cols, values, unit, n`) |
| `category_over_time(db, table, cat_col, time_col, period="month")` | heatmap of counts per category per month, plus `first_last_period` per category: shows renamed, new and vanished codes |
| `duplicates(db, table, key=None)` | `rows, exact_duplicate_rows, keys_duplicated, extra_rows_on_duplicated_keys` |
| `orphans(db, child, fk, parent, pk)` | child rows whose key has no parent: `orphans, checked` |
| `pivot_events(F, key, kind, when)` | event log → (`Frame` with `key` and the first time of each kind, `{kind: keys with repeats}`). `when` must already be seconds (`ts()`) |

## Two or more variables

| call | returns |
|---|---|
| `pearson(x, y)`, `spearman(x, y)` | `r` / `rho`, `n`, `p` |
| `kendall(x, y)` | `tau_b, n, n_used, p` (seeded sample of 3,000 above that) |
| `corr_matrix({name: array}, method="spearman")` | heatmap data on [-1, 1], diverging (pairwise complete) |
| `crosstab(a, b)` | `(row_labels, col_labels, counts)` |
| `cramers_v(a, b)` | `v` (bias-corrected), `chi2, dof, p, n, min_expected` |
| `mutual_info(a, b, bins=10)` | `mi_bits, normalized, n` (numeric inputs cut into quantile bins) |
| `mann_whitney(x, y)` | `u, z, p, prob_y_greater, rank_biserial` |
| `kruskal({name: array})` | `h, dof, p, n, epsilon_sq` |
| `group_summary(values, groups, flag=None, min_n=1, order=None)` | list of `{group, n, n_valid, mean, median, p90, flag: {k, n, rate, lo, hi}}` → `bar` chart with `value_keys`, or a `table` |

## Time series

| call | returns |
|---|---|
| `resample(seconds, values=None, how="count", freq="day")` | `x, values, n` with every day (or ISO week) present. `how`: `count, sum, mean, median, p50, p90, rate` |
| `series(x, **named)` | `{x, series: [{name, values}]}` → `line` chart |
| `rolling_mean(values, window=7)` | trailing mean, NaN until the window is full |
| `acf(x, nlags=28)`, `pacf(x, nlags=28)` | `lags, values, band (±1.96/√n), n` → `stem` chart |
| `adf(x, regression="c")` | ADF, H0 unit root: `stat, p, lags_used, nobs, crit, reject_h0_5pct` |
| `kpss(x, regression="c")` | KPSS, H0 stationary: same fields plus `p_bounded` (p is bounded to 0.01-0.10) |
| `decompose(values, period=7)` | classical additive: `trend, seasonal, resid, seasonal_profile, strength_seasonal, strength_trend` (not STL) |
| `change_points(values, max_breaks=4, min_size=14, x=None)` | `breaks: [{index, at, ci95, mean_before, mean_after, shift}]`, `segments`, `bic_by_breaks`. Up to 2,500 points |
| `chow_test(values, k)` | `f, p` for a change in mean at index `k` |
| `cusum(values, x=None)` | `values, peak_index, peak_at, peak` |

`change_points` finds mean shifts. Autocorrelation and weekly seasonality create extra breaks: run it
on a weekly series or on `decompose()` residuals as well, and treat breaks as dates to explain.
ADF and KPSS together: ADF rejects and KPSS does not → stationary; the reverse → unit root or trend;
both reject → likely a structural break or trend in an otherwise stationary series.

## Other

| call | returns |
|---|---|
| `clean(obj)` | the JSON-safe copy `save()` writes |
| `brief(obj)` | the one-line summary `save()` prints |
| `python3 edalib.py selftest` | a quick check that the library works |
