#!/usr/bin/env python3
"""Build FB5 (On-demand Search Article) and patch FB4 (Zalo bot) to trigger it.

Usage:
  python scripts/build-fb5-search.py            # chỉ ghi file JSON (nguồn + merged)
  python scripts/build-fb5-search.py --deploy   # ghi file + đẩy lên n8n (FB5 tạo mới/cập nhật, FB4 patch live, kích hoạt FB5)

Lệnh Zalo: "tìm bài: <chủ đề>"  (không phân biệt hoa/thường)
"""
import copy
import json
import os
import sys
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(ROOT, "workflows")
WF1 = os.path.join(WF, "wf1-collect-ai-edit-pickleball-v3-ahxUsV52R1bPasfe.json")
WF4 = os.path.join(WF, "wf4-zalo-approval-bot-v3-p0XYAEuvDCC5SfV9.json")
MERGED_FB = os.path.join(WF, "merged-fb-content-pipeline.json")
FB5_FILE = os.path.join(WF, "fb5-on-demand-search-article.json")
FB5_NAME = "FB5 - On-demand Search Article"
FB_LIVE_NAME = "FB - Content Pipeline (WF1-WF4)"
WEBHOOK_PATH = "fb-search-article"
IMAGE_WEBHOOK_PATH = "fb-image-action"

PREPARE_IMAGE = r"""
const b = $input.first().json.body || $input.first().json || {};
const mode = b.mode === 'attach' ? 'attach' : 'generate';
let error = '';
if (!b.source_url) error = 'Thiếu bài cần gắn ảnh.';
else if (mode === 'attach' && !b.photo_url) error = 'Không đọc được link ảnh từ tin nhắn Zalo (bot nhận được: ' + String(b.msg_keys || '?') + ').';
return [{ json: { mode, source_url: b.source_url || '', title: String(b.title || ''), key_facts: String(b.key_facts || ''),
  photo_url: String(b.photo_url || ''), index: Number(b.index || 1), flag: error ? 'error' : 'ok', error } }];
"""

OLLAMA_IMAGE_BODY = (
    "={{ JSON.stringify({ model: $env.OLLAMA_MODEL || 'qwen3:14b', stream: false, think: false, format: 'json', "
    "options: { temperature: 0.6, num_ctx: 2048, num_predict: 200 }, messages: ["
    "{ role: 'system', content: 'You write prompts for the Stable Diffusion XL image model. Given a Vietnamese social media post topic for a pickleball shop, "
    "reply ONLY with JSON {\"prompt\": \"...\"} where prompt is ONE English sentence, max 45 words, describing a vivid realistic photo: pickleball paddles, balls, "
    "an outdoor or indoor pickleball court, warm natural light. STRICT: no text, no letters, no logos, no brand names; do not depict any famous person "
    "(use anonymous players seen from behind or far away); illustrative only, never claim to show a specific product model.' }, "
    "{ role: 'user', content: 'Topic: ' + $json.title + '\\nKey facts: ' + String($json.key_facts || '').replace(/\\s+/g, ' ').slice(0, 500) } ] }) }}"
)

PARSE_IMAGE_PROMPT = r"""
const r = $('Prepare Image Request').first().json;
const FALLBACK = 'Pickleball players on a sunny outdoor court in Da Nang, paddles and bright yellow balls in the foreground, energetic mood, anonymous players seen from behind';
let prompt = '';
try {
  const content = String($input.first().json.message.content || '');
  prompt = String(JSON.parse(content.replace(/^```json\s*/i, '').replace(/```$/, '').trim()).prompt || '').trim();
} catch (e) { prompt = ''; }
if (prompt.length < 20) prompt = FALLBACK;
return [{ json: { ...r, prompt: prompt.slice(0, 600) } }];
"""

REPLY_IMAGE_SET = (
    "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: ("
    "'🖼️ Đã gắn ' + ($('Prepare Image Request').first().json.mode === 'generate' ? 'ảnh AI tự tạo' : 'ảnh bạn gửi') + ' cho bài #' + $('Prepare Image Request').first().json.index"
    " + ': ' + String($('Prepare Image Request').first().json.title || '').slice(0, 90)"
    " + '\\n👁️ Xem ảnh: https://drive.google.com/file/d/' + $('Upload Image (Drive)').first().json.id + '/view'"
    " + '\\n✅ Nhắn \"duyệt ' + $('Prepare Image Request').first().json.index + '\" để duyệt • \"tạo ảnh ' + $('Prepare Image Request').first().json.index + '\" để tạo lại • hoặc gửi ảnh khác để thay.').slice(0, 1950) }) }}"
)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def uid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "fb5:" + seed))


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


# --------------------------------------------------------------------------- JS code
BUILD_QUERIES = r"""
const body = $input.first().json.body || $input.first().json || {};
let q = String(body.query || '').replace(/\s+/g, ' ').trim().slice(0, 200);
// Cờ "tạo ảnh" ở cuối câu lệnh: bot sẽ tự tạo ảnh AI thay vì lấy ảnh của bài báo
let wantImage = '';
const genRe = /[\s,;|\-–]*(?:t[uự]\s*)?(?:t[aạ]o|sinh|gen)\s*[aả]nh(?:\s*ai)?\s*$/i;
if (genRe.test(q)) { wantImage = 'generate'; q = q.replace(genRe, '').trim(); }
if (!q) throw new Error('Thiếu chủ đề tìm bài (query rỗng)');
const strip = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
const STOP = new Set(['ve','cua','nha','va','la','cho','bai','tim','the','of','and','moi','new','mot','cac','nhung','co','san','pham','pickleball','pickle','ra','mat']);
const withPb = t => (/pickle/i.test(t) ? t : t + ' pickleball');
const variants = [...new Set([withPb(q), q])].slice(0, 2);
const toks = t => [...new Set(strip(t).replace(/[^a-z0-9\s]/g, ' ').split(/\s+/).filter(x => x.length >= 2 && !STOP.has(x)))];
return variants.map(v => ({ json: { query: q, search_query: v, tokens: toks(v), want_image: wantImage } }));
"""

