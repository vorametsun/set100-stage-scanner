# SET100 Stage Scanner

แอปสแกนหุ้น SET100 ตามแนวคิด Stage Analysis (Stan Weinstein) จัดหุ้นแต่ละตัวเป็น Stage 1–4 ด้วยเส้นค่าเฉลี่ย 30 สัปดาห์
เป็นเว็บไฟล์เดียว (HTML + JavaScript ล้วน) ไม่ต้องมีเซิร์ฟเวอร์ และไม่ผูกกับ AI หรือบริการเจ้าใดเจ้าหนึ่ง ข้อมูลอัปเดตตามรอบวันทำการด้วย GitHub Actions

A static Stage Analysis scanner for Thai SET100 stocks. Plain HTML/JS, no build step, no backend, no AI dependency. Prices are refreshed daily by a GitHub Actions job that writes JSON files the page reads.

> ใช้เพื่อการศึกษาเท่านั้น ไม่ใช่คำแนะนำการลงทุน · Educational use only, not investment advice.

---

## ภาษาไทย

### ทำงานอย่างไร
1. **GitHub Actions** (`.github/workflows/update-data.yml`) ตั้งเวลาเริ่มงานไทย 18:30 น. วันจันทร์–ศุกร์ และงานสหรัฐฯ 05:30 น. วันอังคาร–เสาร์ ตามเวลาไทย ข้อมูลขึ้นหลังเข้าคิวและประมวลผลสำเร็จ
2. รัน `scripts/fetch_data.py` ซึ่งดึงราคาย้อนหลังสูงสุด 10 ปีจาก Yahoo Finance (ไลบรารี `yfinance`) ของหุ้นใน `config/set100.txt`
3. สคริปต์คำนวณเส้นเฉลี่ย 10/30/40 สัปดาห์ ผลตอบแทน 3/6/12 เดือน จุดสูงสุด/ต่ำสุด 52 สัปดาห์ และวอลุ่มเทียบค่าเฉลี่ย แล้วเขียนลง `data/th.json` และกราฟรายตัวที่ `data/charts/th/<ชื่อหุ้น>.json`
4. Actions commit ไฟล์ข้อมูลกลับเข้า repo แล้ว **GitHub Pages** เสิร์ฟ `index.html` ซึ่งอ่านไฟล์ JSON เหล่านี้และจัด Stage ในเบราว์เซอร์

### การตรวจและแจ้งเตือนรอบอัตโนมัติ

