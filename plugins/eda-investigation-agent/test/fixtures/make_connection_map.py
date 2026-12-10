#!/usr/bin/env python3
"""Write a connection map for data/grocery_delivery.db, standing in for a Data Connector Agent run.

    python3 make_connection_map.py RUN_DIR FORMULATION_JSON

RUN_DIR must hold data/grocery_delivery.db. The map follows the Data Connector Agent's schema
(plugins/data-connector-agent/agents/data-connector.md) and is written to
RUN_DIR/connections/<formulation file name>. Every fact in it is metadata read from the database
itself (tables, columns, row counts, first and last dates), plus what a client would plausibly have
said about meaning and permissions. It contains nothing about what happened in the business: that
is for the EDA agent to find.
"""
import datetime as dt
import json
import os
import re
import sqlite3
import sys

run, formulation = sys.argv[1], sys.argv[2]
DB_REL = "data/grocery_delivery.db"
con = sqlite3.connect(f"file:{os.path.join(run, DB_REL)}?mode=ro", uri=True)
F = json.load(open(formulation))
name = os.path.basename(formulation)

SENSITIVE = {"customers": ["full_name", "email", "phone", "postcode"], "drivers": ["full_name", "phone"],
             "orders": ["delivery_postcode"]}
GPS = "driver_gps_pings"
TIME = re.compile(r"(_at|_on|_date|_start|_end)$")


def objects():
    out = []
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        cols = {c[1]: c[2].lower() for c in con.execute(f"PRAGMA table_info({t})")}
        o = {"object": t, "object_type": "table", "columns": cols}
        if t == GPS:
            o.update({"row_count": None, "row_count_basis": "not_measured", "time_columns": [], "partitioning": "",
                      "possibly_sensitive_columns": list(cols), "notes": "Use not approved by the client: existence and schema recorded only. Not counted or sampled."})
            out.append(o)
            continue
        o["row_count"] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        o["row_count_basis"] = "exact"
        tc = []
        for c in cols:
            if TIME.search(c) or c in ("weather_date", "holiday_date"):
                lo, hi = con.execute(f"SELECT MIN({c}), MAX({c}) FROM {t}").fetchone()
                if lo and re.match(r"\d{4}-\d{2}-\d{2}", str(lo)):
                    tc.append({"column": c, "min": lo, "max": hi})
        o["time_columns"] = tc
        o["partitioning"] = ""
        o["possibly_sensitive_columns"] = SENSITIVE.get(t, [])
        o["notes"] = ""
        out.append(o)
    return out


OBJ = objects()
cols_of = {o["object"]: list(o["columns"]) for o in OBJ}

# Requirement wording -> where it lives. Matched in order; the first rule that fits wins.
RULES = [
    (r"gps", "access_pending", [(GPS, ["driver_id", "recorded_at", "latitude", "longitude", "speed_kph"])],
     "Table exists; the client has not approved its use.", "Use not approved; not analysed."),
    (r"order event|event log|order event/stage|^order event$", "found", [("order_events", ["order_id", "event_type", "event_at", "source_system"])],
     "order_events: one row per status event with its time and source system.", ""),
    (r"order attributes", "found", [("orders", ["item_count", "basket_value_gbp", "store_id", "zone_id", "distance_km"])],
     "orders holds item count, basket value, store, zone and distance.", "Delivery address is held only as a postcode, which is personal data."),
    (r"dispatch|assignment", "found", [("dispatch_assignments", cols_of["dispatch_assignments"])], "dispatch_assignments: driver, assigned, picked-up and completed times per order.", ""),
    (r"roster|shift", "found", [("shifts", cols_of["shifts"]), ("drivers", ["driver_id", "employment_type", "partner_company", "home_zone_id", "started_on", "left_on"])],
     "shifts (rostered shifts and status) and drivers (employment type, partner company, start and leave dates).", ""),
    (r"cancel", "found", [("cancellations", cols_of["cancellations"])], "cancellations: who cancelled, when and the reason.", ""),
    (r"weather|calendar|holiday|external context", "found", [("weather_daily", cols_of["weather_daily"]), ("holidays", cols_of["holidays"])],
     "weather_daily (one row per day) and holidays.", ""),
    (r"complaint", "found", [("complaints", cols_of["complaints"])], "complaints: created time, channel, category, and an order ID where linked.", "Some complaints have no order ID."),
    (r"business change", "found", [("business_changes", cols_of["business_changes"])], "business_changes: dated log kept by operations.", ""),
    (r"^order$", "found", [("orders", ["order_id", "order_type", "placed_at", "status"])], "orders: one row per order.", ""),
    (r"site|store", "found", [("stores", cols_of["stores"]), ("orders", ["store_id"])], "stores, and store_id on orders.", ""),
    (r"zone", "found", [("zones", cols_of["zones"]), ("orders", ["zone_id"])], "zones, and zone_id on orders.", ""),
    (r"^driver", "found", [("drivers", ["driver_id", "employment_type", "partner_company", "home_zone_id", "started_on", "left_on"]), ("shifts", ["driver_id", "shift_start", "shift_end", "status"])],
     "drivers and shifts give driver availability.", "Driver names and phone numbers are personal data."),
    (r"snapshot|landmark", "partially_found", [("order_events", ["order_id", "event_type", "event_at"])],
     "No snapshot table; snapshots can be rebuilt from order_events.", "Must be constructed."),
    (r"day / hour", "found", [("orders", ["placed_at"])], "Aggregates can be built from orders.placed_at.", ""),
    (r"y = 1\[t >= 45\]|y60|t = t_delivered|r = t_delivered|from placed and delivered", "found",
     [("order_events", ["order_id", "event_type", "event_at"])], "Placed and delivered events are in order_events.", ""),
    (r"cancellation as a competing", "found", [("cancellations", ["order_id", "cancelled_at"]), ("orders", ["status"])], "cancellations and orders.status.", ""),
    (r"none \(descriptive", "found", [], "No label needed.", ""),
    (r"history|annual cycle|recent weeks|baseline|prior-year|severe-delay", "partially_found",
     [("orders", ["placed_at"])], "", ""),
]