PARSE_RANK = r"""
const q = String($('Build Search Queries').first().json.query || '');
const strip = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
const variants = $('Build Search Queries').all().map(i => i.json);
const BLOCK = /(^|\.)(facebook|youtube|youtu|tiktok|instagram|pinterest|twitter|x|zalo|shopee|lazada|tiki|amazon|ebay|bing|google)\.[a-z.]+$/i;
const DROP = /^(utm_|fbclid|gclid|mc_|ref$|igshid$)/i;

function normUrl(raw) {
  const m = String(raw || '').trim().match(/^(https?:\/\/)([^\/?#]+)([^?#]*)(\?[^#]*)?/i);
  if (!m) return null;
  const host = m[2].toLowerCase().replace(/^www\./, '');
  const kept = m[4] ? m[4].slice(1).split('&').filter(p => p && !DROP.test(p.split('=')[0])) : [];
  return { url: (m[1].toLowerCase() + host + (m[3] || '') + (kept.length ? '?' + kept.join('&') : '')).replace(/\/$/, ''), host };
}
const clean = s => String(s || '').replace(/<!\[CDATA\[|\]\]>/g, '').replace(/<[^>]+>/g, ' ')
  .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16))).replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(Number(d)))
  .replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>')
  .replace(/\s+/g, ' ').trim();
const realUrl = l => { const m = String(l).match(/[?&]url=([^&]+)/); if (!m) return l; try { return decodeURIComponent(m[1]); } catch (e) { return l; } };

const seen = new Set();
const out = [];
let vi = -1;
for (const it of $input.all()) {
  vi++;
  const tokens = (variants[vi] && variants[vi].tokens) || [];
  const xml = String(it.json.bingXml || '');
  const re = /<item>([\s\S]*?)<\/item>/gi;
  let m;
  while ((m = re.exec(xml)) !== null) {
    const b = m[1];
    const title = clean((b.match(/<title>([\s\S]*?)<\/title>/i) || [])[1]);
    const link = realUrl(clean((b.match(/<link>([\s\S]*?)<\/link>/i) || [])[1]));
    const desc = clean((b.match(/<description>([\s\S]*?)<\/description>/i) || [])[1]);
    const pub = clean((b.match(/<pubDate>([\s\S]*?)<\/pubDate>/i) || [])[1]);
    const n = normUrl(link);
    if (!n || BLOCK.test(n.host) || seen.has(n.url)) continue;
    if (!/pickle/i.test((variants[vi] && variants[vi].search_query) || '') && !/pickle/i.test(strip(title + ' ' + desc + ' ' + n.url))) continue;
    seen.add(n.url);
    const hay = strip(title + ' ' + desc);
    const hit = tokens.filter(t => hay.includes(t)).length;
    const titleHit = tokens.filter(t => strip(title).includes(t)).length;
    const ageDays = pub && !Number.isNaN(Date.parse(pub)) ? (Date.now() - Date.parse(pub)) / 86400000 : 999;
    const rel = (tokens.length ? (hit + titleHit) / (tokens.length * 2) : 0.5) + (ageDays < 14 ? 0.3 : ageDays < 60 ? 0.15 : 0);
    out.push({ json: { source_url: n.url, source_name: n.host, raw_title: title, snippet: desc, published_at: pub, rel } });
  }
}
out.sort((a, b) => b.json.rel - a.json.rel);
const top = out.filter(x => x.json.rel >= 0.3).slice(0, 8);
return top.length ? top : [{ json: { _no_result: true, query: q } }];
"""

FILTER_PICK = r"""
const q = String($('Build Search Queries').first().json.query || '');
const cands = $('Parse & Rank Results').all().map(i => i.json);
if (cands.length === 1 && cands[0]._no_result) return [{ json: { flag: 'none', query: q, reason: 'Không có kết quả tìm kiếm phù hợp.' } }];

const normT = s => String(s || '').replace(/\s+-\s+[^-]{2,50}$/, '').toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, ' ').replace(/\s+/g, ' ').trim();
const normU = u => String(u || '').trim().toLowerCase().replace(/^https?:\/\/(www\.)?/, '').replace(/[?#].*$/, '').replace(/\/$/, '');
const rows = $input.all().map(i => i.json).filter(r => r && (r.source_url || r.raw_title));
const urls = new Set(rows.map(r => normU(r.source_url)));
const titles = new Set(rows.map(r => normT(r.raw_title)).filter(Boolean));

const fresh = cands.filter(c => !urls.has(normU(c.source_url)) && !titles.has(normT(c.raw_title))).slice(0, 3);
if (!fresh.length) return [{ json: { flag: 'none', query: q, reason: 'Tất cả bài tìm được đều đã có trong hàng đợi/đã đăng.' } }];
return fresh.map(c => ({ json: { flag: 'ok', query: q, ...c } }));
"""

