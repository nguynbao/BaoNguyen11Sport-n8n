#!/usr/bin/env python3
"""Đổi giờ mở cửa 08:00 -> 08:30 (footer + prompt) trong file nguồn và workflow live.

  python scripts/fix-opening-hours.py          # chỉ file
  python scripts/fix-opening-hours.py --deploy # file + n8n live (FB pipeline)
"""
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAT = re.compile(r"08:00(?= (?:–|\\+u2013) 21:00)")
FILES = [
    "workflows/wf1-collect-ai-edit-pickleball-v3-ahxUsV52R1bPasfe.json",
    "workflows/merged-fb-content-pipeline.json",
    "scripts/deploy-workflows.py",
]


def fix_text(t):
    return PAT.sub("08:30", t)


def fix_obj(o):
    if isinstance(o, str):
        return fix_text(o)
    if isinstance(o, list):
        return [fix_obj(x) for x in o]
    if isinstance(o, dict):
        return {k: fix_obj(v) for k, v in o.items()}
    return o


def api(method, path, body=None):
    key = next(l.split("=", 1)[1].strip() for l in open(os.path.join(ROOT, ".env"), encoding="utf-8") if l.startswith("N8N_API_KEY="))
    req = urllib.request.Request("http://localhost:5678" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-N8N-API-KEY": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


for rel in FILES:
    p = os.path.join(ROOT, rel)
    with open(p, encoding="utf-8", newline="") as f:
        t = f.read()
    n = fix_text(t)
    if n != t:
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(n)
    print(rel, "changed" if n != t else "unchanged", len(PAT.findall(t)), "match")

if "--deploy" in sys.argv:
    wfs = {w["name"]: w for w in api("GET", "/api/v1/workflows?limit=100")["data"]}
    wid = wfs["FB - Content Pipeline (WF1-WF4)"]["id"]
    live = api("GET", f"/api/v1/workflows/{wid}")
    new = fix_obj({"nodes": live["nodes"]})
    if new["nodes"] != live["nodes"]:
        s = {k: v for k, v in live["settings"].items() if k in ("timezone", "executionOrder", "errorWorkflow", "saveManualExecutions", "saveExecutionProgress", "saveDataErrorExecution", "saveDataSuccessExecution", "executionTimeout")}
        api("PUT", f"/api/v1/workflows/{wid}", {"name": live["name"], "nodes": new["nodes"], "connections": live["connections"], "settings": s})
        print("live FB pipeline updated")
    else:
        print("live FB pipeline unchanged")
