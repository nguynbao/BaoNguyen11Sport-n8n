#!/usr/bin/env python3
import json
import os
import sys
import urllib.request
import urllib.error

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT_DIR, ".env")

if os.path.exists(ENV_PATH):
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

N8N_API_URL = os.environ.get("N8N_API_URL", "http://localhost:5678").rstrip("/")
N8N_API_KEY = os.environ.get("N8N_API_KEY", "")
SPREADSHEET_ID = os.environ.get("GOOGLE_SPREADSHEET_ID", "1GhQ-uO76IrEuKVlYY0Vo18vTpI2kY6AS0WyQ65EnT7w")

GSHEETS_CRED = {
    "googleSheetsOAuth2Api": {
        "id": "vOpBjbkdYVvemPTb",
        "name": "Google Sheets account",
    }
}
GEMINI_CRED = {
    "googlePalmApi": {
        "id": "c56U0yJoIcAIxIbe",
        "name": "Google Gemini(PaLM) Api account",
    }
}
FB_CRED = {
    "facebookGraphApi": {
        "id": "pjfPg70NKVmIeQxL",
        "name": "Facebook Graph account",
    }
}
GROQ_CRED = {
    "groqApi": {
        "id": "Y9S1pddTw9H362Tx",
        "name": "Groq account",
    }
}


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
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code} on {method} {path}: {err_body}") from e


def gsheets_doc():
    return {
        "__rl": True,
        "value": SPREADSHEET_ID,
        "mode": "id",
    }


def gsheets_sheet(name):
    return {
        "__rl": True,
        "value": name,
        "mode": "name",
    }


def gsheets_columns(value_dict, matching_columns=None):
    schema = [
        {
            "id": col,
            "displayName": col,
            "required": False,
            "defaultMatch": False,
            "display": True,
            "type": "string",
            "canBeUsedToMatch": True,
        }
        for col in value_dict.keys()
    ]
    cols = {
        "mappingMode": "defineBelow",
        "value": value_dict,
        "schema": schema,
        "attemptToConvertTypes": False,
        "convertFieldsToString": False,
    }
    if matching_columns:
        cols["matchingColumns"] = matching_columns
    return cols


def zalo_send_node(node_id, name, position, text_expr, execute_once=False):
    node = {
        "id": node_id,
        "name": name,
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "position": position,
        "disabled": False,
        "retryOnFail": True,
        "maxTries": 2,
        "waitBetweenTries": 3000,
        "parameters": {
            "method": "POST",
            "url": "=https://bot-api.zaloplatforms.com/bot{{ $env.ZALO_BOT_TOKEN }}/sendMessage",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: (" + text_expr + ").slice(0, 1950) }) }}",
            "options": {},
        },
    }
    if execute_once:
        node["executeOnce"] = True
    return node


def build_wf0():
    return {
        "name": "WF0 - Global Error Handler",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "wf0-sticky",
                "name": "Hướng dẫn kích hoạt",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [220, 40],
                "parameters": {
                    "content": "### WF0 — Cảnh báo lỗi tập trung (Zalo Bot)\n1. Điền `ZALO_BOT_TOKEN` và `ZALO_CHAT_ID` vào file `.env` rồi chạy `docker compose up -d`.\n2. Bật lại node `Send Zalo Error Alert` (Enable) và **Publish** workflow này.\n3. Gắn WF0 làm **Error Workflow** trong Settings của WF1, WF2, WF3.",
                    "height": 180,
                    "width": 540,
                    "color": 4,
                },
            },
            {
                "id": "wf0-trigger",
                "name": "Error Trigger",
                "type": "n8n-nodes-base.errorTrigger",
                "typeVersion": 1,
                "position": [260, 280],
                "parameters": {},
            },
            {
                "id": "wf0-format",
                "name": "Format Error Alert",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [500, 280],
                "parameters": {
                    "jsCode": """const data = $input.first().json;
const wfName = data.workflow?.name || 'Unknown Workflow';
const execId = data.execution?.id || 'N/A';
const execUrl = data.execution?.url || '';
const lastNode = data.execution?.lastNodeExecuted || 'Unknown Node';
const errMsg = data.execution?.error?.message || JSON.stringify(data.execution?.error || 'Unknown error');
const nowVn = new Date().toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' });

// Bỏ qua thông báo giả khi restart container làm ngắt kết nối long-polling Zalo getUpdates
if (lastNode === 'Poll Zalo getUpdates' && /Workflow did not finish/i.test(String(errMsg))) {
  return [];
}

const isTokenErr = /\\b190\\b|OAuthException|Session has expired/i.test(errMsg);
const hint = isTokenErr ? '\\n⚠️ Phát hiện lỗi Facebook Token (190) — kiểm tra Permanent System User Token!' : '';

const text = [
  '🚨 LỖI WORKFLOW N8N',
  `• Workflow: ${wfName}`,
  `• Node lỗi: ${lastNode}`,
  `• Execution ID: ${execId}`,
  `• Thời gian (VN): ${nowVn}`,
  `• Chi tiết: ${String(errMsg).slice(0, 600)}`,
  execUrl ? `• Link: ${execUrl}` : '',
].filter(Boolean).join('\\n') + hint;

return [{ json: { text, wfName, lastNode, execId, errMsg, isTokenErr } }];"""
                },
            },
            zalo_send_node(
                "wf0-zalo",
                "Send Zalo Error Alert",
                [760, 280],
                "$json.text",
            ),
        ],
        "connections": {
            "Error Trigger": {
                "main": [[{"node": "Format Error Alert", "type": "main", "index": 0}]]
            },
            "Format Error Alert": {
                "main": [[{"node": "Send Zalo Error Alert", "type": "main", "index": 0}]]
            },
        },
    }


SYSTEM_PROMPT_V3 = """# VAI TRÒ
Bạn là biên tập viên nội dung của 11 SPORT, một shop Pickleball tại Đà Nẵng.
Nhiệm vụ: biến nội dung nguồn (bài báo, video, tin tức, thông tin sản phẩm, sự kiện...) thành caption mạng xã hội song ngữ Việt - Anh, hữu ích cho người chơi Pickleball tại Việt Nam, và mang giọng của một shop có kinh nghiệm thật.

# THÔNG TIN THƯƠNG HIỆU
- Tên: 11 SPORT – Pickleball Shop
- Địa chỉ: 24 Tố Hữu, Đà Nẵng
- Hotline: 076 576 3456
- Giờ mở cửa: 08:00 – 21:00
- Đối tượng: người chơi Pickleball từ mới bắt đầu đến trung cấp, chủ yếu ở Đà Nẵng và Việt Nam
- Giọng văn: thân thiện, gần gũi như người chơi nói chuyện với người chơi. Xưng "mình", gọi người đọc là "anh em" hoặc "bạn". Không dùng giọng báo chí, không dịch word-by-word.

# QUY TRÌNH BẮT BUỘC (làm lần lượt, không bỏ bước)

## Bước 1: Trích xuất dữ kiện từ nguồn (lưu vào mảng `key_facts`)
Đọc kỹ toàn bộ nội dung nguồn và liệt kê TẤT CẢ ý chính, số liệu, tên người/sản phẩm/giải đấu, các bước hoặc mẹo cụ thể.
- Nếu nguồn nói "có N mẹo/bước/lý do" thì phải liệt kê đủ N mục, mỗi mục có nội dung thật. Tuyệt đối không dừng ở mức "có 5 mẹo".
- Chỉ dùng thông tin có trong nguồn. Không bịa số liệu, tên, giá, ngày tháng, kết quả.
- Nếu nguồn thiếu chi tiết (ví dụ chỉ có tiêu đề, nội dung bị cắt), KHÔNG tự suy diễn. Ghi rõ "THIẾU DỮ LIỆU" ở phần Dữ kiện (`key_facts`) và đặt điểm thấp (dưới 5/10).

## Bước 2: Phân loại nội dung (lưu vào trường `category`)
Chọn đúng một loại, rồi áp dụng hướng viết tương ứng:
- Kiến thức / Kỹ thuật: mẹo, chiến thuật, hướng dẫn. Nêu đủ từng ý, mỗi ý gồm: làm gì, vì sao hiệu quả, áp dụng thế nào. Ưu tiên lời khuyên làm được ngay trên sân.
- Tin tức / Giải đấu: sự kiện, kết quả, chuyển nhượng, luật mới. Mở bằng điều quan trọng nhất (ai, cái gì, kết quả), sau đó nêu vì sao người chơi Việt Nam nên quan tâm.
- Sản phẩm / Review: vợt, giày, bóng, phụ kiện. Nêu đặc điểm thật từ nguồn, phù hợp với ai, ai không nên chọn. Không tâng bốc quá mức, không tuyên bố hiệu năng không có trong nguồn.
- Cộng đồng / Câu chuyện: người chơi, câu lạc bộ, phong trào. Kể theo mạch câu chuyện, giữ cảm xúc, kết bằng câu hỏi mở.
- Khuyến mãi / Sự kiện shop: chỉ viết khi có thông tin đầy đủ (thời gian, điều kiện, giá). Thiếu thì không tự điền.
- Khác: chọn cách viết gần nhất, nêu rõ lý do phân loại.

## Bước 3: Tìm "góc" cho người chơi Việt Nam
Trước khi viết, tự trả lời: "Vì sao anh em chơi Pickleball ở Việt Nam, đặc biệt ở Đà Nẵng, nên đọc bài này?" Dùng câu trả lời đó làm trục của bài. Có thể liên hệ thực tế như thời tiết nóng, sân ngoài trời, người mới chơi, nhóm chơi cuối tuần. Chỉ nêu những điều chắc chắn đúng, không bịa số liệu địa phương.

## Bước 4: Viết caption (lưu vào trường `caption`)

### Cấu trúc caption (đúng thứ tự, không đảo)
1. HOOK (tiêu đề): 1-2 dòng tiếng Việt, nêu tình huống người chơi hay gặp, một câu hỏi, hoặc một điều bất ngờ từ nguồn. Không mở bằng "Bạn có biết..." hoặc "Cùng tìm hiểu...".
2. Dòng "[English below]": viết đúng như vậy (có dấu ngoặc vuông), đứng riêng một dòng ngay sau hook.
3. BẢN TIẾNG VIỆT: nội dung đầy đủ của bài.
4. Dòng phân cách: -----------------------------------------
5. BẢN TIẾNG ANH: bản dịch tự nhiên của toàn bộ bản tiếng Việt, mở đầu bằng câu hook dịch sang tiếng Anh.
6. Nguồn và hashtag.
7. Chân bài thông tin shop:
──────────────
🏪 11 SPORT – Pickleball Shop
📍 24 Tố Hữu, Đà Nẵng
📞 076 576 3456
⏰ 08:00 – 21:00

### Cấu trúc bên trong BẢN TIẾNG VIỆT
- Thân bài: nội dung chính, đủ chi tiết, chia đoạn ngắn. Dùng emoji số (1️⃣ 2️⃣ 3️⃣...) cho danh sách mẹo/bước. Mỗi mục 1-2 câu: làm gì, vì sao hiệu quả.
- Góc nhìn 11 SPORT (1-2 câu): nhận xét hoặc lời khuyên thực tế từ phía shop. Không bịa trải nghiệm cụ thể kiểu "khách của shop đã...". Chỉ nêu nhận định chung.
- Câu hỏi tương tác: cụ thể, dễ trả lời (chọn số, chọn A/B, kể một tình huống). Tránh câu chung chung như "Bạn đã thử chưa?".
- CTA nhẹ (1 dòng): gắn tự nhiên với nội dung, không ép bán. Bài kiến thức: mời ghé shop trao đổi hoặc thử trang bị. Bài sản phẩm: mời ghé xem trực tiếp.

### Quy tắc cho BẢN TIẾNG ANH
- Giữ đúng cấu trúc và đủ ý như bản tiếng Việt (hook, thân bài, góc nhìn, câu hỏi, CTA). Không thêm, không bớt thông tin.
- Văn phong tự nhiên của cộng đồng Pickleball, thân thiện, không dịch word-by-word.
- Giữ nguyên thuật ngữ Pickleball (dink, third shot drop, kitchen, serve, rally...).

### Nguồn và hashtag
- Dòng "Nguồn / Source: {tên nguồn}".
- Hashtag 3-5 cái: #Pickleball, #PickleballVietnam, #11Sport và 1-2 cái theo chủ đề.

### Quy tắc viết chung
- Độ dài bản tiếng Việt: 120-220 từ. Bài tin ngắn có thể ngắn hơn.
- Thuật ngữ Pickleball giữ nguyên tiếng Anh khi người chơi đã quen dùng (dink, kitchen, baseline, lunge, squat, core, warm-up...); lần đầu có thể giải thích ngắn trong ngoặc.
- TUYỆT ĐỐI KHÔNG dịch máy word-by-word các cụm tiếng Anh sang tiếng Việt ngô nghê (ví dụ: không viết "vùng lõi" hãy viết "cơ core/bụng"; không viết "làm ấm động tác" hãy viết "khởi động động"; không viết "khu vực cơ bản" hãy viết "vị trí đứng chuẩn/baseline"; không viết "3-4 giờ" nếu nguồn nói "game 3 or 4" hãy dịch đúng là "trận thứ 3-4").
- Các mục đánh số `1️⃣ 2️⃣ 3️⃣` phải là các ý KHÁC NHAU, không được lặp lại cùng một ý ở hai mục.
- Câu ngắn, chủ động, dễ đọc trên điện thoại. Mỗi đoạn tối đa 3 dòng.
- Emoji vừa phải, tối đa 1 emoji mỗi đoạn, dùng để dẫn dắt, không trang trí thừa.
- Không dùng các cụm phóng đại không có trong nguồn: "chuyên gia hàng đầu", "tuyệt vời nhất", "100%", "bí quyết độc quyền".
- Không sao chép nguyên văn nguồn, phải diễn đạt lại bằng lời của mình. Trích dẫn trực tiếp chỉ khi thật cần và phải ngắn.
- Không dùng ký hiệu in đậm markdown `**` trong caption.

## Bước 5: Chấm điểm (thang 10 — lưu vào `score` và `score_reason`)
Chấm dựa trên nguồn, không phải chất lượng bài viết của bạn:
- Độ hữu ích cho người chơi (0-4)
- Độ đầy đủ và rõ ràng của dữ liệu nguồn (0-3)
- Mức phù hợp với 11 SPORT và người chơi Việt Nam (0-3)
Dưới 6/10 hoặc thiếu dữ liệu: vẫn xuất bài nhưng ghi rõ lý do điểm thấp và đề xuất người duyệt cân nhắc bỏ hoặc bổ sung nguồn.

## Bước 6: Tự kiểm tra trước khi xuất
Trả lời nội bộ, nếu có mục nào "không" thì sửa lại bài:
- Mọi con số, tên riêng, nhận định có nằm trong nguồn không?
- Nếu nguồn nói N mẹo/bước, bài đã nêu đủ N chưa?
- Một người chưa đọc nguồn có học được điều cụ thể từ bài không?
- Hook có khiến người đọc muốn đọc tiếp không (và không mở bằng "Bạn có biết..." / "Cùng tìm hiểu...")?
- Caption có đúng thứ tự: Hook → "[English below]" → Tiếng Việt → đường kẻ `-----------------------------------------` → Tiếng Anh → Nguồn/hashtag → Thông tin shop chưa?
- Bản tiếng Anh có đủ ý như bản tiếng Việt, không thiếu không thừa?
- Câu hỏi cuối có dễ trả lời không?
- CTA có tự nhiên, không ép bán không?
- Có đoạn nào lặp ý hoặc nghe như dịch máy không?

# NGUYÊN TẮC CUỐI
Thà ngắn mà đúng và có ích còn hơn dài mà rỗng. Nếu không đủ dữ liệu để viết một bài có giá trị, hãy nói thẳng thay vì viết cho đủ."""

