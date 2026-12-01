#!/usr/bin/env python3
"""Build, validate, and deploy TikTok (Douyin -> VI/EN Dub & Sub -> Google Drive -> TikTok API) workflows."""

import importlib.util
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
WORKFLOWS_DIR = os.path.join(ROOT_DIR, "workflows")

_spec = importlib.util.spec_from_file_location("deploy_workflows", os.path.join(SCRIPT_DIR, "deploy-workflows.py"))
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

GSHEETS_CRED = base.GSHEETS_CRED
GDRIVE_CRED = {
    "googleDriveOAuth2Api": {
        "id": "viSRDyKMHsIvi1ZW",
        "name": "Google Drive account",
    }
}
api_request = base.api_request
gsheets_doc = base.gsheets_doc
gsheets_sheet = base.gsheets_sheet
gsheets_columns = base.gsheets_columns
zalo_send_node = base.zalo_send_node


def _gdrive_upload_node(node_id, name, position, file_name_expr):
    return {
        "id": node_id,
        "name": name,
        "type": "n8n-nodes-base.googleDrive",
        "typeVersion": 3,
        "position": position,
        "retryOnFail": True,
        "maxTries": 3,
        "waitBetweenTries": 3000,
        "credentials": GDRIVE_CRED,
        "parameters": {
            "authentication": "oAuth2",
            "resource": "file",
            "operation": "upload",
            "inputDataFieldName": "data",
            "name": file_name_expr,
            "driveId": {"__rl": True, "mode": "list", "value": "My Drive"},
            "folderId": {
                "__rl": True,
                "mode": "id",
                "value": "={{ $env.GDRIVE_PREVIEW_FOLDER_ID || 'root' }}",
            },
            "options": {},
        },
    }


def _gdrive_share_node(node_id, name, position):
    return {
        "id": node_id,
        "name": name,
        "type": "n8n-nodes-base.googleDrive",
        "typeVersion": 3,
        "position": position,
        "retryOnFail": True,
        "maxTries": 2,
        "waitBetweenTries": 2000,
        "credentials": GDRIVE_CRED,
        "parameters": {
            "authentication": "oAuth2",
            "resource": "file",
            "operation": "share",
            "fileId": {"__rl": True, "mode": "id", "value": "={{ $json.id }}"},
            "permissionsUi": {
                "permissionsValues": {
                    "role": "reader",
                    "type": "anyone",
                }
            },
            "options": {},
        },
    }


def _tiktok_channel_nodes(lang_tag, pos_x_start, pos_y, file_field, caption_field):
    """Build the TikTok Content Posting API v2 sequence for one channel (VN or EN) using refreshed Bearer tokens."""
    prefix = f"tt2-{lang_tag.lower()}"
    token_field = "vn_access_token" if lang_tag == "VN" else "en_access_token"
    read_name = f"Read {lang_tag} Video"
    meta_name = f"Prepare {lang_tag} Upload Meta"
    init_name = f"TikTok {lang_tag}: Init Upload"
    attach_name = f"Attach {lang_tag} Binary"
    put_name = f"TikTok {lang_tag}: PUT Binary"
    wait_name = f"Wait 10s ({lang_tag})"
    status_name = f"TikTok {lang_tag}: Check Status"

    nodes = [
        {
            "id": f"{prefix}-read",
            "name": read_name,
            "type": "n8n-nodes-base.readWriteFile",
            "typeVersion": 1.1,
            "position": [pos_x_start, pos_y],
            "parameters": {
                "operation": "read",
                "fileSelector": f"={{{{ $('Select Top 1 Approved Video').first().json.{file_field} }}}}",
                "options": {},
            },
        },
        {
            "id": f"{prefix}-meta",
            "name": meta_name,
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [pos_x_start + 220, pos_y],
            "parameters": {
                "jsCode": f"""const row = $('Select Top 1 Approved Video').first().json;
const buf = await this.helpers.getBinaryDataBuffer(0, 'data');
const videoSize = buf.length;
const mode = String($env.TIKTOK_PUBLISH_MODE || 'DIRECT').toUpperCase();
const privacy = String($env.TIKTOK_PRIVACY_LEVEL || 'SELF_ONLY').toUpperCase();
const caption = String(row.{caption_field} || row.title_{'vi' if lang_tag == 'VN' else 'en'} || '11Sport Pickleball #pickleball').slice(0, 2200);

const isInbox = mode === 'INBOX';
const initUrl = isInbox
  ? 'https://open.tiktokapis.com/v2/post/publish/inbox/video/init/'
  : 'https://open.tiktokapis.com/v2/post/publish/video/init/';

const sourceInfo = {{
  source: 'FILE_UPLOAD',
  video_size: videoSize,
  chunk_size: videoSize,
  total_chunk_count: 1,
}};

const initBody = isInbox
  ? {{ source_info: sourceInfo }}
  : {{
      post_info: {{
        title: caption,
        privacy_level: privacy,
        disable_duet: false,
        disable_comment: false,
        disable_stitch: false,
        video_cover_timestamp_ms: 1000,
      }},
      source_info: sourceInfo,
    }};

return [{{
  json: {{
    lang: '{lang_tag}',
    video_size: videoSize,
    content_range: `bytes 0-${{videoSize - 1}}/${{videoSize}}`,
    init_url: initUrl,
    init_body: initBody,
    mode,
  }},
  binary: $input.first().binary,
}}];"""
            },
        },
        {
            "id": f"{prefix}-init",
            "name": init_name,
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.5,
            "position": [pos_x_start + 440, pos_y],
            "retryOnFail": True,
            "maxTries": 3,
            "waitBetweenTries": 4000,
            "onError": "continueErrorOutput",
            "notes": "Why HTTP: Official TikTok Content Posting API v2 with auto-refreshed Bearer token.",
            "parameters": {
                "method": "POST",
                "url": "={{ $json.init_url }}",
                "authentication": "none",
                "sendHeaders": True,
                "headerParameters": {
                    "parameters": [
                        {
                            "name": "Authorization",
                            "value": f"={{{{ 'Bearer ' + $('Build Refreshed Token File').first().json.{token_field} }}}}",
                        }
                    ]
                },
                "sendBody": True,
                "contentType": "json",
                "specifyBody": "json",
                "jsonBody": "={{ JSON.stringify($json.init_body) }}",
                "options": {"timeout": 30000},
            },
        },
        {
            "id": f"{prefix}-attach",
            "name": attach_name,
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [pos_x_start + 660, pos_y],
            "parameters": {
                "jsCode": f"""const initResp = $input.first().json || {{}};
const errCode = initResp.error?.code;
if (errCode && errCode !== 'ok') {{
  throw new Error(`TikTok {lang_tag} init failed (${{errCode}}): ${{initResp.error?.message || JSON.stringify(initResp)}}`);
}}
const uploadUrl = initResp.data?.upload_url;
const publishId = initResp.data?.publish_id;
if (!uploadUrl || !publishId) {{
  throw new Error('TikTok {lang_tag} init missing upload_url/publish_id: ' + JSON.stringify(initResp));
}}
const metaItem = $('{meta_name}').first();
return [{{
  json: {{
    lang: '{lang_tag}',
    publish_id: publishId,
    upload_url: uploadUrl,
    content_range: metaItem.json.content_range,
  }},
  binary: metaItem.binary,
}}];"""
            },
        },
        {
            "id": f"{prefix}-put",
            "name": put_name,
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.5,
            "position": [pos_x_start + 880, pos_y],
            "retryOnFail": True,
            "maxTries": 3,
            "waitBetweenTries": 5000,
            "onError": "continueErrorOutput",
            "notes": "Why HTTP: Direct PUT binary transfer to TikTok open-upload URL returned by /video/init/.",
            "parameters": {
                "method": "PUT",
                "url": "={{ $json.upload_url }}",
                "authentication": "none",
                "sendHeaders": True,
                "headerParameters": {
                    "parameters": [
                        {"name": "Content-Type", "value": "video/mp4"},
                        {"name": "Content-Range", "value": "={{ $json.content_range }}"},
                    ]
                },
                "sendBody": True,
                "contentType": "binaryData",
                "inputDataFieldName": "data",
                "options": {"timeout": 120000},
            },
        },
        {
            "id": f"{prefix}-wait",
            "name": wait_name,
            "type": "n8n-nodes-base.wait",
            "typeVersion": 1.1,
            "position": [pos_x_start + 1100, pos_y],
            "parameters": {
                "resume": "timeInterval",
                "amount": 10,
                "unit": "seconds",
            },
        },
        {
            "id": f"{prefix}-status",
            "name": status_name,
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.5,
            "position": [pos_x_start + 1320, pos_y],
            "retryOnFail": True,
            "maxTries": 2,
            "waitBetweenTries": 3000,
            "notes": "Why HTTP: Poll TikTok Content Posting API v2 publish status.",
            "parameters": {
                "method": "POST",
                "url": "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
                "authentication": "none",
                "sendHeaders": True,
                "headerParameters": {
                    "parameters": [
                        {
                            "name": "Authorization",
                            "value": f"={{{{ 'Bearer ' + $('Build Refreshed Token File').first().json.{token_field} }}}}",
                        }
                    ]
                },
                "sendBody": True,
                "contentType": "json",
                "specifyBody": "json",
                "jsonBody": f"={{{{ JSON.stringify({{ publish_id: $('{attach_name}').first().json.publish_id }}) }}}}",
                "options": {"timeout": 20000},
            },
        },
    ]

    names = {
        "read": read_name,
        "meta": meta_name,
        "init": init_name,
        "attach": attach_name,
        "put": put_name,
        "wait": wait_name,
        "status": status_name,
    }
    return nodes, names


