# 11Sport Automation Platform

Hệ thống tự động hóa đa kênh cho **11 SPORT – Pickleball Shop (Đà Nẵng)** trên nền **n8n**, **Ollama (`qwen3:14b`)**, **Google Sheets**, **Zalo Bot**, **Facebook Graph API**, **Douyin Downloader (`dtk`)**, **Video Worker (Whisper + Edge-TTS + FFmpeg)** và **TikTok Official API v2**.

---

## 1. Kiến trúc tổng thể (4 Workflow trên n8n)

Múi giờ chuẩn toàn hệ thống: **`Asia/Ho_Chi_Minh` (`UTC+7`)**.

Các luồng nghiệp vụ đã được gộp thành **3 pipeline chính** theo từng nền tảng, dùng chung **1 Global Error Handler (`WF0`)**:

| Workflow trên n8n | ID live | Số node | Trigger / Lịch chạy | Chức năng chính |
| :--- | :--- | :---: | :--- | :--- |
| **`WF0 - Global Error Handler`** | `Tz4Jrns6v4od9zaF` | 4 | Error Trigger | Bắt toàn bộ lỗi runtime từ các workflow khác và gửi cảnh báo chi tiết về Zalo (`ZALO_CHAT_ID`). |
| **`FB - Content Pipeline (WF1-WF4)`** | `GLRdZe2eqyX6nuyY` | 90 | 4 triggers (`FB1`–`FB4`) | Thu thập RSS Pickleball → AI biên tập song ngữ → duyệt qua Zalo → đăng Facebook Fanpage → dọn dẹp & thống kê. |
| **`TT - TikTok Pipeline (TT0-TT3)`** | `5x9A9OcxEDLw911d` | 73 | 6 triggers (`TT0`–`TT3`) | OAuth2 TikTok → quét/nhận link Douyin → tách thoại/dịch/lồng tiếng/phụ đề 2 bản VI & EN → preview Drive → duyệt Zalo → đăng 2 kênh TikTok → dọn file. |
| **`ZALO - Lunch Bot (WF5-WF6)`** | `IIRHpTgroOK1Y7Ec` | 19 | 2 triggers (`ZL5`–`ZL6`) | Nhắc giờ làm việc/ăn trưa/tan ca (kèm thời tiết Đà Nẵng + gợi ý món AI) và bot hỏi đáp nhóm Zalo (kèm Lịch Âm/Dương VN + Bing Web Search). |

> **Lưu ý về workflow nguồn:** Các file đơn lẻ `workflows/wf1-*.json` … `workflows/wf_tt3-*.json` vẫn được giữ làm nguồn chuẩn để sinh lại 3 file gộp qua `scripts/merge-workflows.py`. Trên n8n, 10 workflow đơn lẻ cũ đã được chuyển sang trạng thái **Archived** (`active: false`).

---

## 2. Chi tiết từng Pipeline

### 2.1. `FB - Content Pipeline (WF1-WF4)`
Gồm 4 cụm nhánh độc lập trong cùng một workflow (node đặt prefix `FB1 ·`, `FB2 ·`, `FB3 ·`, `FB4 ·`):

- **`FB1` — Collect & AI Edit Pickleball (`07:00, 11:00, 15:00, 19:00`):**
  - Đọc danh sách nguồn từ Google Sheet `Sources_Config` (`active = Y`, `type = RSS`) kết hợp danh sách nguồn gear mặc định.
  - Chuẩn hóa URL (loại bỏ `utm_*`, `fbclid`…), decode HTML entities, lọc bài mới trong 7 ngày.
  - Lọc trùng 3 lớp dựa trên cả Google Sheet **`Content_Queue`** và n8n Data Table **`Seen_Articles`** (`u94mv60EtXIIjMWG`): URL chuẩn hóa, tiêu đề chuẩn hóa chính xác, và độ tương đồng chủ đề (Jaccard ≥ 0.45 hoặc Overlap ≥ 0.65 trong 30 ngày).
  - Trộn đều round-robin theo `weight` nguồn, chọn tối đa **1 bài/lượt** (tối đa 3 ứng viên dự phòng nếu điểm < 6).
  - Tải nội dung trang gốc nếu RSS ngắn, gọi **Ollama (`qwen3:14b`)** chấm điểm 1–10, trích xuất `key_facts` và viết caption song ngữ Việt – Anh (`[English below]`), ghi `Content_Queue` (`Pending` nếu điểm ≥ 6, `Rejected` nếu < 6), upsert vào `Seen_Articles` và gửi thẻ duyệt về Zalo.