รอบที่ตลาดเปิดจะตรวจวันที่ ความครบถ้วน กราฟ Replay พอร์ตจำลอง และสถานะของอีกตลาดก่อนบันทึกข้อมูล จากนั้นตรวจไฟล์บนเว็บจริงกับรุ่นที่บันทึกไว้ หากผ่านจะแจ้งผ่าน GitHub Mobile ใน [ตลาดไทย](https://github.com/vorametsun/set100-stage-scanner/issues/48) หรือ [ตลาดสหรัฐฯ](https://github.com/vorametsun/set100-stage-scanner/issues/49) โดยไม่เรียกโมเดล เปิด Direct mentions และตั้ง Working Hours ให้ครอบคลุมรอบเช้าและเย็น รวมถึงเวลารอคิว

นับตามตลาดและวันซื้อขายของตลาดนั้น สหรัฐฯ ใช้ S&P 500, Nasdaq-100 และหุ้นแม่ DR ชุดเดียวกัน ตรวจและรายงานจำนวนราคาปิด กราฟ และข้อมูลพื้นฐานเทียบกับรายชื่อที่ต้องมีจริงในแต่ละรอบ แยกจำนวนงบ SEC ที่เข้าเกณฑ์ออกจากราคาหุ้น ไม่ส่งรายงานแยกตามดัชนี

ถ้าตรวจไม่ผ่านหรือไม่มีรายงานหลังเวลานัด 2 ชั่วโมง ระบบจะแจ้งใน [ช่องแจ้งเหตุ](https://github.com/vorametsun/set100-stage-scanner/issues/50) โดยตรวจประวัติทั้งช่องตลาดและช่องแจ้งเหตุก่อนแท็กผู้รับ หากตรวจซ้ำผ่านจะปรับผลบนข้อความแจ้งเหตุเดิม พร้อมลิงก์รอบก่อนและหลังแก้ไข ไม่สร้างข้อความแท็กซ้ำ เมื่อ GitHub ไม่ตอบกลับหลังสั่งโพสต์ ระบบจะอ่านหลักฐานซ้ำเพื่อยืนยันผลการส่ง

งานตรวจซ้ำบน Cloud เวลาไทย 20:30 น. สำหรับไทย และ 07:30 น. สำหรับสหรัฐฯ ตรวจข้อมูลและเว็บจริงอีกครั้ง นับข้อความที่แท็กผู้รับจากบอตตามวันตลาด และอ่าน 👍 ของเจ้าของที่ข้อความจริง เก็บผลในสรุป GitHub Actions ถ้ายังไม่กด 👍 จะรอยืนยัน ไม่ส่งซ้ำและไม่เรียก AI จากเหตุนี้ GitHub ยืนยันจำนวนข้อความได้ แต่ยืนยันจำนวนแบนเนอร์บนโทรศัพท์ไม่ได้

งาน AI แก้เหตุแยกจาก GitHub Actions รับเฉพาะอีเมลแจ้งเหตุของ GitHub จึงต้องคงการติดตามอีเมลของ #50 ไว้ รวมถึงกรณีพบปัญหาตอนตรวจซ้ำหลังเคยรายงานว่าผ่านแล้ว ซึ่งระบบจะแจ้งเหตุทาง #50 โดยไม่แท็กผู้รับเพิ่ม ข้อความใน Issues เป็นสาธารณะ ห้ามใส่ข้อมูลส่วนบุคคลหรือความลับ

ตรวจและอัปเดตวันปิดตลาดใน `scripts/market_calendar.py` เมื่อมีประกาศพิเศษหรือก่อนเริ่มปีใหม่ที่ยังไม่ครอบคลุม (ไทยถึงปี 2027 และสหรัฐฯ ถึงปี 2028) ถ้าขาดปฏิทิน ระบบจะแจ้งเหตุแทนการเดาวันทำการ วันปิดเร็วถือเป็นวันทำการ

### ใช้งาน / ดูแล
- **ทดสอบการแจ้งเตือน:** ที่ Actions → STAGE monitor verification → Run workflow บน main เลือก `notify` เมื่อต้องการทดสอบ GitHub Mobile ทั้งสองตลาด ระบบใช้วันที่ราคาล่าสุดที่บันทึกไว้และตรวจเว็บโดยไม่อัปเดตราคา การทดสอบนี้ไม่ยืนยันวันซื้อขายรอบใหม่
- **ดึงข้อมูลทันที:** แท็บ Actions → Update data → Run workflow
- **รายชื่อ SET100 เปลี่ยน** (ทุก 1 ม.ค. และ 1 ก.ค.): แก้ `config/set100.txt` หนึ่งชื่อต่อบรรทัด
- **เปลี่ยนกฎการจัด Stage:** แก้ `orbit_weeks()` ใน `scripts/fetch_data.py` แล้วรอรอบสร้างข้อมูลใหม่
- **รันในเครื่อง:** `pip install -r requirements.txt && python scripts/fetch_data.py th && python -m http.server` แล้วเปิด http://localhost:8000
- **ดูหุ้นตามกลุ่ม (หุ้น US):** กดกลุ่มในหน้าภาพรวม หรือเลือกกลุ่มในหน้าสแกน กลุ่มเทคโนโลยีจะแยกกลุ่มย่อย (ชิป, ซอฟต์แวร์ ฯลฯ) และธีมที่จัดเองใน `config/themes.json`
- **DR หุ้นสหรัฐฯ:** เลือกในเมนูตลาดหรือเปิด `#dr` ค้นจากชื่อหุ้นแม่ ชื่อบริษัท หรือรหัส DR กดการ์ดเพื่อเปิดข้อมูลหุ้นแม่ที่มีราคาและกราฟจากแหล่งข้อมูลเดิม หุ้นแม่นอก S&P 500 ได้ใช้เกณฑ์ ORBIT, Minervini และเรตติ้งเดียวกัน ค่า RS เทียบหุ้นใน S&P 500 ที่มีผลตอบแทนครบและมีวันที่ราคาเดียวกัน รายชื่อใน `config/us-dr.json` คัดจากรายการ DR โดยใช้ตลาดและรหัสหลักทรัพย์อ้างอิง ตัวกรองใช้ Sector และกลุ่มย่อยจากชุดข้อมูล S&P 500 เมื่อมีข้อมูล ส่วนหุ้นนอกชุดใช้ข้อมูลกลุ่มจาก Nasdaq Stock Screener และโปรไฟล์ที่ระบุใน `classificationSources` ของไฟล์เดียวกัน รายชื่อ Theme ใช้ชุดเดียวกับ S&P 500 ตรวจสอบสถานะและราคา DR ผ่านลิงก์ SET และอัปเดตรายการผ่าน Pull Request
- **หุ้นสหรัฐฯ** เลือก S&P 500, Nasdaq-100 (`#ndx`), All US (`#all-us`) หรือหุ้นแม่ DR (`#dr`) ในเมนูตลาด หุ้นที่อยู่หลายกลุ่มใช้ราคา กราฟ และงบชุดเดียวกัน ทุกกลุ่มอัปเดตพร้อมกันรอบ 05:30 น. ตามเวลาไทยและรับแจ้งเตือนรอบสหรัฐฯ เดิม
- **เปรียบเทียบ S&P 500 กับ Nasdaq-100** ดูสัดส่วนหุ้น Stage 2 จากหุ้นที่จัด Stage ได้ในสัปดาห์ปิดเดียวกัน กดจำนวนหุ้นที่เข้าหรือออก Stage 2 เพื่อดูรายชื่อใน Scanner ระบบนับการเปลี่ยนแปลงเฉพาะหุ้นที่มีข้อมูลสองสัปดาห์ติดกัน ในมุมมอง Nasdaq-100 ค่า RS จัดอันดับในกลุ่มสมาชิก ส่วนผลตอบแทน 6 เดือนเทียบกับดัชนี Nasdaq-100 (`^NDX`) ณ วันราคาเดียวกัน
- **สิ่งที่เปลี่ยน:** หน้า Watchlist แสดงหุ้นที่เข้าหรือออก Stage 2 ระหว่างสองสัปดาห์ที่ปิดแล้ว หรือมีข่าว FACT รายบริษัทที่มีต้นทางและวันที่ในช่วง 7 วันปฏิทิน (ICT) หุ้นหนึ่งตัวแสดงเพียงครั้งเดียว
- **บริษัทและพื้นฐาน:** เปิดรายละเอียดหุ้นเพื่อดูชื่อและประเภทธุรกิจ ทุกหุ้นแสดงตัวเลขพื้นฐานอัตโนมัติ (P/E, P/BV, ROE, อัตรากำไร, การเติบโต, ปันผล, มูลค่าตลาด, วันประกาศงบ) จาก TradingView สำรองด้วย Yahoo และหุ้นที่มีบันทึกคัดเองใน `fundamentalNotes` จะแสดงงวด ผลประกอบการ ประเด็นติดตาม และลิงก์ประกาศงบ หุ้นอื่นมีลิงก์โปรไฟล์เพื่อไปอ่านต้นทาง
- **บริบทจาก NEXUS:** กดดาวหุ้น แล้วเปิดรายละเอียดเพื่อดูข่าวรายบริษัท บริบทกลุ่ม หรือปฏิทินตลาดที่ตรงกับหุ้น พร้อมวันที่และต้นทาง แสดงงบ SEC ที่เข้าเกณฑ์ในช่วง 7 วันล่าสุดแยกตามบริษัท รายการรุ่นแรกคัดจากรายงานวันที่ 8 ธ.ค. 2569 และอัปเดตผ่าน Pull Request ลิงก์บทวิเคราะห์เปิดใน Notion ตามสิทธิ์ของผู้ใช้
- **วิเคราะห์ตลาด:** `#analysis` แสดงสรุปตลาดอัตโนมัติจาก STAGE และแยกคลังรายงาน NEXUS สำหรับสหรัฐฯ พร้อม Snapshot ID วันตัดข้อมูล และลิงก์ต้นทางสาธารณะ อ่านแยกจากความกว้างตลาด ORBIT ที่ใช้ข้อมูล STAGE ของ S&P 500 ตามรอบปกติ กดชื่อกลุ่มเพื่อเปิดเครื่องสแกนกลุ่มนั้น
- **เพิ่มตลาดอื่น:** ดูหัวข้อ "Adding a market" ด้านล่าง

---

## English

### Data checks and publication

The Thai schedule only updates Thailand. The US schedule refreshes S&P 500 and Nasdaq-100 membership, prices, global markets, risk, filings and fundamentals. Manual runs and pushes to main that change `scripts/data_health.py` refresh both markets. A release which includes verified data may put `[skip data refresh]` in its commit message to skip only the redundant push refresh. A skipped source keeps its last check time. A partial report names unavailable, stale or out-of-session symbols, including missing SEC issuers. A successor company must have its own eligible report.

Run from the repository root with the dependencies in `requirements.txt` installed.

```sh
node tests/integrity.cjs && node tests/interaction.cjs && node tests/portfolio.cjs && node tests/strategy-study.cjs && node tests/freshness.cjs
python3 tests/integrity.py && python3 tests/sec_coverage.py && python3 tests/price_quality.py
python3 tests/market_calendar.py && python3 tests/check_market.py && python3 tests/check_published.py && python3 tests/stage_round.py
python3 tests/nasdaq100.py && python3 tests/ndx_data.py && node tests/ndx_comparison.cjs && node tests/ndx_ui.cjs --snapshot
```

The sizing tool divides exact decimal inputs in integer units before flooring lots. Watchlist clicks synchronously persist one change under `ss_watch_<market>:<symbol>` (1 for added and 0 for removed). These changes overlay the legacy list. Web Locks serialize the legacy list mirror where available. Other tabs listen for changes. Browser storage stays local.

### Update the public NEXUS brief

The live analysis summary uses the latest dated STAGE weekly breadth and same-session sector data. The NEXUS section archives the last reviewed publication, with its own date. The watchlist uses a seven-day ICT window for curated items and eligible period filings linked directly to SEC EDGAR. It does not retrieve private Notion content.

Update `publicAnalysis` in `index.html` via PR using the matching published report and validated snapshot. Verify that dates, metrics, source IDs and coverage status agree. Use public source links and publish only the selected market commentary. The page does not query Notion at runtime. ORBIT breadth uses only current, non-stale rows on the latest closed week, and transition counts use consecutive weeks.

### Architecture
```
GitHub Actions (cron, weekdays 11:30 and 22:30 UTC)
   ├─ refresh US membership on the US run
   ├─ scripts/fetch_data.py th or us
   │    ├─ read market settings and member lists from config/
   │    ├─ fetch up to 10y of daily OHLCV for the deduplicated list
   │    └─ write data/{market}.json and data/charts/{market}/{symbol}.json
   └─ refresh fundamentals, check snapshots and commit data/ and config/
GitHub Pages → verify public files → notify once per market result
```

| Path | What it is |
|---|---|
| `index.html` | The whole app: CSS, HTML, JS. No framework, no build. |
| `scripts/fetch_data.py` | Shared price, chart and weekly Stage pipeline. |
| `config/markets.json` | Per-market settings: Yahoo suffix, universe file, benchmark, indices, currency, lot size. |
| `config/set100.txt` | SET100 tickers, one per line. |
| `config/sp500_sectors.csv` | S&P 500 GICS sector and sub-industry per ticker. Refreshed daily from Wikipedia by `scripts/fetch_sp500_sectors.py` (which also rewrites `sp500.txt`). |
| `config/themes.json` | Hand-picked themes (e.g. AI chips, cybersecurity) shown as chips inside the Technology group. Edit freely. |
| `config/sp500.txt` | S&P 500 tickers (`BRK.B` style; converted to Yahoo's `BRK-B`). |
| `config/nasdaq100.json` | [Current constituents](https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies) refreshed by `scripts/fetch_nasdaq100.py`. `asOf` is the checked session, `effectiveDate` is the source's membership date. A failed fetch or validation keeps the previous file and flags the failure. |
| `data/` | Generated. Do not edit by hand. |
| `.github/workflows/update-data.yml` | Daily job. |
| `AGENTS.md` | Short brief for AI coding assistants. |

### Global Markets

Choose Global Markets or open `#global`. The US refresh runs the global pipeline after price validation. Run `python scripts/fetch_data.py global` for just the global snapshot. The first listed index per market contributes to the 20-market breadth and rotation panels. The pan-European index and four secondary indices are included in the 25-index ranking only. The map uses simplified [world.geo.json](https://github.com/johan/world.geo.json) shapes stored as projected SVG paths in `config/world-map.json`.

### Index fallback

Each refresh checks the index first. The 25 ETF mappings in `scripts/global_markets.py` are used only for a missing current week or insufficient weekly history (67 bars and no consecutive gaps across the rotation window). A substitute must pass the same checks. Each snapshot uses one complete source for all price indicators, including breadth. The index symbol identifies the row. Optional `etf`, `exposure` and `localCurrency` describe the substitute, its basket and the original market currency. `currency` is the source quote currency, with London pence converted to GBP. Local returns convert to the original currency, while Stage uses prices as traded. ETF holdings, distributions, currency and closing times can differ from the target index.

### Fundamental comparison

Open `#fundamental` from Scan or DR. The sheet compares each metric against at least five other issuers in the same market and industry, falling back to the sector. Excludes stale records, non-positive multiples and Yahoo growth fields with different periods. Scenarios multiply positive trailing EPS adjusted by the user's assumption by interpolated peer P/E quartiles. US DR cases are in underlying USD. This is a sensitivity analysis, independent of ORBIT and the 50/50 rating.

### Smart Opportunity

Open `#smart` from Scan, DR or Fundamentals. Smart and Fundamentals use the selected scanner list for results. P/E peer comparisons use the shared market pool across those lists. Both Smart and the early MACD preset require Stage 2 age 1–2 and an ORBIT week matching the latest market breadth week. Missing or mismatched weeks are excluded. Defaults are exploratory: fundamental score ≥35/50, operating cash flow / positive profit ≥1, and positive P/E ≤ the peer median (same peer fallback as #fundamental). All three are adjustable. Missing checks cannot pass. Exclude stale data and fundamentals dated more than 10 days from price. Finance companies have no conversion test. Weekly MACD is an optional filter, not a fourth check. Sort by passes, completeness, existing total rating, then symbol. No changes to ORBIT, ratings or generated data.

### Financial health

In `#fundamental` switch to สุขภาพการเงินและคุณภาพกำไร. Stock sheets show amounts in millions and a cash conversion check. These snapshots do not establish multi-year persistence. Exclude stale records and Finance companies from these comparisons. Zero debt is valid. Negative FCF can reflect investment. No changes to ORBIT or ratings.

### Phase 10.1 — data integrity

- Before deployment run `node tests/integrity.cjs` and `python3 tests/integrity.py` from the repository root. The update workflow also runs these before downloading data.
- Manual and push refreshes publish usable data and source status before flagging failures. Scheduled refreshes reject invalid batches before commit. Exceptions require a same-day SET spot with the TDEX.BK fallback or a verified lack of eligible SEC facts for SYY or an additional Nasdaq-100 issuer. Skipped SEC runs keep their previous check time.
- Use `python3 scripts/check_market.py th YYYY-MM-DD` or `us` to check a snapshot. Add `--previous SHA` to compare a single scheduled refresh to its parent. `python3 scripts/check_published.py th` or `us` checks public files. Only bot comments matching the exchange and session count. Both scheduled writers use the same concurrency group. A recovery updates the original incident in place, retaining its ID. Tests and drills use independent run IDs. A GitHub comment alone cannot certify device receipt.
- Refresh invalidates the earnings calendar and provider caches. A market switch clears monetary sizing inputs to avoid carrying money across currencies. Set position limits in (0, 100] and use positive integer lots.
- Stock RS requires all three return windows and ranks non-stale rows against the same price date. New High requires reaching the recorded high. Gaps interrupt stock charts and the 30-week average. A provisional price is marked, with no confirmed moving average.
- The stock scanner, sheet, watchlist and MACD reject mismatched weekly records. US close time is 17:00 New York across stocks, global markets and risk. This does not reconstruct missing vendor history.

### Data format

`sessionDate` is the closing date shared by a majority of constituents after removing the open session. Reject an older market batch or less than 80% current coverage before writing derived files. Stale rows keep their date and are excluded from signals, near-high scans, sizing and current portfolio totals. `portfolioStale` and `replayStale` indicate a failed secondary refresh. `config/markets.json` can specify a per-symbol `history_starts` boundary for a new issuer. The scanner and Replay warm up ORBIT with the same history. A missing entire week resets the contiguous window. A 52-week high or low needs 52 weekly bars.

For US equities, ETFs and indices, a missing last daily Close can use Yahoo's regular-market price only from the same response, for the same ticker, same New York trading date, timestamp at or after 16:00, after the session cutoff and within a validated OHLCV bar. If a minority of stocks still lack a usable last bar, `tradingview_fallback` allows one US TradingView request. Check the full candle, previous day's date and close, and any published same-day closing price. Record the supplemental bar in `fallbackBars` and tag its row `source: "TradingView"`. Preserve the existing completed snapshot if a repeat run cannot cover all current symbols, indices and FX.

For Thai prices, `tradingview_fallback` enables one optional batch of dated OHLCV bars from TradingView when Yahoo data is missing. `fallbackBars` stores up to 520 supplemental observations per Yahoo symbol as [day, open, high, low, close, volume]. A row with a supplemental latest quote has `source: "TradingView"`. Optional `spot` holds the SET index close (sym, date, c, source). If the SET index lacks history, the benchmark can still be TDEX as explicitly shown in the app. Never calculate a six-month comparison across different quote dates.

For the SET index and stocks with a configured relisting date, retain the rolling TradingView bars even when Yahoo supplied a matching close. Exclude bars before the listing date. Use the primary stock majority to check SET trading dates, reject conflicting closes, and keep only the continuous tail after a missing session. A separate, current series can stand alone without joining different price bases. A short history cannot qualify the index as a benchmark or create an ORBIT stage.

`data/health.json` contains `updated` and `sources` (state, checked, optional missing symbols, reason and SEC `coverage` as [available, expected]). States: Updated, Partial, Stale, Failed or Pending. The `ndxMembers` source covers Nasdaq-100 membership. The US file includes `globalStale` after a failed global refresh. The SEC snapshot includes retrieval date `updated`, the `refreshed` count and `noEligible` for issuers checked without eligible periodic facts. Download errors do not qualify. No contact details are included in published data.


Optional TradingView fields in `data/fund_{th,us}.json` (no Yahoo substitution):
- `ocf`, `fcf`, `profit`, `revenue` are trailing twelve-month operating cash flow, free cash flow, net income and sales in reporting units (not millions).
- `roic` in percent, `de` and `liquidity` in multiples, `equity` latest quarterly total equity. Suppress D/E unless equity is positive.
- Browser derives OCF / profit (positive profit only), FCF / sales and OCF / sales (positive sales only). Missing inputs stay unavailable. `asof` is the retrieval date.


- Portfolio Monitor opens via `#portfolio`, the market selector or Watchlist. Open lots live only in origin-local browser storage under `ss_portfolio_v1`. Export version 1 JSON with lots (kind th/us/dr, symbol, date, qty, cost, optional sector, buy FX override, DR price and asof). Cleartext backup. Import validates the whole file before confirming replacement. No account link, external order, server-side holdings or push alert. Removing or reducing lots doesn't track realized proceeds.
- Generated `data/portfolio-{market}.json` contains public benchmark closes, US daily USDTHB, and assets with current/previous weekly RS, MACD 12/26 minus signal 9, Wilder ATR14 and compressed suffix maxima of weekly close minus 3 ATR. First retained date on or after purchase gives the trailing level. Stage and latest stock quote come from the market snapshot. DR marks use user-entered THB prices, technicals refer to USD underlying. THB returns compare equal initial capital on purchase dates to the local reference for Thai shares or S&P 500 converted to THB for US shares and DRs. Prior purchase prices and FX are allowed up to 7 days. A listed share needs a current market quote for valuation and an exact same-day reference close for comparison. DR quotes are manually dated. No dividends, fees or realized results. Run `node tests/portfolio.cjs` for isolated synthetic portfolio tests.

- Phase 7 · Strategy Optimization runs locally in Replay using existing version 2 snapshots. It ignores Replay filters and the selected date. First-week 2A only. Grid: five RS choices (none, 60/70/80/90), eight subsets of trend/MACD/volume flags, four fixed stops (none/5/8/15), four horizons (4/13/26/52). Signal i enters at i+1 and exits by i+1+h. Compare to full-horizon benchmark, averaging equally within signal week and then over active weeks. Unfiltered 2A uses its own matched weeks. Require 30 matched signals and 15 active weeks in training, maximize mean excess, break ties by count then grid order. Insufficient training reports no selection.
- With 468 weeks, expanding training ends before test starts at indices 156, 208, 260 and 364. Purge any training exit on or after each start. Each development signal block spans up to 52 weeks with exits strictly before 364. Weeks 312–363 allow outcomes to mature. Final 104 weeks are hidden until reveal and excluded from selection. Previously viewed historical data, repeated re-fitting, survivor bias, temporal overlap, multiple testing and small samples limit generalization. Run `node tests/strategy-study.cjs` to check boundaries and holdout isolation.

- Phase 5 · Open `#replay` from Scan or Analysis for SET100 or S&P 500. The latest successful refresh writes `data/replay/{market}.json` (version 2, weeks, market, current universe size, benchmark, reference closes and filenames) and market-number chunks mapping symbol to weekly [close, ORBIT stage, age, Radar label or null, breakout 0/1, RS or null, flags, weekly low, gap candidates]. Flags 1/2/4 mean Minervini 7/7 at the final daily observation, weekly MACD crossing above zero and weekly volume at least 1.5 times the previous ten-week mean. RS uses weighted 63/126/252-session returns (40/30/30), ranked among complete histories per week, upper ties. Gap candidates are [lowest price earlier this week or null, daily open] when a new open is below the previous floor. Each array aligns to 468 calendar Fridays. Missing bars stay null. Downloads request ten years for warming up the replay. Scanner and Replay share the same contiguous input. Revised prices can change historical classifications vs previously shown data. Historical membership is unavailable. Choose the configured reference with most weekly coverage (Thailand may use TDEX.BK).
- Phase 5.1 · AND filters with a fixed entry-based 5/8/15% stop or no stop. First post-entry touch exits at stop, or at a lower opening gap. Cash earns zero until the horizon. Missing pre-exit lows invalidate stop studies. Compare against the same signal without refinements. Median, arithmetic expectancy, positive share and profit factor (sum of positive returns divided by absolute sum of negative returns) use matched observations. Weekly portfolio max drawdown is independent of these trade statistics. Rotate equal starting cash sleeves (one per holding week capped by window width), split available sleeve cash equally across eligible entries, hold units, recycle matured proceeds on that sleeve's turn. Mark missing quotes at last known price and defer exits, flagging the result. Include open positions through the last observation. No intraday portfolio drawdown.
- Outcome study: choose a signal window ending at the selected Friday. Default entry is the next weekly close, optionally the signal close. 4/13/26/52-week forward price returns may extend beyond the selected date after explicit reveal. Equal-weight signal observations, including repeated names and overlapping windows. Summary requires matched instrument and benchmark endpoints. Positive fraction is strictly above zero. No costs, dividends, transaction constraints, portfolio compounding or delisted-universe reconstruction. Missing benchmark observations exclude pairs, not individual results.

- Phase 4 adds optional row.radar (including Nasdaq-100 and DR supplements): closed week, label, parent stage age, resistance/entry level, signed percentage gap, percentage distance to SMA30W, relative volume. ORBIT stages remain unchanged. 1B requires S1, 0–5% above SMA30W, nonnegative slope and positive 4-week change. 2A requires S2 age ≤4 and price still above the 13-week high crossed on entry or within the previous three bars. The entry level stays fixed. Remaining S2 is 2C if age ≥26 or extension ≥25%, otherwise 2B. `earlyForward` summarizes simple 4-week price returns from first-week 2A entries for the primary index only (SET100 or S&P 500).
- US risk contains 104 dated scores with weight coverage, current factors and forward samples by score bucket (<35, 35–64, ≥65). scripts/phase4.py uses unadjusted Yahoo weekday closes. Stress above 13-week mean for VIX (20), DXY (10), 10Y (10), gold (5), WTI (5), below for BTC (10), HYG/IEF (20), copper/gold (10), negative 10Y minus 13-week bill (10). Normalize triggered weights to available weights, require ≥80/100. riskStale flags fallback on failure. Samples report n, mean percent return and positive count. S&P 500 forward windows overlap. Experimental heuristics, no calibration or transaction costs.

- `data/<market>.json` adds universeSize and breadth for up to 52 closed weeks with >=80% current constituent coverage (survivorship bias, excluding stale rows and symbols outside the primary index). Each week has total, benchmark price, above50/n50 and above200/n200 using daily closes, s2 and s4 / staged from ORBIT, positive weekly EMA12 minus EMA26 (macd/nMacd), inclusive 52-week high and low touches / n52, up and down / compared versus the preceding week, and ad (cumulative net advances over displayed observations). Missing benchmark prices remain null. Analysis compares the selected series and benchmark over four calendar weeks on separate axes.
- Global uses existing USD Mansfield values to reconstruct 12 weekly ranks across available instruments before filtering. Equal values share the best tied position. Changes are previous rank minus current rank at 1 and 4 weeks. History uses the currently selected data source for each instrument.

- `data/global.json` contains the completed Friday `week` (17:00 New York cutoff), `indices` with local [week, close, ORBIT stage, high] history, latest ORBIT record, daily EMAs and last December close, plus weekly USD ETF benchmarks, FX in local units per USD and year-end FX. Missing current observations are excluded. The scanner retains prior observations on partial failure and rejects refreshes missing more than half the indices. Relative strength uses the USD ratio to ACWI, SPY or QQQ vs its 52-week mean. The 4-week change is plotted vertically. Local price carry-forward is limited to one missing historical week for RS. Returns use 4/13/26 weeks and prior year-end. These are price series with differing index dividend conventions.


- `data/us.json` stores each ticker once. All US combines `rows` (S&P 500), `drRows` (additional DR underlyings) and `ndxRows` (remaining Nasdaq-100 members). `drMissing` and `ndxMissing` list missing fresh prices among the respective supplements. `nasdaq100` lists every member by its shared symbol, and `nasdaqAsOf` records the checked session. Charts, fundamentals, SEC records and portfolio data use the same US symbol keys.
- On 22 Dec 2026, the [21 Dec reconstitution](https://www.nasdaq.com/press-release/nasdaq-announces-annual-reconstitution-nasdaq-100-indexr-2026-12-12) gave 101 securities across 100 companies. Of those, 86 were in the S&P 500 and six were already DR supplements. The other nine brought All US to 503 + 63 + 9 = 575 securities. Membership and counts can change.
- `breadth`, `universeSize` and US Replay retain the S&P 500 universe. `nasdaqBreadth` uses the same weekly fields and coverage rules with `^NDX` as benchmark. Both histories apply current membership retrospectively. Compare `s2 / staged` on matching closed weeks and count transitions only across consecutive eligible weeks. Nasdaq-100 RS ranks members with complete return windows on the same session. The six-month index comparison uses `p6` for the stock and `^NDX` on the same date.

- `data/us.json` includes `sp500Monthly`, up to 24 pairs of `[YYYY-MM, closing price]` for completed months, using the last available S&P 500 close in each month. The US price refresh also fetches `cfnaiMonthly`, up to 30 `[YYYY-MM, value]` observations of the Chicago Fed National Activity Index three-month moving average ([CFNAIMA3 via FRED](https://fred.stlouisfed.org/series/CFNAIMA3)). If the refresh fails, the previous observations are retained and `cfnaiMonthlyStale` is `true` when saved observations are available. The overview aligns both series by observation month automatically. A local FRED CSV can override the economics series for the current browser session. FRED release dates are linked separately.

- `data/<market>.json` rows have `trendTemplate`, seven booleans (or null) in ORBIT V2.0 order: close above SMA150 and SMA200, SMA150 above SMA200, SMA200 above its value 21 sessions earlier, SMA50 above SMA150 and SMA200, close above SMA50, close at least 30% above the 52-week low, and close within 25% of the 52-week high.
- Each SEC fundamentals row may include `earnings`, with diluted EPS currency, a 10-Q standalone quarter and a like-period comparison when available, plus up to three distinct full-year observations. Filing dates and accessions are retained. These fields are shown as CAN SLIM C/A research inputs, separate from the rating.

#### Growth-stock rating

Technical (50) = weekly ORBIT Stage (Stage 1/2/3/4: 15/25/8/0) + 25 points scaled by passed Minervini checks (rounded). Fundamental (50) uses the market fundamentals snapshot: positive EPS and EPS growth (20/14/8/4 points for ≥25%/positive/zero/negative growth, 0 for non-positive EPS), revenue growth (15/10/5/0 for ≥15%/positive/zero/negative), ROE (10/5/0 for ≥15%/positive/other, 0 for non-positive EPS), and positive margin (5). These are screening heuristics. P/E and other valuation figures are displayed as context. No total is shown for missing or stale inputs, or if the growth figures were filled by Yahoo Finance on a potentially different period basis. Ratings A/B/C/D correspond to ≥80/65/50/lower. Scan can sort by rating or filter stocks with all seven Minervini checks; unscored stocks sort last.


`data/fundamentals-us.json` is generated by `scripts/fetch_sec_fundamentals.py` on the existing US market workflow and on manual runs. It is keyed by shared US symbol and records the most recent eligible periodic SEC filing, with form, period start/end, filed date, filing link and selected facts. The script compares the same tag and currency within the same filing and displays amounts in millions of reporting currency. Only comparable standalone quarters or full years are selected. Cash flow appears only when the filing includes a fact for the same period, so year-to-date amounts never appear as quarterly amounts. Missing facts and comparisons are displayed as unavailable. The previous published snapshot is kept on systemic errors, and older per-company filings remain labelled with their original dates during partial errors.

The scanner loads the fundamentals snapshot on demand when opening a US stock or a market with watched US stocks. The separate qualitative notes remain curated. The workflow uses public SEC data and requires a monitored email in the Actions secret `SEC_EDGAR_CONTACT` (or the existing repository variable). The address is included in the SEC User-Agent only. Missing or invalid contact, HTTP 403 and rate limits stop SEC collection without deleting the previous snapshot. A configured address does not guarantee upstream availability.

`data/<market>.json`
```json
{
  "market": "th", "updated": "2026-12-08T11:35:00+00:00", "benchmark": "^SET.BK",
  "currency": "บาท", "lot": 100, "missing": [],
  "indices": [{"sym": "^SET.BK", "n": "SET", "c": 1458.07, "s10": 0, "s30": 0, "s40": 0, "s30_4w": 0, "h52": 0, "l52": 0, "p3": 0, "p6": 0, "pY": 0, "vr": null, "date": "2026-12-08"}],
  "rows":    [{"sym": "PTT", "n": "PTT", "c": 38.3, "...": "same fields as indices"}]
}
```
`orbitWeeks` stores up to two closed Friday-labelled weeks with `week`, `stage`, `s30`, `slope` (SMA30W % change versus four weeks ago), `age` (weeks in stage), `rvol` and `breakout`. Rows from earlier builds show a pending Stage until refreshed. Friday bars are eligible from 17:00 local exchange time with a Friday observation; after a Friday holiday the comparison can advance once a later observation arrives.

Fields: `c` last close · `s10/s30/s40` simple moving averages of weekly closes (weeks end Friday; the current partial week counts) · `s30_4w` the 30-week average as of 4 weeks ago · `h52/l52` 252-day high/low · `p3/p6/pY` % change over 63/126/252 trading days · `vr` last day's volume ÷ average of the previous 10 days.

US rows use `company`, `sec` and `sub` from `config/sp500_sectors.csv` for S&P 500 constituents, then `config/us-dr.json` for DR supplements. Additional Nasdaq-100 rows use the membership table’s ICB classifications with sector labels mapped to STAGE. Sector ETF rows may include `gics` for clickable tiles. `themes` comes from `config/themes.json`.

`data/fund_<market>.json` is written by `scripts/fetch_fundamentals.py` (see "Fundamentals"):
```json
{"market": "th", "updated": "...", "source": "...",
 "rows": {"PTT": {"name": "PTT PCL", "sector": "...", "industry": "...", "mcap": 0, "pe": 0, "pb": 0, "eps": 0,
                  "epsG": 0, "revG": 0, "roe": 0, "margin": 0, "dy": 0, "next": "2027-02-18", "asof": "2026-12-09"}}}
```
`mcap` market cap in the market's currency · `pe` P/E TTM · `pb` P/BV · `eps` diluted EPS TTM · `epsG`/`revG` % growth of TTM EPS/revenue versus a year earlier · `roe`, `margin` (net margin), `dy` (trailing dividend yield) in % · `next` next earnings date. Any field can be absent. `yahoo` lists fields filled from Yahoo; `stale: true` marks a stock kept from an earlier run.

`data/charts/<market>/<NAME>.json` → `{"t":[unix seconds], "c":[weekly close], "v":[weekly volume]}`, last 170 weeks.

### Stage rules

Only non-stale rows matching the market’s latest breadth week are eligible for current Stage displays. The underlying ORBIT transitions are unchanged.

- Stage follows the default settings of ORBIT V2.0. The data job replays the Stage history using up to ten years of contiguous OHLCV, as in Replay. All Stage views and transitions use only completed weeks.
- Rising/falling means SMA30W is up/down by at least 0.75% versus four weeks ago. Above/below means the close is more than 1% above/below SMA30W.
- Advance requires an above/rising bar and an upside crossing of the prior 13-week high within three weekly bars. Decline requires a below/falling bar plus either two consecutive below bars or a recent downside crossing of the prior 13-week low.
- After initialization, the previous Stage determines which transitions are allowed. Stage age counts consecutive weeks in the same Stage. The Watchlist compares adjacent completed weeks.
- Weekly Breakout requires an upside crossing and at least 1.5× the previous 10 weeks' average volume. Daily volume sorting and the scanner's within-market RS percentile (weighted 3/6/12-month returns) are separate metrics. ORBIT's TradingView Long Signal and Mansfield RS are outside this Stage port.
- The NEXUS assessment can be attached to a company-specific source item with a matching `stageWeek` and `stageReview` of `candidate` or `confirmed`. Sector reports and market events do not establish a stock's assessment.
- Stage can differ from TradingView when the weekly OHLCV, history start or indicator settings differ.

### Fundamentals
- `scripts/fetch_fundamentals.py <market>` runs daily after the price job. It asks TradingView's public screener endpoint (`scanner.tradingview.com`) in batches for the primary list and extra symbols, then calls Yahoo `.info` only for stocks still missing a name, P/E, ROE or revenue growth (at most 200 calls). Yahoo's growth figures are quarterly year-over-year, so they can differ from TradingView's TTM values.
- Neither endpoint is official. If TradingView rejects a column, the script drops that column and retries. If fewer than half the stocks get data, the previous file is kept. The page loads this file separately, so a failure never affects prices or Stage.
- Hand-written summaries in `fundamentalNotes` in `index.html` still show above the automatic figures.
- For US stocks this sits beside the SEC EDGAR snapshot (`data/fundamentals-us.json`): `fund_us.json` gives market ratios (P/E, ROE, yield), the SEC file gives reported revenue, net income and cash flow from the filing.

### Adding a market
1. Add an entry to `config/markets.json` (e.g. `"us"` with `"yahoo_suffix": ""`, `"benchmark": "^GSPC"`, a universe file).
2. Add a step `python scripts/fetch_data.py us` to the workflow.
3. Add the market to `MARKETS` near the top of the script in `index.html`; the market selector appears automatically when there is more than one.

### Caveats
- Yahoo Finance is an unofficial, free source. If `yfinance` breaks, upgrade it in `requirements.txt` or swap the `download()` function for another source; nothing else depends on it.
- Missing prices are retried. A stock that still fails keeps its previous row, marked `"stale": true`, and is listed in `missing`, `drMissing` or `ndxMissing` according to its row group. The script refuses to overwrite data if fewer than 80% of symbols download fresh.
- Watchlist and "alerts" live in the visitor's browser (localStorage); alerts appear when the page is opened.
- Sector indices are not included because Yahoo has no reliable symbols for SET sector indices.
- Yahoo often returns nothing for `^SET.BK`. `benchmark` in `config/markets.json` is a list: the first symbol that downloads is used for the market stage, and the fallback is TDEX.BK, an ETF that tracks the SET50.
