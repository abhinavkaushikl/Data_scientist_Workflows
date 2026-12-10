#!/usr/bin/env python3
"""Checks edalib's statistics against scipy and statsmodels, and its read-only and privacy guards.

    uv run --with scipy --with statsmodels python test/edalib-test.py     # full comparison
    python3 test/edalib-test.py                                           # guards only, if scipy is missing
"""
import os
import sqlite3
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "scripts"))
import edalib as E  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{(' - ' + str(detail)) if detail else ''}")


def close(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol * max(1.0, abs(b))


rng = np.random.default_rng(20261211)
x = rng.gamma(2.0, 7.0, 1500)
y = 0.4 * x + rng.normal(0, 6, 1500)
g = rng.choice(["a", "b", "c"], 1500, p=[0.5, 0.3, 0.2])
h = np.where(rng.random(1500) < 0.7, g, rng.choice(["a", "b", "c"], 1500))
walk = np.cumsum(rng.normal(size=400))
ar = np.zeros(400)
for i in range(1, 400):
    ar[i] = 0.6 * ar[i - 1] + rng.normal()
trend = 0.05 * np.arange(400) + rng.normal(size=400)

try:
    import scipy.stats as S
    from statsmodels.tsa.stattools import acf, adfuller, kpss, pacf
    import warnings
    warnings.simplefilter("ignore")
    have_ref = True
except ImportError:
    have_ref = False
    print("  SKIP  scipy/statsmodels not installed: reference comparisons skipped")

if have_ref:
    r = S.pearsonr(x, y)
    m = E.pearson(x, y)
    check("pearson r and p", close(m["r"], r[0]) and close(m["p"], r[1], 1e-4), (m["r"], r[0]))
    r = S.spearmanr(x, y)
    m = E.spearman(x, y)
    check("spearman rho and p", close(m["rho"], r[0]) and close(m["p"], r[1], 1e-4), (m["rho"], r[0]))
    xi, yi = np.round(x[:800]), np.round(y[:800])
    r = S.kendalltau(xi, yi)
    m = E.kendall(xi, yi)
    check("kendall tau-b (with ties)", close(m["tau_b"], r[0], 1e-9), (m["tau_b"], r[0]))
    check("kendall p (normal approx.)", abs(m["p"] - r[1]) < 0.02 or (m["p"] < 1e-6 and r[1] < 1e-6), (m["p"], r[1]))
    r = S.mannwhitneyu(y[g == "b"], y[g == "a"], use_continuity=False, alternative="two-sided")
    m = E.mann_whitney(y[g == "a"], y[g == "b"])
    check("mann-whitney p", close(m["p"], r.pvalue, 1e-6), (m["p"], r.pvalue))
    r = S.kruskal(*[y[g == k] for k in "abc"])
    m = E.kruskal({k: y[g == k] for k in "abc"})
    check("kruskal-wallis H and p", close(m["h"], r.statistic) and close(m["p"], r.pvalue, 1e-6), (m["h"], r.statistic))
    ct = np.array([[np.sum((g == a) & (h == b)) for b in "abc"] for a in "abc"])
    r = S.chi2_contingency(ct, correction=False)
    m = E.cramers_v(g, h)
    check("chi-square of independence", close(m["chi2"], r[0]) and close(m["p"], r[1], 1e-6) and m["dof"] == r[2], (m["chi2"], r[0]))
    check("cramer's V (uncorrected) matches scipy", close(m["v_uncorrected"], S.contingency.association(ct, method="cramer")))
    check("t p-value", close(E.t_two_sided_p(2.1, 17), 2 * S.t.sf(2.1, 17), 1e-9))
    check("F p-value", close(E.f_sf(3.3, 2, 40), S.f.sf(3.3, 2, 40), 1e-9))
    check("chi2 p-value", close(E.chi2_sf(12.7, 5), S.chi2.sf(12.7, 5), 1e-9) and close(E.chi2_sf(150.0, 120), S.chi2.sf(150.0, 120), 1e-9))
    d = E.describe(x)
    check("skew and excess kurtosis", close(d["skew"], S.skew(x)) and close(d["kurtosis_excess"], S.kurtosis(x)))
    for name, s in (("random walk", walk), ("AR(0.6)", ar), ("trend", trend)):
        for reg in ("c", "ct"):
            ref = adfuller(s, regression=reg, autolag="AIC")
            m = E.adf(s, regression=reg)
            ok = close(m["stat"], ref[0], 1e-6) and m["lags_used"] == ref[2] and close(m["p"], ref[1], 1e-6) and \
                all(close(m["crit"][k], ref[4][k], 1e-6) for k in ("1%", "5%", "10%"))
            check(f"ADF {reg} on {name}", ok, (round(m["stat"], 4), round(ref[0], 4), m["lags_used"], ref[2]))
            ref = kpss(s, regression=reg, nlags="auto")
            m = E.kpss(s, regression=reg)
            check(f"KPSS {reg} on {name}", close(m["stat"], ref[0], 1e-6) and m["lags_used"] == ref[2] and close(m["p"], ref[1], 1e-6),
                  (round(m["stat"], 4), round(ref[0], 4)))
    check("ACF", np.allclose(E.acf(ar, 20)["values"], acf(ar, nlags=20, fft=False), atol=1e-10))
    check("PACF (Durbin-Levinson, biased)", np.allclose(E.pacf(ar, 20)["values"], pacf(ar, nlags=20, method="ldb"), atol=1e-8))

# --- behaviour that needs no reference library -------------------------------------------------
w = E.rate_ci(45, 100)
check("Wilson interval", close(w["lo"], 0.3561, 1e-3) and close(w["hi"], 0.5476, 1e-3), w)
s = np.r_[rng.normal(30, 3, 200), rng.normal(38, 3, 120)]
cp = E.change_points(s, max_breaks=3, min_size=14, n_boot=100)
b = cp["breaks"]
check("change point found at the true break", len(b) == 1 and abs(b[0]["index"] - 200) <= 2 and b[0]["ci95"][0] <= 200 <= b[0]["ci95"][1], b)
check("no change point in pure noise", not E.change_points(rng.normal(size=300), n_boot=20)["breaks"])
dec = E.decompose(np.tile([1, 2, 3, 4, 5, 9, 9.0], 20) + 0.01 * np.arange(140), 7)
check("decomposition recovers a weekly profile", dec["strength_seasonal"] > 0.99)
o = E.outliers(np.r_[rng.normal(size=1000), [50.0, 60.0]])
check("outlier rules count the planted extremes", all(r["n_hi"] >= 2 for r in o["rules"][:4]))
rs = E.resample(E.ts(["2026-01-05 10:00:00", "2026-01-05 11:00:00", "2026-01-07 09:00:00"]), how="count")
check("daily resample keeps empty days", rs["x"] == ["2026-01-05", "2026-01-06", "2026-01-07"] and rs["values"] == [2, 0, 1], rs)
wk = E.resample(E.ts(["2026-01-07 10:00:00", "2026-01-12 10:00:00"]), how="count", freq="week")
check("weekly resample starts on Monday", wk["x"] == ["2026-01-05", "2026-01-12"], wk["x"])

with tempfile.TemporaryDirectory() as tmp:
    dbp = os.path.join(tmp, "t.db")
    con = sqlite3.connect(dbp)
    con.executescript("CREATE TABLE orders (id TEXT, placed_at TEXT, v REAL, email TEXT);"
                      "INSERT INTO orders VALUES ('a','2026-01-01 10:00:00',1.5,'x@example.com'),('a','2026-01-01 10:00:00',1.5,'x@example.com'),('b',NULL,NULL,'y@example.com');"
                      "CREATE TABLE gps (driver TEXT, lat REAL);")
    con.commit()
    con.close()
    db = E.connect_ro(dbp, deny=["gps"])
    for sql, why in (("DELETE FROM orders", "delete"), ("UPDATE orders SET v = 1", "update"), ("DROP TABLE orders", "drop"),
                     ("SELECT 1; DELETE FROM orders", "stacked"), ("ATTACH DATABASE 'x.db' AS x", "attach"),
                     ("SELECT * FROM gps", "blocked object"), ("WITH a AS (SELECT * FROM gps) SELECT * FROM a", "blocked object in CTE")):
        try:
            db.execute(sql)
            check(f"refuses {why}", False)
        except E.EdaError:
            check(f"refuses {why}", True)
    try:
        db.con.execute("DELETE FROM orders")
        check("connection itself is read-only", False)
    except sqlite3.OperationalError:
        check("connection itself is read-only", True)
    check("string functions such as replace() still work", E.scalar(db, "SELECT replace('ab','a','c')") == "cb")
    check("blocked object hidden from tables()", db.tables() == ["orders"])
    pr = E.table_profile(db, "orders", sensitive=["email"])
    em = next(c for c in pr["columns"] if c["column"] == "email")
    check("sensitive column profiled as counts only", "top" not in em and em.get("values_withheld") and "example.com" not in str(pr))
    check("missing counted", next(c for c in pr["columns"] if c["column"] == "v")["missing"] == 1)
    check("exact duplicates counted", E.duplicates(db, "orders", "id")["exact_duplicate_rows"] == 1)
    R = E.Results(os.path.join(tmp, "eda", "x", "results"))
    for bad, why in (({"a": "jo.smith@example.com"}, "e-mail"), ({"a": ["07700 900123"]}, "phone"), ({"a": "ZZ5 3AB"}, "postcode")):
        try:
            R.save("t", bad, show=False)
            check(f"Results refuses a {why}", False)
        except E.EdaError:
            check(f"Results refuses a {why}", True)
    ok = R.save("fine", {"when": "2026-10-05 08:00:00", "note": "change near 2026-10-05 (CI 2026-09-30 to 2026-10-09)", "zone": "ZZ5"}, show=False)
    check("Results allows dates, notes and districts", ok["zone"] == "ZZ5")
    try:
        R.save("../escape", {}, show=False)
        check("Results refuses path tricks", False)
    except E.EdaError:
        check("Results refuses path tricks", True)

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