def build_wf_tt0():
    return {
        "name": "WF_TT0 - TikTok OAuth2 Helper",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "tt0-sticky",
                "name": "Ghi chú WF_TT0",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [140, 20],
                "parameters": {
                    "content": "### WF_TT0 — Đăng nhập TikTok OAuth2 (gửi client_key chuẩn TikTok) cho 2 kênh VN & EN\n• Link kênh VN: `<HTTPS_URL>/webhook/tiktok-oauth-start?channel=vn`\n• Link kênh EN: `<HTTPS_URL>/webhook/tiktok-oauth-start?channel=en`\n• Lưu token tại `/data/media_tmp/tiktok_tokens.json`.",
                    "height": 140,
                    "width": 720,
                    "color": 5,
                },
            },
            {
                "id": "tt0-wh-start",
                "name": "Webhook Start TikTok Auth",
                "type": "n8n-nodes-base.webhook",
                "typeVersion": 2.2,
                "position": [160, 240],
                "webhookId": "tiktok-oauth-start-11sport",
                "parameters": {
                    "httpMethod": "GET",
                    "path": "tiktok-oauth-start",
                    "authentication": "none",
                    "responseMode": "responseNode",
                    "options": {},
                },
            },
            {
                "id": "tt0-build-auth",
                "name": "Build TikTok Authorize URL",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [400, 240],
                "parameters": {
                    "jsCode": """const q = $input.first().json.query || {};
const ch = String(q.channel || 'vn').toLowerCase() === 'en' ? 'en' : 'vn';
const clientKey = String($env.TIKTOK_CLIENT_KEY || '').trim();
const redirectUri = String($env.TIKTOK_REDIRECT_URI || '').trim();
if (!clientKey || !redirectUri) {
  throw new Error('Missing TIKTOK_CLIENT_KEY or TIKTOK_REDIRECT_URI in .env');
}
const authUrl = 'https://www.tiktok.com/v2/auth/authorize/'
  + `?client_key=${encodeURIComponent(clientKey)}`
  + '&response_type=code'
  + '&scope=user.info.basic,video.publish,video.upload'
  + `&redirect_uri=${encodeURIComponent(redirectUri)}`
  + `&state=${ch}`;
return [{ json: { channel: ch, auth_url: authUrl } }];"""
                },
            },
            {
                "id": "tt0-resp-redir",
                "name": "Redirect To TikTok Login",
                "type": "n8n-nodes-base.respondToWebhook",
                "typeVersion": 1.5,
                "position": [640, 240],
                "parameters": {
                    "respondWith": "redirect",
                    "redirectURL": "={{ $json.auth_url }}",
                    "options": {},
                },
            },
            {
                "id": "tt0-wh-cb",
                "name": "Webhook TikTok Callback",
                "type": "n8n-nodes-base.webhook",
                "typeVersion": 2.2,
                "position": [160, 480],
                "webhookId": "tiktok-oauth-callback-11sport",
                "parameters": {
                    "httpMethod": "GET",
                    "path": "tiktok-oauth-callback",
                    "authentication": "none",
                    "responseMode": "responseNode",
                    "options": {},
                },
            },
            {
                "id": "tt0-exchange",
                "name": "Exchange Code For Token",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.5,
                "position": [400, 480],
                "onError": "continueErrorOutput",
                "notes": "Why HTTP: TikTok /v2/oauth/token/ requires client_key instead of client_id.",
                "parameters": {
                    "method": "POST",
                    "url": "https://open.tiktokapis.com/v2/oauth/token/",
                    "authentication": "none",
                    "sendBody": True,
                    "contentType": "form-urlencoded",
                    "specifyBody": "keypair",
                    "bodyParameters": {
                        "parameters": [
                            {"name": "client_key", "value": "={{ $env.TIKTOK_CLIENT_KEY }}"},
                            {"name": "client_secret", "value": "={{ $env.TIKTOK_CLIENT_SECRET }}"},
                            {"name": "code", "value": "={{ $json.query.code }}"},
                            {"name": "grant_type", "value": "authorization_code"},
                            {"name": "redirect_uri", "value": "={{ $env.TIKTOK_REDIRECT_URI }}"},
                        ]
                    },
                    "options": {"timeout": 20000},
                },
            },
            {
                "id": "tt0-read-tok",
                "name": "Read Existing Token File",
                "type": "n8n-nodes-base.readWriteFile",
                "typeVersion": 1.1,
                "position": [640, 420],
                "alwaysOutputData": True,
                "onError": "continueRegularOutput",
                "parameters": {
                    "operation": "read",
                    "fileSelector": "/data/media_tmp/tiktok_tokens.json",
                    "options": {},
                },
            },
            {
                "id": "tt0-merge-tok",
                "name": "Merge & Serialize Tokens",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [880, 420],
                "parameters": {
                    "jsCode": """const cb = $('Webhook TikTok Callback').first().json.query || {};
const tok = $('Exchange Code For Token').first().json || {};
if (!tok.access_token) {
  throw new Error('TikTok OAuth failed: ' + JSON.stringify(tok));
}

let store = {};
try {
  if ($input.first().binary?.data) {
    const buf = await this.helpers.getBinaryDataBuffer(0, 'data');
    store = JSON.parse(buf.toString('utf8'));
  }
} catch (e) {
  store = {};
}

const ch = String(cb.state || 'vn').toLowerCase() === 'en' ? 'en' : 'vn';
store[ch] = {
  channel: ch,
  open_id: tok.open_id || '',
  access_token: tok.access_token,
  refresh_token: tok.refresh_token || '',
  expires_at: new Date(Date.now() + Number(tok.expires_in || 86400) * 1000).toISOString(),
  refresh_expires_at: new Date(Date.now() + Number(tok.refresh_expires_in || 31536000) * 1000).toISOString(),
  scope: tok.scope || '',
  updated_at: new Date().toISOString(),
};

const jsonStr = JSON.stringify(store, null, 2);
const bin = await this.helpers.prepareBinaryData(Buffer.from(jsonStr, 'utf8'), 'tiktok_tokens.json', 'application/json');
const html = `<html><body style="font-family:sans-serif;padding:40px;max-width:600px;margin:auto">`
  + `<h2>✅ Kết nối TikTok kênh <b>${ch.toUpperCase()}</b> thành công!</h2>`
  + `<p><b>open_id:</b> ${store[ch].open_id}</p>`
  + `<p><b>scope:</b> ${store[ch].scope}</p>`
  + `<p>Bạn có thể đóng tab này và quay lại Zalo / n8n.</p></body></html>`;

return [{ json: { channel: ch, open_id: store[ch].open_id, html }, binary: { data: bin } }];"""
                },
            },
            {
                "id": "tt0-write-tok",
                "name": "Save TikTok Token File",
                "type": "n8n-nodes-base.readWriteFile",
                "typeVersion": 1.1,
                "position": [1120, 420],
                "parameters": {
                    "operation": "write",
                    "fileName": "/data/media_tmp/tiktok_tokens.json",
                    "dataPropertyName": "data",
                    "options": {},
                },
            },
            {
                "id": "tt0-resp-ok",
                "name": "Respond Callback HTML",
                "type": "n8n-nodes-base.respondToWebhook",
                "typeVersion": 1.5,
                "position": [1360, 420],
                "parameters": {
                    "respondWith": "text",
                    "responseBody": "={{ $('Merge & Serialize Tokens').first().json.html }}",
                    "options": {
                        "responseHeaders": {
                            "entries": [{"name": "Content-Type", "value": "text/html; charset=utf-8"}]
                        }
                    },
                },
            },
            zalo_send_node(
                "tt0-zalo-ok",
                "Notify Zalo TikTok Linked",
                [1600, 420],
                "'✅ Đã kết nối thành công TikTok kênh ' + $('Merge & Serialize Tokens').first().json.channel.toUpperCase() + ' (open_id: ' + $('Merge & Serialize Tokens').first().json.open_id + ')'",
            ),
            {
                "id": "tt0-resp-err",
                "name": "Respond Error HTML",
                "type": "n8n-nodes-base.respondToWebhook",
                "typeVersion": 1.5,
                "position": [640, 620],
                "parameters": {
                    "respondWith": "text",
                    "responseBody": "={{ '<h2>❌ Lỗi đăng nhập TikTok</h2><pre>' + JSON.stringify($json, null, 2) + '</pre>' }}",
                    "options": {
                        "responseCode": 400,
                        "responseHeaders": {
                            "entries": [{"name": "Content-Type", "value": "text/html; charset=utf-8"}]
                        }
                    },
                },
            },
        ],
        "connections": {
            "Webhook Start TikTok Auth": {"main": [[{"node": "Build TikTok Authorize URL", "type": "main", "index": 0}]]},
            "Build TikTok Authorize URL": {"main": [[{"node": "Redirect To TikTok Login", "type": "main", "index": 0}]]},
            "Webhook TikTok Callback": {"main": [[{"node": "Exchange Code For Token", "type": "main", "index": 0}]]},
            "Exchange Code For Token": {
                "main": [
                    [{"node": "Read Existing Token File", "type": "main", "index": 0}],
                    [{"node": "Respond Error HTML", "type": "main", "index": 0}],
                ]
            },
            "Read Existing Token File": {"main": [[{"node": "Merge & Serialize Tokens", "type": "main", "index": 0}]]},
            "Merge & Serialize Tokens": {"main": [[{"node": "Save TikTok Token File", "type": "main", "index": 0}]]},
            "Save TikTok Token File": {"main": [[{"node": "Respond Callback HTML", "type": "main", "index": 0}]]},
            "Respond Callback HTML": {"main": [[{"node": "Notify Zalo TikTok Linked", "type": "main", "index": 0}]]},
        },
    }


