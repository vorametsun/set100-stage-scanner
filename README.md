# SET100 Stage Scanner

แอปสแกนหุ้น SET100 ตามแนวคิด Stage Analysis (Stan Weinstein) จัดหุ้นแต่ละตัวเป็น Stage 1–4 ด้วยเส้นค่าเฉลี่ย 30 สัปดาห์
เป็นเว็บไฟล์เดียว (HTML + JavaScript ล้วน) ไม่ต้องมีเซิร์ฟเวอร์ และไม่ผูกกับ AI หรือบริการเจ้าใดเจ้าหนึ่ง ข้อมูลอัปเดตเองทุกวันด้วย GitHub Actions

A static Stage Analysis scanner for Thai SET100 stocks. Plain HTML/JS, no build step, no backend, no AI dependency. Prices are refreshed daily by a GitHub Actions job that writes JSON files the page reads.

> ใช้เพื่อการศึกษาเท่านั้น ไม่ใช่คำแนะนำการลงทุน · Educational use only, not investment advice.

---

## ภาษาไทย

### ทำงานอย่างไร
1. **GitHub Actions** (`.github/workflows/update-data.yml`) รันทุกวันจันทร์–ศุกร์ 18:30 น. เวลาไทย
2. รัน `scripts/fetch_data.py` ซึ่งดึงราคาย้อนหลัง 3 ปีจาก Yahoo Finance (ไลบรารี `yfinance`) ของหุ้นใน `config/set100.txt`
3. สคริปต์คำนวณเส้นเฉลี่ย 10/30/40 สัปดาห์ ผลตอบแทน 3/6/12 เดือน จุดสูงสุด/ต่ำสุด 52 สัปดาห์ และวอลุ่มเทียบค่าเฉลี่ย แล้วเขียนลง `data/th.json` และกราฟรายตัวที่ `data/charts/th/<ชื่อหุ้น>.json`
4. Actions commit ไฟล์ข้อมูลกลับเข้า repo แล้ว **GitHub Pages** เสิร์ฟ `index.html` ซึ่งอ่านไฟล์ JSON เหล่านี้และจัด Stage ในเบราว์เซอร์

### ใช้งาน / ดูแล
- **ดึงข้อมูลทันที:** แท็บ Actions → Update data → Run workflow
- **รายชื่อ SET100 เปลี่ยน** (ทุก 1 ม.ค. และ 1 ก.ค.): แก้ `config/set100.txt` หนึ่งชื่อต่อบรรทัด
- **เปลี่ยนกฎการจัด Stage:** แก้ฟังก์ชัน `classify()` ใน `index.html`
- **รันในเครื่อง:** `pip install -r requirements.txt && python scripts/fetch_data.py th && python -m http.server` แล้วเปิด http://localhost:8000
- **ดูหุ้นตามกลุ่ม (หุ้น US):** กดกลุ่มในหน้าภาพรวม หรือเลือกกลุ่มในหน้าสแกน กลุ่มเทคโนโลยีจะแยกกลุ่มย่อย (ชิป, ซอฟต์แวร์ ฯลฯ) และธีมที่จัดเองใน `config/themes.json`
- **หุ้น US (S&P 500):** มีแล้ว เลือกที่มุมขวาบน ข้อมูลอัปเดต 05:30 น. เวลาไทยหลังตลาด US ปิด รายชื่ออยู่ใน `config/sp500.txt`
- **สิ่งที่เปลี่ยน:** หน้า Watchlist แสดงหุ้นที่เข้าหรือออก Stage 2 ระหว่างสองสัปดาห์ที่ปิดแล้ว หรือมีข่าว FACT รายบริษัทที่มีต้นทางและวันที่ในช่วง 7 วันปฏิทิน (ICT) หุ้นหนึ่งตัวแสดงเพียงครั้งเดียว
- **บริษัทและพื้นฐาน:** เปิดรายละเอียดหุ้นเพื่อดูชื่อและประเภทธุรกิจ สำหรับหุ้นที่มีบันทึกคัดเองใน `fundamentalNotes` จะแสดงงวด ผลประกอบการ ประเด็นติดตาม และลิงก์ประกาศงบ หุ้นอื่นมีลิงก์โปรไฟล์เพื่อไปอ่านต้นทาง
- **บริบทจาก NEXUS:** กดดาวหุ้น แล้วเปิดรายละเอียดเพื่อดูข่าวรายบริษัท บริบทกลุ่ม หรือปฏิทินตลาดที่ตรงกับหุ้น พร้อมวันที่และต้นทาง รายการรุ่นแรกคัดจากรายงานวันที่ 8 ธ.ค. 2569 และอัปเดตผ่าน Pull Request ลิงก์บทวิเคราะห์เปิดใน Notion ตามสิทธิ์ของผู้ใช้
- **เพิ่มตลาดอื่น:** ดูหัวข้อ "Adding a market" ด้านล่าง

---

## English

### Architecture
```
GitHub Actions (cron, weekdays 11:30 and 22:30 UTC)
   └─ scripts/fetch_data.py th   (and: us)
        ├─ reads  config/markets.json, config/set100.txt
        ├─ fetches daily OHLCV (3y) from Yahoo Finance via yfinance
        └─ writes data/th.json  +  data/charts/th/<NAME>.json
   └─ commits data/ back to the repo
GitHub Pages serves index.html → fetch("data/th.json") → classify + render in the browser
```