def coverage():
    reqs, order = {}, []
    kinds = {"expected_data_sources": "data_source", "required_entities": "entity",
             "potential_labels": "label", "historical_coverage_requirements": "historical_coverage"}
    same = []
    for r in F.get("conceptual_data_requirements", []):
        ml = r["ml_problem_id"]
        for key, kind in kinds.items():
            for text in r.get(key, []):
                m = re.match(r"^\s*same as (ML\d+)", text, re.I)
                if m:
                    same.append((ml, m.group(1).upper(), kind))
                    continue
                k = (kind, text.strip().lower())
                if k not in reqs:
                    reqs[k] = {"kind": kind, "requirement": text, "ml_problem_ids": [ml]}
                    order.append(k)
                elif ml not in reqs[k]["ml_problem_ids"]:
                    reqs[k]["ml_problem_ids"].append(ml)
    for ml, ref, kind in same:
        for k in order:
            if reqs[k]["kind"] == kind and ref in reqs[k]["ml_problem_ids"] and ml not in reqs[k]["ml_problem_ids"]:
                reqs[k]["ml_problem_ids"].append(ml)
    span = con.execute("SELECT MIN(placed_at), MAX(placed_at) FROM orders").fetchone()
    out = []
    for i, k in enumerate(order, 1):
        r = reqs[k]
        low = r["requirement"].lower()
        rule = next((x for x in RULES if re.search(x[0], low)), None)
        status, matches, evidence, gaps = ("not_checked", [], "", "") if rule is None else rule[1:]
        if r["kind"] == "historical_coverage":
            matches = [("orders", ["placed_at"])]
            evidence = f"orders.placed_at runs from {span[0][:10]} to {span[1][:10]}; the client says nothing earlier was migrated."
            status = "partially_found" if "prior-year" in low or "annual cycle" in low else "found"
            gaps = "Only one earlier season is available for the same calendar months." if status == "partially_found" else ""
        out.append({"requirement_id": f"R{i}", "kind": r["kind"], "requirement": r["requirement"],
                    "ml_problem_ids": r["ml_problem_ids"], "also_stated_as": [], "status": status,
                    "matches": [{"source_id": "S1", "object": o, "columns": c} for o, c in matches],
                    "basis": "client_stated_and_observed" if matches else "client_stated", "evidence": evidence, "gaps": gaps})
    return out


VAL = {
    "event": [("order_events", ["order_id", "event_type", "event_at", "source_system"])],
    "placed": [("order_events", ["event_type", "event_at"]), ("orders", ["placed_at"])],
    "changed": [("order_events", ["event_type", "event_at"]), ("business_changes", ["effective_date", "description"])],
    "prevalence": [("order_events", ["event_type", "event_at"]), ("orders", ["zone_id", "store_id", "order_type"])],
    "scheduled": [("orders", ["order_type", "slot_start", "slot_end"])],
    "cancel": [("cancellations", ["order_id", "cancelled_at", "cancelled_by", "reason"])],
    "complaint": [("complaints", ["order_id", "created_at", "channel", "category"])],
    "roster": [("shifts", ["driver_id", "zone_id", "shift_start", "shift_end", "status"]), ("dispatch_assignments", ["order_id", "driver_id", "assigned_at"])],
    "historical": [("orders", ["placed_at"])],
    "live": [("order_events", ["event_at", "source_system"])],
    "gps": [(GPS, [])],
    "recording": [("order_events", ["event_type", "source_system"]), ("business_changes", ["effective_date", "change_type"])],
}