PICK_BEST = r"""
// Chọn 1 bài tốt nhất trong tối đa 3 ứng viên đã tải trang
const q = String($('Build Search Queries').first().json.query || '');
const cands = $('Filter Duplicates & Pick Top 3').all().map(i => i.json);
const pages = $input.all();
const strip = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
const tokens = [...new Set($('Build Search Queries').all().flatMap(i => i.json.tokens || []))];
const NAMED = { nbsp: 160, amp: 38, quot: 34, apos: 39, lt: 60, gt: 62, ndash: 8211, mdash: 8212, lsquo: 8216, rsquo: 8217, ldquo: 8220, rdquo: 8221, hellip: 8230, bull: 8226 };
'Agrave,Aacute,Acirc,Atilde,Auml,Aring,AElig,Ccedil,Egrave,Eacute,Ecirc,Euml,Igrave,Iacute,Icirc,Iuml,ETH,Ntilde,Ograve,Oacute,Ocirc,Otilde,Ouml,times,Oslash,Ugrave,Uacute,Ucirc,Uuml,Yacute,THORN,szlig,agrave,aacute,acirc,atilde,auml,aring,aelig,ccedil,egrave,eacute,ecirc,euml,igrave,iacute,icirc,iuml,eth,ntilde,ograve,oacute,ocirc,otilde,ouml,divide,oslash,ugrave,uacute,ucirc,uuml,yacute,thorn,yuml'.split(',').forEach((n, i) => { NAMED[n] = 0xC0 + i; });
const ent = s => String(s || '')
  .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
  .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(Number(d)))
  .replace(/&([a-zA-Z]+);/g, (m, n) => (NAMED[n] ? String.fromCodePoint(NAMED[n]) : m));
function ageDaysOf(iso) { const t = Date.parse(iso); return Number.isNaN(t) ? null : (Date.now() - t) / 86400000; }

function extract(html) {
  html = String(html || '');
  if (html.length < 500) return { text: '', title: '', pub: '', img: '' };
  const ogRaw = (html.match(/<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)/i)
    || html.match(/<meta[^>]+content=["']([^"']+)["'][^>]+property=["']og:image["']/i)
    || html.match(/<meta[^>]+name=["']twitter:image["'][^>]+content=["']([^"']+)/i) || [])[1] || '';
  const img = ent(ogRaw).trim();
  const title = ent((html.match(/<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)/i) || html.match(/<title[^>]*>([\s\S]*?)<\/title>/i) || [])[1] || '').trim();
  const pub = (html.match(/<meta[^>]+(?:article:published_time|datePublished)["'][^>]+content=["']([^"']+)/i) || [])[1] || '';
  const art = html.match(/<article[^>]*>([\s\S]*?)<\/article>/i) || html.match(/<main[^>]*>([\s\S]*?)<\/main>/i);
  const target = (art ? art[1] : html).replace(/<(script|style|nav|footer|aside)[^>]*>[\s\S]*?<\/\1>/gi, ' ');
  const paras = [];
  const re = /<(p|h2|h3|li|blockquote)[^>]*>([\s\S]*?)<\/\1>/gi;
  let m;
  while ((m = re.exec(target)) !== null) {
    const t = ent(m[2].replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim();
    if (t.length >= 35 && !/cookie|privacy policy|subscribe|newsletter|all rights reserved|đăng ký nhận/i.test(t)) paras.push(t);
  }
  return { text: paras.join('\n\n').slice(0, 7500), title, pub, img };
}

let best = null;
const scores = [];
cands.forEach((c, i) => {
  const pg = pages[i] ? extract(pages[i].json.pageHtml) : { text: '', title: '', pub: '', img: '' };
  const body = pg.text.length >= 400 ? pg.text : '';
  const hay = strip((pg.title || c.raw_title) + ' ' + c.snippet + ' ' + body.slice(0, 3000));
  const hit = tokens.length ? tokens.filter(t => hay.includes(t)).length / tokens.length : 0.5;
  const age = ageDaysOf(pg.pub || c.published_at);
  const recency = age === null ? 0 : (age <= 30 ? 3 : age <= 150 ? 2.5 : age <= 365 ? 1 : 0);
  const score = hit * 5 + Math.min(body.length / 2000, 1.5) + (body ? 1 : 0) + c.rel + recency;
  const cand = { c, pg, body, score };
  scores.push(`${i}:${Math.round(score * 100) / 100}|hit=${Math.round(hit * 100) / 100}|body=${body.length}|age=${age === null ? 'na' : Math.round(age)}|rel=${Math.round(c.rel * 100) / 100}`);
  if (!best || score > best.score) best = cand;
});

const c = best.c;
const wantGen = $('Build Search Queries').first().json.want_image === 'generate';
let imgUrl = String(best.pg.img || '').trim();
if (imgUrl.startsWith('//')) imgUrl = 'https:' + imgUrl;
else if (imgUrl.startsWith('/')) { try { imgUrl = new URL(c.source_url).origin + imgUrl; } catch (e) { imgUrl = ''; } }
if (!/^https?:\/\//i.test(imgUrl)) imgUrl = '';
const header = `[Chủ shop yêu cầu tìm bài về: "${q}". Chỉ viết dựa trên nội dung nguồn bên dưới.]`;
let content = best.body;
if (!content) content = `(Chỉ có đoạn tóm tắt từ kết quả tìm kiếm, KHÔNG tải được toàn văn — thiếu dữ liệu, hãy chấm điểm thấp nếu không đủ chi tiết.)\n${c.raw_title}\n${c.snippet}`;
let pubIso = '';
const pubRaw = best.pg.pub || c.published_at;
if (pubRaw && !Number.isNaN(Date.parse(pubRaw))) pubIso = new Date(Date.parse(pubRaw)).toISOString();
return [{ json: {
  flag: 'ok',
  query: q,
  source_url: c.source_url,
  source_name: c.source_name,
  raw_title: (best.pg.title || c.raw_title || '').slice(0, 300),
  raw_excerpt: (best.body || c.snippet || '').slice(0, 800),
  raw_content: (header + '\n\n' + content).slice(0, 8000),
  published_at: pubIso || 'không rõ',
  allow_image: (wantGen || !imgUrl) ? 'N' : 'Y',
  image_url: wantGen ? '' : imgUrl,
  want_image: wantGen ? 'generate' : '',
  _scores: scores.join(' ; '),
} }];
"""

NO_RESULT_BODY = (
    "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: ('🔎 Không tìm được bài phù hợp cho: \"' + $json.query + '\"\\n' "
    "+ $json.reason + '\\nThử đổi từ khóa (ví dụ thêm tên hãng/tên sản phẩm bằng tiếng Anh) rồi gửi lại \"tìm bài: ...\".').slice(0, 1950) }) }}"
)

# --------------------------------------------------------------------------- FB5 builder