| Path | What it is |
|---|---|
| `index.html` | The whole app: CSS, HTML, JS. No framework, no build. |
| `scripts/fetch_data.py` | Data pipeline. Only place that talks to the data source. |
| `config/markets.json` | Per-market settings: Yahoo suffix, universe file, benchmark, indices, currency, lot size. |
| `config/set100.txt` | SET100 tickers, one per line. |
| `config/sp500_sectors.csv` | S&P 500 GICS sector and sub-industry per ticker. Refreshed daily from Wikipedia by `scripts/fetch_sp500_sectors.py` (which also rewrites `sp500.txt`). |
| `config/themes.json` | Hand-picked themes (e.g. AI chips, cybersecurity) shown as chips inside the Technology group. Edit freely. |
| `config/sp500.txt` | S&P 500 tickers (`BRK.B` style; converted to Yahoo's `BRK-B`). |
| `data/` | Generated. Do not edit by hand. |
| `.github/workflows/update-data.yml` | Daily job. |
| `AGENTS.md` | Short brief for AI coding assistants. |

### Data format
`data/<market>.json`
```json
{
  "market": "th", "updated": "2026-12-08T11:35:00+00:00", "benchmark": "^SET.BK",
  "currency": "บาท", "lot": 100, "missing": [],
  "indices": [{"sym": "^SET.BK", "n": "SET", "c": 1458.07, "s10": 0, "s30": 0, "s40": 0, "s30_4w": 0, "h52": 0, "l52": 0, "p3": 0, "p6": 0, "pY": 0, "vr": null, "date": "2026-12-08"}],
  "rows":    [{"sym": "PTT", "n": "PTT", "c": 38.3, "...": "same fields as indices"}]
}
```
`closedWeeks` stores the latest two completed W-FRI cutoffs, each with `week`, `c`, `s10`, `s30`, `s40` and `pY`, calculated with data available at that cutoff. The last observed trading date must reach the Friday label. After a Friday holiday the comparison advances on the next observation. Watchlist compares consecutive weeks using `classify()`; the main Stage can include the current partial week. Older rows without this field show a pending message until refreshed.

Fields: `c` last close · `s10/s30/s40` simple moving averages of weekly closes (weeks end Friday; the current partial week counts) · `s30_4w` the 30-week average as of 4 weeks ago · `h52/l52` 252-day high/low · `p3/p6/pY` % change over 63/126/252 trading days · `vr` last day's volume ÷ average of the previous 10 days.

US rows may carry `company` (the Security column in the constituent list, populated on the next successful refresh) and carry `sec` (GICS sector) and `sub` (GICS sub-industry) from `config/sp500_sectors.csv`; index rows may carry `gics` (the sector an ETF stands for, which makes its tile clickable); the file also has `themes` copied from `config/themes.json`.

`data/charts/<market>/<NAME>.json` → `{"t":[unix seconds], "c":[weekly close], "v":[weekly volume]}`, last 170 weeks.

### Stage rules (in `index.html`, `classify()`)
- slope = `(s30 / s40 − 1) × 100`; rising if > 1, falling if < −1, else flat. (A proxy kept identical to the original Claude version; `s30_4w` is available if you want the true 4-week slope.)
- Price above `s30` and slope rising → **Stage 2**
- Price below `s30` and slope falling → **Stage 4**
- Price below `s30`, slope rising → Stage 2 if `s10 > s30` (pullback) else **Stage 3**
- Price above `s30`, slope falling → **Stage 1**
- Flat slope → Stage 3 if 12-month return > 15% else Stage 1
- **RS** = percentile rank (1–99) of `0.4·p3 + 0.3·p6 + 0.3·pY` within the universe
- **Breakout** = Stage 2, within 3% of the 52-week high, `vr ≥ 1.5`
- **Hold status**: Stage 2 above line → hold; Stage 2 below line → caution; Stage 3 → reduce; Stage 4 → avoid; Stage 1 → wait
- **Market stage** = the same rules applied to the benchmark index

### Adding a market
1. Add an entry to `config/markets.json` (e.g. `"us"` with `"yahoo_suffix": ""`, `"benchmark": "^GSPC"`, a universe file).
2. Add a step `python scripts/fetch_data.py us` to the workflow.
3. Add the market to `MARKETS` near the top of the script in `index.html`; the market selector appears automatically when there is more than one.

### Caveats
- Yahoo Finance is an unofficial, free source. If `yfinance` breaks, upgrade it in `requirements.txt` or swap the `download()` function for another source; nothing else depends on it.
- Symbols missing from a batch are retried one by one. A stock that still fails keeps its previous row, marked `"stale": true`, and is listed in `missing`. The script refuses to overwrite data if fewer than 80% of symbols download fresh.
- Watchlist and "alerts" live in the visitor's browser (localStorage); alerts appear when the page is opened.
- Sector indices are not included because Yahoo has no reliable symbols for SET sector indices.
- Yahoo often returns nothing for `^SET.BK`. `benchmark` in `config/markets.json` is a list: the first symbol that downloads is used for the market stage, and the fallback is TDEX.BK, an ETF that tracks the SET50.
