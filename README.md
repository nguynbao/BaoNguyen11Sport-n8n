# 11Sport Pickleball Automation (n8n + Ollama + Google Sheets + Zalo Bot + Facebook)

Hệ thống tự động hóa thu thập tin tức Pickleball, biên tập song ngữ Việt – Anh (`English below:`) bằng AI chạy local (**Ollama**), duyệt bài 1 chạm qua **Zalo Bot**, lưu trữ trên **Google Sheets** và xuất bản kèm hình ảnh lên **Facebook Fanpage** qua **Facebook Graph API**.

---

## 1. Kiến trúc 5 Workflow trên n8n (`Asia/Ho_Chi_Minh`)

| Workflow | Lịch chạy | Chức năng chính |
| :--- | :--- | :--- |
| **`WF0 - Global Error Handler`** | Tự động khi có lỗi | Bắt mọi lỗi phát sinh từ `WF1`–`WF4` và gửi cảnh báo chi tiết về Zalo Bot. |
| **`WF1 - Collect & AI Edit Pickleball (v3)`** | `07:00, 11:00, 15:00, 19:00` | Đọc nguồn `active = Y` từ `Sources_Config`, chuẩn hóa URL, lọc trùng 2 lớp (URL + Jaccard tiêu đề ≥ 0.6), trộn đều đa nguồn (`Limit = 1`), gọi Ollama (`qwen2.5:7b`, JSON mode) chấm điểm 1–10 & viết bài song ngữ, ghi `Content_Queue` và gửi thẻ duyệt kèm link ảnh về Zalo. |
| **`WF2 - Publish to Facebook (v3)`** | Mỗi `15 phút` (`*/15 * * * *`) | Chọn 1 bài `Approved` (`priority` tăng dần → `score` giảm dần → `approved_at` tăng dần), khóa `Posting`, tải ảnh binary đăng `/photos` (hoặc `/feed`), ghi `Posted_NoComment` + `fb_post_id` ngay để chống đăng trùng, chờ 15 giây thả First Comment, chốt `Posted` và gửi link bài viết về Zalo. |
| **`WF3 - Cleanup & Analytics (v3)`** | `06:30` hằng ngày | Chuyển `Expired` bài quá hạn (`Approved` quá `expires_at`, `Pending` > 3 ngày), cảnh báo bài treo `Posting` và kho `Approved < 2` qua Zalo, lấy `reach_24h` / `engagement_24h`, gửi báo cáo tuần vào Chủ nhật. |
| **`WF4 - Zalo Approval Bot (v3)`** | Mỗi `1 phút` (`* * * * *`) | Long-polling `getUpdates` (55s/phút) nhận lệnh từ `ZALO_CHAT_ID` trên Zalo (`list`, `duyệt`/`oke`/`được`, `bỏ`/`loại`) để cập nhật trực tiếp trạng thái trên `Content_Queue`. |

---

## 2. Cấu trúc thư mục

```text
11sport-automation/
├── docker-compose.yml           # Cấu hình n8n container (múi giờ Asia/Ho_Chi_Minh)
├── .env.example                 # Mẫu biến môi trường (copy sang .env)
├── .env                         # Biến môi trường thực tế (không commit lên git)
├── scripts/
│   ├── deploy-workflows.py      # Đẩy/cập nhật toàn bộ WF0-WF4 lên n8n qua REST API
│   └── backup-workflows.sh      # Xuất toàn bộ workflow ra JSON vào thư mục workflows/
├── templates/
│   ├── Content_Queue.csv        # Schema 26 cột cho tab Content_Queue
│   └── Sources_Config.csv       # Schema 9 cột cho tab Sources_Config
└── workflows/                   # Bản backup JSON các workflow (không chứa secrets)
```

---

## 3. Yêu cầu & Chuẩn bị môi trường

1. **Docker Desktop** (đã bật sẵn).
2. **Ollama** cài trên macOS và đã tải model `qwen2.5:7b`:
   ```bash
   /Applications/Ollama.app/Contents/Resources/ollama pull qwen2.5:7b
   ```
3. **File `.env`:** Copy từ `.env.example` và điền đầy đủ giá trị:
   ```bash
   cp .env.example .env
   ```
   Các biến cần có trong `.env`:
   - `N8N_API_URL=http://localhost:5678`
   - `N8N_API_KEY=...` *(lấy trong n8n Settings → n8n API)*
   - `GOOGLE_SPREADSHEET_ID=...` *(ID từ link Google Sheets)*
   - `ZALO_BOT_TOKEN=...` *(tạo qua `Zalo Bot Manager` trên app Zalo)*
   - `ZALO_CHAT_ID=...` *(ID cuộc trò chuyện riêng giữa bạn và Bot)*
   - `FB_PAGE_ID=...` *(ID Fanpage Facebook mục tiêu)*