def build_wf_tt1():
    return {
        "name": "WF_TT1 - Collect Douyin, AI Dub/Sub & Preview",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "tt1-sticky",
                "name": "Ghi chú WF_TT1",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [140, 20],
                "parameters": {
                    "content": "### WF_TT1 — Douyin -> Whisper (RTX 3050) -> Ollama (VI+EN) -> Edge-TTS & Sub -> Google Drive Preview -> Zalo\n1. Lịch chạy: 08:00, 12:30, 17:00, 20:30 VN hoặc nhận link trực tiếp từ Zalo qua Webhook `/webhook/douyin-ingest`.\n2. Chọn Credential **Google Drive OAuth2** ở 4 node Google Drive trước khi Publish.",
                    "height": 150,
                    "width": 760,
                    "color": 5,
                },
            },
            {
                "id": "tt1-sched",
                "name": "Schedule Douyin Scan",
                "type": "n8n-nodes-base.scheduleTrigger",
                "typeVersion": 1.2,
                "position": [160, 240],
                "parameters": {
                    "rule": {
                        "interval": [
                            {"field": "cronExpression", "expression": "0 8,12,17,20 * * *"}
                        ]
                    }
                },
            },
            {
                "id": "tt1-read-src",
                "name": "Read Douyin_Sources",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [380, 240],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Douyin_Sources"),
                    "options": {},
                },
            },
            {
                "id": "tt1-filter-src",
                "name": "Filter Active Douyin Sources",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [600, 240],
                "parameters": {
                    "jsCode": """const rows = $input.all().map(i => i.json).filter(r => String(r.active || '').trim().toUpperCase() === 'Y' && r.query_or_uid);
if (rows.length === 0) return [];
// Xoay vòng theo giờ để không quét dồn tất cả từ khóa cùng lúc
const slot = new Date().getHours() % rows.length;
const picked = rows[slot];
return [{
  json: {
    source_name: picked.source_name || 'Douyin',
    source_type: String(picked.source_type || 'keyword').trim().toLowerCase(),
    query_or_uid: String(picked.query_or_uid).trim(),
    category: String(picked.category || '').trim(),
    min_sec: Number(picked.min_sec || 10),
    max_sec: Number(picked.max_sec || 150),
  }
}];"""
                },
            },
            {
                "id": "tt1-discover",
                "name": "Discover Douyin Videos",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.5,
                "position": [820, 240],
                "retryOnFail": True,
                "maxTries": 2,
                "waitBetweenTries": 3000,
                "onError": "continueErrorOutput",
                "notes": "Why HTTP: Calls local video-worker FastAPI service for Douyin discovery.",
                "parameters": {
                    "method": "POST",
                    "url": "={{ ($env.VIDEO_WORKER_URL || 'http://video-worker:8000').replace(/\\/$/, '') + '/douyin/discover' }}",
                    "sendBody": True,
                    "contentType": "json",
                    "specifyBody": "json",
                    "jsonBody": "={{ JSON.stringify({ source_type: $json.source_type, query_or_uid: $json.query_or_uid, count: 12 }) }}",
                    "options": {"timeout": 35000},
                },
            },
            {
                "id": "tt1-read-q",
                "name": "Read TikTok_Queue (Dedup)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1040, 240],
                "alwaysOutputData": True,
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("TikTok_Queue"),
                    "options": {},
                },
            },
            {
                "id": "tt1-pick-one",
                "name": "Pick Top 1 New Douyin Video",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1260, 240],
                "parameters": {
                    "jsCode": """const src = $('Filter Active Douyin Sources').first().json;
const discovered = $('Discover Douyin Videos').first().json?.items || [];
const existing = $input.all().map(i => i.json).filter(r => r && r.douyin_id);
const seenIds = new Set(existing.map(r => String(r.douyin_id).trim()));

const candidates = discovered
  .filter(v => {
    const id = String(v.douyin_id || '').trim();
    if (!id || seenIds.has(id)) return false;
    const dur = Number(v.duration_sec || 0);
    if (dur > 0 && (dur < src.min_sec || dur > src.max_sec)) return false;
    return true;
  })
  .sort((a, b) => Number(b.digg_count || 0) - Number(a.digg_count || 0));

if (candidates.length === 0) return [];
const top = candidates[0];
return [{
  json: {
    douyin_url: top.douyin_url,
    title_hint: top.raw_title || '',
    category_hint: src.category || '',
    source_name: src.source_name,
    is_direct: false,
  }
}];"""
                },
            },
            {
                "id": "tt1-webhook",
                "name": "Webhook Douyin Direct",
                "type": "n8n-nodes-base.webhook",
                "typeVersion": 2.2,
                "position": [820, 460],
                "webhookId": "douyin-ingest-11sport",
                "parameters": {
                    "httpMethod": "POST",
                    "path": "douyin-ingest",
                    "authentication": "none",
                    "responseMode": "onReceived",
                    "options": {},
                },
            },
            {
                "id": "tt1-parse-wh",
                "name": "Parse Direct Douyin Link",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1040, 460],
                "parameters": {
                    "jsCode": """const body = $input.first().json.body || $input.first().json || {};
const url = String(body.douyin_url || body.url || body.text || '').trim();
if (!url) return [];
return [{
  json: {
    douyin_url: url,
    title_hint: String(body.title_hint || '').trim(),
    category_hint: String(body.category_hint || '').trim(),
    source_name: String(body.source_name || 'Zalo Direct').trim(),
    is_direct: true,
  }
}];"""
                },
            },
            {
                "id": "tt1-prep",
                "name": "Prepare Process Payload",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1480, 340],
                "parameters": {
                    "jsCode": "return $input.all();"
                },
            },
            {
                "id": "tt1-process",
                "name": "Process Video (VI + EN)",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.5,
                "position": [1700, 340],
                "retryOnFail": True,
                "maxTries": 2,
                "waitBetweenTries": 5000,
                "onError": "continueErrorOutput",
                "notes": "Why HTTP: Calls video-worker /process to download Douyin no-watermark, Whisper STT, Ollama VI+EN dub/sub, FFmpeg render.",
                "parameters": {
                    "method": "POST",
                    "url": "={{ ($env.VIDEO_WORKER_URL || 'http://video-worker:8000').replace(/\\/$/, '') + '/process' }}",
                    "sendBody": True,
                    "contentType": "json",
                    "specifyBody": "json",
                    "jsonBody": "={{ JSON.stringify({ douyin_url: $json.douyin_url, title_hint: $json.title_hint, category_hint: $json.category_hint, langs: ['vi', 'en'], min_score: $json.is_direct ? 1 : 6 }) }}",
                    "options": {"timeout": 300000},
                },
            },
            {
                "id": "tt1-if-ok",
                "name": "Video Processed OK?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1920, 340],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-tt1-ok",
                                "leftValue": "={{ $json.ok }}",
                                "rightValue": True,
                                "operator": {"type": "boolean", "operation": "true"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "tt1-read-vi",
                "name": "Read VI Video",
                "type": "n8n-nodes-base.readWriteFile",
                "typeVersion": 1.1,
                "position": [2140, 220],
                "parameters": {
                    "operation": "read",
                    "fileSelector": "={{ $json.outputs.vi.container_path }}",
                    "options": {},
                },
            },
            _gdrive_upload_node(
                "tt1-up-vi",
                "Upload VI Preview (Drive)",
                [2360, 220],
                "={{ $('Process Video (VI + EN)').item.json.douyin_id + '_vi.mp4' }}",
            ),
            _gdrive_share_node("tt1-sh-vi", "Share VI Preview", [2580, 220]),
            {
                "id": "tt1-save-vi",
                "name": "Save VI Drive Link",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [2800, 220],
                "parameters": {
                    "jsCode": """const up = $('Upload VI Preview (Drive)').item.json;
const fileId = up.id;
const previewUrl = up.webViewLink || `https://drive.google.com/file/d/${fileId}/view`;
return [{ json: { gdrive_file_id_vi: fileId, preview_url_vi: previewUrl } }];"""
                },
            },
            {
                "id": "tt1-read-en",
                "name": "Read EN Video",
                "type": "n8n-nodes-base.readWriteFile",
                "typeVersion": 1.1,
                "position": [3020, 220],
                "parameters": {
                    "operation": "read",
                    "fileSelector": "={{ $('Process Video (VI + EN)').item.json.outputs.en.container_path }}",
                    "options": {},
                },
            },
            _gdrive_upload_node(
                "tt1-up-en",
                "Upload EN Preview (Drive)",
                [3240, 220],
                "={{ $('Process Video (VI + EN)').item.json.douyin_id + '_en.mp4' }}",
            ),
            _gdrive_share_node("tt1-sh-en", "Share EN Preview", [3460, 220]),
            {
                "id": "tt1-build-row",
                "name": "Build TikTok_Queue Row",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [3680, 220],
                "parameters": {
                    "jsCode": """const prep = $('Prepare Process Payload').item.json;
const proc = $('Process Video (VI + EN)').item.json;
const viDrive = $('Save VI Drive Link').item.json;
const enUp = $('Upload EN Preview (Drive)').item.json;
const gdriveEnId = enUp.id;
const previewEn = enUp.webViewLink || `https://drive.google.com/file/d/${gdriveEnId}/view`;
const nowIso = new Date().toISOString();
const expIso = new Date(Date.now() + 72 * 60 * 60 * 1000).toISOString();

return [{
  json: {
    douyin_id: proc.douyin_id,
    douyin_url: proc.douyin_url,
    source_name: prep.source_name || 'Douyin',
    category: proc.category || 'other',
    raw_title: proc.raw_title || proc.title_vi || '',
    created_at: nowIso,
    duration_sec: String(proc.duration_sec || ''),
    score: String(proc.score || ''),
    score_reason: proc.score_reason || '',
    title_vi: proc.title_vi || '',
    title_en: proc.title_en || '',
    caption_vi: proc.caption_vi || '',
    caption_en: proc.caption_en || '',
    script_vi: proc.script_vi || '',
    script_en: proc.script_en || '',
    file_vi: proc.outputs?.vi?.container_path || '',
    file_en: proc.outputs?.en?.container_path || '',
    gdrive_file_id_vi: viDrive.gdrive_file_id_vi || '',
    gdrive_file_id_en: gdriveEnId || '',
    preview_url_vi: viDrive.preview_url_vi || '',
    preview_url_en: previewEn,
    status: 'Pending',
    approved_at: '',
    expires_at: expIso,
    retry_count: '0',
    error_message: '',
    tiktok_publish_id_vi: '',
    tiktok_publish_id_en: '',
    posted_at: '',
    view_24h: '',
    like_24h: '',
  }
}];"""
                },
            },
            {
                "id": "tt1-append",
                "name": "Append Pending to TikTok_Queue",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [3900, 220],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "append",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("TikTok_Queue"),
                    "columns": gsheets_columns({
                        "douyin_id": "={{ $json.douyin_id }}",
                        "douyin_url": "={{ $json.douyin_url }}",
                        "source_name": "={{ $json.source_name }}",
                        "category": "={{ $json.category }}",
                        "raw_title": "={{ $json.raw_title }}",
                        "created_at": "={{ $json.created_at }}",
                        "duration_sec": "={{ $json.duration_sec }}",
                        "score": "={{ $json.score }}",
                        "score_reason": "={{ $json.score_reason }}",
                        "title_vi": "={{ $json.title_vi }}",
                        "title_en": "={{ $json.title_en }}",
                        "caption_vi": "={{ $json.caption_vi }}",
                        "caption_en": "={{ $json.caption_en }}",
                        "script_vi": "={{ $json.script_vi }}",
                        "script_en": "={{ $json.script_en }}",
                        "file_vi": "={{ $json.file_vi }}",
                        "file_en": "={{ $json.file_en }}",
                        "gdrive_file_id_vi": "={{ $json.gdrive_file_id_vi }}",
                        "gdrive_file_id_en": "={{ $json.gdrive_file_id_en }}",
                        "preview_url_vi": "={{ $json.preview_url_vi }}",
                        "preview_url_en": "={{ $json.preview_url_en }}",
                        "status": "={{ $json.status }}",
                        "expires_at": "={{ $json.expires_at }}",
                        "retry_count": "={{ $json.retry_count }}",
                    }),
                    "options": {},
                },
            },
            {
                "id": "tt1-fmt-zalo",
                "name": "Format Zalo TikTok Card",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [4120, 220],
                "parameters": {
                    "jsCode": """const r = $('Build TikTok_Queue Row').item.json;
const text = [
  `🎬 VIDEO TIKTOK MỚI (${r.category.toUpperCase()} | ${r.score}/10 | ${r.duration_sec}s)`,
  `• Tiếng Việt: ${r.title_vi}`,
  `• English: ${r.title_en}`,
  '',
  `👀 Xem trước bản Việt (Drive): ${r.preview_url_vi}`,
  `👀 Xem trước bản Anh (Drive): ${r.preview_url_en}`,
  `🔗 Nguồn Douyin: ${r.douyin_url}`,
  '',
  `📝 Caption VI: ${String(r.caption_vi).slice(0, 220)}`,
  `📝 Caption EN: ${String(r.caption_en).slice(0, 220)}`,
  '',
  '👉 Nhắn "tt list" để xem danh sách, "tt duyệt 1" để đăng cả 2 kênh hoặc "tt bỏ 1" để loại.',
].join('\\n');
return [{ json: { text } }];"""
                },
            },
            zalo_send_node("tt1-send-zalo", "Send Zalo TikTok Card", [4340, 220], "$json.text"),
            zalo_send_node(
                "tt1-skip-zalo",
                "Notify Zalo Video Skipped/Err",
                [2140, 480],
                "'⚠️ Không xử lý được video Douyin: ' + ($json.reason || $json.error?.message || 'Lỗi không xác định')",
            ),
        ],
        "connections": {
            "Schedule Douyin Scan": {"main": [[{"node": "Read Douyin_Sources", "type": "main", "index": 0}]]},
            "Read Douyin_Sources": {"main": [[{"node": "Filter Active Douyin Sources", "type": "main", "index": 0}]]},
            "Filter Active Douyin Sources": {"main": [[{"node": "Discover Douyin Videos", "type": "main", "index": 0}]]},
            "Discover Douyin Videos": {
                "main": [
                    [{"node": "Read TikTok_Queue (Dedup)", "type": "main", "index": 0}],
                    [{"node": "Notify Zalo Video Skipped/Err", "type": "main", "index": 0}],
                ]
            },
            "Read TikTok_Queue (Dedup)": {"main": [[{"node": "Pick Top 1 New Douyin Video", "type": "main", "index": 0}]]},
            "Pick Top 1 New Douyin Video": {"main": [[{"node": "Prepare Process Payload", "type": "main", "index": 0}]]},
            "Webhook Douyin Direct": {"main": [[{"node": "Parse Direct Douyin Link", "type": "main", "index": 0}]]},
            "Parse Direct Douyin Link": {"main": [[{"node": "Prepare Process Payload", "type": "main", "index": 0}]]},
            "Prepare Process Payload": {"main": [[{"node": "Process Video (VI + EN)", "type": "main", "index": 0}]]},
            "Process Video (VI + EN)": {
                "main": [
                    [{"node": "Video Processed OK?", "type": "main", "index": 0}],
                    [{"node": "Notify Zalo Video Skipped/Err", "type": "main", "index": 0}],
                ]
            },
            "Video Processed OK?": {
                "main": [
                    [{"node": "Read VI Video", "type": "main", "index": 0}],
                    [{"node": "Notify Zalo Video Skipped/Err", "type": "main", "index": 0}],
                ]
            },
            "Read VI Video": {"main": [[{"node": "Upload VI Preview (Drive)", "type": "main", "index": 0}]]},
            "Upload VI Preview (Drive)": {"main": [[{"node": "Share VI Preview", "type": "main", "index": 0}]]},
            "Share VI Preview": {"main": [[{"node": "Save VI Drive Link", "type": "main", "index": 0}]]},
            "Save VI Drive Link": {"main": [[{"node": "Read EN Video", "type": "main", "index": 0}]]},
            "Read EN Video": {"main": [[{"node": "Upload EN Preview (Drive)", "type": "main", "index": 0}]]},
            "Upload EN Preview (Drive)": {"main": [[{"node": "Share EN Preview", "type": "main", "index": 0}]]},
            "Share EN Preview": {"main": [[{"node": "Build TikTok_Queue Row", "type": "main", "index": 0}]]},
            "Build TikTok_Queue Row": {"main": [[{"node": "Append Pending to TikTok_Queue", "type": "main", "index": 0}]]},
            "Append Pending to TikTok_Queue": {"main": [[{"node": "Format Zalo TikTok Card", "type": "main", "index": 0}]]},
            "Format Zalo TikTok Card": {"main": [[{"node": "Send Zalo TikTok Card", "type": "main", "index": 0}]]},
        },
    }


