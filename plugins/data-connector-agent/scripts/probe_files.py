#!/usr/bin/env python3
"""Catalog local data files without copying or printing their contents.

Usage:
  python3 probe_files.py PATH [PATH ...] [--max-files 60] [--scan-rows 5000000]

PATH may be a file or a folder. Supported: CSV/TSV/TXT (delimited), JSON, JSONL/NDJSON,
SQLite (.db/.sqlite/.sqlite3), Parquet, Excel (.xlsx) and DuckDB files. Parquet, Excel and
DuckDB need the optional duckdb, pyarrow or openpyxl packages; without them the file is
listed and the missing package named.

Prints one JSON object. For each file or table it reports only metadata:
  columns and inferred types, exact row count, min and max of date/time-like columns,
  partition-style folder names, and columns whose names suggest personal or location data.
It never prints cell values, except the min/max of time columns. It opens databases
read-only and never writes anything.
"""
import csv
import datetime as dt
import json
import os
import re
import sqlite3
import sys
from collections import defaultdict

DATA_EXT = {".csv": "csv", ".tsv": "csv", ".txt": "csv", ".json": "json", ".jsonl": "jsonl",
            ".ndjson": "jsonl", ".parquet": "parquet", ".pq": "parquet", ".xlsx": "excel",
            ".xlsm": "excel", ".db": "sqlite", ".sqlite": "sqlite", ".sqlite3": "sqlite",
            ".duckdb": "duckdb"}
TIME_NAME = re.compile(r"(date|time|_at$|_ts$|^ts$|timestamp|created|updated|placed|delivered|dispatched|"
                       r"picked|cancel+ed|started|ended|start$|end$|^day$|month|period|week)", re.I)
SENSITIVE_NAME = re.compile(
    r"(e-?mail|phone|mobile|first_?name|last_?name|full_?name|^name$|customer_?name|driver_?name|"
    r"address|street|postcode|post_?code|zip|lat$|^lat|latitude|lon$|^lon|^lng|longitude|gps|geo|"
    r"location|ip_?addr|^ip$|dob|birth|ssn|national_?id|passport|licen[cs]e|card|iban|account_?n|salary|"
    r"gender|ethnic|religion|health|device_?id|imei|plate)", re.I)
csv.field_size_limit(10 ** 8)

TIME_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
                "%d/%m/%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%d-%m-%Y",
                "%Y%m%d"]


def parse_time(v):
    v = v.strip()
    if not v or len(v) < 6:
        return None
    try:
        return dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        pass
    for f in TIME_FORMATS:
        try:
            return dt.datetime.strptime(v, f)
        except ValueError:
            continue
    return None


def kind_of(v):
    v = v.strip()
    if v == "":
        return "empty"
    if re.fullmatch(r"[-+]?\d+", v):
        return "integer"
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?", v):
        return "number"
    if v.lower() in ("true", "false", "yes", "no", "t", "f"):
        return "boolean"
    if parse_time(v) is not None:
        return "date" if len(v) <= 10 else "datetime"
    return "text"


def merge_type(kinds):
    ks = {k for k in kinds if k != "empty"}
    if not ks:
        return "empty"
    if len(ks) == 1:
        return ks.pop()
    if ks <= {"integer", "number"}:
        return "number"
    if ks <= {"date", "datetime"}:
        return "datetime"
    return "text"


def iso(t):
    return t.isoformat(sep=" ") if isinstance(t, dt.datetime) else str(t)


def sensitive(cols):
    return [c for c in cols if SENSITIVE_NAME.search(str(c))]


