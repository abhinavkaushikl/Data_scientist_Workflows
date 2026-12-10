#!/usr/bin/env python3
"""Generate a small, fake grocery-delivery dataset for testing the Data Connector Agent.

Usage: python3 make_grocery_fixtures.py OUT_DIR

Writes, deterministically (fixed seed):
  OUT_DIR/data/orders.csv          one row per order (Sep 2025 - Dec 2026)
  OUT_DIR/data/order_events.csv    append-only order status events with timestamps
  OUT_DIR/data/ops.db              SQLite: drivers, shifts, dispatch_assignments
All people, phone numbers and postcodes are invented. Phone numbers use the UK range
reserved for drama (07700 900xxx).
"""
import csv
import datetime as dt
import os
import random
import sqlite3
import sys

START = dt.datetime(2025, 9, 1, 8, 0)
END = dt.datetime(2026, 12, 7, 22, 0)
ZONES = ["north", "south", "east", "west", "central"]
SITES = ["S1", "S2", "S3", "S4"]
FIRST = ["Asha", "Ben", "Chen", "Dara", "Elif", "Femi", "Gus", "Hana", "Ivan", "Jo", "Kofi", "Lena", "Mo", "Nia"]
LAST = ["Patel", "Okafor", "Smith", "Nowak", "Silva", "Khan", "Murphy", "Ito", "Brown", "Haddad"]


def main(out):
    rnd = random.Random(20261209)
    data = os.path.join(out, "data")
    os.makedirs(data, exist_ok=True)
    orders, events, assigns = [], [], []
    drivers = [(f"D{i:03d}", f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", f"07700 900{rnd.randint(100, 999)}", rnd.choice(ZONES))
               for i in range(1, 41)]
    span = (END - START).total_seconds()
    for n in range(1, 3001):
        placed = START + dt.timedelta(seconds=rnd.random() * span)
        placed = placed.replace(hour=rnd.randint(8, 21), second=0, microsecond=0)
        zone = rnd.choice(ZONES)
        slow = 14 if (placed >= dt.datetime(2026, 10, 1) and zone == "north") else 0
        typ = "scheduled" if rnd.random() < 0.1 else "on_demand"
        oid = f"O{n:05d}"
        cancelled = rnd.random() < 0.04
        t_pick = placed + dt.timedelta(minutes=rnd.randint(2, 9))
        t_pack = t_pick + dt.timedelta(minutes=rnd.randint(5, 14))
        t_disp = t_pack + dt.timedelta(minutes=rnd.randint(1, 12) + slow // 2)
        t_del = t_disp + dt.timedelta(minutes=rnd.randint(8, 26) + slow)
        ev = [("placed", placed), ("picking_started", t_pick), ("packed", t_pack)]
        if cancelled:
            t_can = t_pack + dt.timedelta(minutes=rnd.randint(1, 20))
            ev.append(("cancelled", t_can))
            delivered, cancelled_at = "", t_can.isoformat(sep=" ")
        else:
            ev += [("dispatched", t_disp), ("delivered", t_del)]
            delivered, cancelled_at = t_del.isoformat(sep=" "), ""
            d = rnd.choice(drivers)[0]
            assigns.append((oid, d, (t_pack + dt.timedelta(minutes=1)).isoformat(sep=" ")))
        orders.append([oid, f"C{rnd.randint(1, 900):04d}", placed.isoformat(sep=" "), delivered, cancelled_at, typ, zone,
                       rnd.choice(SITES), rnd.randint(1, 40), round(rnd.uniform(8, 160), 2),
                       f"ZZ{rnd.randint(1, 9)} {rnd.randint(1, 9)}{rnd.choice('ABDEFGHJ')}{rnd.choice('LNPQRSTU')}"])
        events += [[oid, e, t.isoformat(sep=" ")] for e, t in ev]
    with open(os.path.join(data, "orders.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "customer_id", "placed_at", "delivered_at", "cancelled_at", "order_type", "zone",
                    "site_id", "item_count", "basket_value_gbp", "delivery_postcode"])
        w.writerows(sorted(orders, key=lambda r: r[2]))
    with open(os.path.join(data, "order_events.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "event", "event_ts"])
        w.writerows(sorted(events, key=lambda r: r[2]))
    db = os.path.join(data, "ops.db")
    if os.path.exists(db):
        os.remove(db)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE drivers (driver_id TEXT PRIMARY KEY, driver_name TEXT, phone TEXT, home_zone TEXT)")
    con.execute("CREATE TABLE shifts (shift_id TEXT PRIMARY KEY, driver_id TEXT, zone TEXT, shift_start TIMESTAMP, shift_end TIMESTAMP)")
    con.execute("CREATE TABLE dispatch_assignments (order_id TEXT, driver_id TEXT, assigned_at TIMESTAMP)")
    con.executemany("INSERT INTO drivers VALUES (?,?,?,?)", drivers)
    shifts, day, k = [], dt.datetime(2026, 3, 1), 0
    while day < END:
        for d in rnd.sample(drivers, 12):
            k += 1
            s = day.replace(hour=rnd.choice([8, 12, 16]))
            shifts.append((f"SH{k:06d}", d[0], d[3], s.isoformat(sep=" "), (s + dt.timedelta(hours=6)).isoformat(sep=" ")))
        day += dt.timedelta(days=1)
    con.executemany("INSERT INTO shifts VALUES (?,?,?,?,?)", shifts)
    con.executemany("INSERT INTO dispatch_assignments VALUES (?,?,?)", [a for a in assigns if a[2] >= "2026-03-01"])
    con.commit()
    con.close()
    print(f"wrote {len(orders)} orders, {len(events)} events, {len(shifts)} shifts to {data}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