def build_wf_tt2():
    vn_nodes, vn = _tiktok_channel_nodes("VN", 2580, 200, "file_vi", "caption_vi")
    en_nodes, en = _tiktok_channel_nodes("EN", 4120, 200, "file_en", "caption_en")

    nodes = [
        {
            "id": "tt2-sticky",
            "name": "Ghi chú WF_TT2",
            "type": "n8n-nodes-base.stickyNote",
            "typeVersion": 1,
            "position": [140, 20],
            "parameters": {
                "content": "### WF_TT2 — Đăng video Approved lên TikTok (Official Content Posting API v2)\n1. Tự động đọc & refresh token VN/EN từ `/data/media_tmp/tiktok_tokens.json` (tạo bởi `WF_TT0 - TikTok OAuth2 Helper`).\n2. Biến `.env`: `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_PUBLISH_MODE=DIRECT` (hoặc `INBOX`), `TIKTOK_PRIVACY_LEVEL=SELF_ONLY` (đổi sang `PUBLIC_TO_EVERYONE` sau khi App được TikTok Audit).",
                "height": 150,
                "width": 980,
                "color": 6,
            },
        },
        {
            "id": "tt2-sched",
            "name": "Schedule Every 30m",
            "type": "n8n-nodes-base.scheduleTrigger",
            "typeVersion": 1.2,
            "position": [160, 260],
            "parameters": {
                "rule": {
                    "interval": [{"field": "cronExpression", "expression": "*/30 * * * *"}]
                }
            },
        },
        {
            "id": "tt2-read",
            "name": "Read TikTok_Queue",
            "type": "n8n-nodes-base.googleSheets",
            "typeVersion": 4.5,
            "position": [380, 260],
            "alwaysOutputData": True,
            "credentials": GSHEETS_CRED,
            "parameters": {
                "resource": "sheet",
                "operation": "read",
                "documentId": gsheets_doc(),
                "sheetName": gsheets_sheet("TikTok_Queue"),
                "options": {},
            },
        },
        {
            "id": "tt2-select",
            "name": "Select Top 1 Approved Video",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [600, 260],
            "parameters": {
                "jsCode": """const now = Date.now();
const rows = $input.all().map(i => i.json).filter(r => r && r.douyin_id);
const approved = rows
  .filter(r => String(r.status || '').trim() === 'Approved')
  .filter(r => !r.expires_at || Date.parse(r.expires_at) > now)
  .sort((a, b) => {
    const sa = Number(a.score || 0);
    const sb = Number(b.score || 0);
    if (sb !== sa) return sb - sa;
    return (Date.parse(a.approved_at || 0) || 0) - (Date.parse(b.approved_at || 0) || 0);
  });

if (approved.length === 0) return [];
return [{ json: approved[0] }];"""
            },
        },
        {
            "id": "tt2-has",
            "name": "Has Approved Video?",
            "type": "n8n-nodes-base.if",
            "typeVersion": 2.2,
            "position": [820, 260],
            "parameters": {
                "conditions": {
                    "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                    "conditions": [
                        {
                            "id": "cond-tt2-has",
                            "leftValue": "={{ $json.douyin_id }}",
                            "rightValue": "",
                            "operator": {"type": "string", "operation": "notEmpty"},
                        }
                    ],
                    "combinator": "and",
                },
                "options": {},
            },
        },
        {
            "id": "tt2-lock",
            "name": "Lock Row (Status = Posting)",
            "type": "n8n-nodes-base.googleSheets",
            "typeVersion": 4.5,
            "position": [1040, 200],
            "credentials": GSHEETS_CRED,
            "parameters": {
                "resource": "sheet",
                "operation": "update",
                "documentId": gsheets_doc(),
                "sheetName": gsheets_sheet("TikTok_Queue"),
                "columns": gsheets_columns(
                    {
                        "douyin_id": "={{ $json.douyin_id }}",
                        "status": "Posting",
                    },
                    matching_columns=["douyin_id"],
                ),
                "options": {},
            },
        },
        {
            "id": "tt2-read-tok",
            "name": "Read TikTok Tokens",
            "type": "n8n-nodes-base.readWriteFile",
            "typeVersion": 1.1,
            "position": [1260, 200],
            "parameters": {
                "operation": "read",
                "fileSelector": "/data/media_tmp/tiktok_tokens.json",
                "options": {},
            },
        },
        {
            "id": "tt2-parse-tok",
            "name": "Parse Stored Tokens",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [1480, 200],
            "parameters": {
                "jsCode": """if (!$input.first().binary?.data) {
  throw new Error('Chưa có /data/media_tmp/tiktok_tokens.json. Hãy mở WF_TT0 đăng nhập cả 2 kênh VN và EN trước.');
}
const buf = await this.helpers.getBinaryDataBuffer(0, 'data');
const store = JSON.parse(buf.toString('utf8'));
if (!store?.vn?.refresh_token || !store?.en?.refresh_token) {
  throw new Error('Thiếu refresh_token cho kênh VN hoặc EN trong tiktok_tokens.json. Hãy chạy lại WF_TT0 cho cả ?channel=vn và ?channel=en.');
}
return [{
  json: {
    store,
    vn_refresh_token: store.vn.refresh_token,
    en_refresh_token: store.en.refresh_token,
  }
}];"""
            },
        },
        {
            "id": "tt2-refresh-vn",
            "name": "Refresh VN Token",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.5,
            "position": [1700, 200],
            "retryOnFail": True,
            "maxTries": 2,
            "waitBetweenTries": 3000,
            "onError": "continueErrorOutput",
            "notes": "Why HTTP: Refresh TikTok VN access_token using client_key (TikTok OAuth2 non-standard field).",
            "parameters": {
                "method": "POST",
                "url": "https://open.tiktokapis.com/v2/oauth/token/",
                "authentication": "none",
                "sendBody": True,
                "contentType": "form-urlencoded",
                "specifyBody": "keypair",
                "bodyParameters": {
                    "parameters": [
                        {"name": "client_key", "value": "={{ $env.TIKTOK_CLIENT_KEY }}"},
                        {"name": "client_secret", "value": "={{ $env.TIKTOK_CLIENT_SECRET }}"},
                        {"name": "grant_type", "value": "refresh_token"},
                        {"name": "refresh_token", "value": "={{ $('Parse Stored Tokens').first().json.vn_refresh_token }}"},
                    ]
                },
                "options": {"timeout": 20000},
            },
        },
        {
            "id": "tt2-refresh-en",
            "name": "Refresh EN Token",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.5,
            "position": [1920, 200],
            "retryOnFail": True,
            "maxTries": 2,
            "waitBetweenTries": 3000,
            "onError": "continueErrorOutput",
            "notes": "Why HTTP: Refresh TikTok EN access_token using client_key (TikTok OAuth2 non-standard field).",
            "parameters": {
                "method": "POST",
                "url": "https://open.tiktokapis.com/v2/oauth/token/",
                "authentication": "none",
                "sendBody": True,
                "contentType": "form-urlencoded",
                "specifyBody": "keypair",
                "bodyParameters": {
                    "parameters": [
                        {"name": "client_key", "value": "={{ $env.TIKTOK_CLIENT_KEY }}"},
                        {"name": "client_secret", "value": "={{ $env.TIKTOK_CLIENT_SECRET }}"},
                        {"name": "grant_type", "value": "refresh_token"},
                        {"name": "refresh_token", "value": "={{ $('Parse Stored Tokens').first().json.en_refresh_token }}"},
                    ]
                },
                "options": {"timeout": 20000},
            },
        },
        {
            "id": "tt2-build-tok",
            "name": "Build Refreshed Token File",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [2140, 200],
            "parameters": {
                "jsCode": """const prev = $('Parse Stored Tokens').first().json.store || {};
const vnTok = $('Refresh VN Token').first().json || {};
const enTok = $('Refresh EN Token').first().json || {};

if (!vnTok.access_token) {
  throw new Error('Refresh TikTok VN token thất bại: ' + JSON.stringify(vnTok));
}
if (!enTok.access_token) {
  throw new Error('Refresh TikTok EN token thất bại: ' + JSON.stringify(enTok));
}

const now = Date.now();
const nextStore = {
  vn: {
    ...(prev.vn || {}),
    channel: 'vn',
    open_id: vnTok.open_id || prev.vn?.open_id || '',
    access_token: vnTok.access_token,
    refresh_token: vnTok.refresh_token || prev.vn?.refresh_token || '',
    expires_at: new Date(now + Number(vnTok.expires_in || 86400) * 1000).toISOString(),
    refresh_expires_at: new Date(now + Number(vnTok.refresh_expires_in || 31536000) * 1000).toISOString(),
    scope: vnTok.scope || prev.vn?.scope || '',
    updated_at: new Date(now).toISOString(),
  },
  en: {
    ...(prev.en || {}),
    channel: 'en',
    open_id: enTok.open_id || prev.en?.open_id || '',
    access_token: enTok.access_token,
    refresh_token: enTok.refresh_token || prev.en?.refresh_token || '',
    expires_at: new Date(now + Number(enTok.expires_in || 86400) * 1000).toISOString(),
    refresh_expires_at: new Date(now + Number(enTok.refresh_expires_in || 31536000) * 1000).toISOString(),
    scope: enTok.scope || prev.en?.scope || '',
    updated_at: new Date(now).toISOString(),
  },
};

const bin = await this.helpers.prepareBinaryData(
  Buffer.from(JSON.stringify(nextStore, null, 2), 'utf8'),
  'tiktok_tokens.json',
  'application/json'
);

return [{
  json: {
    vn_access_token: nextStore.vn.access_token,
    en_access_token: nextStore.en.access_token,
  },
  binary: { data: bin },
}];"""
            },
        },
        {
            "id": "tt2-save-tok",
            "name": "Save Refreshed Tokens",
            "type": "n8n-nodes-base.readWriteFile",
            "typeVersion": 1.1,
            "position": [2360, 200],
            "parameters": {
                "operation": "write",
                "fileName": "/data/media_tmp/tiktok_tokens.json",
                "dataPropertyName": "data",
                "options": {},
            },
        },
        *vn_nodes,
        *en_nodes,
        {
            "id": "tt2-mark-posted",
            "name": "Mark TikTok Posted",
            "type": "n8n-nodes-base.googleSheets",
            "typeVersion": 4.5,
            "position": [5660, 200],
            "credentials": GSHEETS_CRED,
            "parameters": {
                "resource": "sheet",
                "operation": "update",
                "documentId": gsheets_doc(),
                "sheetName": gsheets_sheet("TikTok_Queue"),
                "columns": gsheets_columns(
                    {
                        "douyin_id": "={{ $('Select Top 1 Approved Video').first().json.douyin_id }}",
                        "status": "Posted",
                        "tiktok_publish_id_vi": f"={{{{ $('{vn['attach']}').first().json.publish_id }}}}",
                        "tiktok_publish_id_en": f"={{{{ $('{en['attach']}').first().json.publish_id }}}}",
                        "posted_at": "={{ new Date().toISOString() }}",
                        "error_message": "",
                    },
                    matching_columns=["douyin_id"],
                ),
                "options": {},
            },
        },
        zalo_send_node(
            "tt2-notify-ok",
            "Notify Zalo TikTok Posted",
            [5880, 200],
            f"""'🎉 ĐÃ ĐĂNG TIKTOK 2 KÊNH (Việt + Anh)\\n• Video: ' + $('Select Top 1 Approved Video').first().json.title_vi + '\\n• VN publish_id: ' + $('{vn['attach']}').first().json.publish_id + ' (' + ($json.data?.status || $('{vn['status']}').first().json.data?.status || 'SENT') + ')\\n• EN publish_id: ' + $('{en['attach']}').first().json.publish_id + ' (' + ($('{en['status']}').first().json.data?.status || 'SENT') + ')\\n• Chế độ: ' + ($env.TIKTOK_PUBLISH_MODE || 'DIRECT') + ' / ' + ($env.TIKTOK_PRIVACY_LEVEL || 'SELF_ONLY')""",
        ),
        {
            "id": "tt2-mark-err",
            "name": "Mark TikTok Error",
            "type": "n8n-nodes-base.googleSheets",
            "typeVersion": 4.5,
            "position": [2800, 480],
            "credentials": GSHEETS_CRED,
            "parameters": {
                "resource": "sheet",
                "operation": "update",
                "documentId": gsheets_doc(),
                "sheetName": gsheets_sheet("TikTok_Queue"),
                "columns": gsheets_columns(
                    {
                        "douyin_id": "={{ $('Select Top 1 Approved Video').first().json.douyin_id }}",
                        "status": "Error",
                        "error_message": "={{ $json.error?.message || $json.message || JSON.stringify($json).slice(0, 300) }}",
                    },
                    matching_columns=["douyin_id"],
                ),
                "options": {},
            },
        },
        zalo_send_node(
            "tt2-notify-err",
            "Notify Zalo TikTok Error",
            [3040, 480],
            "'🚨 LỖI ĐĂNG TIKTOK: ' + $('Select Top 1 Approved Video').first().json.title_vi + '\\n• Chi tiết: ' + ($('Mark TikTok Error').first().json.error_message || 'Kiểm tra credential TikTok OAuth2 trên n8n')",
        ),
    ]

    connections = {
        "Schedule Every 30m": {"main": [[{"node": "Read TikTok_Queue", "type": "main", "index": 0}]]},
        "Read TikTok_Queue": {"main": [[{"node": "Select Top 1 Approved Video", "type": "main", "index": 0}]]},
        "Select Top 1 Approved Video": {"main": [[{"node": "Has Approved Video?", "type": "main", "index": 0}]]},
        "Has Approved Video?": {"main": [[{"node": "Lock Row (Status = Posting)", "type": "main", "index": 0}], []]},
        "Lock Row (Status = Posting)": {"main": [[{"node": "Read TikTok Tokens", "type": "main", "index": 0}]]},
        "Read TikTok Tokens": {"main": [[{"node": "Parse Stored Tokens", "type": "main", "index": 0}]]},
        "Parse Stored Tokens": {"main": [[{"node": "Refresh VN Token", "type": "main", "index": 0}]]},
        "Refresh VN Token": {
            "main": [
                [{"node": "Refresh EN Token", "type": "main", "index": 0}],
                [{"node": "Mark TikTok Error", "type": "main", "index": 0}],
            ]
        },
        "Refresh EN Token": {
            "main": [
                [{"node": "Build Refreshed Token File", "type": "main", "index": 0}],
                [{"node": "Mark TikTok Error", "type": "main", "index": 0}],
            ]
        },
        "Build Refreshed Token File": {"main": [[{"node": "Save Refreshed Tokens", "type": "main", "index": 0}]]},
        "Save Refreshed Tokens": {"main": [[{"node": vn["read"], "type": "main", "index": 0}]]},
        vn["read"]: {"main": [[{"node": vn["meta"], "type": "main", "index": 0}]]},
        vn["meta"]: {"main": [[{"node": vn["init"], "type": "main", "index": 0}]]},
        vn["init"]: {
            "main": [
                [{"node": vn["attach"], "type": "main", "index": 0}],
                [{"node": "Mark TikTok Error", "type": "main", "index": 0}],
            ]
        },
        vn["attach"]: {"main": [[{"node": vn["put"], "type": "main", "index": 0}]]},
        vn["put"]: {
            "main": [
                [{"node": vn["wait"], "type": "main", "index": 0}],
                [{"node": "Mark TikTok Error", "type": "main", "index": 0}],
            ]
        },
        vn["wait"]: {"main": [[{"node": vn["status"], "type": "main", "index": 0}]]},
        vn["status"]: {"main": [[{"node": en["read"], "type": "main", "index": 0}]]},
        en["read"]: {"main": [[{"node": en["meta"], "type": "main", "index": 0}]]},
        en["meta"]: {"main": [[{"node": en["init"], "type": "main", "index": 0}]]},
        en["init"]: {
            "main": [
                [{"node": en["attach"], "type": "main", "index": 0}],
                [{"node": "Mark TikTok Error", "type": "main", "index": 0}],
            ]
        },
        en["attach"]: {"main": [[{"node": en["put"], "type": "main", "index": 0}]]},
        en["put"]: {
            "main": [
                [{"node": en["wait"], "type": "main", "index": 0}],
                [{"node": "Mark TikTok Error", "type": "main", "index": 0}],
            ]
        },
        en["wait"]: {"main": [[{"node": en["status"], "type": "main", "index": 0}]]},
        en["status"]: {"main": [[{"node": "Mark TikTok Posted", "type": "main", "index": 0}]]},
        "Mark TikTok Posted": {"main": [[{"node": "Notify Zalo TikTok Posted", "type": "main", "index": 0}]]},
        "Mark TikTok Error": {"main": [[{"node": "Notify Zalo TikTok Error", "type": "main", "index": 0}]]},
    }

    return {
        "name": "WF_TT2 - Publish to TikTok (Official API v2)",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": nodes,
        "connections": connections,
    }