def probe_csv(path, scan_rows):
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        head = fh.read(65536)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(head, delimiters=",\t;|")
        except csv.Error:
            dialect = csv.excel_tab if path.lower().endswith(".tsv") else csv.excel
        reader = csv.reader(fh, dialect)
        header = next(reader, None)
        if header is None:
            return {"format": "csv", "columns": [], "row_count": 0}
        header = [h.strip() for h in header]
        n = len(header)
        kinds = [[] for _ in range(n)]
        tmin, tmax = [None] * n, [None] * n
        rows = 0
        capped = False
        for row in reader:
            rows += 1
            if rows > scan_rows:
                capped = True
                break
            for i in range(min(n, len(row))):
                v = row[i]
                if rows <= 5000:
                    kinds[i].append(kind_of(v))
                if (TIME_NAME.search(header[i]) or (rows > 5000 and merge_type(kinds[i]) in ("date", "datetime"))) and v.strip():
                    t = parse_time(v)
                    if t is not None:
                        t = t.replace(tzinfo=None) if t.tzinfo else t
                        if tmin[i] is None or t < tmin[i]:
                            tmin[i] = t
                        if tmax[i] is None or t > tmax[i]:
                            tmax[i] = t
    cols = [{"name": h, "type": merge_type(kinds[i])} for i, h in enumerate(header)]
    times = [{"column": header[i], "min": iso(tmin[i]), "max": iso(tmax[i])} for i in range(n) if tmin[i] is not None]
    out = {"format": "csv", "delimiter": getattr(dialect, "delimiter", ","), "columns": cols,
           "row_count": rows - 1 if capped else rows, "row_count_basis": "scan capped, at least" if capped else "exact",
           "time_columns": times}
    return out


def schema_of(v, depth=0):
    if isinstance(v, dict):
        if depth >= 3:
            return "object"
        return {k: schema_of(x, depth + 1) for k, x in list(v.items())[:80]}
    if isinstance(v, list):
        return [schema_of(v[0], depth + 1)] if v else []
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if v is None:
        return "null"
    s = str(v)
    k = kind_of(s)
    return k if k in ("date", "datetime") else "text"


def probe_records(records, fmt):
    keys, kinds = [], defaultdict(list)
    tmin, tmax = {}, {}
    count = 0
    for r in records:
        count += 1
        if not isinstance(r, dict):
            continue
        for k, v in r.items():
            if k not in kinds:
                keys.append(k)
            if count <= 5000:
                kinds[k].append(kind_of(str(v)) if not isinstance(v, (dict, list)) else "nested")
            if isinstance(v, str) and TIME_NAME.search(k):
                t = parse_time(v)
                if t is not None:
                    t = t.replace(tzinfo=None) if t.tzinfo else t
                    tmin[k] = min(tmin.get(k, t), t)
                    tmax[k] = max(tmax.get(k, t), t)
    cols = [{"name": k, "type": "nested" if "nested" in kinds[k] else merge_type(kinds[k])} for k in keys]
    times = [{"column": k, "min": iso(tmin[k]), "max": iso(tmax[k])} for k in keys if k in tmin]
    return {"format": fmt, "columns": cols, "row_count": count, "row_count_basis": "exact", "time_columns": times}


def probe_json(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return probe_records(data, "json (array of records)")
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                out = probe_records(v, f"json (records under '{k}')")
                out["top_level_keys"] = list(data.keys())[:50]
                return out
        return {"format": "json (object)", "structure": schema_of(data)}
    return {"format": "json", "structure": schema_of(data)}


def probe_jsonl(path):
    def gen():
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        yield json.loads(line)
                    except ValueError:
                        yield None
    return probe_records(gen(), "jsonl")


def probe_sqlite(path):
    con = sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True)
    try:
        objs = con.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') "
                           "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        tables = []
        for name, typ in objs:
            q = '"' + name.replace('"', '""') + '"'
            cols = [{"name": c[1], "type": c[2] or "untyped"} for c in con.execute(f"PRAGMA table_info({q})")]
            count = con.execute(f"SELECT COUNT(*) FROM {q}").fetchone()[0]
            times = []
            for c in cols:
                if TIME_NAME.search(c["name"]) or c["type"].upper() in ("DATE", "DATETIME", "TIMESTAMP"):
                    cq = '"' + c["name"].replace('"', '""') + '"'
                    lo, hi = con.execute(f"SELECT MIN({cq}), MAX({cq}) FROM {q} WHERE {cq} IS NOT NULL AND {cq} <> ''").fetchone()
                    if lo is not None:
                        times.append({"column": c["name"], "min": str(lo), "max": str(hi)})
            tables.append({"object": name, "object_type": typ, "columns": cols, "row_count": count,
                           "row_count_basis": "exact", "time_columns": times,
                           "possibly_sensitive_columns": sensitive([c["name"] for c in cols])})
        return {"format": "sqlite", "opened": "read-only", "tables": tables}
    finally:
        con.close()


