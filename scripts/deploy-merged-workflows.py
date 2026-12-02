#!/usr/bin/env python3
"""Deploy the 3 merged workflows to n8n (inactive by default).
Optionally pass --activate-merged to deactivate legacy workflows and activate the 3 merged ones.
"""

import json
import os
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, ".env")

if os.path.exists(ENV_PATH):
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if v:
                os.environ[k] = v

N8N_API_URL = os.environ.get("N8N_API_URL", "http://localhost:5678").rstrip("/")
N8N_API_KEY = os.environ.get("N8N_API_KEY", "")

MERGED_FILES = [
    os.path.join(ROOT, "workflows", "merged-fb-content-pipeline.json"),
    os.path.join(ROOT, "workflows", "merged-tt-tiktok-pipeline.json"),
    os.path.join(ROOT, "workflows", "merged-zalo-lunch-bot.json"),
]

LEGACY_IDS = [
    "ahxUsV52R1bPasfe",  # WF1
    "ZTsmh8y1pyzeVLyB",  # WF2
    "nJhB6W0256yWY88X",  # WF3
    "p0XYAEuvDCC5SfV9",  # WF4
    "TOtEbk9wbHZFZcH5",  # WF5
    "BfNqFaJErhQR7iji",  # WF6 (live ID)
    "XWtFchSU8qWOfl1e",  # WF_TT0
    "cBmIJUYREIgAdm04",  # WF_TT1
    "uInD8Lm0xMRHby3D",  # WF_TT2
    "9MPnY8Phyln40XhN",  # WF_TT3
]


def api_request(method, path, body=None):
    url = f"{N8N_API_URL}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "X-N8N-API-KEY": N8N_API_KEY,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code} on {method} {path}: {err_body}") from e


def list_all_workflows():
    res = api_request("GET", "/api/v1/workflows?limit=100")
    return res.get("data", [])


def upsert_workflow(wf_data):
    existing = {w["name"]: w for w in list_all_workflows()}
    payload = {
        "name": wf_data["name"],
        "nodes": wf_data["nodes"],
        "connections": wf_data["connections"],
        "settings": wf_data.get("settings", {"timezone": "Asia/Ho_Chi_Minh", "executionOrder": "v1"}),
    }
    if wf_data["name"] in existing:
        wf_id = existing[wf_data["name"]]["id"]
        res = api_request("PUT", f"/api/v1/workflows/{wf_id}", payload)
        print(f"Updated {wf_data['name']} -> {res['id']} (active={res.get('active')})")
        return res["id"]
    else:
        res = api_request("POST", "/api/v1/workflows", payload)
        print(f"Created {wf_data['name']} -> {res['id']} (active={res.get('active')})")
        return res["id"]


def main():
    activate_merged = "--activate-merged" in sys.argv
    merged_ids = []
    for path in MERGED_FILES:
        with open(path, "r", encoding="utf-8") as f:
            wf_data = json.load(f)
        merged_ids.append(upsert_workflow(wf_data))

    if activate_merged:
        for wid in LEGACY_IDS:
            try:
                api_request("POST", f"/api/v1/workflows/{wid}/deactivate")
                print(f"Deactivated legacy {wid}")
            except Exception as e:
                print(f"Warn deactivating {wid}: {e}")
        for wid in merged_ids:
            api_request("POST", f"/api/v1/workflows/{wid}/activate")
            print(f"Activated merged {wid}")


if __name__ == "__main__":
    main()
