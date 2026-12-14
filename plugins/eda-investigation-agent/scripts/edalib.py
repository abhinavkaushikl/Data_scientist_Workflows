#!/usr/bin/env python3
"""edalib: read-only statistics for the EDA Investigation Agent. Needs numpy and the standard library only.

An analysis script uses it like this:

    import edalib as E
    M = E.ConnectionMap("connections/<name>.json")       # what may be read, and what is sensitive
    db = M.open("S1")                                     # read-only connection; blocked objects refused
    F = E.query(db, "SELECT order_id, placed_at FROM orders")   # -> Frame: columns as numpy arrays
    R = E.Results("eda/<name>/results")
    R.save("orders_profile", E.table_profile(db, "orders", sensitive=M.sensitive_columns("orders")))

Rules it enforces:
- databases open read-only (SQLite `mode=ro` plus `PRAGMA query_only`), and `query()` accepts only
  SELECT / WITH / PRAGMA table_info statements;
- objects the connection map marks sensitive and not approved are refused by `query()`;
- `Results.save()` is the only writer. It writes JSON inside its own folder and refuses values that look
  like e-mail addresses, phone numbers or full postcodes;
- sensitive columns are profiled as counts only, never values.

Every function returns plain dicts and lists, ready for Results.save() and for the report's charts.
Run `python3 edalib.py selftest` for a quick check.
"""
import bisect
import csv
import datetime as dt
import json
import math
import os
import re
import sqlite3
import sys

import numpy as np

__version__ = "0.1.0"

# ----------------------------------------------------------------------------------------------
# safety
# ----------------------------------------------------------------------------------------------
SQL_WRITE = re.compile(
    r"\b(insert|update|delete|replace\s+into|merge|upsert|create|drop|alter|truncate|attach|detach|vacuum|reindex|"
    r"grant|revoke|copy|load_extension)\b", re.I)