def probe_duck(path, fmt):
    try:
        import duckdb  # optional
    except ImportError:
        duckdb = None
    if duckdb is not None:
        if fmt == "duckdb":
            con = duckdb.connect(path, read_only=True)
            try:
                tabs = con.execute("SELECT table_schema, table_name, table_type FROM information_schema.tables "
                                   "WHERE table_schema NOT IN ('information_schema','pg_catalog')").fetchall()
                out = []
                for sch, name, typ in tabs:
                    q = f'"{sch}"."{name}"'
                    cols = [{"name": r[0], "type": r[1]} for r in con.execute(f"DESCRIBE {q}").fetchall()]
                    out.append(_duck_stats(con, q, f"{sch}.{name}", typ.lower(), cols))
                return {"format": "duckdb", "opened": "read-only", "tables": out}
            finally:
                con.close()
        con = duckdb.connect(":memory:")
        try:
            src = {"parquet": f"read_parquet('{_q(path)}')", "excel": f"read_xlsx('{_q(path)}')"}[fmt]
            if fmt == "excel":
                try:
                    con.execute("LOAD excel")
                except Exception:
                    raise ImportError("duckdb excel extension")
            cols = [{"name": r[0], "type": r[1]} for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()]
            res = _duck_stats(con, src, os.path.basename(path), "file", cols)
            res.pop("object", None)
            res["format"] = fmt
            return res
        except ImportError:
            pass
        finally:
            con.close()
    if fmt == "parquet":
        try:
            import pyarrow.parquet as pq  # optional
        except ImportError:
            return {"format": "parquet", "error": "needs the duckdb or pyarrow Python package to read the schema"}
        f = pq.ParquetFile(path)
        cols = [{"name": fld.name, "type": str(fld.type)} for fld in f.schema_arrow]
        times = []
        md = f.metadata
        for ci, c in enumerate(cols):
            if "timestamp" in c["type"] or "date" in c["type"] or TIME_NAME.search(c["name"]):
                lo = hi = None
                for rg in range(md.num_row_groups):
                    st = md.row_group(rg).column(ci).statistics
                    if st is not None and st.has_min_max:
                        lo = st.min if lo is None else min(lo, st.min)
                        hi = st.max if hi is None else max(hi, st.max)
                if lo is not None:
                    times.append({"column": c["name"], "min": str(lo), "max": str(hi)})
        return {"format": "parquet", "columns": cols, "row_count": md.num_rows, "row_count_basis": "file metadata",
                "time_columns": times}
    if fmt == "excel":
        try:
            import openpyxl  # optional
        except ImportError:
            return {"format": "excel", "error": "needs the duckdb (excel extension) or openpyxl Python package"}
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        sheets = []
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            header = next(rows, None) or []
            sheets.append({"sheet": ws.title, "columns": [{"name": str(h), "type": "unknown"} for h in header if h is not None],
                           "row_count": max((ws.max_row or 1) - 1, 0), "row_count_basis": "sheet dimensions"})
        return {"format": "excel", "sheets": sheets}
    return {"format": fmt, "error": "needs the duckdb Python package"}


def _q(p):
    return p.replace("'", "''")


