#!/usr/bin/env python3
"""Merge n8n workflows into 3 consolidated pipelines:
1. FB - Content Pipeline (WF1 + WF2 + WF3 + WF4)
2. TT - TikTok Pipeline (WF_TT0 + WF_TT1 + WF_TT2 + WF_TT3)
3. ZALO - Lunch Bot (WF5 + WF6)
WF0 (Global Error Handler) remains standalone.
"""

import copy
import json
import os
import re
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF0_ID = "Tz4Jrns6v4od9zaF"

MERGES = [
    {
        "name": "FB - Content Pipeline (WF1-WF4)",
        "output": os.path.join(ROOT, "workflows", "merged-fb-content-pipeline.json"),
        "sources": [
            ("FB1", os.path.join(ROOT, "workflows", "wf1-collect-ai-edit-pickleball-v3-ahxUsV52R1bPasfe.json")),
            ("FB2", os.path.join(ROOT, "workflows", "wf2-publish-to-facebook-v3-ZTsmh8y1pyzeVLyB.json")),
            ("FB3", os.path.join(ROOT, "workflows", "wf3-cleanup-analytics-v3-nJhB6W0256yWY88X.json")),
            ("FB4", os.path.join(ROOT, "workflows", "wf4-zalo-approval-bot-v3-p0XYAEuvDCC5SfV9.json")),
        ],
    },
    {
        "name": "TT - TikTok Pipeline (TT0-TT3)",
        "output": os.path.join(ROOT, "workflows", "merged-tt-tiktok-pipeline.json"),
        "sources": [
            ("TT0", os.path.join(ROOT, "workflows", "wf_tt0-tiktok-oauth2-helper-XWtFchSU8qWOfl1e.json")),
            ("TT1", os.path.join(ROOT, "workflows", "wf_tt1-collect-douyin-ai-dub-sub-preview-cBmIJUYREIgAdm04.json")),
            ("TT2", os.path.join(ROOT, "workflows", "wf_tt2-publish-to-tiktok-official-api-v2-uInD8Lm0xMRHby3D.json")),
            ("TT3", os.path.join(ROOT, "workflows", "wf_tt3-cleanup-tiktok-media-drive-9MPnY8Phyln40XhN.json")),
        ],
    },
    {
        "name": "ZALO - Lunch Bot (WF5-WF6)",
        "output": os.path.join(ROOT, "workflows", "merged-zalo-lunch-bot.json"),
        "sources": [
            ("ZL5", os.path.join(ROOT, "workflows", "wf5-zalo-group-daily-reminders-8h30-11h15-17h30-21h-TOtEbk9wbHZFZcH5.json")),
            ("ZL6", os.path.join(ROOT, "workflows", "wf6-zalo-group-interactive-bot-Sg8gMoVhPP0w9XPd.json")),
        ],
    },
]

REF_PATTERN = re.compile(r"""(\$\(\s*(['"])([^'"]+)\2\s*\))|(\$node\[\s*(['"])([^'"]+)\5\s*\])""")


def deterministic_uuid4(seed: str) -> str:
    raw = bytearray(uuid.uuid5(uuid.NAMESPACE_URL, seed).bytes)
    raw[6] = (raw[6] & 0x0F) | 0x40
    raw[8] = (raw[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(raw)))


def rewrite_refs(value, name_map, src_label):
    if isinstance(value, str):
        def _repl(m):
            if m.group(1):
                quote = m.group(2)
                old_name = m.group(3)
                if old_name not in name_map:
                    raise ValueError(f"[{src_label}] Unknown node ref $('{old_name}')")
                return f"$({quote}{name_map[old_name]}{quote})"
            else:
                quote = m.group(5)
                old_name = m.group(6)
                if old_name not in name_map:
                    raise ValueError(f"[{src_label}] Unknown node ref $node[{quote}{old_name}{quote}]")
                return f"$node[{quote}{name_map[old_name]}{quote}]"

        return REF_PATTERN.sub(_repl, value)
    if isinstance(value, list):
        return [rewrite_refs(v, name_map, src_label) for v in value]
    if isinstance(value, dict):
        return {k: rewrite_refs(v, name_map, src_label) for k, v in value.items()}
    return value


def merge_group(spec):
    merged_nodes = []
    merged_connections = {}
    y_cursor = 0
    gap = 260

    for prefix, path in spec["sources"]:
        with open(path, "r", encoding="utf-8") as f:
            wf = json.load(f)

        nodes = copy.deepcopy(wf.get("nodes", []))
        conns = copy.deepcopy(wf.get("connections", {}))
        if not nodes:
            continue

        xs = [n["position"][0] for n in nodes if isinstance(n.get("position"), list) and len(n["position"]) == 2]
        ys = [n["position"][1] for n in nodes if isinstance(n.get("position"), list) and len(n["position"]) == 2]
        min_x = min(xs) if xs else 0
        min_y = min(ys) if ys else 0
        max_y = max(ys) if ys else 0

        dx = -min_x + 200
        dy = y_cursor - min_y

        name_map = {}
        for n in nodes:
            old_name = n["name"]
            new_name = f"{prefix} · {old_name}"
            if new_name in name_map.values():
                raise ValueError(f"Duplicate new node name: {new_name}")
            name_map[old_name] = new_name

        for n in nodes:
            old_name = n["name"]
            n["name"] = name_map[old_name]
            n["id"] = deterministic_uuid4(f"{spec['name']}::{prefix}::{old_name}")
            if isinstance(n.get("position"), list) and len(n["position"]) == 2:
                n["position"] = [n["position"][0] + dx, n["position"][1] + dy]
            if "parameters" in n:
                n["parameters"] = rewrite_refs(n["parameters"], name_map, prefix)
            merged_nodes.append(n)

        for src_name, conn_types in conns.items():
            if src_name not in name_map:
                raise ValueError(f"[{prefix}] Connection source '{src_name}' missing in nodes")
            new_src = name_map[src_name]
            merged_connections[new_src] = {}
            for ctype, outputs in conn_types.items():
                new_outputs = []
                for branch in outputs:
                    new_branch = []
                    for edge in branch:
                        tgt = edge["node"]
                        if tgt not in name_map:
                            raise ValueError(f"[{prefix}] Connection target '{tgt}' missing in nodes")
                        new_edge = copy.deepcopy(edge)
                        new_edge["node"] = name_map[tgt]
                        new_branch.append(new_edge)
                    new_outputs.append(new_branch)
                merged_connections[new_src][ctype] = new_outputs

        y_cursor += (max_y - min_y) + gap

    out_wf = {
        "name": spec["name"],
        "active": False,
        "nodes": merged_nodes,
        "connections": merged_connections,
        "settings": {
            "timezone": "Asia/Ho_Chi_Minh",
            "executionOrder": "v1",
            "errorWorkflow": WF0_ID,
        },
        "pinData": {},
        "tags": [],
    }

    with open(spec["output"], "w", encoding="utf-8", newline="\n") as f:
        json.dump(out_wf, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Generated {os.path.relpath(spec['output'], ROOT)}: {len(merged_nodes)} nodes, {len(merged_connections)} connection sources")


def main():
    for spec in MERGES:
        merge_group(spec)


if __name__ == "__main__":
    main()