def build_fb5():
    wf1 = load(WF1)
    N1 = {n["name"]: n for n in wf1["nodes"]}

    def clone(name, new_name=None, pos=None):
        n = copy.deepcopy(N1[name])
        n["id"] = uid(new_name or name)
        if new_name:
            n["name"] = new_name
        n["position"] = pos
        n.pop("webhookId", None)
        return n

    def code(name, js, pos, note):
        return {"id": uid(name), "name": name, "type": "n8n-nodes-base.code", "typeVersion": 2, "position": pos,
                "parameters": {"jsCode": js.strip()}, "notes": note, "notesInFlow": False}

    X, Y = 0, 300

    base_if = copy.deepcopy(next(n for n in load(WF4)["nodes"] if n["name"] == "Is Douyin Link?"))

    def mk_if(name, left, right, pos):
        n = copy.deepcopy(base_if)
        n.update({"id": uid(name), "name": name, "position": pos})
        n["parameters"]["conditions"]["conditions"][0].update({"id": uid("cond-" + name), "leftValue": left, "rightValue": right})
        return n

    def zalo_reply(name, body, pos):
        return {"id": uid(name), "name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos,
                "notes": "Why HTTP: Zalo Bot API.", "notesInFlow": False,
                "parameters": {"method": "POST", "url": "=https://bot-api.zaloplatforms.com/bot{{ $env.ZALO_BOT_TOKEN }}/sendMessage",
                               "sendBody": True, "specifyBody": "json", "jsonBody": body, "options": {}}}
    nodes = []
    nodes.append({
        "id": uid("note"), "name": "Ghi chú FB5", "type": "n8n-nodes-base.stickyNote", "typeVersion": 1,
        "position": [-40, 40], "parameters": {"width": 760, "height": 200, "content":
            "## FB5 · Tìm bài theo yêu cầu (Zalo)\n"
            "Zalo: `tìm bài: <chủ đề>` → FB4 gọi webhook `/webhook/" + WEBHOOK_PATH + "` → tìm Bing → lọc trùng với Content_Queue → "
            "tải trang → chọn 1 bài tốt nhất → Ollama viết caption song ngữ → ghi Content_Queue (`Pending`, xếp hàng như thường) → gửi thẻ duyệt về Zalo.\n"
            "Duyệt bằng lệnh Zalo như thường (`duyệt`, `bỏ`, `list`)."}})
    nodes.append({
        "id": uid("webhook"), "name": "Webhook Search Article", "type": "n8n-nodes-base.webhook", "typeVersion": 2,
        "position": [X, Y], "webhookId": uid("webhook-id"),
        "parameters": {"httpMethod": "POST", "path": WEBHOOK_PATH, "responseMode": "onReceived", "options": {}}})
    nodes.append(code("Build Search Queries", BUILD_QUERIES, [X + 240, Y], "Why Code: tách query + sinh biến thể tìm kiếm, không có node native tương ứng."))
    nodes.append({
        "id": uid("bing"), "name": "Search Web (Bing RSS)", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
        "position": [X + 480, Y], "onError": "continueRegularOutput", "retryOnFail": True, "maxTries": 8, "waitBetweenTries": 1000,
        "notes": "Why HTTP: Bing RSS không có node riêng (cùng cách ZL6 dùng).", "notesInFlow": False,
        "parameters": {
            "method": "GET",
            "url": "={{ 'https://www.bing.com/news/search?q=' + encodeURIComponent($json.search_query) + '&format=rss' }}",
            "sendHeaders": True,
            "headerParameters": {"parameters": [{"name": "User-Agent", "value": UA}]},
            "options": {"timeout": 10000, "response": {"response": {"responseFormat": "text", "outputPropertyName": "bingXml"}}}}})
    nodes.append(code("Parse & Rank Results", PARSE_RANK, [X + 720, Y], "Why Code: parse RSS XML + xếp hạng theo độ liên quan."))

    rq = clone("Read Content_Queue (All Status)", None, [X + 960, Y])
    rq["alwaysOutputData"] = True
    rq["executeOnce"] = True
    nodes.append(rq)
    nodes.append(code("Filter Duplicates & Pick Top 3", FILTER_PICK, [X + 1200, Y], "Why Code: so khớp trùng URL/tiêu đề với Content_Queue."))

    if_node = copy.deepcopy(load(WF4)["nodes"][[n["name"] for n in load(WF4)["nodes"]].index("Is Douyin Link?")])
    if_node.update({"id": uid("is-any"), "name": "Has Candidate?", "position": [X + 1440, Y]})
    cond = if_node["parameters"]["conditions"]["conditions"][0]
    cond.update({"id": uid("cond"), "leftValue": "={{ $json.flag }}", "rightValue": "ok"})
    nodes.append(if_node)

    nodes.append({
        "id": uid("noresult"), "name": "Reply Zalo No Result", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
        "position": [X + 1680, Y + 220], "notes": "Why HTTP: Zalo Bot API.", "notesInFlow": False,
        "parameters": {"method": "POST", "url": "=https://bot-api.zaloplatforms.com/bot{{ $env.ZALO_BOT_TOKEN }}/sendMessage",
                       "sendBody": True, "specifyBody": "json", "jsonBody": NO_RESULT_BODY, "options": {}}})

    nodes.append({
        "id": uid("fetch"), "name": "Fetch Candidate Page", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
        "position": [X + 1680, Y - 120], "onError": "continueRegularOutput", "retryOnFail": True, "maxTries": 3, "waitBetweenTries": 2000,
        "notes": "Why HTTP: tải HTML trang bài viết.", "notesInFlow": False,
        "parameters": {"method": "GET", "url": "={{ $json.source_url }}", "sendHeaders": True,
                       "headerParameters": {"parameters": [{"name": "User-Agent", "value": UA}]},
                       "options": {"timeout": 10000, "response": {"response": {"responseFormat": "text", "outputPropertyName": "pageHtml"}}}}})
    # Tên node phải trùng "Select 1 Candidate to Generate" vì "Prepare Content_Queue Row" (clone từ FB1) tham chiếu tên này
    nodes.append(code("Select 1 Candidate to Generate", PICK_BEST, [X + 1920, Y - 120], "Why Code: trích nội dung + chọn bài tốt nhất; giữ tên này vì Prepare Content_Queue Row tham chiếu."))

    nodes.append(clone("Ollama AI Score & Edit (JSON)", None, [X + 2160, Y - 120]))
    prep = clone("Prepare Content_Queue Row", None, [X + 2400, Y - 120])
    anchor = "let c = String(rawCaption || '').replace(/\\*\\*/g, '').trim();\n  if (!c) return '';\n"
    assert anchor in prep["parameters"]["jsCode"], "Không thấy điểm chèn trong formatCaption"
    prep["parameters"]["jsCode"] = prep["parameters"]["jsCode"].replace(
        anchor,
        anchor + "  // Dòng Hook không đánh số: thay emoji số (1️⃣ 2️⃣ ...) ở đầu dòng đầu tiên bằng icon pickleball\n"
        "  c = c.replace(/^\\s*[0-9]\\uFE0F?\\u20E3\\s*/, '🏓 ');\n", 1)
    nodes.append(prep)
    nodes.append(clone("Append Pending Row", None, [X + 2640, Y - 120]))
    fmt = clone("Format Pending Zalo Cards", None, [X + 2880, Y - 240])
    js = fmt["parameters"]["jsCode"]
    assert "BÀI MỚI CHỜ DUYỆT" in js
    fmt["parameters"]["jsCode"] = js.replace("📝 BÀI MỚI CHỜ DUYỆT", "🔎 BÀI THEO YÊU CẦU CHỜ DUYỆT")
    nodes.append(fmt)
    nodes.append(clone("Send Zalo Pending Card", None, [X + 3120, Y - 240]))
    nodes.append(clone("Save to Seen_Articles", None, [X + 2880, Y]))

    # ----- Nhánh "Tự tạo ảnh ngay sau khi tìm bài" (câu lệnh có kèm "tạo ảnh")
    nodes.append(mk_if("Want Generated Image?", "={{ $('Select 1 Candidate to Generate').first().json.want_image }}", "generate",
                       [X + 2880, Y + 220]))
    nodes.append({
        "id": uid("trig-gen"), "name": "Trigger Image Generate", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
        "position": [X + 3120, Y + 220], "notes": "Why HTTP: gọi webhook nhánh ảnh của chính workflow này.", "notesInFlow": False,
        "parameters": {"method": "POST", "url": "http://localhost:5678/webhook/" + IMAGE_WEBHOOK_PATH, "sendBody": True, "specifyBody": "json",
                       "jsonBody": "={{ JSON.stringify({ mode: 'generate', source_url: $json.source_url, title: $json.raw_title, key_facts: $json.key_facts, index: 1 }) }}",
                       "options": {"timeout": 10000}}})

    # ----- Nhánh ảnh: webhook fb-image-action (mode generate | attach)
    IY = Y + 640
    nodes.append({
        "id": uid("note-img"), "name": "Ghi chú nhánh ảnh", "type": "n8n-nodes-base.stickyNote", "typeVersion": 1,
        "position": [-40, IY - 200], "parameters": {"width": 900, "height": 160, "content":
            "## Nhánh ảnh · `/webhook/" + IMAGE_WEBHOOK_PATH + "`\n"
            "FB4 gọi khi bạn gửi ảnh cho bot (`attach`) hoặc gõ `tạo ảnh [số]` (`generate`, SDXL-Lightning chạy cục bộ qua container `image-worker`). "
            "Ảnh → Google Drive (public) → ghi `image_url` + `image_status=Own` vào `Content_Queue` → báo Zalo. "
            "FB2 đăng ảnh này qua `/photos`."}})
    nodes.append({
        "id": uid("webhook-img"), "name": "Webhook Image Action", "type": "n8n-nodes-base.webhook", "typeVersion": 2,
        "position": [X, IY], "webhookId": uid("webhook-img-id"),
        "parameters": {"httpMethod": "POST", "path": IMAGE_WEBHOOK_PATH, "responseMode": "onReceived", "options": {}}})
    nodes.append(code("Prepare Image Request", PREPARE_IMAGE, [X + 240, IY], "Why Code: kiểm tra đầu vào."))
    nodes.append(mk_if("Image Request Valid?", "={{ $json.flag }}", "ok", [X + 480, IY]))
    nodes.append(zalo_reply("Reply Zalo Image Error", "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: ('⚠️ ' + $json.error).slice(0, 1950) }) }}", [X + 720, IY + 240]))
    nodes.append(mk_if("Mode = Generate?", "={{ $json.mode }}", "generate", [X + 720, IY - 60]))
    nodes.append({
        "id": uid("ollama-img"), "name": "Ollama Image Prompt", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
        "position": [X + 960, IY - 160], "retryOnFail": True, "maxTries": 2, "waitBetweenTries": 3000,
        "notes": "Why HTTP: Ollama dịch chủ đề tiếng Việt thành prompt tiếng Anh cho SDXL (CLIP chỉ hiểu tiếng Anh).", "notesInFlow": False,
        "parameters": {"method": "POST", "url": "={{ ($env.OLLAMA_BASE_URL || 'http://ollama:11434').replace(/\\/$/, '') + '/api/chat' }}",
                       "sendBody": True, "specifyBody": "json", "jsonBody": OLLAMA_IMAGE_BODY, "options": {"timeout": 300000}}})
    nodes.append(code("Parse Image Prompt", PARSE_IMAGE_PROMPT, [X + 1200, IY - 160], "Why Code: parse JSON của Ollama + prompt dự phòng."))
    nodes.append({
        "id": uid("sdxl"), "name": "Generate Image (Local SDXL)", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
        "position": [X + 1440, IY - 160], "onError": "continueErrorOutput",
        "notes": "Why HTTP: container image-worker (SDXL-Lightning chạy cục bộ trên GPU, miễn phí). Lần đầu tải model ~7GB nên có thể mất vài phút.", "notesInFlow": False,
        "parameters": {"method": "POST", "url": "http://image-worker:8000/generate", "sendBody": True, "specifyBody": "json",
                       "jsonBody": "={{ JSON.stringify({ prompt: $json.prompt, width: 1024, height: 1024 }) }}",
                       "options": {"timeout": 900000, "response": {"response": {"responseFormat": "file", "outputPropertyName": "data"}}}}})
    nodes.append({
        "id": uid("dl-photo"), "name": "Download Zalo Photo", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
        "position": [X + 960, IY + 60], "onError": "continueErrorOutput",
        "notes": "Why HTTP: tải ảnh người dùng gửi qua Zalo.", "notesInFlow": False,
        "parameters": {"method": "GET", "url": "={{ $json.photo_url }}", "sendHeaders": True,
                       "headerParameters": {"parameters": [{"name": "User-Agent", "value": UA}]},
                       "options": {"timeout": 30000, "response": {"response": {"responseFormat": "file", "outputPropertyName": "data"}}}}})
    drive_cred = {"googleDriveOAuth2Api": {"id": "viSRDyKMHsIvi1ZW", "name": "Google Drive account"}}
    nodes.append({
        "id": uid("drive-up"), "name": "Upload Image (Drive)", "type": "n8n-nodes-base.googleDrive", "typeVersion": 3,
        "position": [X + 1680, IY - 40], "credentials": drive_cred,
        "parameters": {"authentication": "oAuth2", "resource": "file", "operation": "upload", "inputDataFieldName": "data",
                       "name": "={{ 'fbimg_' + $('Prepare Image Request').first().json.index + '_' + $now.toMillis() + '.' + ($binary.data.fileExtension || 'jpg') }}",
                       "driveId": {"__rl": True, "mode": "list", "value": "My Drive"},
                       "folderId": {"__rl": True, "mode": "id", "value": "={{ $env.GDRIVE_PREVIEW_FOLDER_ID || 'root' }}"}, "options": {}}})
    nodes.append({
        "id": uid("drive-share"), "name": "Share Image (Drive)", "type": "n8n-nodes-base.googleDrive", "typeVersion": 3,
        "position": [X + 1920, IY - 40], "credentials": drive_cred,
        "parameters": {"authentication": "oAuth2", "resource": "file", "operation": "share", "fileId": {"__rl": True, "mode": "id", "value": "={{ $json.id }}"},
                       "permissionsUi": {"permissionsValues": {"role": "reader", "type": "anyone"}}, "options": {}}})
    img_cols = ["source_url", "image_url", "image_status", "image_credit"]
    setrow = clone("Append Pending Row", "Set Row Image", [X + 2160, IY - 40])
    setrow["parameters"]["operation"] = "update"
    setrow["parameters"]["columns"] = {
        "mappingMode": "defineBelow",
        "value": {
            "source_url": "={{ $('Prepare Image Request').first().json.source_url }}",
            "image_url": "={{ 'https://drive.google.com/uc?export=download&id=' + $('Upload Image (Drive)').first().json.id }}",
            "image_status": "Own",
            "image_credit": "={{ $('Prepare Image Request').first().json.mode === 'generate' ? 'AI generated' : 'Owner photo (Zalo)' }}",
        },
        "schema": [{"id": c, "displayName": c, "required": False, "defaultMatch": False, "display": True, "type": "string", "canBeUsedToMatch": True} for c in img_cols],
        "attemptToConvertTypes": False, "convertFieldsToString": False, "matchingColumns": ["source_url"],
    }
    nodes.append(setrow)
    nodes.append(zalo_reply("Reply Zalo Image Set", REPLY_IMAGE_SET, [X + 2400, IY - 40]))
    nodes.append(zalo_reply("Reply Zalo Image Failed",
                            "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: ('⚠️ Không lấy/tạo được ảnh: ' + String(($json.error && ($json.error.message || $json.error)) || 'lỗi không rõ').slice(0, 300) + '\\nBạn có thể gửi ảnh trực tiếp cho bot để thay thế.').slice(0, 1950) }) }}",
                            [X + 1440, IY + 240]))

    conn = {}

    def link(a, b, out=0):
        conn.setdefault(a, {"main": []})
        while len(conn[a]["main"]) <= out:
            conn[a]["main"].append([])
        conn[a]["main"][out].append({"node": b, "type": "main", "index": 0})

    chain = ["Webhook Search Article", "Build Search Queries", "Search Web (Bing RSS)", "Parse & Rank Results",
             "Read Content_Queue (All Status)", "Filter Duplicates & Pick Top 3", "Has Candidate?"]
    for a, b in zip(chain, chain[1:]):
        link(a, b)
    link("Has Candidate?", "Fetch Candidate Page", 0)
    link("Has Candidate?", "Reply Zalo No Result", 1)
    chain2 = ["Fetch Candidate Page", "Select 1 Candidate to Generate", "Ollama AI Score & Edit (JSON)",
              "Prepare Content_Queue Row", "Append Pending Row"]
    for a, b in zip(chain2, chain2[1:]):
        link(a, b)
    link("Append Pending Row", "Format Pending Zalo Cards")
    link("Append Pending Row", "Save to Seen_Articles")
    link("Format Pending Zalo Cards", "Send Zalo Pending Card")
    link("Append Pending Row", "Want Generated Image?")
    link("Want Generated Image?", "Trigger Image Generate", 0)

    # nhánh ảnh
    link("Webhook Image Action", "Prepare Image Request")
    link("Prepare Image Request", "Image Request Valid?")
    link("Image Request Valid?", "Mode = Generate?", 0)
    link("Image Request Valid?", "Reply Zalo Image Error", 1)
    link("Mode = Generate?", "Ollama Image Prompt", 0)
    link("Mode = Generate?", "Download Zalo Photo", 1)
    link("Ollama Image Prompt", "Parse Image Prompt")
    link("Parse Image Prompt", "Generate Image (Local SDXL)")
    link("Generate Image (Local SDXL)", "Upload Image (Drive)", 0)
    link("Generate Image (Local SDXL)", "Reply Zalo Image Failed", 1)
    link("Download Zalo Photo", "Upload Image (Drive)", 0)
    link("Download Zalo Photo", "Reply Zalo Image Failed", 1)
    link("Upload Image (Drive)", "Share Image (Drive)")
    link("Share Image (Drive)", "Set Row Image")
    link("Set Row Image", "Reply Zalo Image Set")

    return {"name": FB5_NAME, "nodes": nodes, "connections": conn,
            "settings": {"timezone": "Asia/Ho_Chi_Minh", "executionOrder": "v1", "errorWorkflow": "Tz4Jrns6v4od9zaF"}}