- **`FB2` — Publish to Facebook (mỗi `15 phút`):**
  - Lấy 1 bài `Approved` theo thứ tự ưu tiên `priority` → `score` → `approved_at`.
  - Khóa trạng thái `Posting`, tải ảnh binary (nếu `image_status = Press_OK`) đăng lên `/photos` hoặc `/feed`, ghi `Posted_NoComment` + `fb_post_id` ngay để chống đăng trùng, đợi 15 giây thả First Comment chứa link nguồn, chốt `Posted` và báo link về Zalo.
- **`FB3` — Cleanup & Analytics (`06:30` hằng ngày):**
  - Chuyển `Expired` cho bài quá hạn, xóa dòng `Rejected` cũ, cảnh báo nếu có bài kẹt `Posting` hoặc kho `Approved < 2`, cập nhật `reach_24h` / `engagement_24h`, gửi báo cáo tuần vào Chủ nhật.
- **`FB4` — Zalo Approval Bot (long-polling mỗi `1 phút`):**
  - Lắng nghe `getUpdates` (`timeout: 55s`) từ `ZALO_CHAT_ID` để duyệt/loại cả bài Facebook (`Content_Queue`) lẫn video TikTok (`TikTok_Queue`), và nhận trực tiếp link Douyin gửi sang webhook `TT1`.

### 2.2. `TT - TikTok Pipeline (TT0-TT3)`
Gồm 4 cụm nhánh (`TT0 ·`, `TT1 ·`, `TT2 ·`, `TT3 ·`):

- **`TT0` — TikTok OAuth2 Helper (Webhook `/webhook/tiktok-oauth-start` & `/webhook/tiktok-oauth-callback`):**
  - Hỗ trợ đăng nhập OAuth2 cho 2 kênh **TikTok VN** và **TikTok EN**, tự động lưu và làm mới token vào `media_tmp/tiktok_tokens.json` (có trang portal tĩnh tại `docs/index.html` kèm file xác minh domain TikTok và chính sách `PRIVACY_POLICY.md`, `TERMS_OF_SERVICE.md`).
- **`TT1` — Collect Douyin, AI Dub/Sub & Preview (Schedule + Webhook `douyin-direct`):**
  - Đọc nguồn từ `Douyin_Sources` hoặc nhận link trực tiếp từ Zalo (`FB4`).
  - Gọi `video-worker` (`/douyin/discover` & `/process`) tải video sạch watermark qua `douyin-api`, nhận diện thoại bằng `faster-whisper` (GPU), dịch & viết caption Việt/Anh bằng Ollama, lồng tiếng bằng `edge-tts`, mix âm thanh nền + burn phụ đề `.ass` bằng FFmpeg thành 2 file `_vi.mp4` và `_en.mp4`.
  - Upload tạm lên Google Drive (`GDRIVE_PREVIEW_FOLDER_ID`), ghi `TikTok_Queue` (`Pending`) và gửi link preview về Zalo.
- **`TT2` — Publish to TikTok Official API v2 (mỗi `30 phút`):**
  - Lấy video `Approved` trong `TikTok_Queue`, tự động refresh access token cho kênh VN và EN, upload binary lên TikTok Official API v2 (`DIRECT` hoặc `INBOX` theo `TIKTOK_PUBLISH_MODE`), kiểm tra trạng thái xử lý và gửi thông báo kết quả về Zalo.