def build_wf_tt3():
    return {
        "name": "WF_TT3 - Cleanup TikTok Media & Drive",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "tt3-sticky",
                "name": "Ghi chú WF_TT3",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [140, 40],
                "parameters": {
                    "content": "### WF_TT3 — Dọn file video tạm trên ổ đĩa & Google Drive\n1. Chạy 06:45 hằng ngày: đánh dấu Expired các bài Pending/Approved quá hạn, xóa file preview trên Google Drive của bài Posted > 24h hoặc Rejected/Expired, và gọi `video-worker /cleanup`.",
                    "height": 130,
                    "width": 640,
                    "color": 4,
                },
            },
            {
                "id": "tt3-sched",
                "name": "Schedule 06:45 VN",
                "type": "n8n-nodes-base.scheduleTrigger",
                "typeVersion": 1.2,
                "position": [160, 260],
                "parameters": {
                    "rule": {
                        "interval": [{"field": "cronExpression", "expression": "45 6 * * *"}]
                    }
                },
            },
            {
                "id": "tt3-read",
                "name": "Read TikTok_Queue (WF_TT3)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [380, 260],
                "alwaysOutputData": True,
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("TikTok_Queue"),
                    "options": {},
                },
            },
            {
                "id": "tt3-analyze",
                "name": "Analyze TikTok Cleanup",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [600, 260],
                "parameters": {
                    "jsCode": """const now = Date.now();
const DAY_MS = 24 * 60 * 60 * 1000;
const rows = $input.all().map(i => i.json).filter(r => r && r.douyin_id);
const localFiles = [];
const expireRows = [];
const driveIds = [];

for (const r of rows) {
  const st = String(r.status || '').trim();
  const expMs = Date.parse(r.expires_at || 0);
  const postedMs = Date.parse(r.posted_at || 0);

  if ((st === 'Pending' || st === 'Approved') && !Number.isNaN(expMs) && expMs < now) {
    expireRows.push(r.douyin_id);
  }

  const shouldCleanMedia =
    st === 'Rejected' ||
    st === 'Expired' ||
    (st === 'Posted' && !Number.isNaN(postedMs) && (now - postedMs) > DAY_MS);

  if (shouldCleanMedia) {
    if (r.file_vi) localFiles.push(r.file_vi);
    if (r.file_en) localFiles.push(r.file_en);
    if (r.gdrive_file_id_vi) driveIds.push(r.gdrive_file_id_vi);
    if (r.gdrive_file_id_en) driveIds.push(r.gdrive_file_id_en);
  }
}

return [{
  json: {
    expire_ids: expireRows,
    local_files: localFiles,
    drive_ids: driveIds,
  }
}];"""
                },
            },
            {
                "id": "tt3-clean-local",
                "name": "Cleanup Local Media (Worker)",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.5,
                "position": [840, 260],
                "notes": "Why HTTP: Calls video-worker /cleanup to purge stale MP4 files.",
                "parameters": {
                    "method": "POST",
                    "url": "={{ ($env.VIDEO_WORKER_URL || 'http://video-worker:8000').replace(/\\/$/, '') + '/cleanup' }}",
                    "sendBody": True,
                    "contentType": "json",
                    "specifyBody": "json",
                    "jsonBody": "={{ JSON.stringify({ files: $json.local_files || [], older_than_hours: 72 }) }}",
                    "options": {"timeout": 30000},
                },
            },
            {
                "id": "tt3-split-drive",
                "name": "Expand Drive IDs",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1060, 260],
                "parameters": {
                    "jsCode": """const ids = $('Analyze TikTok Cleanup').first().json.drive_ids || [];
return ids.filter(Boolean).map(id => ({ json: { file_id: id } }));"""
                },
            },
            {
                "id": "tt3-del-drive",
                "name": "Delete Preview From Drive",
                "type": "n8n-nodes-base.googleDrive",
                "typeVersion": 3,
                "position": [1280, 260],
                "onError": "continueRegularOutput",
                "credentials": GDRIVE_CRED,
                "parameters": {
                    "authentication": "oAuth2",
                    "resource": "file",
                    "operation": "deleteFile",
                    "fileId": {"__rl": True, "mode": "id", "value": "={{ $json.file_id }}"},
                    "options": {},
                },
            },
        ],
        "connections": {
            "Schedule 06:45 VN": {"main": [[{"node": "Read TikTok_Queue (WF_TT3)", "type": "main", "index": 0}]]},
            "Read TikTok_Queue (WF_TT3)": {"main": [[{"node": "Analyze TikTok Cleanup", "type": "main", "index": 0}]]},
            "Analyze TikTok Cleanup": {"main": [[{"node": "Cleanup Local Media (Worker)", "type": "main", "index": 0}]]},
            "Cleanup Local Media (Worker)": {"main": [[{"node": "Expand Drive IDs", "type": "main", "index": 0}]]},
            "Expand Drive IDs": {"main": [[{"node": "Delete Preview From Drive", "type": "main", "index": 0}]]},
        },
    }