def readiness():
    out = []
    for item in (F.get("downstream_handoff") or {}).get("items_requiring_empirical_validation", []):
        low = item.lower()
        keys = [("gps", r"\bgps\b"), ("recording", r"recording or system changes"), ("live", r"\blive\b"),
                ("historical", r"historical coverage"), ("roster", r"roster|dispatch"), ("complaint", r"complaint"),
                ("cancel", r"cancel"), ("scheduled", r"scheduled"), ("prevalence", r"prevalence"),
                ("changed", r"actually changed"), ("placed", r"'order placed'")]
        key = next((k for k, rx in keys if re.search(rx, low)), "event")
        ready = "blocked" if key == "gps" else "partially_ready" if key == "live" else "ready"
        note = {"gps": "Use not approved by the client.", "live": "Only historical extracts were connected; live freshness cannot be checked from them."}.get(key, "")
        out.append({"item": item, "readiness": ready,
                    "where_to_look": [{"source_id": "S1", "object": o, "columns": c} for o, c in VAL[key]], "note": note})
    return out


today = dt.date.today().isoformat()
M = {
    "agent_metadata": {"agent_name": "Data Connector Agent", "input_source": "Principal Data Scientist Debate Agent",
                       "input_file": f"formulations/{name}", "date": today, "access_mode": "read-only", "data_copied": False,
                       "note": "Test fixture written by plugins/eda-investigation-agent/test/fixtures/make_connection_map.py in place of a Data Connector Agent run."},
    "status": "approved",
    "approval": {"approved": True, "approval_note": "Approved as written."},
    "domain_summary": "Regional grocery delivery business: order-level delivery times, dispatch and complaints.",
    "sources": [{
        "source_id": "S1", "name": "Operations database (SQLite extract)", "kind": "database", "technology": "SQLite",
        "location": DB_REL, "owner": "Ops IT (client-stated)", "access_method": "probe_files.py",
        "credentials": {"env_vars": [], "profiles": [], "mcp_server": None, "secret_values_recorded": False},
        "status": "connected", "status_reason": "", "read_only": "confirmed",
        "read_only_basis": "Opened with SQLite mode=ro; a local extract, so the live systems are untouched.",
        "verified_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "objects": OBJ}],
    "requirement_coverage": coverage(),
    "validation_readiness": readiness(),
    "sensitive_data": [
        {"source_id": "S1", "object": GPS, "columns": cols_of[GPS], "category": "location", "usage_status": "not_approved",
         "handling": "existence recorded only; not connected or sampled"},
        {"source_id": "S1", "object": "customers", "columns": SENSITIVE["customers"], "category": "personal", "usage_status": "approved",
         "handling": "aggregate use only; never report values"},
        {"source_id": "S1", "object": "drivers", "columns": SENSITIVE["drivers"], "category": "personal", "usage_status": "approved",
         "handling": "aggregate use only; never report values"},
        {"source_id": "S1", "object": "orders", "columns": SENSITIVE["orders"], "category": "personal", "usage_status": "approved",
         "handling": "aggregate use only; never report values"}],
    "access_gaps": [{"gap": "Driver GPS use not approved", "blocks": [], "next_action": "Client to confirm whether GPS may be used, and under what conditions.", "owner": "Client operations lead"}],
    "client_statements": [
        "order_events is the order status history written by the order system, the store app and the dispatch system. The 'placed' and 'delivered' events mark the start and end of a delivery.",
        "order_type tells on-demand orders apart from scheduled delivery slots. The 45-minute target applies to on-demand orders.",
        "orders.status is the final status of the order: delivered or cancelled.",
        "business_changes is a dated log of operational changes kept by the operations team.",
        "Nothing before September 2025 was migrated into this database; the extract was taken on 2026-12-08.",
        "Complaints come in through several channels and carry an order ID when the channel records one.",
        "Driver GPS pings exist, but their use for analysis has not been approved.",
    ],
    "assumptions": ["Timestamps are local time."],
    "open_questions": ["Is the 45-minute target measured from 'placed' or from 'accepted'?"],
    "downstream_handoff": {
        "next_agent": "Data Investigation Agent", "ready_sources": ["S1"],
        "blocked_requirements": [c["requirement_id"] for c in coverage() if c["status"] == "access_pending"],
        "not_done_here": ["data quality assessment", "label validation", "exploratory data analysis", "bias and leakage assessment", "feasibility judgement"],
        "notes": "No data was copied, sampled into this file, or analysed. Facts above are metadata only."},
}
os.makedirs(os.path.join(run, "connections"), exist_ok=True)
out = os.path.join(run, "connections", name)
with open(out, "w") as fh:
    json.dump(M, fh, indent=2)
print(f"Wrote {os.path.relpath(out, run)}: {len(OBJ)} objects, {len(M['requirement_coverage'])} requirements, "
      f"{len(M['validation_readiness'])} validation items")