- **`TT3` — Cleanup TikTok Media & Drive (`06:45` hằng ngày):**
  - Dọn file preview quá hạn trên Google Drive và file tạm trong `media_tmp/` theo trạng thái trong `TikTok_Queue`.

### 2.3. `ZALO - Lunch Bot (WF5-WF6)`
Gồm 2 cụm nhánh (`ZL5 ·`, `ZL6 ·`) sử dụng bot riêng (`ZALO_LUNCH_BOT_TOKEN`, `ZALO_LUNCH_GROUP_ID`):

- **`ZL5` — Daily Group Reminders (`08:30, 11:15, 17:30, 21:00`):**
  - Lấy thời tiết Đà Nẵng theo thời gian thực từ **Open-Meteo**, gọi Ollama `qwen3:14b` sinh lời chào buổi sáng (`08:30`), gợi ý 3 món trưa GrabFood theo thời tiết (`11:15`), nhắc tan ca + mang áo mưa nếu trời mưa (`17:30`, `21:00`).
- **`ZL6` — Zalo Group Interactive Bot (long-polling mỗi `1 phút`):**
  - Nhận câu hỏi trong nhóm Zalo, tự động lấy thời gian thực + Lịch Âm Dương VN, thời tiết Đà Nẵng, tìm kiếm nhanh qua Bing RSS + đọc trang top 1, rồi tổng hợp qua Ollama `qwen3:14b` để trả lời ngắn gọn, chính xác.

---

## 3. Dịch vụ Docker (`docker-compose.yml`)

| Service | Container | Port | Vai trò |
| :--- | :--- | :---: | :--- |
| `ollama` | `ollama` | `11434` | Chạy LLM local (`qwen3:14b`) với GPU NVIDIA. |
| `ollama-init` | `ollama-init` | — | Tự động `ollama pull` model cấu hình khi khởi chạy lần đầu. |
| `n8n` | `n8n` | `5678` | Động cơ điều phối workflow, mount `./media_tmp:/data/media_tmp`. |
| `douyin-postgres` | `douyin-postgres` | — | Postgres / TimescaleDB lưu `identities`, `api_keys`, `tasks` cho `douyin-api`. |
| `douyin-redis` | `douyin-redis` | — | Redis queue/cache cho `douyin-api`. |
| `douyin-api` | `douyin-api` | `8080 -> 8000` | Service `dtk` (`evil0ctal/douyin_tiktok_download_api`), quản lý cookie & parser Douyin. |
| `video-worker` | `video-worker` | `8000` | FastAPI worker (GPU NVIDIA) chạy `faster-whisper`, `edge-tts`, `ffmpeg` xử lý video Douyin. |

---

## 4. Cấu trúc thư mục

```text
11Sport-automation/
├── docker-compose.yml                        # Toàn bộ stack Docker (n8n, Ollama, Douyin API, Video Worker)
├── .env.example                              # Mẫu biến môi trường (copy thành .env trước khi chạy)
├── README.md
├── PRIVACY_POLICY.md / TERMS_OF_SERVICE.md   # Tài liệu pháp lý cho TikTok App Review
├── docs/                                     # GitHub Pages portal (Login Kit + domain verification)
├── media_tmp/                                # File video raw, work, output (_vi.mp4, _en.mp4) & tiktok_tokens.json
├── video-worker/                             # FastAPI service xử lý audio/subtitle/dubbing GPU
│   ├── app.py
│   ├── config.py
│   ├── douyin_client.py
│   ├── renderer.py
│   ├── transcriber.py
│   ├── translator.py
│   ├── tts_dubber.py
│   ├── Dockerfile
│   └── requirements.txt
├── templates/                                # CSV mẫu để tạo các tab Google Sheets
│   ├── Content_Queue.csv
│   ├── Sources_Config.csv
│   ├── Douyin_Sources.csv
│   └── TikTok_Queue.csv
├── scripts/
│   ├── merge-workflows.py                    # Gộp các workflow nguồn thành 3 file merged-*.json
│   ├── deploy-merged-workflows.py            # Đẩy 3 workflow gộp lên n8n (thêm --activate-merged để chuyển đổi)
│   ├── deploy-workflows.py                   # Script deploy bộ workflow đơn lẻ cũ (WF0-WF6)
│   ├── deploy-tiktok-workflows.py            # Script deploy bộ TikTok đơn lẻ cũ (TT0-TT3)
│   └── backup-workflows.sh                   # Export toàn bộ workflow từ n8n về workflows/
└── workflows/
    ├── merged-fb-content-pipeline.json       # Bản gộp FB (WF1-WF4)
    ├── merged-tt-tiktok-pipeline.json        # Bản gộp TikTok (TT0-TT3)
    ├── merged-zalo-lunch-bot.json            # Bản gộp Bot ăn trưa (WF5-WF6)
    ├── wf0-global-error-handler-*.json       # Error handler dùng chung
    └── wf*.json                              # Các file workflow nguồn đơn lẻ
```