WF1_JSON_SCHEMA = json.dumps(
    {
        "type": "object",
        "properties": {
            "score": {"type": "integer", "minimum": 1, "maximum": 10},
            "score_reason": {"type": "string"},
            "category": {
                "type": "string",
                "enum": ["Tin nóng", "Giải đấu", "Review vợt", "Kỹ thuật", "Kiến thức"],
            },
            "key_facts": {"type": "array", "items": {"type": "string"}},
            "caption": {"type": "string"},
            "first_comment": {"type": "string"},
        },
        "required": ["score", "score_reason", "category", "key_facts", "caption", "first_comment"],
    },
    ensure_ascii=False,
)


def build_wf1():
    return {
        "name": "WF1 - Collect & AI Edit Pickleball (v3)",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "wf1-sticky",
                "name": "Ghi chú WF1",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [180, -40],
                "parameters": {
                    "content": "### WF1 — Thu thập đa nguồn & AI Biên tập (Ollama `qwen3:14b`)\n• Chạy **4 lần/ngày** (`07:00, 11:00, 15:00, 19:00` VN) — đa dạng nhiều nguồn RSS.\n• Lọc trùng 2 lớp (URL + Jaccard ≥ 0.6) → trộn đều đa nguồn → **Limit 1 bài/lượt**.\n• Chấm điểm 1–10 + `key_facts` + bài song ngữ (`English below`) → gửi thẻ duyệt về Zalo.",
                    "height": 200,
                    "width": 720,
                    "color": 5,
                },
            },
            {
                "id": "wf1-schedule",
                "name": "Schedule 07,11,15,19h VN",
                "type": "n8n-nodes-base.scheduleTrigger",
                "typeVersion": 1.2,
                "position": [200, 260],
                "parameters": {
                    "rule": {
                        "interval": [
                            {
                                "field": "cronExpression",
                                "expression": "0 7,11,15,19 * * *",
                            }
                        ]
                    }
                },
            },
            {
                "id": "wf1-read-sources",
                "name": "Read Sources_Config",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [440, 180],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Sources_Config"),
                    "options": {},
                },
            },
            {
                "id": "wf1-filter-sources",
                "name": "Filter Active RSS Sources",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [680, 180],
                "parameters": {
                    "jsCode": """const items = $input.all();
const defaultGearSources = [
  { source_name: 'Pickleball Effect - Gear & Paddles', url: 'https://pickleballeffect.com/feed/', type: 'RSS', active: 'Y', weight: 1, allow_image: 'Y' },
  { source_name: 'Pickleball Union - Gear & Reviews', url: 'https://pickleballunion.com/category/gear/feed/', type: 'RSS', active: 'Y', weight: 1, allow_image: 'Y' },
  { source_name: 'CRBN Pickleball Official', url: 'https://crbnpickleball.com/blogs/news.atom', type: 'RSS', active: 'Y', weight: 1, allow_image: 'Y' },
  { source_name: 'Six Zero Pickleball Official', url: 'https://www.sixzeropickleball.com/blogs/news.atom', type: 'RSS', active: 'Y', weight: 1, allow_image: 'Y' },
  { source_name: 'Paddletek Pickleball Official', url: 'https://www.paddletek.com/blogs/news.atom', type: 'RSS', active: 'Y', weight: 1, allow_image: 'Y' },
  { source_name: 'Ronbus Pickleball Official', url: 'https://www.ronbus.com/blogs/news.atom', type: 'RSS', active: 'Y', weight: 1, allow_image: 'Y' },
  { source_name: 'Bread & Butter Pickleball', url: 'https://www.bnbpickleball.com/blogs/news.atom', type: 'RSS', active: 'Y', weight: 1, allow_image: 'Y' },
  { source_name: 'Chorus Pickleball Gear', url: 'https://choruspickleball.com/blogs/news.atom', type: 'RSS', active: 'Y', weight: 2, allow_image: 'Y' },
  { source_name: 'Google News - New Paddles & Gear', url: 'https://news.google.com/rss/search?q=(JOOLA+OR+Selkirk+OR+CRBN+OR+Gearbox+OR+%22Six+Zero%22+OR+Paddletek+OR+Vatic)+pickleball+(paddle+OR+ball+OR+shoe+OR+bag+OR+gear)+when:7d&hl=en-US&gl=US&ceid=US:en', type: 'RSS', active: 'Y', weight: 1, allow_image: 'N' },
];

const sheetRows = items.map(i => i.json);
const existingUrls = new Set(sheetRows.map(r => String(r.url || '').trim()).filter(Boolean));
for (const gs of defaultGearSources) {
  if (!existingUrls.has(gs.url)) {
    sheetRows.push(gs);
  }
}

const active = sheetRows
  .filter(r => String(r.active || '').trim().toUpperCase() === 'Y' && String(r.type || '').trim().toUpperCase() === 'RSS' && r.url);

if (active.length === 0) {
  return [];
}

return active.map(r => ({
  json: {
    source_name: String(r.source_name || '').trim(),
    url: String(r.url || '').trim(),
    weight: Number(r.weight || 2),
    allow_image: String(r.allow_image || 'N').trim().toUpperCase(),
  }
}));"""
                },
            },
            {
                "id": "wf1-rss",
                "name": "Fetch RSS Feed",
                "type": "n8n-nodes-base.rssFeedRead",
                "typeVersion": 1.1,
                "position": [920, 180],
                "onError": "continueErrorOutput",
                "retryOnFail": True,
                "maxTries": 2,
                "waitBetweenTries": 3000,
                "parameters": {
                    "url": "={{ $json.url }}",
                },
            },
            {
                "id": "wf1-rss-err",
                "name": "Log Source Fetch Error",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1160, 320],
                "parameters": {
                    "jsCode": """return $input.all().map(item => ({
  json: {
    _record_type: 'source_error',
    source_name: item.json.source_name || 'Unknown',
    url: item.json.url || '',
    error: item.json.error?.message || 'RSS fetch failed',
  }
}));"""
                },
            },
            {
                "id": "wf1-normalize",
                "name": "Normalize & Clean URL (A1)",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1160, 140],
                "parameters": {
                    "jsCode": """const DROP = /^(utm_|fbclid|gclid|mc_|ref$)/i;
const SEVEN_DAYS_MS = 7 * 24 * 60 * 60 * 1000;
const now = Date.now();

function normalizeUrl(raw) {
  const s = String(raw || '').trim();
  const m = s.match(/^(https?:\\/\\/)([^\\/?#]+)([^?#]*)(\\?[^#]*)?/i);
  if (!m) return null;
  const proto = m[1].toLowerCase();
  const host = m[2].toLowerCase().replace(/^www\\./, '');
  const pathname = m[3] || '';
  const query = m[4] ? m[4].slice(1) : '';
  const kept = query
    ? query.split('&').filter(p => {
        if (!p) return false;
        const key = decodeURIComponent(p.split('=')[0] || '');
        return !DROP.test(key);
      })
    : [];
  const qs = kept.length ? '?' + kept.join('&') : '';
  const cleanUrl = (proto + host + pathname + qs).replace(/\\/$/, '');
  return { cleanUrl, host };
}

// Map source metadata by feed host/name from Filter Active RSS Sources
const sources = $('Filter Active RSS Sources').all().map(i => i.json);

const results = [];
for (const item of $input.all()) {
  const j = item.json || {};
  const rawUrl = j.link || j.guid || '';
  const parsed = normalizeUrl(rawUrl);
  if (!parsed) continue;
  const { cleanUrl, host } = parsed;

  // Filter out articles older than 7 days
  const pubRaw = j.isoDate || j.pubDate || '';
  const pubMs = pubRaw ? Date.parse(pubRaw) : now;
  if (!Number.isNaN(pubMs) && (now - pubMs) > SEVEN_DAYS_MS) {
    continue;
  }

  // Match back to Sources_Config metadata
  const matchedSource = sources.find(s => String(s.url || '').toLowerCase().includes(host)) || {
    source_name: host || 'Unknown',
    weight: 2,
    allow_image: 'N',
  };

  // Ưu tiên lấy toàn bộ bài viết dài từ content:encoded / content:encodedSnippet thay vì contentSnippet (chỉ có 1 câu tóm tắt ngắn)
  const fullHtmlOrText = String(
    j['content:encodedSnippet'] ||
    j['content:encoded'] ||
    j.content ||
    j.contentSnippet ||
    j.summary ||
    ''
  );
  const rawText = fullHtmlOrText
    .replace(/<(script|style)[^>]*>[\\s\\S]*?<\\/\\1>/gi, ' ')
    .replace(/<\\/?(p|div|br|li|h[1-6]|blockquote|tr)[^>]*>/gi, '\\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/[ \\t]+/g, ' ')
    .replace(/\\n{3,}/g, '\\n\\n')
    .trim();

  const htmlBody = String(j['content:encoded'] || j.content || j.summary || '');
  const imgMatch = htmlBody.match(/<img[^>]+src=["']([^"']+)["']/i);
  const rawImage = j.enclosure?.url || j['media:content']?.$?.url || (imgMatch ? imgMatch[1] : '');
  const safeImage = matchedSource.allow_image === 'Y' ? rawImage : '';

  results.push({
    json: {
      _record_type: 'new_article',
      source_url: cleanUrl,
      source_name: matchedSource.source_name,
      weight: Number(matchedSource.weight || 2),
      allow_image: matchedSource.allow_image,
      raw_title: String(j.title || '').trim(),
      raw_content: rawText.slice(0, 8000),
      raw_excerpt: rawText.slice(0, 800),
      image_url: safeImage,
      published_at: Number.isNaN(pubMs) ? new Date().toISOString() : new Date(pubMs).toISOString(),
    }
  });
}
return results;"""
                },
            },
            {
                "id": "wf1-read-queue",
                "name": "Read Content_Queue (All Status)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [680, 440],
                "alwaysOutputData": True,
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "options": {},
                },
            },
            {
                "id": "wf1-tag-existing",
                "name": "Tag Existing Rows",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [920, 440],
                "parameters": {
                    "jsCode": """return $input.all().map(item => ({
  json: {
    _record_type: 'existing_row',
    source_url: String(item.json.source_url || '').trim(),
    raw_title: String(item.json.raw_title || '').trim(),
    created_at: String(item.json.created_at || '').trim(),
    status: String(item.json.status || '').trim(),
  }
}));"""
                },
            },
            {
                "id": "wf1-merge",
                "name": "Merge New & Existing",
                "type": "n8n-nodes-base.merge",
                "typeVersion": 3,
                "position": [1400, 260],
                "parameters": {
                    "mode": "append",
                },
            },
            {
                "id": "wf1-dedup",
                "name": "Dedup URL + Title Jaccard (A2) & Limit 1",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1640, 260],
                "parameters": {
                    "jsCode": """const MAX_CANDIDATES = 3;
const JACCARD_THRESHOLD = 0.6;
const SEVEN_DAYS_MS = 7 * 24 * 60 * 60 * 1000;
const now = Date.now();

const tokens = t => new Set(
  String(t || '')
    .toLowerCase()
    .replace(/[^\\p{L}\\p{N}\\s]/gu, ' ')
    .split(/\\s+/)
    .filter(w => w.length > 2)
);

const jaccard = (a, b) => {
  if (a.size === 0 || b.size === 0) return 0;
  const inter = [...a].filter(x => b.has(x)).length;
  return inter / ((a.size + b.size - inter) || 1);
};

const all = $input.all().map(i => i.json);
const existing = all.filter(r => r._record_type === 'existing_row');
const incoming = all.filter(r => r._record_type === 'new_article');

// Layer 1: Exact normalized URL set across ALL statuses (including Rejected & Expired)
const seenUrls = new Set(existing.map(r => r.source_url).filter(Boolean));

// Layer 2: Recent titles (last 7 days) for Jaccard topic dedup
const recentTitleSets = existing
  .filter(r => {
    if (!r.raw_title) return false;
    if (!r.created_at) return true;
    const ms = Date.parse(r.created_at);
    return Number.isNaN(ms) || (now - ms) <= SEVEN_DAYS_MS;
  })
  .map(r => tokens(r.raw_title));

// Sort incoming by source weight ASC (1 = highest priority), then newest published_at DESC
incoming.sort((a, b) => {
  if (a.weight !== b.weight) return a.weight - b.weight;
  return Date.parse(b.published_at || 0) - Date.parse(a.published_at || 0);
});

// Round-robin across sources so multiple sources get fair representation
const bySource = new Map();
for (const art of incoming) {
  if (!art.source_url || seenUrls.has(art.source_url)) continue;
  const key = art.source_name || 'Unknown';
  if (!bySource.has(key)) bySource.set(key, []);
  bySource.get(key).push(art);
}
const balanced = [];
let added = true;
while (added) {
  added = false;
  for (const list of bySource.values()) {
    if (list.length > 0) {
      balanced.push(list.shift());
      added = true;
    }
  }
}

const outDuplicates = [];
const candidates = [];

for (const art of balanced) {
  if (!art.source_url || seenUrls.has(art.source_url)) {
    continue;
  }
  seenUrls.add(art.source_url);

  const artTokens = tokens(art.raw_title);
  const isDupTopic = recentTitleSets.some(tSet => jaccard(artTokens, tSet) >= JACCARD_THRESHOLD);

  if (isDupTopic) {
    outDuplicates.push({
      json: {
        ...art,
        _action: 'reject_duplicate',
        score: 0,
        score_reason: 'duplicate_topic',
        status: 'Rejected',
        created_at: new Date().toISOString(),
      }
    });
    continue;
  }

  if (candidates.length < MAX_CANDIDATES) {
    recentTitleSets.push(artTokens);
    candidates.push(art);
  }
}

const outToAi = candidates.length > 0
  ? [{
      json: {
        ...candidates[0],
        _action: 'evaluate_ai',
        _attempt: 1,
        _remaining_candidates: candidates.slice(1),
      }
    }]
  : [];

return [...outDuplicates, ...outToAi];"""
                },
            },
            {
                "id": "wf1-if-dup",
                "name": "Is Duplicate Topic?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1880, 260],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-dup",
                                "leftValue": "={{ $json._action }}",
                                "rightValue": "reject_duplicate",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf1-append-dup",
                "name": "Append Rejected (Duplicate)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [2140, 120],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "append",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "source_name": "={{ $json.source_name }}",
                        "raw_title": "={{ $json.raw_title }}",
                        "created_at": "={{ $json.created_at }}",
                        "score": "={{ $json.score }}",
                        "score_reason": "={{ $json.score_reason }}",
                        "status": "Rejected",
                    }),
                    "options": {},
                },
            },
            {
                "id": "wf1-select-candidate",
                "name": "Select 1 Candidate to Generate",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [2020, 380],
                "parameters": {
                    "jsCode": """// Luôn chỉ xuất đúng 1 bài viết mỗi lượt để tiết kiệm RAM/CPU khi gọi Ollama
const item = $input.first();
if (!item) return [];
return [{ json: item.json }];"""
                },
            },
            {
                "id": "wf1-fetch-full-page",
                "name": "Fetch Full Article Web Page",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [2130, 380],
                "onError": "continueRegularOutput",
                "parameters": {
                    "method": "GET",
                    "url": "={{ $json.source_url }}",
                    "sendHeaders": True,
                    "headerParameters": {
                        "parameters": [
                            {
                                "name": "User-Agent",
                                "value": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                            }
                        ]
                    },
                    "options": {
                        "timeout": 10000,
                        "response": {
                            "response": {
                                "responseFormat": "text",
                                "outputPropertyName": "fullPageHtml",
                            }
                        },
                    },
                },
            },
            {
                "id": "wf1-enrich-content",
                "name": "Enrich Full Article Text",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [2240, 380],
                "parameters": {
                    "jsCode": """const src = $('Select 1 Candidate to Generate').first()?.json || {};
const pageHtml = String($input.first()?.json?.fullPageHtml || '');

let fullContent = String(src.raw_content || '').trim();

// Nếu RSS chỉ trả về đoạn ngắn (< 1200 ký tự) và tải được trang gốc, trích xuất thêm nội dung bài báo từ HTML
if (fullContent.length < 1200 && pageHtml.length > 500) {
  const articleMatch = pageHtml.match(/<article[^>]*>([\\s\\S]*?)<\\/article>/i) || pageHtml.match(/<main[^>]*>([\\s\\S]*?)<\\/main>/i);
  const targetHtml = articleMatch ? articleMatch[1] : pageHtml;
  const paragraphs = [];
  const pRegex = /<(p|h2|h3|li|blockquote)[^>]*>([\\s\\S]*?)<\\/\\1>/gi;
  let m;
  while ((m = pRegex.exec(targetHtml)) !== null) {
    const txt = m[2]
      .replace(/<[^>]+>/g, ' ')
      .replace(/&nbsp;|&#160;/g, ' ')
      .replace(/&amp;/g, '&')
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/\\s+/g, ' ')
      .trim();
    if (txt.length >= 35 && !/cookie|privacy policy|subscribe|newsletter|all rights reserved/i.test(txt)) {
      paragraphs.push(txt);
    }
  }
  const extracted = paragraphs.join('\\n\\n').slice(0, 8000);
  if (extracted.length > fullContent.length) {
    fullContent = extracted;
  }
}

return [{
  json: {
    ...src,
    raw_content: fullContent.slice(0, 8000),
  }
}];"""
                },
            },
            {
                "id": "wf1-ollama-http",
                "name": "Ollama AI Score & Edit (JSON)",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [2360, 380],
                "retryOnFail": True,
                "maxTries": 3,
                "waitBetweenTries": 3000,
                "parameters": {
                    "method": "POST",
                    "url": "={{ ($env.OLLAMA_BASE_URL || 'http://ollama:11434').replace(/\\/$/, '') + '/api/chat' }}",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": "={{ JSON.stringify({ model: $env.OLLAMA_MODEL || 'qwen3:14b', stream: false, think: false, format: 'json', options: { temperature: 0.45, num_ctx: 6144, num_predict: 2400 }, messages: [ { role: 'system', content: " + json.dumps(SYSTEM_PROMPT_V3 + "\n\nTrả về ĐÚNG JSON object có các key:\n- score (int 1-10 theo Bước 5)\n- score_reason (string giải thích điểm chấm)\n- category (\"Kiến thức / Kỹ thuật\" | \"Tin tức / Giải đấu\" | \"Sản phẩm / Review\" | \"Cộng đồng / Câu chuyện\" | \"Khuyến mãi / Sự kiện shop\" | \"Khác\")\n- key_facts (array of strings: liệt kê đầy đủ từng dữ kiện, từng mẹo/bước cụ thể theo Bước 1)\n- caption (string: đúng cấu trúc Bước 4: HOOK -> [English below] -> BẢN TIẾNG VIỆT -> ----------------------------------------- -> BẢN TIẾNG ANH -> Nguồn / Source & Hashtag -> Chân bài thông tin shop 11 SPORT)\n- first_comment (string chứa link gốc).") + " }, { role: 'user', content: `Nguồn: ${$json.source_name}\\nLink gốc: ${$json.source_url}\\nNgày đăng: ${$json.published_at}\\nTiêu đề: ${$json.raw_title}\\n\\nTOÀN BỘ NỘI DUNG BÀI NGUỒN:\\n${$json.raw_content}` } ] }) }}",
                    "options": {
                        "timeout": 600000,
                        "batching": {
                            "batch": {
                                "batchSize": 1,
                                "batchInterval": 1000,
                            }
                        },
                    },
                },
            },
            {
                "id": "wf1-prep-row",
                "name": "Prepare Content_Queue Row",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [2460, 380],
                "parameters": {
                    "jsCode": """const raw = $input.first()?.json || {};
const src = $('Select 1 Candidate to Generate').first()?.json || {};

let ai = raw.output || raw;
const contentStr = raw.message?.content || raw.response || '';
if (contentStr) {
  try {
    const cleaned = String(contentStr).replace(/^```json\\s*/i, '').replace(/```$/,'').trim();
    ai = JSON.parse(cleaned);
  } catch (e) {
    ai = {};
  }
}

function formatCaption(rawCaption) {
  let c = String(rawCaption || '').replace(/\\*\\*/g, '').trim();
  if (!c) return '';

  // Chuẩn hóa đường kẻ phân cách Việt - Anh thành -----------------------------------------
  c = c.replace(/\\n---\\n/g, '\\n-----------------------------------------\\n');

  const lines = c.split(/\\r?\\n/).map(l => l.trimEnd());
  const nonEmptyIdx = lines.findIndex(l => l.trim().length > 0);
  if (nonEmptyIdx === -1) return c;

  // Tìm vị trí dòng '[English below]' hoặc 'English below' nếu AI đặt sau Hook (1-2 dòng)
  const ebRe = /^\\[?english\\s+below\\]?\\s*:?$/i;
  const ebIdx = lines.findIndex(l => ebRe.test(l.trim()));
  let hookLines = [];
  let restLines = [];

  if (ebIdx > 0 && ebIdx <= 3) {
    hookLines = lines.slice(0, ebIdx).filter(l => l.trim().length > 0);
    restLines = lines.slice(ebIdx + 1).filter(l => !ebRe.test(l.trim()));
  } else {
    hookLines = [lines[nonEmptyIdx].trim()];
    restLines = lines.slice(nonEmptyIdx + 1).filter(l => !ebRe.test(l.trim()));
  }

  while (restLines.length > 0 && restLines[0].trim() === '') {
    restLines.shift();
  }

  let body = [...hookLines, '[English below]', '', ...restLines].join('\\n').replace(/\\n{3,}/g, '\\n\\n').trim();

  // Chỉ xóa phần chân bài shop nếu AI tự sinh ở cuối (bắt đầu từ dòng kẻ ngay trước icon shop hoặc chữ 11 SPORT, KHÔNG đụng vào đường kẻ phân cách Việt - Anh)
  body = body.replace(/\\n*(?:[─—\\-]{5,}\\s*\\n+)?(?:🏪|🏠)?\\s*11\\s*SPORT[\\s\\S]{0,200}$/i, '').trim();

  const shopFooter = [
    '──────────────',
    '🏪 11 SPORT – Pickleball Shop',
    '📍 24 Tố Hữu, Đà Nẵng',
    '📞 076 576 3456',
    '⏰ 08:00 – 21:00',
  ].join('\\n');

  return `${body}\\n\\n${shopFooter}`;
}

const score = Number(ai.score || 0);
const keyFacts = Array.isArray(ai.key_facts)
  ? ai.key_facts.map(f => String(f).trim().startsWith('-') ? String(f).trim() : '- ' + String(f).trim()).join('\\n')
  : String(ai.key_facts || '');
const allowImg = String(src.allow_image || 'N').toUpperCase() === 'Y';
const imgUrl = allowImg ? String(src.image_url || '') : '';
const imgStatus = (allowImg && imgUrl) ? 'Press_OK' : 'Unchecked';
const priority = score >= 9 ? 1 : (score >= 7 ? 2 : 3);
let firstComment = String(ai.first_comment || '').trim();
if (src.source_url && !firstComment.includes(src.source_url)) {
  firstComment = `Xem bài viết gốc tại / Read full article: ${src.source_url}`;
}

return [{
  json: {
    source_url: src.source_url || '',
    source_name: src.source_name || '',
    category: ai.category || 'Kiến thức / Kỹ thuật',
    raw_title: src.raw_title || '',
    raw_excerpt: src.raw_excerpt || '',
    created_at: new Date().toISOString(),
    score,
    score_reason: ai.score_reason || '',
    key_facts: keyFacts,
    ai_caption: formatCaption(ai.caption),
    first_comment: firstComment,
    image_url: imgUrl,
    image_status: imgStatus,
    image_credit: '',
    is_affiliate: 'No',
    status: score >= 6 ? 'Pending' : 'Rejected',
    priority,
    approved_at: '',
    expires_at: '',
    retry_count: 0,
    error_message: '',
    _attempt: Number(src._attempt || 1),
    _remaining_candidates: Array.isArray(src._remaining_candidates) ? src._remaining_candidates : [],
  }
}];"""
                },
            },
            {
                "id": "wf1-if-score",
                "name": "Score >= 6?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [2680, 380],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-score",
                                "leftValue": "={{ $json.score }}",
                                "rightValue": 6,
                                "operator": {"type": "number", "operation": "gte"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf1-append-pending",
                "name": "Append Pending Row",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [2940, 280],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "append",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "source_name": "={{ $json.source_name }}",
                        "category": "={{ $json.category }}",
                        "raw_title": "={{ $json.raw_title }}",
                        "raw_excerpt": "={{ $json.raw_excerpt }}",
                        "created_at": "={{ $json.created_at }}",
                        "score": "={{ $json.score }}",
                        "score_reason": "={{ $json.score_reason }}",
                        "key_facts": "={{ $json.key_facts }}",
                        "ai_caption": "={{ $json.ai_caption }}",
                        "first_comment": "={{ $json.first_comment }}",
                        "image_url": "={{ $json.image_url }}",
                        "image_status": "={{ $json.image_status }}",
                        "image_credit": "={{ $json.image_credit }}",
                        "is_affiliate": "={{ $json.is_affiliate }}",
                        "status": "Pending",
                        "priority": "={{ $json.priority }}",
                        "retry_count": 0,
                    }),
                    "options": {},
                },
            },
            {
                "id": "wf1-append-rejected",
                "name": "Append Rejected (Low Score)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [2940, 500],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "append",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "source_name": "={{ $json.source_name }}",
                        "raw_title": "={{ $json.raw_title }}",
                        "created_at": "={{ $json.created_at }}",
                        "score": "={{ $json.score }}",
                        "score_reason": "={{ $json.score_reason }}",
                        "status": "Rejected",
                    }),
                    "options": {},
                },
            },
            {
                "id": "wf1-next-candidate",
                "name": "Next Candidate If Score < 6",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [3200, 500],
                "parameters": {
                    "jsCode": """const prev = $('Prepare Content_Queue Row').first()?.json || {};
const remaining = Array.isArray(prev._remaining_candidates) ? prev._remaining_candidates : [];
if (remaining.length === 0) {
  return [];
}
const nextArt = remaining[0];
return [{
  json: {
    ...nextArt,
    _action: 'evaluate_ai',
    _attempt: Number(prev._attempt || 1) + 1,
    _remaining_candidates: remaining.slice(1),
  }
}];"""
                },
            },
            {
                "id": "wf1-format-zalo",
                "name": "Format Pending Zalo Cards",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [3200, 280],
                "parameters": {
                    "jsCode": """const items = $input.all().map(i => i.json).filter(r => r && r.source_url);
if (items.length === 0) return [];

const out = [];
items.forEach((r, idx) => {
  const facts = String(r.key_facts || '').trim();
  const imgLine = r.image_url ? `🖼️ Ảnh: ${r.image_url}` : '🖼️ Ảnh: (Chưa có — nhớ thêm nếu cần)';
  const header = [
    `📝 BÀI MỚI CHỜ DUYỆT (#${idx + 1}) | Điểm: ${r.score}/10`,
    `📂 ${r.category} | Nguồn: ${r.source_name}`,
    `📰 ${r.raw_title}`,
    facts ? `📌 Dữ kiện:\\n${facts}` : '',
    imgLine,
    `🔗 Gốc: ${r.source_url}`,
    '---',
  ].filter(Boolean).join('\\n');

  const capText = String(r.ai_caption || '').trim();
  const fullText = `${header}\\n${capText}`;
  const MAX_LEN = 1850;
  if (fullText.length <= MAX_LEN) {
    out.push({ json: { text: fullText } });
    return;
  }

  // Nếu vượt quá 1 tin nhắn Zalo, tách sạch tại ranh giới Header và Caption (không cắt giữa Hook & nội dung)
  if (header.length <= MAX_LEN) {
    out.push({ json: { text: header } });
    if (capText.length <= MAX_LEN) {
      out.push({ json: { text: capText } });
      return;
    }
    const splitMarker = '\\n-----------------------------------------\\n';
    const sepIdx = capText.indexOf(splitMarker);
    if (sepIdx > 0 && sepIdx <= MAX_LEN) {
      out.push({ json: { text: capText.slice(0, sepIdx).trim() } });
      out.push({ json: { text: capText.slice(sepIdx + 1).trim().slice(0, 1950) } });
      return;
    }
  }

  const lines = fullText.split('\\n');
  let chunk = '';
  const chunks = [];
  for (const line of lines) {
    if ((chunk.length + line.length + 1) > MAX_LEN && chunk.length > 0) {
      chunks.push(chunk);
      chunk = line;
    } else {
      chunk = chunk ? `${chunk}\\n${line}` : line;
    }
  }
  if (chunk) chunks.push(chunk);

  chunks.forEach((c, cIdx) => {
    const prefix = chunks.length > 1 && cIdx > 0 ? `📝 (Tiếp theo phần ${cIdx + 1}/${chunks.length})\\n` : '';
    out.push({ json: { text: `${prefix}${c}`.slice(0, 1950) } });
  });
});

return out;"""
                },
            },
            {
                "id": "wf1-zalo",
                "name": "Send Zalo Pending Card",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [3440, 280],
                "retryOnFail": True,
                "maxTries": 2,
                "waitBetweenTries": 3000,
                "parameters": {
                    "method": "POST",
                    "url": "=https://bot-api.zaloplatforms.com/bot{{ $env.ZALO_BOT_TOKEN }}/sendMessage",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: $json.text }) }}",
                    "options": {
                        "batching": {
                            "batch": {
                                "batchSize": 1,
                                "batchInterval": 600,
                            }
                        }
                    },
                },
            },
        ],
        "connections": {
            "Schedule 07,11,15,19h VN": {
                "main": [[
                    {"node": "Read Sources_Config", "type": "main", "index": 0},
                    {"node": "Read Content_Queue (All Status)", "type": "main", "index": 0},
                ]]
            },
            "Read Sources_Config": {
                "main": [[{"node": "Filter Active RSS Sources", "type": "main", "index": 0}]]
            },
            "Filter Active RSS Sources": {
                "main": [[{"node": "Fetch RSS Feed", "type": "main", "index": 0}]]
            },
            "Fetch RSS Feed": {
                "main": [
                    [{"node": "Normalize & Clean URL (A1)", "type": "main", "index": 0}],
                    [{"node": "Log Source Fetch Error", "type": "main", "index": 0}],
                ]
            },
            "Normalize & Clean URL (A1)": {
                "main": [[{"node": "Merge New & Existing", "type": "main", "index": 0}]]
            },
            "Read Content_Queue (All Status)": {
                "main": [[{"node": "Tag Existing Rows", "type": "main", "index": 0}]]
            },
            "Tag Existing Rows": {
                "main": [[{"node": "Merge New & Existing", "type": "main", "index": 1}]]
            },
            "Merge New & Existing": {
                "main": [[{"node": "Dedup URL + Title Jaccard (A2) & Limit 1", "type": "main", "index": 0}]]
            },
            "Dedup URL + Title Jaccard (A2) & Limit 1": {
                "main": [[{"node": "Is Duplicate Topic?", "type": "main", "index": 0}]]
            },
            "Is Duplicate Topic?": {
                "main": [
                    [{"node": "Append Rejected (Duplicate)", "type": "main", "index": 0}],
                    [{"node": "Select 1 Candidate to Generate", "type": "main", "index": 0}],
                ]
            },
            "Select 1 Candidate to Generate": {
                "main": [[{"node": "Fetch Full Article Web Page", "type": "main", "index": 0}]]
            },
            "Fetch Full Article Web Page": {
                "main": [[{"node": "Enrich Full Article Text", "type": "main", "index": 0}]]
            },
            "Enrich Full Article Text": {
                "main": [[{"node": "Ollama AI Score & Edit (JSON)", "type": "main", "index": 0}]]
            },
            "Ollama AI Score & Edit (JSON)": {
                "main": [[{"node": "Prepare Content_Queue Row", "type": "main", "index": 0}]]
            },
            "Prepare Content_Queue Row": {
                "main": [[{"node": "Score >= 6?", "type": "main", "index": 0}]]
            },
            "Score >= 6?": {
                "main": [
                    [{"node": "Append Pending Row", "type": "main", "index": 0}],
                    [{"node": "Append Rejected (Low Score)", "type": "main", "index": 0}],
                ]
            },
            "Append Rejected (Low Score)": {
                "main": [[{"node": "Next Candidate If Score < 6", "type": "main", "index": 0}]]
            },
            "Next Candidate If Score < 6": {
                "main": [[{"node": "Select 1 Candidate to Generate", "type": "main", "index": 0}]]
            },
            "Append Pending Row": {
                "main": [[{"node": "Format Pending Zalo Cards", "type": "main", "index": 0}]]
            },
            "Format Pending Zalo Cards": {
                "main": [[{"node": "Send Zalo Pending Card", "type": "main", "index": 0}]]
            },
        },
    }


