#!/usr/bin/env python3
"""Read-only probe of a REST API endpoint: status, headers and response structure.

Usage:
  python3 probe_api.py URL [--auth-env VAR] [--auth-scheme Bearer|Basic|Token|none]
                           [--auth-header Authorization] [--param key=value ...]
                           [--header-env Name=VAR ...] [--timeout 20]

Examples:
  python3 probe_api.py https://api.example.com/v1/tickets --auth-env ZENDESK_TOKEN --param per_page=1
  python3 probe_api.py https://api.example.com/v1/orders --auth-env API_KEY --auth-header X-API-Key --auth-scheme none

Only GET is ever sent. Secrets are read from environment variables named on the command
line and are never printed. The output shows the HTTP status, content type, pagination
and rate-limit headers, and the *structure* of the body (keys and value types; arrays as
their length and element structure). Values are not printed, except counts and paging
fields such as total, count, page and has_more.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

PAGING_KEYS = re.compile(r"^(total|total_count|count|page|pages|page_size|per_page|limit|offset|has_more|next_page|next|cursor|after_cursor|before_cursor)$", re.I)
KEEP_HEADERS = re.compile(r"^(content-type|link|x-total-count|x-ratelimit-.*|ratelimit-.*|retry-after|x-request-id|x-pagination-.*)$", re.I)


def structure(v, depth=0):
    if isinstance(v, dict):
        if depth >= 4:
            return "object"
        out = {}
        for k, x in list(v.items())[:100]:
            if PAGING_KEYS.match(str(k)) and isinstance(x, (int, float, bool)):
                out[k] = x
            elif PAGING_KEYS.match(str(k)) and isinstance(x, str):
                out[k] = redact_url(x) if x.startswith("http") else "text"
            else:
                out[k] = structure(x, depth + 1)
        return out
    if isinstance(v, list):
        return {"array_length": len(v), "element": structure(v[0], depth + 1) if v else None}
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if v is None:
        return "null"
    s = str(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}([T ][\d:.]+(Z|[+-]\d{2}:?\d{2})?)?", s):
        return "datetime"
    return "text"


def redact_url(u):
    p = urllib.parse.urlsplit(u)
    q = [(k, "***" if re.search(r"token|key|secret|sig|password|auth", k, re.I) else v)
         for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)]
    return urllib.parse.urlunsplit((p.scheme, p.netloc.split("@")[-1], p.path, urllib.parse.urlencode(q), ""))


def main(argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    url, opts, params, header_envs = argv[0], {}, [], []
    it = iter(argv[1:])
    for a in it:
        if a == "--param":
            params.append(next(it))
        elif a == "--header-env":
            header_envs.append(next(it))
        elif a.startswith("--"):
            opts[a[2:]] = next(it)
    if "@" in urllib.parse.urlsplit(url).netloc:
        print(json.dumps({"error": "credentials inside the URL are not allowed; use --auth-env"}))
        return 2
    if params:
        sep = "&" if urllib.parse.urlsplit(url).query else "?"
        url += sep + urllib.parse.urlencode([tuple(p.split("=", 1)) for p in params])
    headers = {"Accept": "application/json", "User-Agent": "data-connector-probe/0.1"}
    if opts.get("auth-env"):
        secret = os.environ.get(opts["auth-env"])
        if not secret:
            print(json.dumps({"error": f"environment variable {opts['auth-env']} is not set"}))
            return 2
        scheme = opts.get("auth-scheme", "Bearer")
        headers[opts.get("auth-header", "Authorization")] = secret if scheme.lower() == "none" else f"{scheme} {secret}"
    for he in header_envs:
        name, var = he.split("=", 1)
        if not os.environ.get(var):
            print(json.dumps({"error": f"environment variable {var} is not set"}))
            return 2
        headers[name] = os.environ[var]
    req = urllib.request.Request(url, headers=headers, method="GET")
    out = {"request": {"method": "GET", "url": redact_url(url),
                       "auth": f"{opts.get('auth-header', 'Authorization')} from ${opts['auth-env']}" if opts.get("auth-env") else "none"}}
    try:
        with urllib.request.urlopen(req, timeout=float(opts.get("timeout", 20))) as r:
            status, hdrs, body = r.status, dict(r.headers), r.read(5_000_000)
    except urllib.error.HTTPError as e:
        status, hdrs, body = e.code, dict(e.headers or {}), e.read(20000)
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"[:300]
        print(json.dumps(out, indent=1))
        return 1
    out["status"] = status
    out["headers"] = {k: (redact_url(v) if k.lower() == "link" else v) for k, v in hdrs.items() if KEEP_HEADERS.match(k)}
    ctype = hdrs.get("Content-Type", hdrs.get("content-type", ""))
    if "json" in ctype or body[:1] in (b"{", b"["):
        try:
            out["body_structure"] = structure(json.loads(body.decode("utf-8", "replace")))
        except ValueError:
            out["body_structure"] = "unparseable JSON"
    elif "csv" in ctype or "text/plain" in ctype:
        first = body.decode("utf-8", "replace").splitlines()[:1]
        out["body_structure"] = {"csv_header": first[0][:2000] if first else ""}
    else:
        out["body_structure"] = f"{len(body)} bytes of {ctype or 'unknown content'}"
    if status in (401, 403):
        out["note"] = "access denied: credentials missing, wrong or without read permission"
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