---

## 5. Cài đặt & Cấu hình (`.env`)

1. Copy `.env.example` sang `.env` và điền đầy đủ giá trị:
   ```powershell
   cp .env.example .env
   ```
2. Các nhóm biến quan trọng trong `.env`:
   - **n8n API:** `N8N_API_URL=http://localhost:5678`, `N8N_API_KEY` (lấy trong *n8n → Settings → n8n API*).
   - **Ollama:** `OLLAMA_BASE_URL=http://ollama:11434`, `OLLAMA_MODEL=qwen3:14b`.
   - **Facebook & Google Sheets:** `GOOGLE_SPREADSHEET_ID`, `FB_PAGE_ID`.
   - **Zalo Bots:** `ZALO_BOT_TOKEN`, `ZALO_CHAT_ID` (bot duyệt bài), `ZALO_LUNCH_BOT_TOKEN`, `ZALO_LUNCH_GROUP_ID` (bot nhóm ăn trưa).
   - **Douyin & Video Worker:**
     - `VIDEO_WORKER_URL=http://video-worker:8000`
     - `DOUYIN_API_URL=http://douyin-api:8000`
     - `DOUYIN_API_KEY` (tạo trong UI `http://localhost:8080`)
     - `DTK_SECRET_KEY`: **Bắt buộc dài tối thiểu 32 ký tự** (ví dụ 64 ký tự ngẫu nhiên). **Không thay đổi key này sau khi đã nạp cookie Douyin**, nếu đổi sẽ không giải mã được cookie cũ trong `douyin-postgres`.
     - `WHISPER_MODEL=small`
   - **TikTok Official API:** `GDRIVE_PREVIEW_FOLDER_ID`, `TIKTOK_PRIVACY_LEVEL` (`SELF_ONLY` hoặc `PUBLIC_TO_EVERYONE`), `TIKTOK_PUBLISH_MODE` (`DIRECT` hoặc `INBOX`), `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`.

3. Khởi động toàn bộ dịch vụ:
   ```powershell
   docker compose up -d
   ```
4. Vào **http://localhost:5678** tạo/kiểm tra Credentials (`Google Sheets account`, `Facebook Graph account`, Google Drive OAuth2) và vào **http://localhost:8080** nạp cookie Douyin cho `douyin-api`.

---

## 6. Vận hành hằng ngày qua Zalo

### Duyệt bài Facebook (`ZALO_CHAT_ID`)
- `list` / `ds` / `danh sách` / `xem` — xem danh sách bài `Pending`.
- `ok` / `oke` / `duyệt` / `được` / `chốt` / `đăng` *(kèm số thứ tự nếu cần, vd `oke 2`)* — chuyển sang `Approved`.
- `bỏ` / `loại` / `không` / `ko` / `hủy` / `skip` *(vd `bỏ 2`)* — chuyển sang `Rejected`.