SQL_OK = re.compile(r"^\s*(select|with|pragma\s+(table_info|table_xinfo|index_list|index_info|foreign_key_list)\b|explain\b)", re.I)
PII = [
    ("e-mail address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("phone number", re.compile(r"(?<![\w.-])(?:\+\d{1,3}[ -]?|0)\d{2,4}[ -]?\d{3,4}[ -]?\d{3,4}(?![\w.-])")),
    ("full postcode", re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b")),
]


DATE_ONLY = re.compile(r"\d{4}-\d{2}(-\d{2})?([ T]\d{2}(:\d{2}){0,2}(\.\d+)?)?")


class EdaError(Exception):
    pass


def _strip_sql(sql):
    """SQL without string literals and comments, for keyword checks."""
    s = re.sub(r"'(?:[^']|'')*'", "''", sql)
    s = re.sub(r"--[^\n]*", " ", s)
    return re.sub(r"/\*.*?\*/", " ", s, flags=re.S)


def check_sql(sql, deny=()):
    s = _strip_sql(sql)
    if ";" in s.strip().rstrip(";"):
        raise EdaError("one statement per query")
    if not SQL_OK.match(s) or SQL_WRITE.search(s):
        raise EdaError("read-only: only SELECT, WITH and PRAGMA table_info queries are allowed")
    low = s.lower()
    for obj in deny:
        name = obj.split(".")[-1].lower()
        if re.search(r"\b" + re.escape(name) + r"\b", low):
            raise EdaError(f"'{obj}' is marked sensitive and not approved for use in the connection map")


class ReadOnlyDB:
    """A read-only SQLite connection that refuses blocked objects."""

    def __init__(self, path, deny=()):
        if not os.path.exists(path):
            raise EdaError(f"database not found: {path}")
        uri = "file:" + os.path.abspath(path) + "?mode=ro"
        self.con = sqlite3.connect(uri, uri=True)
        self.con.execute("PRAGMA query_only = ON")
        self.path, self.deny = path, tuple(deny)

    def execute(self, sql, params=()):
        check_sql(sql, self.deny)
        return self.con.execute(sql, params)

    def tables(self):
        rows = self.con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name").fetchall()
        return [r[0] for r in rows if r[0].lower() not in {d.split(".")[-1].lower() for d in self.deny}]

    def columns(self, table):
        check_sql(f"SELECT * FROM {table}", self.deny)
        return [(r[1], r[2]) for r in self.con.execute(f"PRAGMA table_info('{table}')")]


def connect_ro(path, deny=()):
    return ReadOnlyDB(path, deny)


class ConnectionMap:
    """Reads the Data Connector Agent's connection map: sources, objects, sensitive data."""

    def __init__(self, path):
        self.path = path
        with open(path) as fh:
            self.m = json.load(fh)
        self.root = os.getcwd()

    def sources(self):
        return self.m.get("sources") or []

    def source(self, sid):
        for s in self.sources():
            if s.get("source_id") == sid:
                return s
        raise EdaError(f"no source {sid} in {self.path}")

    def blocked_objects(self):
        """Objects whose use is not approved (sensitive_data entries not marked approved)."""
        out = []
        for x in self.m.get("sensitive_data") or []:
            if x.get("usage_status") != "approved" and x.get("object"):
                out.append(str(x["object"]))
        return out

    def sensitive_columns(self, obj=None):
        """Columns flagged as possibly personal or sensitive, for one object or all."""
        cols = set()
        for s in self.sources():
            for o in s.get("objects") or []:
                if obj is None or str(o.get("object", "")).split(".")[-1] == obj:
                    cols.update(o.get("possibly_sensitive_columns") or [])
        for x in self.m.get("sensitive_data") or []:
            if obj is None or str(x.get("object", "")).split(".")[-1] == obj:
                cols.update(x.get("columns") or [])
        return sorted(cols)

    def open(self, sid):
        s = self.source(sid)
        if s.get("status") != "connected":
            raise EdaError(f"source {sid} is not connected (status {s.get('status')})")
        loc = str(s.get("location", ""))
        tech = (str(s.get("technology", "")) + " " + loc).lower()
        if "sqlite" in tech or loc.endswith((".db", ".sqlite", ".sqlite3")):
            return connect_ro(loc, self.blocked_objects())
        raise EdaError(f"source {sid}: open it with read_csv() or the client's read-only tool ({s.get('technology')})")


# ----------------------------------------------------------------------------------------------
# data frames (a minimal column store)
# ----------------------------------------------------------------------------------------------
class Frame(dict):
    """Columns as numpy arrays: numbers as float (NaN for missing), everything else as object (None)."""

    @property
    def n(self):
        return len(next(iter(self.values()))) if self else 0

    def filter(self, mask):
        mask = np.asarray(mask, dtype=bool)
        return Frame({k: v[mask] for k, v in self.items()})

    def __repr__(self):
        return f"Frame({self.n} rows: {', '.join(self)})"


def _column(values):
    if all(v is None or isinstance(v, (int, float)) for v in values):
        return np.array([np.nan if v is None else float(v) for v in values], dtype=float)
    return np.array(values, dtype=object)


def query(db, sql, params=()):
    cur = db.execute(sql, params)
    names = [d[0] for d in cur.description]
    rows = cur.fetchall()
    cols = list(zip(*rows)) if rows else [[] for _ in names]
    return Frame({n: _column(list(c)) for n, c in zip(names, cols)})


def scalar(db, sql, params=()):
    return db.execute(sql, params).fetchone()[0]


def read_csv(path, columns=None, limit=None):
    """A CSV as a Frame. Values that all parse as numbers become float columns."""
    with open(path, newline="") as fh:
        rd = csv.DictReader(fh)
        rows = []
        for i, r in enumerate(rd):
            if limit and i >= limit:
                break
            rows.append(r)
    names = columns or (list(rows[0].keys()) if rows else [])
    out = Frame()
    for n in names:
        raw = [(r.get(n) if r.get(n) not in ("", None) else None) for r in rows]
        try:
            out[n] = np.array([np.nan if v is None else float(v) for v in raw], dtype=float)
        except ValueError:
            out[n] = np.array(raw, dtype=object)
    return out


# ----------------------------------------------------------------------------------------------
# time
# ----------------------------------------------------------------------------------------------
EPOCH = dt.datetime(1970, 1, 1)


def ts(values):
    """ISO date or datetime strings -> seconds since 1970 (float, NaN when missing or unparseable)."""
    vals = [None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v) for v in values]
    try:  # fast path: plain ISO strings
        d64 = np.array(vals, dtype="datetime64[s]")
        out = d64.astype("int64").astype(float)
        out[np.isnat(d64)] = np.nan
        return out
    except ValueError:
        pass
    out = np.full(len(values), np.nan)
    for i, v in enumerate(vals):
        if v is None:
            continue
        try:
            d = dt.datetime.fromisoformat(str(v).replace("Z", "").replace("T", " ")[:26])
            out[i] = (d.replace(tzinfo=None) - EPOCH).total_seconds()
        except ValueError:
            pass
    return out


def minutes(start, end):
    """Elapsed minutes between two arrays of seconds."""
    return (np.asarray(end, float) - np.asarray(start, float)) / 60.0


def to_date(seconds):
    return (EPOCH + dt.timedelta(seconds=float(seconds))).date().isoformat()


def to_datetime(seconds):
    return (EPOCH + dt.timedelta(seconds=float(seconds))).strftime("%Y-%m-%d %H:%M:%S")


def day_index(seconds):
    return np.floor(np.asarray(seconds, float) / 86400.0)


def hour_of_day(seconds):
    return np.floor((np.asarray(seconds, float) % 86400.0) / 3600.0)


def day_of_week(seconds):
    """0 = Monday ... 6 = Sunday."""
    return (day_index(seconds) + 3) % 7


def month_label(seconds):
    return np.array([None if math.isnan(s) else to_date(s)[:7] for s in np.asarray(seconds, float)], dtype=object)


# ----------------------------------------------------------------------------------------------
# special functions (no scipy needed)
# ----------------------------------------------------------------------------------------------
def _betacf(a, b, x):
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        de = d * c
        h *= de
        if abs(de - 1.0) < 3e-14:
            break
    return h


def betainc(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def gammainc_upper(a, x):
    """Regularized upper incomplete gamma Q(a, x)."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(1000):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-15:
                break
        return max(0.0, 1.0 - s * math.exp(-x + a * math.log(x) - math.lgamma(a)))
    b, c, d = x + 1 - a, 1e300, 1.0 / (x + 1 - a)
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = b + an / c
        c = c if abs(c) > 1e-300 else 1e-300
        de = d * c
        h *= de
        if abs(de - 1) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2))


def norm_cdf(z):
    return 1.0 - norm_sf(z)


def t_two_sided_p(t, df):
    if df <= 0 or not np.isfinite(t):
        return float("nan")
    return betainc(df / 2.0, 0.5, df / (df + t * t))


def f_sf(f, d1, d2):
    if f <= 0:
        return 1.0
    return betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def chi2_sf(x, k):
    return gammainc_upper(k / 2.0, x / 2.0)


# ----------------------------------------------------------------------------------------------
# univariate
# ----------------------------------------------------------------------------------------------
def _num(x):
    x = np.asarray(x, dtype=float)
    return x[np.isfinite(x)]


def describe(x):
    """Count, missing, mean, sd, quantiles, skewness and excess kurtosis of a numeric array."""
    a = np.asarray(x, dtype=float)
    v = a[np.isfinite(a)]
    out = {"n": int(v.size), "missing": int(a.size - v.size)}
    if not v.size:
        return out
    q = np.percentile(v, [0, 1, 5, 25, 50, 75, 95, 99, 100])
    m, sd = float(v.mean()), float(v.std(ddof=1)) if v.size > 1 else 0.0
    out.update({"mean": m, "sd": sd, "min": q[0], "p1": q[1], "p5": q[2], "p25": q[3], "median": q[4],
                "p75": q[5], "p95": q[6], "p99": q[7], "max": q[8], "iqr": q[5] - q[3],
                "n_zero": int((v == 0).sum()), "n_negative": int((v < 0).sum())})
    if v.size > 2 and sd > 0:
        z = (v - m) / v.std()
        out["skew"] = float((z ** 3).mean())
        out["kurtosis_excess"] = float((z ** 4).mean() - 3)
    return out


def histogram(x, bins=40, range=None):
    """Histogram data for the report: bin edges, counts, and counts outside the range."""
    v = _num(x)
    lo, hi = range if range else (float(v.min()), float(v.max())) if v.size else (0.0, 1.0)
    counts, edges = np.histogram(v[(v >= lo) & (v <= hi)], bins=bins, range=(lo, hi))
    return {"bins": edges.tolist(), "counts": counts.tolist(), "n": int(v.size),
            "below": int((v < lo).sum()), "above": int((v > hi).sum())}


def box(x, name=""):
    """Box-plot statistics with 1.5 x IQR whiskers."""
    v = _num(x)
    if not v.size:
        return {"name": name, "n": 0}
    q1, med, q3 = np.percentile(v, [25, 50, 75])
    lo, hi = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
    inside = v[(v >= lo) & (v <= hi)]
    return {"name": name, "n": int(v.size), "q1": q1, "median": med, "q3": q3, "mean": float(v.mean()),
            "whisker_lo": float(inside.min()), "whisker_hi": float(inside.max()), "min": float(v.min()),
            "max": float(v.max()), "n_out_lo": int((v < lo).sum()), "n_out_hi": int((v > hi).sum())}


def outliers(x):
    """Outlier counts by four rules. Nothing is removed: this only measures."""
    v = _num(x)
    n = v.size
    if n < 3:
        return {"n": n}
    q1, q3 = np.percentile(v, [25, 75])
    iqr = q3 - q1
    m, sd = v.mean(), v.std(ddof=1)
    med = np.median(v)
    mad = np.median(np.abs(v - med))
    p_lo, p_hi = np.percentile(v, [0.5, 99.5])

    def rule(lo, hi, label):
        k_lo, k_hi = int((v < lo).sum()), int((v > hi).sum())
        return {"rule": label, "lo": lo, "hi": hi, "n_lo": k_lo, "n_hi": k_hi, "pct": 100.0 * (k_lo + k_hi) / n}

    out = {"n": n, "rules": [
        rule(q1 - 1.5 * iqr, q3 + 1.5 * iqr, "IQR 1.5x"),
        rule(q1 - 3 * iqr, q3 + 3 * iqr, "IQR 3x (extreme)"),
        rule(m - 3 * sd, m + 3 * sd, "z-score |z| > 3"),
    ]}
    if mad > 0:
        s = 1.4826 * mad
        out["rules"].append(rule(med - 3.5 * s, med + 3.5 * s, "robust z (MAD) > 3.5"))
    out["rules"].append(rule(p_lo, p_hi, "outside P0.5-P99.5"))
    return out


def freq(values, top=15, sensitive=False):
    """Category counts, most common first. Sensitive columns return counts only, no values."""
    a = list(values)
    miss = sum(1 for v in a if v is None or (isinstance(v, float) and math.isnan(v)) or v == "")
    vals = [str(v) for v in a if not (v is None or (isinstance(v, float) and math.isnan(v)) or v == "")]
    counts = {}
    for v in vals:
        counts[v] = counts.get(v, 0) + 1
    n = len(a)
    out = {"n": n, "missing": miss, "distinct": len(counts)}
    if sensitive:
        out["values_withheld"] = "sensitive column: counts only"
        return out
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    shown = items[:top]
    out.update({"categories": [k for k, _ in shown], "counts": [c for _, c in shown],
                "pct": [100.0 * c / n for _, c in shown], "other": int(sum(c for _, c in items[top:]))})
    return out


def rate_ci(k, n, z=1.96):
    """A proportion with its Wilson 95% interval."""
    if n == 0:
        return {"k": int(k), "n": 0, "rate": None, "lo": None, "hi": None}
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return {"k": int(k), "n": int(n), "rate": p, "lo": max(0.0, c - h), "hi": min(1.0, c + h)}


def bootstrap_ci(x, stat=np.median, n_boot=1000, seed=7, alpha=0.05):
    v = _num(x)
    if v.size < 2:
        return {"estimate": float(stat(v)) if v.size else None, "lo": None, "hi": None, "n": int(v.size)}
    rng = np.random.default_rng(seed)
    bs = np.array([stat(v[rng.integers(0, v.size, v.size)]) for _ in range(n_boot)])
    return {"estimate": float(stat(v)), "lo": float(np.percentile(bs, 100 * alpha / 2)),
            "hi": float(np.percentile(bs, 100 * (1 - alpha / 2))), "n": int(v.size), "n_boot": n_boot}


def bootstrap_diff(x, y, stat=np.median, n_boot=1000, seed=7, alpha=0.05):
    """stat(y) - stat(x) with a percentile bootstrap interval."""
    a, b = _num(x), _num(y)
    rng = np.random.default_rng(seed)
    bs = np.array([stat(b[rng.integers(0, b.size, b.size)]) - stat(a[rng.integers(0, a.size, a.size)])
                   for _ in range(n_boot)])
    return {"estimate": float(stat(b) - stat(a)), "lo": float(np.percentile(bs, 100 * alpha / 2)),
            "hi": float(np.percentile(bs, 100 * (1 - alpha / 2))), "n_x": int(a.size), "n_y": int(b.size), "n_boot": n_boot}


# ----------------------------------------------------------------------------------------------
# tables: profile, missingness, duplicates, integrity
# ----------------------------------------------------------------------------------------------
def _qi(name):
    return '"' + str(name).replace('"', '""') + '"'


def table_profile(db, table, sensitive=(), top=8, sample_limit=200000):
    """Per-column completeness, distinct counts, and (for non-sensitive columns) top values or a numeric summary."""
    sens = {s.lower() for s in sensitive}
    n = scalar(db, f"SELECT COUNT(*) FROM {_qi(table)}")
    cols = []
    for name, decl in db.columns(table):
        c = _qi(name)
        nn, nd = db.execute(f"SELECT COUNT({c}), COUNT(DISTINCT {c}) FROM {_qi(table)}").fetchone()
        blank = scalar(db, f"SELECT COUNT(*) FROM {_qi(table)} WHERE TRIM(CAST({c} AS TEXT)) = ''")
        info = {"column": name, "declared_type": decl, "missing": n - nn, "pct_missing": 100.0 * (n - nn) / n if n else 0.0,
                "blank_strings": blank, "distinct": nd}
        if name.lower() in sens:
            info["sensitive"] = True
            info["values_withheld"] = "sensitive column: counts only"
        else:
            types = dict(db.execute(f"SELECT typeof({c}), COUNT(*) FROM {_qi(table)} GROUP BY 1").fetchall())
            info["storage_types"] = types
            if nd == nn and nn > 50:
                info["role"] = "identifier (all values distinct)"
            if set(types) <= {"integer", "real", "null"} and nn:
                v = query(db, f"SELECT {c} AS v FROM {_qi(table)} WHERE {c} IS NOT NULL LIMIT {sample_limit}")["v"]
                info["summary"] = describe(v)
            elif nd <= 60:
                rows = db.execute(f"SELECT {c}, COUNT(*) FROM {_qi(table)} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {top}").fetchall()
                info["top"] = [{"value": r[0], "count": r[1]} for r in rows]
            if re.search(r"(_at|_on|date|time|_ts)$", name, re.I) or "date" in str(decl).lower():
                lo, hi = db.execute(f"SELECT MIN({c}), MAX({c}) FROM {_qi(table)}").fetchone()
                if lo is not None and not math.isnan(ts([lo])[0]) and not math.isnan(ts([hi])[0]):
                    info["min"], info["max"] = lo, hi
        cols.append(info)
    return {"table": table, "rows": n, "columns": cols}


def missing_by_period(db, table, time_col, columns, period="month"):
    """Share of missing values per column per month (or day), as heatmap data."""
    k = {"month": 7, "day": 10, "year": 4}[period]
    rows = db.execute(f"SELECT substr({_qi(time_col)},1,{k}) AS p, COUNT(*), " +
                      ", ".join(f"SUM({_qi(c)} IS NULL)" for c in columns) +
                      f" FROM {_qi(table)} GROUP BY 1 ORDER BY 1").fetchall()
    periods = [r[0] for r in rows]
    values = [[100.0 * r[2 + j] / r[1] if r[1] else None for r in rows] for j in range(len(columns))]
    return {"rows": list(columns), "cols": periods, "values": values, "unit": "% missing",
            "n": [r[1] for r in rows]}


def category_over_time(db, table, cat_col, time_col, period="month", top=12):
    """Counts of each category per period: shows renamed, new or vanished codes."""
    k = {"month": 7, "day": 10, "week": 10}[period]
    rows = db.execute(f"SELECT substr({_qi(time_col)},1,{k}), {_qi(cat_col)}, COUNT(*) FROM {_qi(table)} "
                      f"GROUP BY 1, 2 ORDER BY 1").fetchall()
    periods = sorted({r[0] for r in rows if r[0]})
    tot = {}
    for _, c, n in rows:
        tot[c] = tot.get(c, 0) + n
    cats = [c for c, _ in sorted(tot.items(), key=lambda kv: -kv[1])][:top]
    idx = {(r[0], r[1]): r[2] for r in rows}
    values = [[idx.get((p, c), 0) for p in periods] for c in cats]
    first_last = {str(c): [next((p for p in periods if idx.get((p, c))), None),
                           next((p for p in reversed(periods) if idx.get((p, c))), None)] for c in cats}
    return {"rows": [str(c) for c in cats], "cols": periods, "values": values, "unit": "rows",
            "first_last_period": first_last}


def duplicates(db, table, key=None):
    """Exact duplicate rows, and duplicate keys if a key is given."""
    cols = [c for c, _ in db.columns(table)]
    allc = ", ".join(_qi(c) for c in cols)
    exact = scalar(db, f"SELECT COALESCE(SUM(c - 1), 0) FROM (SELECT COUNT(*) c FROM {_qi(table)} GROUP BY {allc} HAVING c > 1)")
    out = {"table": table, "rows": scalar(db, f"SELECT COUNT(*) FROM {_qi(table)}"), "exact_duplicate_rows": exact}
    if key:
        keys = [key] if isinstance(key, str) else list(key)
        kc = ", ".join(_qi(c) for c in keys)
        dk = db.execute(f"SELECT COUNT(*), COALESCE(SUM(c - 1), 0) FROM (SELECT COUNT(*) c FROM {_qi(table)} "
                        f"GROUP BY {kc} HAVING c > 1)").fetchone()
        out.update({"key": keys, "keys_duplicated": dk[0], "extra_rows_on_duplicated_keys": dk[1]})
    return out


def orphans(db, child, fk, parent, pk):
    """Child rows whose foreign key has no parent row (referential integrity)."""
    n = scalar(db, f"SELECT COUNT(*) FROM {_qi(child)} c LEFT JOIN {_qi(parent)} p ON c.{_qi(fk)} = p.{_qi(pk)} "
                   f"WHERE c.{_qi(fk)} IS NOT NULL AND p.{_qi(pk)} IS NULL")
    tot = scalar(db, f"SELECT COUNT(*) FROM {_qi(child)} WHERE {_qi(fk)} IS NOT NULL")
    return {"child": child, "fk": fk, "parent": parent, "pk": pk, "orphans": n, "checked": tot}


def pivot_events(F, key, kind, when, kinds=None):
    """Event log -> one row per key with the first time of each event kind, plus repeat counts.

    F is a Frame with columns key, kind and when (seconds). Returns a Frame with 'key' and one
    column per kind, and a dict of how many keys have the kind more than once."""
    keys = F[key]
    order = sorted(set(keys.tolist()))
    pos = {k: i for i, k in enumerate(order)}
    kinds = kinds or sorted(set(F[kind].tolist()), key=str)
    out = Frame({"key": np.array(order, dtype=object)})
    repeats = {}
    for kd in kinds:
        col = np.full(len(order), np.nan)
        seen = np.zeros(len(order), dtype=int)
        m = F[kind] == kd
        for k, t in zip(keys[m], F[when][m]):
            i = pos[k]
            seen[i] += 1
            if not (t >= col[i]):
                col[i] = t
        out[str(kd)] = col
        repeats[str(kd)] = int((seen > 1).sum())
    return out, repeats


# ----------------------------------------------------------------------------------------------
# bivariate and multivariate
# ----------------------------------------------------------------------------------------------
def _pair(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    m = np.isfinite(x) & np.isfinite(y)
    return x[m], y[m]


def rankdata(a):
    a = np.asarray(a, float)
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(a.size)
    sa = a[order]
    i = 0
    while i < a.size:
        j = i
        while j + 1 < a.size and sa[j + 1] == sa[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1
        i = j + 1
    return ranks


def pearson(x, y):
    a, b = _pair(x, y)
    n = a.size
    if n < 3 or a.std() == 0 or b.std() == 0:
        return {"r": None, "n": int(n), "p": None}
    r = float(np.corrcoef(a, b)[0, 1])
    t = r * math.sqrt((n - 2) / max(1e-300, 1 - r * r))
    return {"r": r, "n": int(n), "p": t_two_sided_p(t, n - 2)}


def spearman(x, y):
    a, b = _pair(x, y)
    n = a.size
    if n < 3:
        return {"rho": None, "n": int(n), "p": None}
    ra, rb = rankdata(a), rankdata(b)
    if ra.std() == 0 or rb.std() == 0:
        return {"rho": None, "n": int(n), "p": None}
    r = float(np.corrcoef(ra, rb)[0, 1])
    t = r * math.sqrt((n - 2) / max(1e-300, 1 - r * r))
    return {"rho": r, "n": int(n), "p": t_two_sided_p(t, n - 2)}


def kendall(x, y, max_n=3000, seed=7):
    """Kendall's tau-b with a normal-approximation p-value. Uses a seeded random sample above max_n rows."""
    a, b = _pair(x, y)
    n_all = a.size
    if n_all > max_n:
        idx = np.random.default_rng(seed).choice(n_all, max_n, replace=False)
        a, b = a[idx], b[idx]
    n = a.size
    if n < 3:
        return {"tau_b": None, "n": int(n_all), "p": None}
    conc = disc = ties_x = ties_y = 0
    for i in range(n - 1):
        dx = np.sign(a[i + 1:] - a[i])
        dy = np.sign(b[i + 1:] - b[i])
        s = dx * dy
        conc += int((s > 0).sum())
        disc += int((s < 0).sum())
        ties_x += int(((dx == 0) & (dy != 0)).sum())
        ties_y += int(((dy == 0) & (dx != 0)).sum())
    den = math.sqrt((conc + disc + ties_x) * (conc + disc + ties_y))
    tau = (conc - disc) / den if den else None
    out = {"tau_b": tau, "n": int(n_all), "n_used": int(n)}
    if tau is not None:
        z = 3 * tau * math.sqrt(n * (n - 1)) / math.sqrt(2 * (2 * n + 5))
        out["p"] = 2 * norm_sf(abs(z))
    if n_all > max_n:
        out["note"] = f"computed on a seeded random sample of {n} rows"
    return out


def corr_matrix(columns, method="spearman"):
    """Pairwise-complete correlation matrix as heatmap data. columns: {name: array}."""
    names = list(columns)
    f = {"pearson": lambda a, b: pearson(a, b)["r"], "spearman": lambda a, b: spearman(a, b)["rho"],
         "kendall": lambda a, b: kendall(a, b)["tau_b"]}[method]
    vals = [[1.0 if i == j else None for j in range(len(names))] for i in range(len(names))]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            r = f(columns[names[i]], columns[names[j]])
            vals[i][j] = vals[j][i] = r
    return {"rows": names, "cols": names, "values": vals, "method": method, "scale": "diverging", "domain": [-1, 1]}


def crosstab(a, b):
    a, b = np.asarray(a, dtype=object), np.asarray(b, dtype=object)
    keep = np.array([not (x is None or (isinstance(x, float) and math.isnan(x)) or y is None or
                          (isinstance(y, float) and math.isnan(y))) for x, y in zip(a, b)], dtype=bool)
    a, b = a[keep], b[keep]
    ra, cb = sorted(set(map(str, a))), sorted(set(map(str, b)))
    ia, ib = {v: i for i, v in enumerate(ra)}, {v: i for i, v in enumerate(cb)}
    t = np.zeros((len(ra), len(cb)))
    for x, y in zip(a, b):
        t[ia[str(x)], ib[str(y)]] += 1
    return ra, cb, t


def cramers_v(a, b):
    """Cramér's V (bias-corrected) with the chi-square test of independence."""
    ra, cb, t = crosstab(a, b)
    n = t.sum()
    if n == 0 or min(t.shape) < 2:
        return {"v": None, "n": int(n)}
    e = t.sum(1, keepdims=True) * t.sum(0, keepdims=True) / n
    chi2 = float(((t - e) ** 2 / np.where(e > 0, e, 1)).sum())
    r, k = t.shape
    dof = (r - 1) * (k - 1)
    phi2 = chi2 / n
    phi2c = max(0.0, phi2 - (k - 1) * (r - 1) / (n - 1))
    rc, kc = r - (r - 1) ** 2 / (n - 1), k - (k - 1) ** 2 / (n - 1)
    v = math.sqrt(phi2c / min(kc - 1, rc - 1)) if min(kc - 1, rc - 1) > 0 else None
    return {"v": v, "v_uncorrected": math.sqrt(phi2 / min(k - 1, r - 1)), "chi2": chi2, "dof": dof,
            "p": chi2_sf(chi2, dof), "n": int(n), "min_expected": float(e.min())}


def _bins(x, bins):
    x = np.asarray(x, float)
    edges = np.unique(np.nanpercentile(x, np.linspace(0, 100, bins + 1)))
    return np.array([None if not np.isfinite(v) else int(np.searchsorted(edges[1:-1], v, side="right")) for v in x], dtype=object)


def mutual_info(a, b, bins=10):
    """Mutual information between two variables (numeric ones are cut into quantile bins)."""
    def prep(v):
        v = np.asarray(v, dtype=object)
        try:
            f = v.astype(float)
            if np.isfinite(f).sum() and len(set(f[np.isfinite(f)].tolist())) > bins:
                return _bins(f, bins)
        except (TypeError, ValueError):
            pass
        return v
    ra, cb, t = crosstab(prep(a), prep(b))
    n = t.sum()
    if n == 0:
        return {"mi_bits": None, "n": 0}
    p = t / n
    pa, pb = p.sum(1, keepdims=True), p.sum(0, keepdims=True)
    nz = p > 0
    mi = float((p[nz] * np.log2(p[nz] / (pa @ pb)[nz])).sum())
    ha = float(-(pa[pa > 0] * np.log2(pa[pa > 0])).sum())
    hb = float(-(pb[pb > 0] * np.log2(pb[pb > 0])).sum())
    return {"mi_bits": mi, "normalized": mi / min(ha, hb) if min(ha, hb) > 0 else None, "n": int(n), "bins": bins}


def mann_whitney(x, y):
    """Mann-Whitney U (normal approximation, tie-corrected) and the probability of superiority P(Y > X)."""
    a, b = _num(x), _num(y)
    n1, n2 = a.size, b.size
    if not n1 or not n2:
        return {"n_x": int(n1), "n_y": int(n2)}
    r = rankdata(np.concatenate([a, b]))
    u2 = r[n1:].sum() - n2 * (n2 + 1) / 2.0
    u1 = n1 * n2 - u2
    _, counts = np.unique(np.concatenate([a, b]), return_counts=True)
    n = n1 + n2
    tie = (counts ** 3 - counts).sum() / (n * (n - 1)) if n > 1 else 0
    sd = math.sqrt(n1 * n2 / 12.0 * ((n + 1) - tie))
    z = (u2 - n1 * n2 / 2.0) / sd if sd else 0.0
    return {"u": float(min(u1, u2)), "z": z, "p": 2 * norm_sf(abs(z)), "n_x": int(n1), "n_y": int(n2),
            "prob_y_greater": u2 / (n1 * n2), "rank_biserial": 2 * u2 / (n1 * n2) - 1}


def kruskal(groups):
    """Kruskal-Wallis H test across groups {name: array}, with epsilon-squared effect size."""
    data = {k: _num(v) for k, v in groups.items() if _num(v).size}
    allv = np.concatenate(list(data.values()))
    n = allv.size
    r = rankdata(allv)
    h, i = 0.0, 0
    for v in data.values():
        rr = r[i:i + v.size]
        h += rr.sum() ** 2 / v.size
        i += v.size
    h = 12.0 / (n * (n + 1)) * h - 3 * (n + 1)
    _, counts = np.unique(allv, return_counts=True)
    c = 1 - (counts ** 3 - counts).sum() / (n ** 3 - n)
    h = h / c if c > 0 else h
    k = len(data)
    return {"h": h, "dof": k - 1, "p": chi2_sf(h, k - 1), "n": int(n), "epsilon_sq": h / ((n * n - 1) / (n + 1))}


def group_summary(values, groups, flag=None, min_n=1, order=None):
    """Per group: n, mean, median, P90, and the rate of a 0/1 flag with its Wilson interval."""
    v = np.asarray(values, float)
    g = np.asarray(groups, dtype=object)
    f = None if flag is None else np.asarray(flag, float)
    names = order or sorted({x for x in g.tolist() if x is not None and not (isinstance(x, float) and math.isnan(x))}, key=str)
    out = []
    for name in names:
        m = g == name
        vv = v[m & np.isfinite(v)]
        if m.sum() < min_n:
            continue
        row = {"group": str(name), "n": int(m.sum()), "n_valid": int(vv.size)}
        if vv.size:
            row.update({"mean": float(vv.mean()), "median": float(np.median(vv)), "p90": float(np.percentile(vv, 90))})
        if f is not None:
            ff = f[m & np.isfinite(f)]
            row["flag"] = rate_ci(int(ff.sum()), int(ff.size))
        out.append(row)
    return out


# ----------------------------------------------------------------------------------------------
# time series
# ----------------------------------------------------------------------------------------------
def _agg(vals, how):
    if how == "count":
        return float(vals.size)
    if not vals.size:
        return float("nan")
    if how == "sum":
        return float(vals.sum())
    if how == "mean":
        return float(vals.mean())
    if how == "median":
        return float(np.median(vals))
    if how.startswith("p") and how[1:].isdigit():
        return float(np.percentile(vals, int(how[1:])))
    if how == "rate":
        return float(vals.mean())
    raise EdaError(f"unknown aggregation {how}")


def resample(seconds, values=None, how="count", freq="day", start=None, end=None):
    """Aggregate values into calendar days or ISO weeks (Monday start). Every period appears, empty or not.

    how: count | sum | mean | median | p50/p90/... | rate (mean of a 0/1 flag)."""
    t = np.asarray(seconds, float)
    v = np.ones_like(t) if values is None else np.asarray(values, float)
    ok = np.isfinite(t) & (np.isfinite(v) if how != "count" else True)
    t, v = t[ok], v[ok]
    d = day_index(t)
    if freq == "week":
        d = d - (d + 3) % 7
    step = 7 if freq == "week" else 1
    lo = day_index(ts([start])[0]) if start else d.min()
    hi = day_index(ts([end])[0]) if end else d.max()
    if freq == "week":
        lo, hi = lo - (lo + 3) % 7, hi - (hi + 3) % 7
    periods = np.arange(lo, hi + 1, step)
    order = np.argsort(d, kind="mergesort")
    d, v = d[order], v[order]
    x, vals, ns = [], [], []
    for p in periods:
        i, j = np.searchsorted(d, p, "left"), np.searchsorted(d, p, "right")
        x.append(to_date(p * 86400))
        vals.append(_agg(v[i:j], how))
        ns.append(int(j - i))
    return {"x": x, "values": vals, "n": ns, "freq": freq, "how": how}


def series(x, **named):
    """Line-chart data: one x axis and named series."""
    return {"x": list(x), "series": [{"name": k.replace("_", " "), "values": list(v)} for k, v in named.items()]}


def rolling_mean(values, window=7):
    v = np.asarray(values, float)
    out = np.full(v.size, np.nan)
    for i in range(window - 1, v.size):
        w = v[i - window + 1:i + 1]
        w = w[np.isfinite(w)]
        out[i] = w.mean() if w.size else np.nan
    return out.tolist()


def acf(x, nlags=28):
    """Autocorrelation (biased autocovariance, as statsmodels' default) with the +/-1.96/sqrt(n) band."""
    v = _num(x)
    n = v.size
    d = v - v.mean()
    c0 = (d * d).sum() / n
    vals = [1.0] + [float((d[k:] * d[:n - k]).sum() / n / c0) for k in range(1, nlags + 1)]
    return {"lags": list(range(nlags + 1)), "values": vals, "band": 1.96 / math.sqrt(n), "n": int(n)}


def pacf(x, nlags=28):
    """Partial autocorrelation by Durbin-Levinson on the biased autocovariance."""
    r = np.array(acf(x, nlags)["values"])
    n = _num(x).size
    out, phi = [1.0], np.zeros(nlags + 1)
    prev = np.zeros(nlags + 1)
    v = 1.0
    for k in range(1, nlags + 1):
        a = (r[k] - (prev[1:k] * r[1:k][::-1]).sum()) / v if k > 1 else r[1]
        phi[:] = prev
        phi[k] = a
        for j in range(1, k):
            phi[j] = prev[j] - a * prev[k - j]
        v *= (1 - a * a)
        prev = phi.copy()
        out.append(float(a))
    return {"lags": list(range(nlags + 1)), "values": out, "band": 1.96 / math.sqrt(n), "n": int(n)}


def _ols(y, X):
    with np.errstate(all="ignore"):  # numpy 2.0 + Apple Accelerate raises spurious matmul warnings
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        cov_raw = np.linalg.pinv(X.T @ X)
    n, k = X.shape
    ssr = float(resid @ resid)
    sigma2 = ssr / (n - k)
    cov = sigma2 * cov_raw
    llf = -n / 2.0 * (math.log(2 * math.pi) + math.log(ssr / n) + 1)
    return beta, np.sqrt(np.diag(cov)), ssr, llf


_ADF = {  # MacKinnon (1994) p-value and (2010) critical-value surfaces, N = 1
    "c": {"max": 2.74, "min": -18.83, "star": -1.61, "small": [2.1659, 1.4412, 0.038269],
          "large": [1.7339, 0.93202, -0.12745, -0.010368],
          "crit": [[-3.43035, -6.5393, -16.786, -79.433], [-2.86154, -2.8903, -4.234, -40.04], [-2.56677, -1.5384, -2.809, 0.0]]},
    "ct": {"max": 0.7, "min": -16.18, "star": -2.89, "small": [3.2512, 1.6047, 0.049588],
           "large": [2.5261, 0.61654, -0.37956, -0.060285],
           "crit": [[-3.95877, -9.0531, -28.428, -134.155], [-3.41049, -4.3904, -9.036, -45.374], [-3.12705, -2.5856, -3.925, -22.38]]},
}


def _lagmat(x, k):
    """Rows t = k..n-1: [x_t, x_{t-1}, ..., x_{t-k}]."""
    n = x.size
    return np.column_stack([x[k - j:n - j] for j in range(k + 1)])


def adf(x, regression="c", maxlag=None, autolag="AIC"):
    """Augmented Dickey-Fuller test, H0: unit root. Lag order chosen by AIC, as statsmodels' adfuller."""
    y = _num(x)
    nobs = y.size
    ntrend = {"c": 1, "ct": 2}[regression]
    if maxlag is None:
        maxlag = int(math.ceil(12.0 * (nobs / 100.0) ** 0.25))
        maxlag = max(0, min(nobs // 2 - ntrend - 1, maxlag))
    dy = np.diff(y)

    def design(lags):
        L = _lagmat(dy, lags)
        m = L.shape[0]
        X = L.copy()
        X[:, 0] = y[-m - 1:-1]
        return dy[-m:], X, m

    def trend(m):
        cols = [np.ones(m)]
        if regression == "ct":
            cols.append(np.arange(1, m + 1, dtype=float))
        return np.column_stack(cols)

    if autolag:
        yy, X, m = design(maxlag)
        full = np.column_stack([trend(m), X])
        start = ntrend + 1
        best, bestlag = None, 0
        for lag in range(start, start + maxlag + 1):
            _, _, _, llf = _ols(yy, full[:, :lag])
            aic = -2 * llf + 2 * lag
            if best is None or aic < best:
                best, bestlag = aic, lag - start
        usedlag = bestlag
    else:
        usedlag = maxlag
    yy, X, m = design(usedlag)
    Z = np.column_stack([X[:, :usedlag + 1], trend(m)])
    beta, se, _, _ = _ols(yy, Z)
    stat = float(beta[0] / se[0])
    T = _ADF[regression]
    if stat > T["max"]:
        p = 1.0
    elif stat < T["min"]:
        p = 0.0
    else:
        c = T["small"] if stat <= T["star"] else T["large"]
        p = norm_cdf(sum(ci * stat ** i for i, ci in enumerate(c)))
    crit = {lvl: sum(b / m ** i for i, b in enumerate(row)) for lvl, row in zip(["1%", "5%", "10%"], T["crit"])}
    return {"test": "ADF", "h0": "unit root (non-stationary)", "regression": regression, "stat": stat, "p": p,
            "lags_used": int(usedlag), "nobs": int(m), "crit": crit, "reject_h0_5pct": bool(stat < crit["5%"])}


def kpss(x, regression="c", nlags="auto"):
    """KPSS test, H0: stationary (level or trend). p-value interpolated in the table, so bounded to 0.01-0.10."""
    y = _num(x)
    n = y.size
    if regression == "ct":
        X = np.column_stack([np.ones(n), np.arange(1, n + 1, dtype=float)])
        with np.errstate(all="ignore"):
            b, *_ = np.linalg.lstsq(X, y, rcond=None)
            resid = y - X @ b
        crit = [0.119, 0.146, 0.176, 0.216]
    else:
        resid = y - y.mean()
        crit = [0.347, 0.463, 0.574, 0.739]
    if nlags == "auto":
        covlags = int(n ** (2.0 / 9.0))
        s0 = (resid ** 2).sum() / n
        s1 = 0.0
        for i in range(1, covlags + 1):
            prod = float(resid[i:] @ resid[:n - i]) / (n / 2.0)
            s0 += prod
            s1 += i * prod
        s_hat = s1 / s0
        nlags = int(1.1447 * (s_hat * s_hat) ** (1 / 3.0) * n ** (1 / 3.0))
    nlags = min(int(nlags), n - 1)
    eta = float((np.cumsum(resid) ** 2).sum()) / n ** 2
    s2 = float((resid ** 2).sum())
    for i in range(1, nlags + 1):
        s2 += 2 * float(resid[i:] @ resid[:n - i]) * (1.0 - i / (nlags + 1.0))
    stat = eta / (s2 / n)
    pv = [0.10, 0.05, 0.025, 0.01]
    p = float(np.interp(stat, crit, pv))
    return {"test": "KPSS", "h0": "stationary around a " + ("trend" if regression == "ct" else "level"),
            "regression": regression, "stat": stat, "p": p, "p_bounded": stat < crit[0] or stat > crit[-1],
            "lags_used": nlags, "nobs": int(n), "crit": dict(zip(["10%", "5%", "2.5%", "1%"], crit)),
            "reject_h0_5pct": bool(stat > crit[1])}


def decompose(values, period=7):
    """Classical additive decomposition (centred moving average trend + mean seasonal profile). Not STL."""
    v = np.asarray(values, float)
    n = v.size
    if period % 2:
        w = np.ones(period) / period
    else:
        w = np.r_[0.5, np.ones(period - 1), 0.5] / period
    h = len(w) // 2
    trend = np.full(n, np.nan)
    for i in range(h, n - h):
        seg = v[i - h:i + h + 1]
        if np.isfinite(seg).all():
            trend[i] = float(seg @ w)
    det = v - trend
    prof = np.array([np.nanmean(det[i::period]) if np.isfinite(det[i::period]).any() else 0.0 for i in range(period)])
    prof -= prof.mean()
    seasonal = np.array([prof[i % period] for i in range(n)])
    resid = v - trend - seasonal
    var = lambda a: float(np.nanvar(a))
    strength_s = max(0.0, 1 - var(resid) / var(resid + seasonal)) if var(resid + seasonal) else None
    strength_t = max(0.0, 1 - var(resid) / var(resid + trend)) if var(resid + trend) else None
    return {"method": f"classical additive, period {period}", "trend": trend.tolist(), "seasonal": seasonal.tolist(),
            "resid": resid.tolist(), "seasonal_profile": prof.tolist(), "strength_seasonal": strength_s,
            "strength_trend": strength_t}


def _seg_cost(cs, cs2, i, j):
    n = j - i
    s = cs[j] - cs[i]
    return (cs2[j] - cs2[i]) - s * s / n


def change_points(values, max_breaks=4, min_size=14, x=None, n_boot=300, seed=7, block=7):
    """Mean-shift change points by optimal least-squares segmentation; number of breaks chosen by BIC.

    Each break gets a block-bootstrap 95% interval for its location. Works on any evenly spaced series
    (daily or weekly). Autocorrelation and seasonality make extra breaks likelier: use a deseasonalised
    or weekly series, and treat breaks as candidates to explain, not as causes."""
    v = np.asarray(values, float)
    keep = np.isfinite(v)
    idx_map = np.flatnonzero(keep)
    y = v[keep]
    n = y.size
    if n > 2500:
        raise EdaError("series too long for exact segmentation: aggregate to daily or weekly first")
    if n < 2 * min_size:
        return {"breaks": [], "segments": [], "n": int(n)}
    cs, cs2 = np.r_[0, np.cumsum(y)], np.r_[0, np.cumsum(y * y)]
    INF = float("inf")
    K = max_breaks
    cost = np.full((K + 1, n + 1), INF)
    back = np.zeros((K + 1, n + 1), dtype=int)
    for j in range(min_size, n + 1):
        cost[0, j] = _seg_cost(cs, cs2, 0, j)
    for k in range(1, K + 1):
        for j in range((k + 1) * min_size, n + 1):
            best, arg = INF, 0
            for i in range(k * min_size, j - min_size + 1):
                c = cost[k - 1, i] + _seg_cost(cs, cs2, i, j)
                if c < best:
                    best, arg = c, i
            cost[k, j], back[k, j] = best, arg
    bic = []
    for k in range(K + 1):
        rss = cost[k, n]
        bic.append(n * math.log(max(rss, 1e-12) / n) + (2 * k + 2) * math.log(n) if rss < INF else INF)
    k_best = int(np.argmin(bic))
    bps, j = [], n
    for k in range(k_best, 0, -1):
        i = back[k, j]
        bps.append(i)
        j = i
    bps = sorted(bps)
    edges = [0] + bps + [n]
    means = [float(y[a:b].mean()) for a, b in zip(edges[:-1], edges[1:])]
    fitted = np.concatenate([np.full(b - a, m) for a, b, m in zip(edges[:-1], edges[1:], means)])
    resid = y - fitted
    rng = np.random.default_rng(seed)
    lab = lambda i: (x[idx_map[i]] if x is not None else int(idx_map[i]))
    breaks = []
    for bi, b in enumerate(bps):
        lo_e, hi_e = edges[bi], edges[bi + 2]
        locs = []
        for _ in range(n_boot):
            r = resid[lo_e:hi_e]
            starts = rng.integers(0, max(1, r.size - block + 1), size=int(math.ceil(r.size / block)))
            rb = np.concatenate([r[s:s + block] for s in starts])[:r.size]
            yb = fitted[lo_e:hi_e] + rb
            c1, c2 = np.r_[0, np.cumsum(yb)], np.r_[0, np.cumsum(yb * yb)]
            cand = range(min_size, yb.size - min_size + 1)
            costs = [_seg_cost(c1, c2, 0, c) + _seg_cost(c1, c2, c, yb.size) for c in cand]
            locs.append(lo_e + min_size + int(np.argmin(costs)))
        lo_ci, hi_ci = np.percentile(locs, [2.5, 97.5])
        breaks.append({"index": int(idx_map[b]), "at": lab(b), "ci95": [lab(int(round(lo_ci))), lab(int(round(hi_ci)))],
                       "mean_before": means[bi], "mean_after": means[bi + 1], "shift": means[bi + 1] - means[bi]})
    segments = [{"start": lab(a), "end": lab(b - 1), "n": int(b - a), "mean": m} for a, b, m in zip(edges[:-1], edges[1:], means)]
    return {"method": "least-squares mean-shift segmentation, BIC", "n": int(n), "min_size": min_size,
            "bic_by_breaks": [None if not np.isfinite(b) else b for b in bic], "breaks": breaks, "segments": segments}


def chow_test(values, k):
    """Chow F-test for a change in mean at index k."""
    y = _num(values)
    n = y.size
    if not 2 <= k <= n - 2:
        raise EdaError(f"chow_test: k={k} must leave at least two values on each side (n={n})")
    rss_p = float(((y - y.mean()) ** 2).sum())
    rss_s = float(((y[:k] - y[:k].mean()) ** 2).sum() + ((y[k:] - y[k:].mean()) ** 2).sum())
    if rss_s <= 1e-12 * max(rss_p, 1e-300):
        return {"f": None if rss_p <= 0 else float("inf"), "p": 1.0 if rss_p <= 0 else 0.0, "n": int(n), "k": int(k)}
    f = ((rss_p - rss_s) / 1) / (rss_s / (n - 2))
    return {"f": f, "p": f_sf(f, 1, n - 2), "n": int(n), "k": int(k)}


def cusum(values, x=None):
    """Standardised CUSUM of deviations from the overall mean, and where it peaks."""
    y = np.asarray(values, float)
    ok = np.isfinite(y)
    s = np.full(y.size, np.nan)
    d = y[ok] - y[ok].mean()
    sd = y[ok].std()
    s[ok] = np.cumsum(d) / (sd * math.sqrt(ok.sum())) if sd > 0 else 0.0
    i = int(np.nanargmax(np.abs(s)))
    return {"values": s.tolist(), "peak_index": i, "peak_at": x[i] if x is not None else i, "peak": float(s[i])}


# ----------------------------------------------------------------------------------------------
# results
# ----------------------------------------------------------------------------------------------
def clean(o, digits=6):
    """JSON-safe copy: numpy types to Python, floats to `digits` significant figures, NaN to None."""
    if isinstance(o, dict):
        return {str(k): clean(v, digits) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v, digits) for v in o]
    if isinstance(o, np.ndarray):
        return [clean(v, digits) for v in o.tolist()]
    if isinstance(o, (np.bool_, bool)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        if not math.isfinite(f):
            return None
        return float(f"{f:.{digits}g}")
    if o is None or isinstance(o, (int, str)):
        return o
    return str(o)


def _pii_scan(o, path="$"):
    if isinstance(o, dict):
        for k, v in o.items():
            _pii_scan(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _pii_scan(v, f"{path}[{i}]")
    elif isinstance(o, str):
        for label, rx in PII:
            if rx.search(o) and not DATE_ONLY.fullmatch(o):
                raise EdaError(f"refusing to save {path}: the value looks like a {label}. Aggregate it or leave it out.")


class Results:
    """Saves analysis results as JSON files inside one folder. The only way analysis scripts write."""

    KEY = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")

    def __init__(self, folder):
        self.folder = os.path.abspath(folder)
        if os.path.basename(os.path.dirname(self.folder)) == "" or os.path.basename(self.folder) != "results":
            raise EdaError("Results folder must be eda/<name>/results")
        os.makedirs(self.folder, exist_ok=True)

    def path(self, key):
        return os.path.join(self.folder, key + ".json")

    def save(self, key, obj, show=True):
        if not self.KEY.match(key):
            raise EdaError("result keys are lower-case letters, digits and underscores")
        data = clean(obj)
        _pii_scan(data)
        with open(self.path(key), "w") as fh:
            json.dump(data, fh, indent=1)
        if show:
            print(f"[saved {key}] " + brief(data))
        return data

    def load(self, key):
        with open(self.path(key)) as fh:
            return json.load(fh)


def brief(o, width=900, items=8):
    """A compact one-line view of a result, for the agent to read cheaply."""
    def cut(v, d=0):
        if isinstance(v, dict):
            return {k: cut(x, d + 1) for k, x in list(v.items())[:40]}
        if isinstance(v, list):
            if len(v) > items:
                return [cut(x, d + 1) for x in v[:items]] + [f"... {len(v) - items} more"]
            return [cut(x, d + 1) for x in v]
        if isinstance(v, float):
            return float(f"{v:.4g}")
        return v
    s = json.dumps(cut(o), separators=(",", ":"), default=str)
    return s if len(s) <= width else s[:width] + f"... ({len(s)} chars)"


# ----------------------------------------------------------------------------------------------
def _selftest():
    rng = np.random.default_rng(1)
    x = rng.normal(size=500)
    y = 0.5 * x + rng.normal(size=500)
    assert abs(pearson(x, y)["r"] - np.corrcoef(x, y)[0, 1]) < 1e-12
    assert 0 < spearman(x, y)["rho"] < 1
    assert abs(t_two_sided_p(1.96, 1e6) - 0.05) < 1e-3
    assert abs(chi2_sf(3.841458820694124, 1) - 0.05) < 1e-6
    w = np.cumsum(rng.normal(size=300))
    assert adf(w)["p"] > 0.05 and adf(rng.normal(size=300))["p"] < 0.01
    s = np.r_[rng.normal(0, 1, 60), rng.normal(3, 1, 60)]
    cp = change_points(s, max_breaks=3, min_size=10, n_boot=50)
    assert len(cp["breaks"]) == 1 and abs(cp["breaks"][0]["index"] - 60) <= 3, cp
    try:
        check_sql("DELETE FROM t")
        raise AssertionError("write allowed")
    except EdaError:
        pass
    try:
        _pii_scan({"a": "jo.smith@example.com"})
        raise AssertionError("pii allowed")
    except EdaError:
        pass
    print("edalib selftest: ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        _selftest()
    else:
        print(__doc__)