# --------------------------------------------------------------------------- FB4 patch
PARSE_INSERT = r"""
  const searchMatch = rawText.match(/^\s*t[iì]m\s*b[aà]i\s*:\s*([\s\S]+)$/i);
  if (searchMatch && searchMatch[1].trim()) {
    cmds.push({ json: { chatId, rawText, platform: 'search_article', action: 'search_article', index: 1, query: searchMatch[1].trim().slice(0, 200) } });
    continue;
  }
"""
PARSE_ANCHOR = "  const douyinMatch ="


def patch_fb4(wf, prefix):
    """Chèn nhánh 'tìm bài:' vào FB4. prefix = '' (file nguồn) hoặc 'FB4 · ' (merged/live)."""
    nm = lambda s: prefix + s
    by = {n["name"]: n for n in wf["nodes"]}
    if nm("Is Search Article?") in by:
        return False  # đã patch
    parse = by[nm("Parse Zalo Command")]
    js = parse["parameters"]["jsCode"]
    assert PARSE_ANCHOR in js, "Không tìm thấy điểm chèn trong Parse Zalo Command"
    parse["parameters"]["jsCode"] = js.replace(PARSE_ANCHOR, PARSE_INSERT.strip("\n") + "\n" + PARSE_ANCHOR, 1)

    douyin = by[nm("Is Douyin Link?")]
    x, y = douyin["position"]
    is_search = copy.deepcopy(douyin)
    is_search.update({"id": uid(prefix + "is-search"), "name": nm("Is Search Article?"), "position": [x - 220, y]})
    c = is_search["parameters"]["conditions"]["conditions"][0]
    c.update({"id": uid("cond-search"), "rightValue": "search_article"})

    trig_src = by[nm("Trigger WF_TT1 Webhook")]
    trig = copy.deepcopy(trig_src)
    trig.update({"id": uid(prefix + "trig"), "name": nm("Trigger FB5 Search Webhook"), "position": [x, y - 260]})
    trig["parameters"]["url"] = "http://localhost:5678/webhook/" + WEBHOOK_PATH
    trig["parameters"]["jsonBody"] = "={{ JSON.stringify({ query: $json.query }) }}"

    rep_src = by[nm("Reply Zalo Douyin Queued")]
    rep = copy.deepcopy(rep_src)
    pn = nm("Parse Zalo Command")
    rep.update({"id": uid(prefix + "rep"), "name": nm("Reply Zalo Search Queued"), "position": [x + 260, y - 260]})
    rep["parameters"]["jsonBody"] = (
        "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: ('🔎 Đã nhận yêu cầu tìm bài: \"' + $('" + pn + "').item.json.query"
        " + '\"\\nĐang tìm, lọc trùng và viết caption song ngữ. Xong sẽ gửi thẻ duyệt về đây (khoảng 1–3 phút).').slice(0, 1950) }) }}")

    wf["nodes"].extend([is_search, trig, rep])
    cn = wf["connections"]
    cn[nm("Parse Zalo Command")] = {"main": [[{"node": nm("Is Search Article?"), "type": "main", "index": 0}]]}
    cn[nm("Is Search Article?")] = {"main": [[{"node": nm("Trigger FB5 Search Webhook"), "type": "main", "index": 0}],
                                              [{"node": nm("Is Douyin Link?"), "type": "main", "index": 0}]]}
    cn[nm("Trigger FB5 Search Webhook")] = {"main": [[{"node": nm("Reply Zalo Search Queued"), "type": "main", "index": 0}]]}
    return True