### Duyệt & xử lý video TikTok (`ZALO_CHAT_ID`)
- `tt list` — xem danh sách video `TikTok_Queue` đang `Pending`.
- `tt duyệt` / `tt duyệt 2` — duyệt đăng lên cả 2 kênh TikTok VN & EN.
- `tt bỏ` / `tt bỏ 2` — loại video.
- **Dán trực tiếp link Douyin (`https://v.douyin.com/...`)** vào chat — bot gửi thẳng qua webhook `TT1` để tải, lồng tiếng và trả link Google Drive preview ngay.

### Bot nhóm ăn trưa (`ZALO_LUNCH_GROUP_ID`)
- Tự động nhắn lúc `08:30`, `11:15`, `17:30`, `21:00`.
- Hỏi đáp trực tiếp trong nhóm bằng cách tag bot (`@Bot trợ lí của 11Sport ...`).

---

## 7. Quy trình chỉnh sửa & Deploy Workflow

Khi cần chỉnh sửa logic workflow:
1. Chỉnh sửa các file nguồn `workflows/wf*.json` (hoặc chỉnh trên UI rồi export backup bằng `scripts/backup-workflows.sh`).
2. Chạy script gộp lại thành 3 file `merged-*.json`:
   ```powershell
   python scripts/merge-workflows.py
   ```
3. Đẩy 3 workflow gộp lên n8n (mặc định ở trạng thái **inactive** để kiểm tra/validate trước):
   ```powershell
   python scripts/deploy-merged-workflows.py
   ```
   Hoặc cập nhật và kích hoạt 3 workflow gộp (đồng thời tắt 10 workflow đơn lẻ cũ):
   ```powershell
   python scripts/deploy-merged-workflows.py --activate-merged
   ```

---

## 8. Xử lý sự cố thường gặp

| Tình huống | Nguyên nhân | Cách khắc phục |
| :--- | :--- | :--- |
| **`douyin-api` crash-loop (`Restarting`) & `video-worker` báo `502 Temporary failure in name resolution`** | `DTK_SECRET_KEY` trong `.env` bị trống hoặc ngắn hơn 32 ký tự khiến `douyin-api` không khởi động được. | Đặt `DTK_SECRET_KEY` ≥ 32 ký tự trong `.env` rồi chạy `docker compose up -d douyin-api`. |
| **`douyin-api` báo `500` (`cryptography.exceptions.InvalidTag`)** | `DTK_SECRET_KEY` trong `.env` không khớp với key đã mã hóa cookie trong bảng `identities` của `douyin-postgres`. | Khôi phục đúng `DTK_SECRET_KEY` cũ; nếu mất key cũ thì xóa các dòng `identities` cũ trong Postgres và nạp lại cookie tại `http://localhost:8080`. |
| **`douyin-api` báo `503 IDENTITY_POOL_EXHAUSTED`** | Chưa có cookie Douyin `active` nào trong `douyin-api`. | Truy cập `http://localhost:8080` và nạp cookie Douyin mới. |
| **`FB1 · Read Seen_Articles` lỗi `Cannot convert undefined or null to object`** | Node Data Table thiếu `operation: "get"` nên rơi về mặc định `insert`. | Đảm bảo `FB1 · Read Seen_Articles` có `operation: "get"`, `returnAll: true` và `FB1 · Save to Seen_Articles` có `operation: "upsert"`. |
| **`FB2` báo `Session has expired`** | Token Facebook Graph API hết hạn. | Tạo lại Page Access Token dài hạn (`Expires: Never`) trên Meta Developer và cập nhật Credential `Facebook Graph account` trong n8n. |
| **Bài bị kẹt ở trạng thái `Posting`** | n8n bị dừng đúng lúc đang đăng bài lên Facebook. | Kiểm tra trực tiếp trên Fanpage xem bài đã lên chưa rồi sửa tay cột `status` trên `Content_Queue` (`Posted` hoặc `Approved`). |
