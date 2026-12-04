#!/usr/bin/env python3
import json, sys, time, urllib.request, os
BASE = "https://data-api.binance.vision/api/v3/klines"
START_MS = 1704067200000
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
sym = sys.argv[1]
rows = []
start = START_MS
while True:
    url = f"{BASE}?symbol={sym}&interval=15m&limit=1000&startTime={start}"
    with urllib.request.urlopen(url, timeout=30) as r:
        batch = json.loads(r.read().decode())
    if not batch:
        break
    rows.extend(batch)
    start = batch[-1][0] + 900000
    if len(batch) < 1000:
        break
    time.sleep(0.03)
with open(os.path.join(OUT, f"{sym}.json"), "w") as f:
    json.dump(rows, f)
print(sym, len(rows))