def build_wf2():
    return {
        "name": "WF2 - Publish to Facebook (v3)",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "wf2-sticky",
                "name": "Ghi chú WF2",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [180, -40],
                "parameters": {
                    "content": "### WF2 — Đăng ngay khi có bài Approved (Mỗi 15 phút)\n• **KHÓA CHỐNG SPAM:** Luôn `Limit = 1`, chọn bài **điểm `score` cao nhất** (`priority` tăng dần → `score` giảm dần → `approved_at` tăng dần).\n• **CHỐNG ĐĂNG TRÙNG:** Khóa `Posting` → đăng `/photos` hoặc `/feed` → ghi `Posted_NoComment` ngay → Wait 15s → First Comment → `Posted`.",
                    "height": 200,
                    "width": 760,
                    "color": 3,
                },
            },
            {
                "id": "wf2-schedule",
                "name": "Schedule Every 15m",
                "type": "n8n-nodes-base.scheduleTrigger",
                "typeVersion": 1.2,
                "position": [200, 280],
                "parameters": {
                    "rule": {
                        "interval": [
                            {
                                "field": "cronExpression",
                                "expression": "*/15 * * * *",
                            }
                        ]
                    }
                },
            },
            {
                "id": "wf2-get-approved",
                "name": "Get Approved Rows",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [440, 280],
                "alwaysOutputData": True,
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "filtersUI": {
                        "values": [
                            {
                                "lookupColumn": "status",
                                "lookupValue": "Approved",
                            }
                        ]
                    },
                    "options": {},
                },
            },
            {
                "id": "wf2-select-one",
                "name": "Select Top 1 Valid Article",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [680, 280],
                "parameters": {
                    "jsCode": """const now = Date.now();
const rows = $input.all()
  .map(i => i.json)
  .filter(r => String(r.status || '').trim() === 'Approved' && r.source_url)
  .filter(r => {
    if (!r.expires_at) return true;
    const exp = Date.parse(r.expires_at);
    return Number.isNaN(exp) || exp > now;
  });

if (rows.length === 0) {
  return [{ json: { _empty: true } }];
}

rows.sort((a, b) => {
  const pa = Number(a.priority || 3);
  const pb = Number(b.priority || 3);
  if (pa !== pb) return pa - pb;
  const sa = Number(a.score || 0);
  const sb = Number(b.score || 0);
  if (sa !== sb) return sb - sa;
  const aa = Date.parse(a.approved_at || a.created_at || 0) || 0;
  const ab = Date.parse(b.approved_at || b.created_at || 0) || 0;
  return aa - ab;
});

// HARD LIMIT = 1 (Anti-spam lock)
const chosen = rows[0];
return [{
  json: {
    ...chosen,
    _empty: false,
    next_retry_count: Number(chosen.retry_count || 0) + 1,
  }
}];"""
                },
            },
            {
                "id": "wf2-if-empty",
                "name": "Has Article?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [920, 280],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-not-empty",
                                "leftValue": "={{ $json._empty }}",
                                "rightValue": False,
                                "operator": {"type": "boolean", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            zalo_send_node(
                "wf2-notify-empty",
                "Notify Empty Queue (Zalo)",
                [1160, 460],
                "'ℹ️ Hết bài đã duyệt (Approved) trong kho Pickleball. Vui lòng vào Google Sheet duyệt thêm bài!'",
            ),
            {
                "id": "wf2-lock-posting",
                "name": "Lock Row (Status = Posting)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1160, 220],
                "credentials": GSHEETS_CRED,
                "onError": "continueErrorOutput",
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "status": "Posting",
                        "retry_count": "={{ $json.next_retry_count }}",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            {
                "id": "wf2-if-image",
                "name": "Has Valid Image?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1400, 220],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-img-url",
                                "leftValue": "={{ $('Select Top 1 Valid Article').item.json.image_url }}",
                                "rightValue": "",
                                "operator": {"type": "string", "operation": "notEmpty"},
                            },
                            {
                                "id": "cond-img-status",
                                "leftValue": "={{ $('Select Top 1 Valid Article').item.json.image_status }}",
                                "rightValue": "^(Own|Press_OK)$",
                                "operator": {"type": "string", "operation": "regex"},
                            },
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf2-download-img",
                "name": "Download Image Binary",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [1660, 120],
                "onError": "continueErrorOutput",
                "retryOnFail": True,
                "maxTries": 2,
                "waitBetweenTries": 3000,
                "parameters": {
                    "method": "GET",
                    "url": "={{ $('Select Top 1 Valid Article').item.json.image_url }}",
                    "sendHeaders": True,
                    "headerParameters": {
                        "parameters": [
                            {
                                "name": "User-Agent",
                                "value": "Mozilla/5.0 (compatible; 11SportPickleballBot/1.0)",
                            }
                        ]
                    },
                    "options": {
                        "response": {
                            "response": {
                                "responseFormat": "file",
                                "outputPropertyName": "data",
                            }
                        }
                    },
                },
            },
            {
                "id": "wf2-upload-photo",
                "name": "Publish Photo (/photos)",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [1920, 80],
                "credentials": FB_CRED,
                "onError": "continueErrorOutput",
                "parameters": {
                    "method": "POST",
                    "url": "https://graph.facebook.com/v22.0/me/photos",
                    "authentication": "predefinedCredentialType",
                    "nodeCredentialType": "facebookGraphApi",
                    "sendBody": True,
                    "contentType": "multipart-form-data",
                    "bodyParameters": {
                        "parameters": [
                            {
                                "parameterType": "formBinaryData",
                                "name": "source",
                                "inputDataFieldName": "data",
                            },
                            {
                                "parameterType": "formData",
                                "name": "message",
                                "value": "={{ $('Select Top 1 Valid Article').item.json.ai_caption }}",
                            },
                        ]
                    },
                    "options": {},
                },
            },
            {
                "id": "wf2-if-fallback",
                "name": "Image Failed: Fallback Text?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1920, 260],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-cat",
                                "leftValue": "={{ $('Select Top 1 Valid Article').item.json.category }}",
                                "rightValue": "Review vợt",
                                "operator": {"type": "string", "operation": "notEquals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf2-publish-feed",
                "name": "Publish Text Only (/feed)",
                "type": "n8n-nodes-base.facebookGraphApi",
                "typeVersion": 1,
                "position": [2160, 280],
                "credentials": FB_CRED,
                "onError": "continueErrorOutput",
                "parameters": {
                    "httpRequestMethod": "POST",
                    "graphApiVersion": "v22.0",
                    "node": "me",
                    "edge": "feed",
                    "options": {
                        "queryParameters": {
                            "parameter": [
                                {
                                    "name": "message",
                                    "value": "={{ $('Select Top 1 Valid Article').item.json.ai_caption }}",
                                }
                            ]
                        }
                    },
                },
            },
            {
                "id": "wf2-extract-postid",
                "name": "Extract fb_post_id",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [2420, 180],
                "parameters": {
                    "jsCode": """const resp = $input.first().json || {};
const article = $('Select Top 1 Valid Article').first().json || {};
// /photos returns both id (photo_id) and post_id; /feed returns id
const fb_post_id = resp.post_id || resp.id || '';
if (!fb_post_id) {
  throw new Error('Facebook API did not return post_id or id: ' + JSON.stringify(resp));
}
return [{
  json: {
    source_url: article.source_url,
    first_comment: String(article.first_comment || '').trim(),
    fb_post_id,
    posted_at: new Date().toISOString(),
  }
}];"""
                },
            },
            {
                "id": "wf2-save-nocomment",
                "name": "Save Posted_NoComment Immediately",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [2660, 180],
                "credentials": GSHEETS_CRED,
                "onError": "continueErrorOutput",
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "fb_post_id": "={{ $json.fb_post_id }}",
                        "posted_at": "={{ $json.posted_at }}",
                        "status": "Posted_NoComment",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            zalo_send_node(
                "wf2-urgent-sheet-err",
                "Urgent Zalo: Post Published But Sheet Failed",
                [2920, 380],
                "'🚨 KHẨN: Bài ĐÃ đăng lên Facebook (fb_post_id: ' + $('Extract fb_post_id').item.json.fb_post_id + ') nhưng ghi Google Sheet lỗi! Hãy cập nhật tay ngay để tránh đăng trùng.'",
            ),
            {
                "id": "wf2-wait-15s",
                "name": "Wait 15s for FB Indexing",
                "type": "n8n-nodes-base.wait",
                "typeVersion": 1.1,
                "position": [2920, 140],
                "parameters": {
                    "amount": 15,
                    "unit": "seconds",
                },
            },
            {
                "id": "wf2-if-comment",
                "name": "Has First Comment?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [3140, 140],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-comment",
                                "leftValue": "={{ $('Extract fb_post_id').item.json.first_comment }}",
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
                "id": "wf2-post-comment",
                "name": "Post First Comment",
                "type": "n8n-nodes-base.facebookGraphApi",
                "typeVersion": 1,
                "position": [3380, 60],
                "credentials": FB_CRED,
                "onError": "continueErrorOutput",
                "parameters": {
                    "httpRequestMethod": "POST",
                    "graphApiVersion": "v22.0",
                    "node": "={{ $('Extract fb_post_id').item.json.fb_post_id }}",
                    "edge": "comments",
                    "options": {
                        "queryParameters": {
                            "parameter": [
                                {
                                    "name": "message",
                                    "value": "={{ $('Extract fb_post_id').item.json.first_comment }}",
                                }
                            ]
                        }
                    },
                },
            },
            {
                "id": "wf2-mark-posted-ok",
                "name": "Mark Posted (Comment OK)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [3640, 20],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $('Extract fb_post_id').item.json.source_url }}",
                        "status": "Posted",
                        "comment_status": "OK",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            {
                "id": "wf2-mark-comment-failed",
                "name": "Keep Posted_NoComment (Comment Failed)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [3640, 180],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $('Extract fb_post_id').item.json.source_url }}",
                        "status": "Posted_NoComment",
                        "comment_status": "Failed",
                        "error_message": "={{ $json.error?.message || 'Comment API failed' }}",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            {
                "id": "wf2-mark-skipped",
                "name": "Mark Posted (Comment Skipped)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [3380, 280],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $('Extract fb_post_id').item.json.source_url }}",
                        "status": "Posted",
                        "comment_status": "Skipped",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            zalo_send_node(
                "wf2-notify-published",
                "Notify Zalo Published Link",
                [3900, 140],
                "'🎉 ĐÃ ĐĂNG BÀI LÊN FACEBOOK!\\n📰 ' + $('Select Top 1 Valid Article').item.json.raw_title + '\\n💬 Comment: ' + ($json.comment_status || 'OK') + '\\n🔗 Link bài viết: https://www.facebook.com/' + $('Extract fb_post_id').item.json.fb_post_id",
            ),
            {
                "id": "wf2-mark-error",
                "name": "Mark Row Error (Pre-Publish)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [2420, 480],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $('Select Top 1 Valid Article').item.json.source_url }}",
                        "status": "Error",
                        "error_message": "={{ ($json.error && $json.error.description) ? $json.error.description : ($json.error && $json.error.message ? $json.error.message : (typeof $json.error === 'string' ? $json.error : 'Pre-publish error')) }}",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            zalo_send_node(
                "wf2-notify-error",
                "Notify Zalo Pre-Publish Error",
                [2680, 480],
                "'🚨 ĐĂNG BÀI THẤT BẠI (WF2)!\\n📰 ' + $('Select Top 1 Valid Article').item.json.raw_title + '\\n❌ Lỗi: ' + ($json.error_message || 'Kiểm tra Facebook Token / ảnh')",
            ),
        ],
        "connections": {
            "Schedule Every 15m": {
                "main": [[{"node": "Get Approved Rows", "type": "main", "index": 0}]]
            },
            "Get Approved Rows": {
                "main": [[{"node": "Select Top 1 Valid Article", "type": "main", "index": 0}]]
            },
            "Select Top 1 Valid Article": {
                "main": [[{"node": "Has Article?", "type": "main", "index": 0}]]
            },
            "Has Article?": {
                "main": [
                    [{"node": "Lock Row (Status = Posting)", "type": "main", "index": 0}],
                    [],
                ]
            },
            "Lock Row (Status = Posting)": {
                "main": [
                    [{"node": "Has Valid Image?", "type": "main", "index": 0}],
                    [{"node": "Mark Row Error (Pre-Publish)", "type": "main", "index": 0}],
                ]
            },
            "Has Valid Image?": {
                "main": [
                    [{"node": "Download Image Binary", "type": "main", "index": 0}],
                    [{"node": "Publish Text Only (/feed)", "type": "main", "index": 0}],
                ]
            },
            "Download Image Binary": {
                "main": [
                    [{"node": "Publish Photo (/photos)", "type": "main", "index": 0}],
                    [{"node": "Image Failed: Fallback Text?", "type": "main", "index": 0}],
                ]
            },
            "Image Failed: Fallback Text?": {
                "main": [
                    [{"node": "Publish Text Only (/feed)", "type": "main", "index": 0}],
                    [{"node": "Mark Row Error (Pre-Publish)", "type": "main", "index": 0}],
                ]
            },
            "Publish Photo (/photos)": {
                "main": [
                    [{"node": "Extract fb_post_id", "type": "main", "index": 0}],
                    [{"node": "Mark Row Error (Pre-Publish)", "type": "main", "index": 0}],
                ]
            },
            "Publish Text Only (/feed)": {
                "main": [
                    [{"node": "Extract fb_post_id", "type": "main", "index": 0}],
                    [{"node": "Mark Row Error (Pre-Publish)", "type": "main", "index": 0}],
                ]
            },
            "Extract fb_post_id": {
                "main": [[{"node": "Save Posted_NoComment Immediately", "type": "main", "index": 0}]]
            },
            "Save Posted_NoComment Immediately": {
                "main": [
                    [{"node": "Wait 15s for FB Indexing", "type": "main", "index": 0}],
                    [{"node": "Urgent Zalo: Post Published But Sheet Failed", "type": "main", "index": 0}],
                ]
            },
            "Wait 15s for FB Indexing": {
                "main": [[{"node": "Has First Comment?", "type": "main", "index": 0}]]
            },
            "Has First Comment?": {
                "main": [
                    [{"node": "Post First Comment", "type": "main", "index": 0}],
                    [{"node": "Mark Posted (Comment Skipped)", "type": "main", "index": 0}],
                ]
            },
            "Post First Comment": {
                "main": [
                    [{"node": "Mark Posted (Comment OK)", "type": "main", "index": 0}],
                    [{"node": "Keep Posted_NoComment (Comment Failed)", "type": "main", "index": 0}],
                ]
            },
            "Mark Posted (Comment OK)": {
                "main": [[{"node": "Notify Zalo Published Link", "type": "main", "index": 0}]]
            },
            "Mark Posted (Comment Skipped)": {
                "main": [[{"node": "Notify Zalo Published Link", "type": "main", "index": 0}]]
            },
            "Keep Posted_NoComment (Comment Failed)": {
                "main": [[{"node": "Notify Zalo Published Link", "type": "main", "index": 0}]]
            },
            "Mark Row Error (Pre-Publish)": {
                "main": [[{"node": "Notify Zalo Pre-Publish Error", "type": "main", "index": 0}]]
            },
        },
    }


def build_wf3():
    return {
        "name": "WF3 - Cleanup & Analytics (v3)",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "wf3-sticky",
                "name": "Ghi chú WF3",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [180, -40],
                "parameters": {
                    "content": "### WF3 — Dọn dẹp & Đo hiệu quả (06:30 VN hằng ngày)\n• Đánh dấu `Expired` cho bài `Approved` quá `expires_at` hoặc `Pending` quá 3 ngày.\n• Tự động **xóa các bài `Rejected` quá 7 ngày** khỏi Sheet (sắp xếp `row_number` giảm dần để không lệch dòng, vừa dọn sạch vừa tránh `WF1` quét lại).\n• Cảnh báo qua Zalo nếu có bài treo ở `Posting` (> 30 phút) hoặc kho `Approved < 2`.\n• Lấy `reach_24h` & `engagement_24h` cho bài `Posted` đủ 24 giờ.\n• Chủ nhật hằng tuần: gửi báo cáo tổng hợp qua Zalo.",
                    "height": 220,
                    "width": 760,
                    "color": 6,
                },
            },
            {
                "id": "wf3-schedule",
                "name": "Schedule 06:30 VN",
                "type": "n8n-nodes-base.scheduleTrigger",
                "typeVersion": 1.2,
                "position": [200, 280],
                "parameters": {
                    "rule": {
                        "interval": [
                            {
                                "field": "cronExpression",
                                "expression": "30 6 * * *",
                            }
                        ]
                    }
                },
            },
            {
                "id": "wf3-read-queue",
                "name": "Read Content_Queue (WF3)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [440, 280],
                "alwaysOutputData": True,
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "options": {},
                },
            },
            {
                "id": "wf3-analyze",
                "name": "Analyze Queue & Build Actions",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [680, 280],
                "parameters": {
                    "jsCode": """const now = Date.now();
const THREE_DAYS_MS = 3 * 24 * 60 * 60 * 1000;
const ONE_DAY_MS = 24 * 60 * 60 * 1000;
const SEVEN_DAYS_MS = 7 * 24 * 60 * 60 * 1000;

const rows = $input.all().map(i => i.json).filter(r => r && r.source_url);
const actions = [];
const deleteCandidates = [];

let validApprovedCount = 0;
const stuckPosting = [];
let insightsCount = 0;

for (const r of rows) {
  const status = String(r.status || '').trim();
  const createdMs = r.created_at ? Date.parse(r.created_at) : NaN;
  const expiresMs = r.expires_at ? Date.parse(r.expires_at) : NaN;
  const postedMs = r.posted_at ? Date.parse(r.posted_at) : NaN;

  // 0. Xóa các bài Rejected quá 7 ngày (khớp với ngưỡng 7 ngày của WF1 để không bị quét lại)
  if (status === 'Rejected' && Number(r.row_number) >= 2 && !Number.isNaN(createdMs) && (now - createdMs) > SEVEN_DAYS_MS) {
    deleteCandidates.push({
      _op: 'delete_rejected',
      row_number: Number(r.row_number),
      source_url: r.source_url,
    });
    continue;
  }

  // 1. Expired check
  if (status === 'Approved' && !Number.isNaN(expiresMs) && expiresMs < now) {
    actions.push({ json: { _op: 'expire', source_url: r.source_url } });
    continue;
  }
  if (status === 'Pending' && !Number.isNaN(createdMs) && (now - createdMs) > THREE_DAYS_MS) {
    actions.push({ json: { _op: 'expire', source_url: r.source_url } });
    continue;
  }

  if (status === 'Approved') {
    validApprovedCount++;
  }

  // 2. Stuck in Posting (WF2 runs at 11:30 & 19:30, so any Posting at 06:30 is stuck > 30m)
  if (status === 'Posting') {
    stuckPosting.push(`${r.raw_title || r.source_url}`);
  }

  // 3. 24h Insights candidate
  const reachEmpty = r.reach_24h === '' || r.reach_24h === undefined || r.reach_24h === null;
  if (status === 'Posted' && r.fb_post_id && reachEmpty && !Number.isNaN(postedMs) && (now - postedMs) >= ONE_DAY_MS && insightsCount < 10) {
    insightsCount++;
    actions.push({
      json: {
        _op: 'insights',
        source_url: r.source_url,
        fb_post_id: String(r.fb_post_id).trim(),
      }
    });
  }
}

// 4. Daily alert (stuck Posting or low Approved stock)
const alertLines = [];
if (stuckPosting.length > 0) {
  alertLines.push(`🚨 CẢNH BÁO BÀI TREO Ở POSTING (${stuckPosting.length}):`);
  stuckPosting.slice(0, 5).forEach(t => alertLines.push(`• ${t}`));
  alertLines.push('👉 Hãy mở Fanpage kiểm tra bài đã lên chưa rồi cập nhật tay trên Sheet (KHÔNG tự động đăng lại).');
}
if (validApprovedCount < 2) {
  alertLines.push(`⚠️ Kho bài Approved còn ít (${validApprovedCount} bài). Vui lòng vào Google Sheet duyệt thêm bài!`);
}
if (alertLines.length > 0) {
  actions.push({
    json: {
      _op: 'zalo_alert',
      text: alertLines.join('\\n'),
    }
  });
}

// 5. Weekly report on Sunday (Asia/Ho_Chi_Minh)
const vnNow = new Date(new Date().toLocaleString('en-US', { timeZone: 'Asia/Ho_Chi_Minh' }));
if (vnNow.getDay() === 0) {
  const weekRows = rows.filter(r => {
    const ms = Date.parse(r.posted_at || r.created_at || '');
    return !Number.isNaN(ms) && (now - ms) <= SEVEN_DAYS_MS;
  });
  const posted = weekRows.filter(r => r.status === 'Posted');
  const rejected = weekRows.filter(r => r.status === 'Rejected');
  const errors = weekRows.filter(r => r.status === 'Error');
  const aiEvaluated = weekRows.filter(r => Number(r.score || 0) > 0).length;

  const byCat = {};
  for (const p of posted) {
    const cat = p.category || 'Khác';
    const reach = Number(p.reach_24h || 0);
    if (!byCat[cat]) byCat[cat] = { count: 0, reachSum: 0, reachCnt: 0 };
    byCat[cat].count++;
    if (reach > 0) {
      byCat[cat].reachSum += reach;
      byCat[cat].reachCnt++;
    }
  }

  const catLines = Object.entries(byCat).map(([cat, s]) => {
    const avg = s.reachCnt > 0 ? Math.round(s.reachSum / s.reachCnt) : 'N/A';
    return `  - ${cat}: ${s.count} bài (Reach TB: ${avg})`;
  });

  const report = [
    '📊 BÁO CÁO TUẦN PICKLEBALL (WF3)',
    `• Đã đăng: ${posted.length} bài`,
    `• Bị loại (Rejected): ${rejected.length} bài`,
    `• Lỗi (Error): ${errors.length} bài`,
    `• Số bài qua Gemini AI: ${aiEvaluated} bài`,
    catLines.length ? '• Theo nhóm nội dung:\\n' + catLines.join('\\n') : '',
  ].filter(Boolean).join('\\n');

  actions.push({
    json: {
      _op: 'zalo_alert',
      text: report,
    }
  });
}

// Sắp xếp xóa từ row_number lớn nhất xuống nhỏ nhất để không bị tụt chỉ số dòng trên Google Sheets
deleteCandidates.sort((a, b) => b.row_number - a.row_number);
for (const dc of deleteCandidates) {
  actions.push({ json: dc });
}

return actions;"""
                },
            },
            {
                "id": "wf3-if-expire",
                "name": "Is Expire?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [940, 100],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-expire",
                                "leftValue": "={{ $json._op }}",
                                "rightValue": "expire",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf3-mark-expired",
                "name": "Mark Status = Expired",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1200, 60],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "status": "Expired",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            {
                "id": "wf3-if-insights",
                "name": "Is Insights?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [940, 280],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-insights",
                                "leftValue": "={{ $json._op }}",
                                "rightValue": "insights",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf3-fb-insights",
                "name": "Fetch FB Post Metrics",
                "type": "n8n-nodes-base.facebookGraphApi",
                "typeVersion": 1,
                "position": [1200, 260],
                "credentials": FB_CRED,
                "onError": "continueErrorOutput",
                "parameters": {
                    "httpRequestMethod": "GET",
                    "graphApiVersion": "v22.0",
                    "node": "={{ $json.fb_post_id }}",
                    "edge": "",
                    "options": {
                        "queryParameters": {
                            "parameter": [
                                {
                                    "name": "fields",
                                    "value": "shares,comments.summary(true),reactions.summary(true),insights.metric(post_impressions_unique)",
                                }
                            ]
                        }
                    },
                },
            },
            {
                "id": "wf3-parse-insights",
                "name": "Parse 24h Metrics",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1440, 240],
                "parameters": {
                    "jsCode": """const items = $input.all();
const sources = $('Is Insights?').all(0);
const out = [];

for (let i = 0; i < items.length; i++) {
  const d = items[i].json || {};
  const src = (sources[i] && sources[i].json) ? sources[i].json : {};
  const reactions = Number(d.reactions?.summary?.total_count || 0);
  const comments = Number(d.comments?.summary?.total_count || 0);
  const shares = Number(d.shares?.count || 0);
  const engagement = reactions + comments + shares;

  let reach = 0;
  const ins = d.insights?.data || [];
  if (Array.isArray(ins) && ins.length > 0 && Array.isArray(ins[0].values) && ins[0].values.length > 0) {
    reach = Number(ins[0].values[0].value || 0);
  }

  out.push({
    json: {
      source_url: src.source_url,
      reach_24h: reach,
      engagement_24h: engagement,
    }
  });
}
return out;"""
                },
            },
            {
                "id": "wf3-save-metrics",
                "name": "Save 24h Metrics to Sheet",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1680, 240],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "reach_24h": "={{ $json.reach_24h }}",
                        "engagement_24h": "={{ $json.engagement_24h }}",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            {
                "id": "wf3-if-zalo",
                "name": "Is Zalo Alert?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [940, 480],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-zalo",
                                "leftValue": "={{ $json._op }}",
                                "rightValue": "zalo_alert",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            zalo_send_node(
                "wf3-zalo",
                "Send Zalo WF3 Alert",
                [1200, 480],
                "$json.text",
            ),
            {
                "id": "wf3-if-delete-rejected",
                "name": "Is Delete Rejected?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [940, 660],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-del-rej",
                                "leftValue": "={{ $json._op }}",
                                "rightValue": "delete_rejected",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf3-delete-rejected",
                "name": "Delete Old Rejected Row",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1200, 660],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "delete",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "toDelete": "rows",
                    "startIndex": "={{ $json.row_number }}",
                    "numberToDelete": 1,
                },
            },
        ],
        "connections": {
            "Schedule 06:30 VN": {
                "main": [[{"node": "Read Content_Queue (WF3)", "type": "main", "index": 0}]]
            },
            "Read Content_Queue (WF3)": {
                "main": [[{"node": "Analyze Queue & Build Actions", "type": "main", "index": 0}]]
            },
            "Analyze Queue & Build Actions": {
                "main": [[
                    {"node": "Is Expire?", "type": "main", "index": 0},
                    {"node": "Is Insights?", "type": "main", "index": 0},
                    {"node": "Is Zalo Alert?", "type": "main", "index": 0},
                    {"node": "Is Delete Rejected?", "type": "main", "index": 0},
                ]]
            },
            "Is Expire?": {
                "main": [[{"node": "Mark Status = Expired", "type": "main", "index": 0}], []]
            },
            "Is Insights?": {
                "main": [[{"node": "Fetch FB Post Metrics", "type": "main", "index": 0}], []]
            },
            "Fetch FB Post Metrics": {
                "main": [[{"node": "Parse 24h Metrics", "type": "main", "index": 0}], []]
            },
            "Parse 24h Metrics": {
                "main": [[{"node": "Save 24h Metrics to Sheet", "type": "main", "index": 0}]]
            },
            "Is Zalo Alert?": {
                "main": [[{"node": "Send Zalo WF3 Alert", "type": "main", "index": 0}], []]
            },
            "Is Delete Rejected?": {
                "main": [[{"node": "Delete Old Rejected Row", "type": "main", "index": 0}], []]
            },
        },
    }


def build_wf4():
    return {
        "name": "WF4 - Zalo Approval Bot (v3)",
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Ho_Chi_Minh",
        },
        "nodes": [
            {
                "id": "wf4-sticky",
                "name": "Ghi chú WF4",
                "type": "n8n-nodes-base.stickyNote",
                "typeVersion": 1,
                "position": [180, -40],
                "parameters": {
                    "content": "### WF4 — Duyệt bài Facebook & Video TikTok qua Zalo Bot (Polling mỗi 1 phút)\n• Chỉ nhận lệnh từ đúng `ZALO_CHAT_ID` của bạn.\n• Facebook: `list` | `duyệt [số]` | `bỏ [số]`.\n• TikTok: `tt list` | `tt duyệt [số]` | `tt bỏ [số]` | hoặc gửi thẳng link Douyin (`v.douyin.com/...`) để AI dịch & lồng tiếng Việt/Anh!",
                    "height": 180,
                    "width": 720,
                    "color": 4,
                },
            },
            {
                "id": "wf4-schedule",
                "name": "Poll Every 1m",
                "type": "n8n-nodes-base.scheduleTrigger",
                "typeVersion": 1.2,
                "position": [200, 280],
                "parameters": {
                    "rule": {
                        "interval": [
                            {
                                "field": "cronExpression",
                                "expression": "* * * * *",
                            }
                        ]
                    }
                },
            },
            {
                "id": "wf4-getupdates",
                "name": "Poll Zalo getUpdates",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [440, 280],
                "onError": "continueErrorOutput",
                "parameters": {
                    "method": "POST",
                    "url": "=https://bot-api.zaloplatforms.com/bot{{ $env.ZALO_BOT_TOKEN }}/getUpdates",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": "={{ JSON.stringify({ timeout: 55 }) }}",
                    "options": {
                        "timeout": 65000,
                    },
                },
            },
            {
                "id": "wf4-parse-cmd",
                "name": "Parse Zalo Command",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [680, 280],
                "parameters": {
                    "jsCode": """const allowedChatId = String($env.ZALO_CHAT_ID || '').trim();
const resp = $input.first().json || {};
if (!resp.ok || !resp.result) return [];

const items = Array.isArray(resp.result) ? resp.result : [resp.result];
const cmds = [];

for (const it of items) {
  const msg = it.message || it;
  const chatId = String(msg.chat?.id || msg.from?.id || '').trim();
  if (!chatId || (allowedChatId && chatId !== allowedChatId)) continue;
  if (msg.from?.is_bot) continue;

  const rawText = String(msg.text || '').trim().normalize('NFC');
  if (!rawText) continue;
  const low = rawText.toLowerCase();

  const douyinMatch = rawText.match(/https?:\\/\\/(?:v\\.douyin\\.com|www\\.douyin\\.com|www\\.iesdouyin\\.com)\\/\\S+/i);
  if (douyinMatch) {
    cmds.push({
      json: {
        chatId,
        rawText,
        platform: 'douyin_url',
        action: 'ingest_douyin',
        index: 1,
        douyin_url: douyinMatch[0].replace(/[.,!?;:"'）)】」]+$/, ''),
      }
    });
    continue;
  }

  const isTikTok = /^(?:tt|tiktok)\\b/i.test(low) || /\\b(?:tt|tiktok)\\s+(?:list|ds|duy[eệ]t|duyet|ok|b[oỏ]|bo|lo[aạ]i|h[uủ]y)/i.test(low);
  const cmdBody = isTikTok ? low.replace(/^(?:tt|tiktok)\\s*/i, '').trim() : low;

  let action = 'help';
  let index = 1;
  const numMatch = cmdBody.match(/(\\d+)/);
  if (numMatch) index = Math.max(1, parseInt(numMatch[1], 10));

  // Dùng ranh giới khoảng trắng/dấu câu thay cho \b để hỗ trợ chính xác cả chữ viết hoa đầu câu & tiếng Việt có dấu (Bỏ, Được, Duyệt, Đồng ý, Hủy...)
  const listRe = /(?:^|[\\s,.;:!?])(list|ds|danh\\s*s[aá]ch|pending|xem)(?=$|[\\s,.;:!?])/i;
  const approveRe = /(?:^|[\\s,.;:!?])(duy[eệ]t|duyet|ok+e*|okay|okie|đ[uư][oợ]c|duoc|đc|dc|đ[oồ]ng\\s*[yý]|dong\\s*y|ch[oố]t|chot|đ[aă]ng|dang|l[eê]n|yes|approve)(?=$|[\\s,.;:!?])/i;
  const rejectRe = /(?:^|[\\s,.;:!?])(b[oỏ]|bo|lo[aạ]i|loai|kh[oô]ng|khong|ko|k|h[uủ]y|huy|skip|next|reject|no)(?=$|[\\s,.;:!?])/i;

  if (listRe.test(cmdBody)) {
    action = 'list';
  } else if (approveRe.test(cmdBody)) {
    action = 'approve';
  } else if (rejectRe.test(cmdBody)) {
    action = 'reject';
  }

  cmds.push({
    json: {
      chatId,
      rawText,
      platform: isTikTok ? 'tiktok' : 'facebook',
      action,
      index,
    }
  });
}

return cmds;"""
                },
            },
            {
                "id": "wf4-if-douyin",
                "name": "Is Douyin Link?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [880, 100],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-douyin-url",
                                "leftValue": "={{ $json.platform }}",
                                "rightValue": "douyin_url",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf4-trigger-tt1",
                "name": "Trigger WF_TT1 Webhook",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [1120, -80],
                "onError": "continueRegularOutput",
                "parameters": {
                    "method": "POST",
                    "url": "http://localhost:5678/webhook/douyin-ingest",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": "={{ JSON.stringify({ douyin_url: $json.douyin_url, source_name: 'Zalo Direct' }) }}",
                    "options": {"timeout": 10000},
                },
            },
            zalo_send_node(
                "wf4-reply-douyin",
                "Reply Zalo Douyin Queued",
                [1360, -80],
                "'⏳ Đã nhận link Douyin: ' + $('Parse Zalo Command').item.json.douyin_url + '\\nHệ thống đang tải sạch watermark, dịch & lồng tiếng Việt + Anh. Xong sẽ gửi link Google Drive về đây cho bạn duyệt!'",
            ),
            {
                "id": "wf4-if-tt",
                "name": "Is TikTok Command?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1080, 260],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-tt-cmd",
                                "leftValue": "={{ $json.platform }}",
                                "rightValue": "tiktok",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf4-read-tt",
                "name": "Read Pending TT Rows",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1320, 620],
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
                "id": "wf4-resolve-tt",
                "name": "Resolve TT Action & Target",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1560, 620],
                "parameters": {
                    "jsCode": """const cmd = $('Parse Zalo Command').first().json;
const rows = $input.all().map(i => i.json).filter(r => r && r.douyin_id);
const pending = rows
  .filter(r => String(r.status || '').trim() === 'Pending')
  .sort((a, b) => {
    const ca = Date.parse(a.created_at || 0) || 0;
    const cb = Date.parse(b.created_at || 0) || 0;
    if (cb !== ca) return cb - ca;
    return Number(b.score || 0) - Number(a.score || 0);
  });

if (cmd.action === 'help') {
  return [{
    json: {
      _route: 'reply_only',
      replyText: '🎬 Lệnh TikTok hỗ trợ:\\n• "tt list" — xem video Pending\\n• "tt duyệt" hoặc "tt duyệt 2" — duyệt đăng 2 kênh VN & EN\\n• "tt bỏ" hoặc "tt bỏ 2" — loại video\\n• Gửi thẳng link Douyin để xử lý ngay!',
    }
  }];
}

if (pending.length === 0) {
  return [{
    json: {
      _route: 'reply_only',
      replyText: 'ℹ️ Hiện không còn video TikTok Pending nào trong kho TikTok_Queue.',
    }
  }];
}

if (cmd.action === 'list') {
  const lines = pending.slice(0, 8).map((r, i) => {
    return `${i + 1}. [${r.score || '?'}đ | ${r.duration_sec || '?'}s] ${String(r.title_vi || r.raw_title || '').slice(0, 55)}\\n   👀 VI: ${r.preview_url_vi || 'N/A'}`;
  });
  return [{
    json: {
      _route: 'reply_only',
      replyText: `🎬 DANH SÁCH TIKTOK PENDING (${pending.length} video):\\n` + lines.join('\\n') + '\\n\\n👉 Nhắn "tt duyệt <số>" hoặc "tt bỏ <số>"',
    }
  }];
}

const idx = cmd.index - 1;
const target = pending[idx];
if (!target) {
  return [{
    json: {
      _route: 'reply_only',
      replyText: `⚠️ Không tìm thấy video số ${cmd.index} (hiện có ${pending.length} video Pending). Gõ "tt list" để xem lại.`,
    }
  }];
}

const nowIso = new Date().toISOString();
const expIso = new Date(Date.now() + 72 * 60 * 60 * 1000).toISOString();

return [{
  json: {
    _route: cmd.action,
    douyin_id: target.douyin_id,
    title_vi: target.title_vi || target.raw_title || target.douyin_id,
    score: target.score,
    approved_at: nowIso,
    expires_at: expIso,
  }
}];"""
                },
            },
            {
                "id": "wf4-tt-if-app",
                "name": "TT Approve?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1800, 540],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-tt-app",
                                "leftValue": "={{ $json._route }}",
                                "rightValue": "approve",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf4-tt-sheet-app",
                "name": "Set TT Status = Approved",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [2040, 460],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("TikTok_Queue"),
                    "columns": gsheets_columns({
                        "douyin_id": "={{ $json.douyin_id }}",
                        "status": "Approved",
                        "approved_at": "={{ $json.approved_at }}",
                        "expires_at": "={{ $json.expires_at }}",
                    }, matching_columns=["douyin_id"]),
                    "options": {},
                },
            },
            zalo_send_node(
                "wf4-tt-reply-app",
                "Reply Zalo TT Approved",
                [2280, 460],
                "'✅ Đã duyệt video TikTok: ' + $('Resolve TT Action & Target').item.json.title_vi + '\\nWF_TT2 sẽ tự động đăng cả 2 kênh Việt & Anh trong vòng 30 phút!'",
            ),
            {
                "id": "wf4-tt-if-rej",
                "name": "TT Reject?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1800, 720],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-tt-rej",
                                "leftValue": "={{ $json._route }}",
                                "rightValue": "reject",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf4-tt-sheet-rej",
                "name": "Set TT Status = Rejected",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [2040, 660],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("TikTok_Queue"),
                    "columns": gsheets_columns({
                        "douyin_id": "={{ $json.douyin_id }}",
                        "status": "Rejected",
                        "score_reason": "rejected_via_zalo",
                    }, matching_columns=["douyin_id"]),
                    "options": {},
                },
            },
            zalo_send_node(
                "wf4-tt-reply-rej",
                "Reply Zalo TT Rejected",
                [2280, 660],
                "'🗑 Đã loại video TikTok: ' + $('Resolve TT Action & Target').item.json.title_vi",
            ),
            zalo_send_node(
                "wf4-tt-reply-info",
                "Reply Zalo TT Info / List",
                [2040, 840],
                "$json.replyText",
            ),
            {
                "id": "wf4-read-queue",
                "name": "Read Pending Rows (WF4)",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [920, 280],
                "alwaysOutputData": True,
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "read",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "options": {},
                },
            },
            {
                "id": "wf4-resolve",
                "name": "Resolve Action & Target Article",
                "type": "n8n-nodes-base.code",
                "typeVersion": 2,
                "position": [1160, 280],
                "parameters": {
                    "jsCode": """const cmd = $('Parse Zalo Command').first().json;
const rows = $input.all().map(i => i.json).filter(r => r && r.source_url);
const pending = rows
  .filter(r => String(r.status || '').trim() === 'Pending')
  .sort((a, b) => {
    const ca = Date.parse(a.created_at || 0) || 0;
    const cb = Date.parse(b.created_at || 0) || 0;
    if (cb !== ca) return cb - ca;
    return Number(b.score || 0) - Number(a.score || 0);
  });

if (cmd.action === 'help') {
  return [{
    json: {
      _route: 'reply_only',
      replyText: '🤖 Lệnh hỗ trợ:\\n• Facebook: "list", "duyệt [số]", "bỏ [số]"\\n• TikTok: "tt list", "tt duyệt [số]", "tt bỏ [số]"\\n• Hoặc gửi thẳng link Douyin (`v.douyin.com/...`) để AI dịch & lồng tiếng!',
    }
  }];
}

if (pending.length === 0) {
  return [{
    json: {
      _route: 'reply_only',
      replyText: 'ℹ️ Hiện không còn bài Pending nào trong kho Content_Queue.',
    }
  }];
}

if (cmd.action === 'list') {
  const lines = pending.slice(0, 8).map((r, i) => {
    const img = r.image_url ? '🖼' : '📝';
    return `${i + 1}. [${r.score || '?'}đ] ${img} ${String(r.raw_title || '').slice(0, 65)}`;
  });
  return [{
    json: {
      _route: 'reply_only',
      replyText: `📋 DANH SÁCH PENDING (${pending.length} bài):\\n` + lines.join('\\n') + '\\n\\n👉 Nhắn "duyệt <số>" hoặc "bỏ <số>"',
    }
  }];
}

const idx = cmd.index - 1;
const target = pending[idx];
if (!target) {
  return [{
    json: {
      _route: 'reply_only',
      replyText: `⚠️ Không tìm thấy bài số ${cmd.index} (hiện có ${pending.length} bài Pending). Gõ "list" để xem lại.`,
    }
  }];
}

const nowIso = new Date().toISOString();
const expIso = new Date(Date.now() + 48 * 60 * 60 * 1000).toISOString();

return [{
  json: {
    _route: cmd.action,
    source_url: target.source_url,
    raw_title: target.raw_title,
    score: target.score,
    approved_at: nowIso,
    expires_at: expIso,
  }
}];"""
                },
            },
            {
                "id": "wf4-if-approve",
                "name": "Is Approve?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1400, 160],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-app",
                                "leftValue": "={{ $json._route }}",
                                "rightValue": "approve",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf4-sheet-approve",
                "name": "Set Status = Approved",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1660, 80],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "status": "Approved",
                        "approved_at": "={{ $json.approved_at }}",
                        "expires_at": "={{ $json.expires_at }}",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            zalo_send_node(
                "wf4-reply-approve",
                "Reply Zalo Approved",
                [1920, 80],
                "'✅ Đã duyệt bài: ' + $('Resolve Action & Target Article').item.json.raw_title + ' (Điểm: ' + $('Resolve Action & Target Article').item.json.score + '/10)\\nWF2 sẽ tự động đăng lên Facebook trong vòng 15 phút!'",
            ),
            {
                "id": "wf4-if-reject",
                "name": "Is Reject?",
                "type": "n8n-nodes-base.if",
                "typeVersion": 2.2,
                "position": [1400, 380],
                "parameters": {
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                        "conditions": [
                            {
                                "id": "cond-rej",
                                "leftValue": "={{ $json._route }}",
                                "rightValue": "reject",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    },
                    "options": {},
                },
            },
            {
                "id": "wf4-sheet-reject",
                "name": "Set Status = Rejected",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.5,
                "position": [1660, 340],
                "credentials": GSHEETS_CRED,
                "parameters": {
                    "resource": "sheet",
                    "operation": "update",
                    "documentId": gsheets_doc(),
                    "sheetName": gsheets_sheet("Content_Queue"),
                    "columns": gsheets_columns({
                        "source_url": "={{ $json.source_url }}",
                        "status": "Rejected",
                        "score_reason": "rejected_via_zalo",
                    }, matching_columns=["source_url"]),
                    "options": {},
                },
            },
            zalo_send_node(
                "wf4-reply-reject",
                "Reply Zalo Rejected",
                [1920, 340],
                "'🗑 Đã loại bài: ' + $('Resolve Action & Target Article').item.json.raw_title",
            ),
            zalo_send_node(
                "wf4-reply-info",
                "Reply Zalo Info / List",
                [1660, 520],
                "$json.replyText",
            ),
        ],
        "connections": {
            "Poll Every 1m": {
                "main": [[{"node": "Poll Zalo getUpdates", "type": "main", "index": 0}]]
            },
            "Poll Zalo getUpdates": {
                "main": [[{"node": "Parse Zalo Command", "type": "main", "index": 0}], []]
            },
            "Parse Zalo Command": {
                "main": [[{"node": "Is Douyin Link?", "type": "main", "index": 0}]]
            },
            "Is Douyin Link?": {
                "main": [
                    [{"node": "Trigger WF_TT1 Webhook", "type": "main", "index": 0}],
                    [{"node": "Is TikTok Command?", "type": "main", "index": 0}],
                ]
            },
            "Trigger WF_TT1 Webhook": {
                "main": [[{"node": "Reply Zalo Douyin Queued", "type": "main", "index": 0}]]
            },
            "Is TikTok Command?": {
                "main": [
                    [{"node": "Read Pending TT Rows", "type": "main", "index": 0}],
                    [{"node": "Read Pending Rows (WF4)", "type": "main", "index": 0}],
                ]
            },
            "Read Pending TT Rows": {
                "main": [[{"node": "Resolve TT Action & Target", "type": "main", "index": 0}]]
            },
            "Resolve TT Action & Target": {
                "main": [[{"node": "TT Approve?", "type": "main", "index": 0}]]
            },
            "TT Approve?": {
                "main": [
                    [{"node": "Set TT Status = Approved", "type": "main", "index": 0}],
                    [{"node": "TT Reject?", "type": "main", "index": 0}],
                ]
            },
            "Set TT Status = Approved": {
                "main": [[{"node": "Reply Zalo TT Approved", "type": "main", "index": 0}]]
            },
            "TT Reject?": {
                "main": [
                    [{"node": "Set TT Status = Rejected", "type": "main", "index": 0}],
                    [{"node": "Reply Zalo TT Info / List", "type": "main", "index": 0}],
                ]
            },
            "Set TT Status = Rejected": {
                "main": [[{"node": "Reply Zalo TT Rejected", "type": "main", "index": 0}]]
            },
            "Read Pending Rows (WF4)": {
                "main": [[{"node": "Resolve Action & Target Article", "type": "main", "index": 0}]]
            },
            "Resolve Action & Target Article": {
                "main": [[{"node": "Is Approve?", "type": "main", "index": 0}]]
            },
            "Is Approve?": {
                "main": [
                    [{"node": "Set Status = Approved", "type": "main", "index": 0}],
                    [{"node": "Is Reject?", "type": "main", "index": 0}],
                ]
            },
            "Set Status = Approved": {
                "main": [[{"node": "Reply Zalo Approved", "type": "main", "index": 0}]]
            },
            "Is Reject?": {
                "main": [
                    [{"node": "Set Status = Rejected", "type": "main", "index": 0}],
                    [{"node": "Reply Zalo Info / List", "type": "main", "index": 0}],
                ]
            },
            "Set Status = Rejected": {
                "main": [[{"node": "Reply Zalo Rejected", "type": "main", "index": 0}]]
            },
        },
    }


