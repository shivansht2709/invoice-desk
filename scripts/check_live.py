"""Runs every sample through a running app and compares the result with what we expect.

    python scripts/check_live.py http://localhost:8000

WARNING: this resets the demo data before and after.
"""

import json
import sys

import httpx

base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
STATUS = {"approve": "approved", "review": "held", "reject": "rejected"}
# The right outcome for the wrong reason is still a failure.
REASON = {"happy": None, "split-ok": None, "split-over": "po_exceeded", "duplicate": "duplicate",
          "scan": "po_inferred", "bank": "bank_changed"}
failures = 0

with httpx.Client(base_url=base, timeout=300) as client:
    health = client.get("/api/health").raise_for_status().json()
    print(f"AI ready: {health['ai_ready']}   history saved: {health['history_saved']}\n")
    client.post("/api/reset").raise_for_status()

    for sample in client.get("/api/samples").json():
        reply = client.post(f"/api/runs/sample/{sample['id']}").raise_for_status()
        last = json.loads(reply.text.strip().splitlines()[-1])
        if last["type"] != "result":
            print(f"FAIL {sample['title']}: {last.get('message')}")
            failures += 1
            continue
        run = last["run"]
        issues = [issue["code"] for issue in run["data"]["result"]["issues"]]
        expected = [REASON[sample["id"]]] if REASON[sample["id"]] else []
        ok = run["status"] == STATUS[sample["expected"]] and issues == expected
        failures += not ok
        read = next(s for s in run["data"]["stages"] if s["id"] == "extract")
        print(f"{'ok  ' if ok else 'FAIL'} {sample['title']:24} {run['status']:9} {run['headline']}")
        print(f"       {read['summary']} ({read['ms'] / 1000:.1f} s)")
        for check in read["checks"] + run["data"]["result"]["issues"]:
            print(f"       - {check['code']}: {check['detail']}")

    client.post("/api/reset").raise_for_status()

print(f"\n{'All samples behaved as expected.' if not failures else f'{failures} sample(s) did not.'}")
sys.exit(bool(failures))