def _duck_stats(con, src, name, typ, cols):
    count = con.execute(f"SELECT COUNT(*) FROM {src}").fetchone()[0]
    times = []
    for c in cols:
        if any(w in c["type"].upper() for w in ("DATE", "TIME")) or TIME_NAME.search(c["name"]):
            cq = '"' + c["name"].replace('"', '""') + '"'
            lo, hi = con.execute(f"SELECT MIN({cq}), MAX({cq}) FROM {src}").fetchone()
            if lo is not None:
                times.append({"column": c["name"], "min": str(lo), "max": str(hi)})
    return {"object": name, "object_type": typ, "columns": cols, "row_count": count, "row_count_basis": "exact",
            "time_columns": times, "possibly_sensitive_columns": sensitive([c["name"] for c in cols])}


def probe_file(path, scan_rows):
    ext = os.path.splitext(path)[1].lower()
    fmt = DATA_EXT.get(ext)
    st = os.stat(path)
    base = {"path": path, "bytes": st.st_size,
            "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(sep=" ", timespec="seconds")}
    try:
        if fmt == "csv":
            res = probe_csv(path, scan_rows)
        elif fmt == "json":
            res = probe_json(path)
        elif fmt == "jsonl":
            res = probe_jsonl(path)
        elif fmt == "sqlite":
            res = probe_sqlite(path)
        elif fmt in ("parquet", "excel", "duckdb"):
            res = probe_duck(path, fmt)
        else:
            res = {"format": "unsupported", "error": f"no reader for '{ext}'"}
    except Exception as e:  # report and keep going
        res = {"format": fmt or ext, "error": f"{type(e).__name__}: {e}"[:300]}
    base.update(res)
    if "columns" in base and isinstance(base["columns"], list):
        base["possibly_sensitive_columns"] = sensitive([c["name"] for c in base["columns"]])
    return base


def walk(folder, max_files):
    groups = defaultdict(list)
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__"))
        for f in sorted(files):
            if f.startswith("."):
                continue
            ext = os.path.splitext(f)[1].lower()
            if ext in DATA_EXT:
                rel = os.path.relpath(root, folder)
                pattern = re.sub(r"=[^/]+", "=*", rel)  # date=2026-10-01 -> date=*
                groups[(pattern, ext)].append(os.path.join(root, f))
    return groups


def compact(x):
    """Show columns as {name: type} so the output stays short."""
    if isinstance(x, dict):
        return {k: ({c["name"]: c["type"] for c in v} if k == "columns" and isinstance(v, list)
                    and all(isinstance(c, dict) and "name" in c for c in v) else compact(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [compact(v) for v in x]
    return x


def main(argv):
    paths, max_files, scan_rows = [], 60, 5_000_000
    it = iter(argv)
    for a in it:
        if a == "--max-files":
            max_files = int(next(it))
        elif a == "--scan-rows":
            scan_rows = int(next(it))
        else:
            paths.append(a)
    if not paths:
        print(__doc__)
        return 2
    result = {"probed_at": dt.datetime.now().isoformat(sep=" ", timespec="seconds"), "items": []}
    probed = 0
    for p in paths:
        if os.path.isdir(p):
            groups = walk(p, max_files)
            for (pattern, ext), files in sorted(groups.items()):
                if len(files) > 5:
                    parts = sorted({m for f in files for m in re.findall(r"(\w+=[^/]+)", os.path.relpath(f, p))})
                    entry = {"file_group": os.path.join(p, pattern, "*" + ext), "file_count": len(files),
                             "bytes_total": sum(os.path.getsize(f) for f in files),
                             "partition_values_first_last": [parts[0], parts[-1]] if parts else [],
                             "sampled_files": []}
                    for f in (files[0], files[-1]):
                        if probed < max_files:
                            entry["sampled_files"].append(probe_file(f, scan_rows))
                            probed += 1
                    result["items"].append(entry)
                else:
                    for f in files:
                        if probed >= max_files:
                            result.setdefault("skipped", []).append(f)
                            continue
                        result["items"].append(probe_file(f, scan_rows))
                        probed += 1
        elif os.path.isfile(p):
            result["items"].append(probe_file(p, scan_rows))
            probed += 1
        else:
            result["items"].append({"path": p, "error": "not found"})
    print(json.dumps(compact(result), indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