# ---- FB4 giai đoạn 2: ảnh (gửi ảnh / "tạo ảnh [số]")
PHOTO_INSERT = r"""
  const ph = msg.photo_url || (msg.photo && msg.photo.url) || (Array.isArray(msg.photo) ? ((msg.photo[msg.photo.length - 1] || {}).url || (msg.photo[msg.photo.length - 1] || {}).photo_url || '') : (typeof msg.photo === 'string' ? msg.photo : '')) || msg.image_url || (msg.attachment && msg.attachment.payload && msg.attachment.payload.url) || ((msg.attachments || [])[0] && ((msg.attachments[0].payload && msg.attachments[0].payload.url) || msg.attachments[0].url)) || '';
  const mtype = String(msg.message_type || it.event_name || '').toUpperCase();
  if (ph || /PHOTO|IMAGE/.test(mtype)) {
    const cap = String(msg.caption || msg.text || '').trim();
    const capNum = cap.match(/(\d+)/);
    cmds.push({ json: { chatId, rawText: cap, platform: 'image_photo', action: 'image_photo', index: capNum ? Math.max(1, parseInt(capNum[1], 10)) : 1, photo_url: String(ph), msg_keys: Object.keys(msg).join(',') } });
    continue;
  }
"""
PHOTO_ANCHOR = "  if (!rawText) continue;\n"
GEN_INSERT = r"""
  const genMatch = rawText.match(/^\s*(?:t[uự]\s*)?t[aạ]o\s*[aả]nh\b(?:[^\d]*(\d+))?/i);
  if (genMatch) {
    cmds.push({ json: { chatId, rawText, platform: 'image_gen', action: 'image_gen', index: genMatch[1] ? Math.max(1, parseInt(genMatch[1], 10)) : 1 } });
    continue;
  }
"""
RESOLVE_IMAGE = r"""
const cmd = $('__PARSE__').first().json;
const rows = $input.all().map(i => i.json).filter(r => r && r.source_url);
const pending = rows.filter(r => String(r.status || '').trim() === 'Pending').sort((a, b) => { const ca = Date.parse(a.created_at || 0) || 0; const cb = Date.parse(b.created_at || 0) || 0; if (cb !== ca) return cb - ca; return Number(b.score || 0) - Number(a.score || 0); });
if (cmd.action === 'image_photo' && !cmd.photo_url) {
  return [{ json: { _route: 'reply_only', replyText: '⚠️ Bot nhận được ảnh nhưng không đọc được link ảnh (trường dữ liệu: ' + (cmd.msg_keys || '?') + '). Bạn báo lại để mình chỉnh.' } }];
}
if (pending.length === 0) return [{ json: { _route: 'reply_only', replyText: 'ℹ️ Chưa có bài Pending nào để gắn ảnh. Hãy gõ "tìm bài: ..." trước.' } }];
const target = pending[cmd.index - 1];
if (!target) return [{ json: { _route: 'reply_only', replyText: `⚠️ Không tìm thấy bài số ${cmd.index} (hiện có ${pending.length} bài Pending). Gõ "list" để xem lại.` } }];
return [{ json: { _route: 'image', mode: cmd.action === 'image_photo' ? 'attach' : 'generate', source_url: target.source_url, title: target.raw_title, key_facts: target.key_facts || '', photo_url: cmd.photo_url || '', index: cmd.index, msg_keys: cmd.msg_keys || '' } }];
"""
HELP_ANCHOR = "• Hoặc gửi thẳng link Douyin"
HELP_INSERT = ("• Tìm bài: \\\"tìm bài: <chủ đề>\\\" (thêm \\\"tạo ảnh\\\" ở cuối để bot tự tạo ảnh AI)\\n"
               "• Ảnh: gửi ảnh cho bot (gắn vào bài Pending mới nhất, ghi \\\"bài 2\\\" để chọn bài khác) hoặc \\\"tạo ảnh [số]\\\"\\n")