---

## 4. Hướng dẫn khởi động hệ thống (All-in-One Docker)

File [docker-compose.yml](file:///Users/nguynbao/workspace/11sport-automation/docker-compose.yml) đã đóng gói sẵn cả **n8n**, **Ollama** và **ollama-init** (tự động tải model `qwen2.5:7b` khi chạy lần đầu trên máy mới).

### Chạy trên máy mới chỉ với 1 lệnh:
1. Copy thư mục dự án sang máy mới, tạo `.env` từ `.env.example` và điền `GOOGLE_SPREADSHEET_ID`, `ZALO_BOT_TOKEN`, `ZALO_CHAT_ID`, `FB_PAGE_ID`.
2. Khởi chạy toàn bộ stack:
   ```bash
   docker compose up -d
   ```
   *(Lần đầu `ollama-init` sẽ tự tải `qwen2.5:7b` vào volume `ollama_data`.)*
3. Truy cập **http://localhost:5678**, tạo tài khoản admin n8n và nhập 2 Credentials (`Google Sheets account`, `Facebook Graph account`).
4. Nạp toàn bộ 5 workflow (`WF0`–`WF4`) từ thư mục backup vào n8n bằng 1 lệnh:
   ```bash
   docker exec n8n n8n import:workflow --separate --input=/backup/workflows
   ```
   *(Hoặc dùng `python3 scripts/deploy-workflows.py` nếu đã tạo `N8N_API_KEY` trong `.env`.)*

*(Ghi chú: nếu chạy trên macOS muốn dùng Ollama cài trực tiếp ngoài Docker để tận dụng thêm RAM, chỉ cần đặt `OLLAMA_BASE_URL=http://host.docker.internal:11434` trong `.env` và chạy `OLLAMA_HOST=0.0.0.0:11434 ollama serve`.)*

---

## 5. Vận hành hằng ngày

### Duyệt bài qua Zalo (`Bot trợ lí anh Bảo`)
Khi `WF1` tổng hợp xong bài `Pending`, Bot sẽ gửi thẻ bài viết (kèm nội dung song ngữ, dữ kiện `key_facts`, link ảnh và link gốc). Bạn nhắn trực tiếp vào khung chat với Bot:

- **Xem danh sách `Pending`:** `list`, `ds`, `danh sách`, `xem`
- **Duyệt bài (`Approved`):** `ok`, `oke`, `duyệt`, `được`, `chốt`, `đăng`, `yes` *(có thể kèm số thứ tự, ví dụ `oke 2`)*
- **Loại bài (`Rejected`):** `bỏ`, `loại`, `không`, `ko`, `hủy`, `skip`, `next` *(có thể kèm số thứ tự, ví dụ `bỏ 2`)*

Sau khi duyệt, tối đa **15 phút** sau `WF2` sẽ tự động đăng bài có điểm cao nhất lên Facebook và nhắn lại link bài viết về Zalo.

### Quản lý nguồn tin (`Sources_Config`)
- Bật/tắt nguồn bằng cột `active` (`Y` / `N`).
- Chỉ bật `allow_image = Y` đối với các nguồn đã kiểm tra quyền sử dụng ảnh trong cột `license_note`.

---

## 6. Xử lý sự cố thường gặp

| Tình huống | Nguyên nhân | Cách khắc phục |
| :--- | :--- | :--- |
| **`WF1` báo `The connection was aborted` ở node Ollama** | `ollama serve` chưa chạy hoặc chưa đặt `OLLAMA_HOST=0.0.0.0:11434`. | Chạy lại `OLLAMA_HOST=0.0.0.0:11434 /Applications/Ollama.app/Contents/Resources/ollama serve`. |
| **`WF2` báo `Session has expired`** | Token lưu trong `Facebook Graph account` là User/Page token ngắn hạn (1 giờ). | Vào Meta Developer → *Trình gỡ lỗi mã truy cập* → bấm **Extend Access Token** → chạy `GET me/accounts` lấy `"access_token"` của Page (`Expires: Never`) → cập nhật vào n8n. |
| **Zalo Bot không phản hồi lệnh `duyệt`** | `WF4` chưa bật (`Active`) hoặc sai `ZALO_CHAT_ID` trong `.env`. | Kiểm tra `WF4` đang bật, và kiểm tra `ZALO_CHAT_ID` rồi chạy lại `docker compose up -d`. |
| **Bài bị kẹt ở trạng thái `Posting`** | n8n bị tắt/sập đúng lúc đang đăng bài. | Mở Fanpage kiểm tra xem bài đã lên chưa rồi cập nhật thủ công cột `status` trên Sheet (`Posted` hoặc `Approved`), **không** tự ý chạy lại khi chưa kiểm tra Page. |

---

## 7. Hướng dẫn chạy & quản lý Ollama (Docker)

Trong dự án này, **Ollama** được đóng gói sẵn trong `docker-compose.yml` với `restart: unless-stopped`, nên sẽ tự động chạy ngay khi Docker Desktop khởi động.

### Kiểm tra trạng thái & danh sách Model
- **Xem trạng thái container `ollama` và `n8n`:**
  ```powershell
  docker compose ps
  ```
- **Xem các model AI đã tải trong Ollama:**
  ```powershell
  docker exec ollama ollama list
  ```
- **Xem model đang được nạp trên RAM/VRAM:**
  ```powershell
  docker exec ollama ollama ps
  ```

### Bật / Khởi động lại & xem Log
- **Khởi động toàn bộ stack (nếu đang tắt):**
  ```powershell
  docker compose up -d
  ```
- **Khởi động lại riêng Ollama:**
  ```powershell
  docker restart ollama
  ```
- **Xem log hoạt động trực tiếp của Ollama:**
  ```powershell
  docker logs -f --tail 50 ollama
  ```

### Chat thử & quản lý Model
- **Chat trực tiếp với model (`qwen3:14b`) trên Terminal** *(gõ `/bye` để thoát)*:
  ```powershell
  docker exec -it ollama ollama run qwen3:14b
  ```
- **Tải thêm model mới:**
  ```powershell
  docker exec ollama ollama pull <tên_model>
  ```
- **Xóa model không dùng để giải phóng dung lượng:**
  ```powershell
  docker exec ollama ollama rm <tên_model>
  ```

### Địa chỉ kết nối (Base URL)
- **Từ bên trong n8n (cùng mạng Docker):** `http://ollama:11434` (hoặc `http://host.docker.internal:11434`)
- **Từ máy host Windows:** `http://localhost:11434`

---

## 8. Tự động hóa Douyin → TikTok (Song ngữ Việt & Anh tách 2 kênh)

Hệ thống bổ sung bộ xử lý video local (`video-worker` + `douyin-api`) và 3 workflow mới (`WF_TT1`, `WF_TT2`, `WF_TT3`) kết nối chung với `WF0` và `WF4` (Zalo Bot).

### Kiến trúc & Dịch vụ mới
- **`douyin-api` (`http://localhost:8080`)**: Parser tải video Douyin sạch watermark và tìm kiếm theo từ khóa/kênh.
- **`video-worker` (`http://localhost:8000`)**: Dùng GPU **RTX 3050** (`faster-whisper`) nhận diện thoại tiếng Trung kèm timestamp → gọi **Ollama (`qwen3:14b`)** chấm điểm & dịch Việt/Anh khớp thời lượng → **Edge-TTS** lồng tiếng + **FFmpeg** mix nền sân đấu (auto-ducking) + burn phụ đề `.ass` → xuất 2 file `_vi.mp4` và `_en.mp4` trong `media_tmp/output/`.
- **Preview qua Google Drive**: `WF_TT1` upload tạm 2 video thành phẩm lên Google Drive và gửi link xem trước về Zalo.
- **Duyệt qua Zalo Bot (`WF4` dùng chung)**:
  - `tt list` — xem các video TikTok đang `Pending`
  - `tt duyệt` hoặc `tt duyệt 2` — duyệt đăng cả 2 kênh VN & EN
  - `tt bỏ` hoặc `tt bỏ 2` — loại video
  - **Gửi thẳng link Douyin (`https://v.douyin.com/...`)** — ưu tiên tải, lồng tiếng và gửi preview về Zalo ngay lập tức.

### Thiết lập lần đầu cho TikTok
1. Tạo thêm 2 tab trong Google Sheet hiện tại từ [Douyin_Sources.csv](file:///c:/11Sport-automation/templates/Douyin_Sources.csv) và [TikTok_Queue.csv](file:///c:/11Sport-automation/templates/TikTok_Queue.csv).
2. Trong **n8n UI**, tạo Credential:
   - **Google Drive OAuth2** → gắn vào các node Google Drive trong `WF_TT1` và `WF_TT3`.
   - **TikTok VN OAuth2** & **TikTok EN OAuth2** (`OAuth2 API`, scope `video.publish` hoặc `video.upload`) → gắn vào `WF_TT2`.
3. Chạy `python scripts/deploy-tiktok-workflows.py` để đẩy/cập nhật `WF_TT1`, `WF_TT2`, `WF_TT3` và `WF4`.
4. Kiểm tra `TIKTOK_PUBLISH_MODE` (`DIRECT` hoặc `INBOX`) và `TIKTOK_PRIVACY_LEVEL` (`SELF_ONLY` khi chưa Audit, `PUBLIC_TO_EVERYONE` sau khi TikTok duyệt App) trong `.env`.