def export_backups(workflows):
    os.makedirs(WORKFLOWS_DIR, exist_ok=True)
    for wf, wf_id in workflows:
        slug = wf["name"].lower().replace(" ", "-").replace("/", "-").replace("(", "").replace(")", "")
        while "--" in slug:
            slug = slug.replace("--", "-")
        path = os.path.join(WORKFLOWS_DIR, f"{slug}-{wf_id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(wf, f, ensure_ascii=False, indent=2)
        print(f"Saved backup: {path}")


def main():
    existing = api_request("GET", "/api/v1/workflows").get("data", [])
    by_name = {w["name"]: w["id"] for w in existing}
    wf0_id = by_name.get("WF0 - Global Error Handler")

    saved = []
    for builder in (build_wf_tt0, build_wf_tt1, build_wf_tt2, build_wf_tt3, base.build_wf4):
        wf = builder()
        if wf0_id:
            wf["settings"]["errorWorkflow"] = wf0_id
        name = wf["name"]
        if name in by_name:
            res = api_request("PUT", f"/api/v1/workflows/{by_name[name]}", wf)
            print(f"Updated: {name} (id={res['id']}, nodes={len(res.get('nodes', []))})")
        else:
            res = api_request("POST", "/api/v1/workflows", wf)
            print(f"Created: {name} (id={res['id']}, nodes={len(res.get('nodes', []))})")
        saved.append((res, res["id"]))

    export_backups(saved)


if __name__ == "__main__":
    main()