def patch_fb4_images(wf, prefix):
    nm = lambda s: prefix + s
    by = {n["name"]: n for n in wf["nodes"]}
    if nm("Is Image Cmd?") in by:
        return False
    assert nm("Is Search Article?") in by, "Cần patch_fb4 (tìm bài) trước"
    parse = by[nm("Parse Zalo Command")]
    js = parse["parameters"]["jsCode"]
    assert PHOTO_ANCHOR in js and PARSE_ANCHOR in js, "Không tìm thấy điểm chèn trong Parse Zalo Command"
    js = js.replace(PHOTO_ANCHOR, PHOTO_INSERT.strip("\n") + "\n" + PHOTO_ANCHOR, 1)
    js = js.replace(PARSE_ANCHOR, GEN_INSERT.strip("\n") + "\n" + PARSE_ANCHOR, 1)
    parse["parameters"]["jsCode"] = js

    res_name = nm("Resolve Action & Target Article")
    if res_name in by and HELP_ANCHOR in by[res_name]["parameters"]["jsCode"]:
        by[res_name]["parameters"]["jsCode"] = by[res_name]["parameters"]["jsCode"].replace(HELP_ANCHOR, HELP_INSERT + HELP_ANCHOR, 1)

    x, y = by[nm("Is Search Article?")]["position"]
    is_img = copy.deepcopy(by[nm("Is Douyin Link?")])
    is_img.update({"id": uid(prefix + "is-img"), "name": nm("Is Image Cmd?"), "position": [x, y + 520]})
    cnd = is_img["parameters"]["conditions"]["conditions"][0]
    cnd.update({"id": uid("cond-img"), "rightValue": "^image_", "operator": {"type": "string", "operation": "regex"}})

    read = copy.deepcopy(by[nm("Read Pending Rows (WF4)")])
    read.update({"id": uid(prefix + "read-img"), "name": nm("Read Pending Rows (Image)"), "position": [x + 220, y + 520]})

    resolve = {"id": uid(prefix + "resolve-img"), "name": nm("Resolve Image Target"), "type": "n8n-nodes-base.code", "typeVersion": 2,
               "position": [x + 440, y + 520], "parameters": {"jsCode": RESOLVE_IMAGE.replace("__PARSE__", nm("Parse Zalo Command")).strip()},
               "notes": "Why Code: chọn bài Pending theo số thứ tự (cùng thứ tự với lệnh list).", "notesInFlow": False}

    route = copy.deepcopy(by[nm("Is Douyin Link?")])
    route.update({"id": uid(prefix + "route-img"), "name": nm("Image Target Found?"), "position": [x + 660, y + 520]})
    route["parameters"]["conditions"]["conditions"][0].update({"id": uid("cond-route"), "leftValue": "={{ $json._route }}", "rightValue": "image"})

    trig = copy.deepcopy(by[nm("Trigger FB5 Search Webhook")])
    trig.update({"id": uid(prefix + "trig-img"), "name": nm("Trigger FB5 Image Webhook"), "position": [x + 880, y + 440]})
    trig["parameters"]["url"] = "http://localhost:5678/webhook/" + IMAGE_WEBHOOK_PATH
    trig["parameters"]["jsonBody"] = ("={{ JSON.stringify({ mode: $json.mode, source_url: $json.source_url, title: $json.title, key_facts: $json.key_facts,"
                                      " photo_url: $json.photo_url, index: $json.index, msg_keys: $json.msg_keys }) }}")

    queued = copy.deepcopy(by[nm("Reply Zalo Search Queued")])
    queued.update({"id": uid(prefix + "queued-img"), "name": nm("Reply Zalo Image Queued"), "position": [x + 1120, y + 440]})
    rn = nm("Resolve Image Target")
    queued["parameters"]["jsonBody"] = (
        "={{ JSON.stringify({ chat_id: $env.ZALO_CHAT_ID, text: (($('" + rn + "').item.json.mode === 'generate' ? '🎨 Đang tạo ảnh AI cho bài #' : '📥 Đang lưu ảnh bạn gửi cho bài #')"
        " + $('" + rn + "').item.json.index + ': ' + String($('" + rn + "').item.json.title || '').slice(0, 90) + '\\nXong sẽ báo lại để bạn duyệt.').slice(0, 1950) }) }}")

    info = copy.deepcopy(by[nm("Reply Zalo Info / List")])
    info.update({"id": uid(prefix + "info-img"), "name": nm("Reply Zalo Image Info"), "position": [x + 880, y + 620]})

    wf["nodes"].extend([is_img, read, resolve, route, trig, queued, info])
    cn = wf["connections"]
    cn[nm("Is Search Article?")]["main"][1] = [{"node": nm("Is Image Cmd?"), "type": "main", "index": 0}]
    cn[nm("Is Image Cmd?")] = {"main": [[{"node": nm("Read Pending Rows (Image)"), "type": "main", "index": 0}],
                                         [{"node": nm("Is Douyin Link?"), "type": "main", "index": 0}]]}
    cn[nm("Read Pending Rows (Image)")] = {"main": [[{"node": nm("Resolve Image Target"), "type": "main", "index": 0}]]}
    cn[nm("Resolve Image Target")] = {"main": [[{"node": nm("Image Target Found?"), "type": "main", "index": 0}]]}
    cn[nm("Image Target Found?")] = {"main": [[{"node": nm("Trigger FB5 Image Webhook"), "type": "main", "index": 0}],
                                               [{"node": nm("Reply Zalo Image Info"), "type": "main", "index": 0}]]}
    cn[nm("Trigger FB5 Image Webhook")] = {"main": [[{"node": nm("Reply Zalo Image Queued"), "type": "main", "index": 0}]]}
    return True