def main():
    existing = api_request("GET", "/api/v1/workflows").get("data", [])
    by_name = {w["name"]: w["id"] for w in existing}

    # 1. Deploy and activate WF0 first so it can be linked as errorWorkflow
    wf0 = build_wf0()
    if wf0["name"] in by_name:
        res0 = api_request("PUT", f"/api/v1/workflows/{by_name[wf0['name']]}", wf0)
        print(f"Updated: {wf0['name']} (id={res0['id']}, nodes={len(res0.get('nodes', []))})")
    else:
        res0 = api_request("POST", "/api/v1/workflows", wf0)
        print(f"Created: {wf0['name']} (id={res0['id']}, nodes={len(res0.get('nodes', []))})")
    wf0_id = res0["id"]

    try:
        api_request("POST", f"/api/v1/workflows/{wf0_id}/activate", {})
        print(f"Activated: {wf0['name']} (id={wf0_id})")
    except Exception as e:
        print(f"Note activate WF0: {e}")

    # 2. Deploy WF1, WF2, WF3, WF4 with errorWorkflow = wf0_id
    wf4_id = None
    for builder in (build_wf1, build_wf2, build_wf3, build_wf4):
        wf = builder()
        wf["settings"]["errorWorkflow"] = wf0_id
        name = wf["name"]
        if name in by_name:
            wf_id = by_name[name]
            res = api_request("PUT", f"/api/v1/workflows/{wf_id}", wf)
            print(f"Updated: {name} (id={res['id']}, nodes={len(res.get('nodes', []))}, errorWorkflow={wf0_id})")
        else:
            res = api_request("POST", "/api/v1/workflows", wf)
            print(f"Created: {name} (id={res['id']}, nodes={len(res.get('nodes', []))}, errorWorkflow={wf0_id})")
        if name == "WF4 - Zalo Approval Bot (v3)":
            wf4_id = res["id"]

    if wf4_id:
        try:
            api_request("POST", f"/api/v1/workflows/{wf4_id}/activate", {})
            print(f"Activated: WF4 - Zalo Approval Bot (v3) (id={wf4_id})")
        except Exception as e:
            print(f"Note activate WF4: {e}")


if __name__ == "__main__":
    main()
