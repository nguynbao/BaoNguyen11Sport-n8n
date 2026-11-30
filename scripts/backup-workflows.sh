#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
OUT_DIR="$ROOT_DIR/workflows"

if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

: "${N8N_API_URL:=http://localhost:5678}"
if [[ -z "${N8N_API_KEY:-}" ]]; then
  echo "Error: N8N_API_KEY is not set in .env or environment." >&2
  exit 1
fi

mkdir -p "$OUT_DIR"

RESPONSE="$(curl -fsS -H "X-N8N-API-KEY: $N8N_API_KEY" "$N8N_API_URL/api/v1/workflows")"

python3 -c '
import json, os, re, sys

out_dir = sys.argv[1]
payload = json.load(sys.stdin)
workflows = payload.get("data", [])

for wf in workflows:
    wf_id = wf.get("id", "unknown")
    name = wf.get("name", "workflow")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower() or "workflow"
    clean = {
        "id": wf_id,
        "name": name,
        "active": wf.get("active", False),
        "nodes": wf.get("nodes", []),
        "connections": wf.get("connections", {}),
        "settings": wf.get("settings", {}),
        "staticData": wf.get("staticData"),
        "tags": wf.get("tags", []),
    }
    path = os.path.join(out_dir, f"{slug}-{wf_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    print(f"Exported: {path}")

print(f"Total exported: {len(workflows)} workflow(s)")
' "$OUT_DIR" <<< "$RESPONSE"