# --------------------------------------------------------------------------- deploy
def env_key():
    with open(os.path.join(ROOT, ".env"), encoding="utf-8") as f:
        for line in f:
            if line.startswith("N8N_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("Thiếu N8N_API_KEY trong .env")


def api(method, path, body=None):
    req = urllib.request.Request(
        "http://localhost:5678" + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-N8N-API-KEY": env_key(), "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def payload(wf):
    return {"name": wf["name"], "nodes": wf["nodes"], "connections": wf["connections"],
            "settings": {k: v for k, v in wf.get("settings", {}).items()
                         if k in ("timezone", "executionOrder", "errorWorkflow", "saveManualExecutions",
                                  "saveExecutionProgress", "saveDataErrorExecution", "saveDataSuccessExecution", "executionTimeout")}}


def main():
    fb5 = build_fb5()
    save(FB5_FILE, fb5)
    print("Wrote", FB5_FILE, len(fb5["nodes"]), "nodes")

    wf4 = load(WF4)
    print("wf4 source patched:", patch_fb4(wf4, ""), patch_fb4_images(wf4, ""))
    save(WF4, wf4)
    merged = load(MERGED_FB)
    print("merged patched:", patch_fb4(merged, "FB4 · "), patch_fb4_images(merged, "FB4 · "))
    save(MERGED_FB, merged)

    if "--deploy" not in sys.argv:
        return
    existing = {w["name"]: w for w in api("GET", "/api/v1/workflows?limit=100")["data"]}

    # FB5
    if FB5_NAME in existing:
        fid = existing[FB5_NAME]["id"]
        api("PUT", f"/api/v1/workflows/{fid}", payload(fb5))
    else:
        fid = api("POST", "/api/v1/workflows", payload(fb5))["id"]
    print("FB5 id", fid)
    api("POST", f"/api/v1/workflows/{fid}/activate")
    print("FB5 activated")

    # FB4 live (backup trước)
    live_id = existing[FB_LIVE_NAME]["id"]
    live = api("GET", f"/api/v1/workflows/{live_id}")
    bdir = os.path.join(ROOT, "workflows", "_backup")
    os.makedirs(bdir, exist_ok=True)
    bfile = os.path.join(bdir, f"fb-content-pipeline-live-{live_id}.{__import__('time').strftime('%Y%m%d-%H%M%S')}.json")
    save(bfile, live)
    a = patch_fb4(live, "FB4 · ")
    b = patch_fb4_images(live, "FB4 · ")
    if a or b:
        api("PUT", f"/api/v1/workflows/{live_id}", payload(live))
        print("Live FB pipeline patched", a, b)
    else:
        print("Live FB pipeline already patched")
    if not api("GET", f"/api/v1/workflows/{live_id}").get("active"):
        api("POST", f"/api/v1/workflows/{live_id}/activate")


if __name__ == "__main__":
    main()
