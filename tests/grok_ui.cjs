const assert = require("node:assert/strict"), fs = require("node:fs");
const html=fs.readFileSync("index.html","utf8");
function section(a,b){
  const pos=html.indexOf(a),end=html.indexOf(b,pos);
  assert.ok(pos!==-1 && end>pos);
  return html.slice(pos,end);
}
const fields={},$=k=>fields[k]??={value:"",dataset:{},classList:{toggle(){},add(){},remove(){}},
  replaceChildren(){},removeAttribute(){},setAttribute(){}};
const render=new Function("$","meta","snapshot", `
  const market="us",idxRows=[],drCatalog=null,watch=new Set(),sourceStates={},selSym="ABC";
  const fmSheet=()=>{},healthSheet=()=>{},renderNexus=()=>{},renderRating=()=>{};
  const STN={2:"ขาขึ้น"},STX={2:"test"},drSymbol=s=>s,marketCap=()=>0,formatMarketCap=()=>"";
  const fundamentalNotes={us:{}},MARKETS={us:{fund:"data/fund_us.json"}};
  ${section("const esc=v","let healthSequence")}
  ${section("function latestOrbitWeek(","const trendLabels")}
  ${section("function profileFor(row)","function getSecFundamentals(")}
  const getSecFundamentals=async()=>snapshot;
  ${section("async function renderSecFundamentals(","function openSheet(")}
  ${section("function earningsEvents(","function calendarItems(")}
  return {fillSheet,earningsEvents,renderSecFundamentals,snapshot};
`)($,{breadth:[{week:"2026-12-25"}],rsReference:{universe:"S&P 500"}},
  {rows:{ABC:{form:"10-Q",filingStatus:"reviewed_index",indexReviewedOn:"2026-12-31",
    url:"https://www.sec.gov/Archives/edgar/data/831001/000083100126000056/0000831001-26-000056-index.htm",metrics:{receivables:{value:0,currency:"USD"},
    operatingCashFlowYtd:{start:"2026-01-01",end:"2026-09-30",value:20,currency:"USD",basis:"ytd"}}}}});
const fund={next:"2027-01-21",source:"mixed",yahoo:["epsG"]};
const row={sym:"ABC",n:"ABC",st:2,sl:1,rsRank:80,fund,orbitWeeks:[{week:"2026-12-25",stage:2,
    lastTradeDate:"2026-12-24",slope5w:2,h26_prior:90,gap26Pct:3,close:92.7,s30:87}]};
(async()=>{
  render.fillSheet(row);
  assert.match($("#dkv").innerHTML,/High 26/);
  assert.match($("#dkv").innerHTML,/S&amp;P 500/);
  assert.match($("#fund-kv").innerHTML,/ยังไม่ทราบสถานะยืนยัน/);
  assert.match($("#fund-kv").innerHTML,/กำไรโต \(Yahoo\)/);
  assert.match(render.earningsEvents({us:{ABC:{...fund,nextStatus:"confirmed",nextSession:"AMC",
    nextStatusSource:"issuer",nextConfirmationUrl:"https:\/\/issuer.example"}}})[0].status,/บริษัทยืนยันวันแล้ว · หลังปิดตลาด/);
  await render.renderSecFundamentals("ABC");
  assert.match($("#sec-fund-status").textContent,/ยังไม่ได้ยืนยันว่าเป็นงวดล่าสุด.*2026-12-31/);
  assert.match($("#sec-fund-filing").href,/index\.htm$/);
  assert.match($("#sec-fund-metrics").innerHTML,/2026-01-01 ถึง 2026-09-30/);
  assert.match($("#sec-fund-metrics").innerHTML,/ลูกหนี้/);
  const ref=render.snapshot.rows.ABC;
  Object.assign(ref,{accession:"abc",periodOfReport:"2026-09-30",filingStatus:"filing_without_matching_facts",
    metrics:{},reviewedHTML:{source:"SEC_filing_HTML_review",accession:"abc",reviewedOn:"2026-12-31",
    metrics:{netIncome:{start:"2026-07-01",end:"2026-09-30",currency:"USD",basis:"quarter",value:2000000,
    label:"<script>"},operatingCashFlowYtd:{start:"2026-07-01",end:"2026-09-30",currency:"USD",
    basis:"quarter",value:7}}}});
  await render.renderSecFundamentals("ABC");
  assert.match($("#sec-fund-summary").textContent,/อ่านจากงบที่ยื่นต่อ SEC/);
  assert.match($("#sec-fund-metrics").innerHTML,/&lt;script&gt;/);
  assert.doesNotMatch($("#sec-fund-metrics").innerHTML,/การดำเนินงานสะสม/);
  ref.reviewedHTML.accession="other";
  await render.renderSecFundamentals("ABC");
  assert.doesNotMatch($("#sec-fund-summary").textContent,/อ่านจากงบที่ยื่นต่อ SEC/);
  render.fillSheet({...row,stale:true});
  assert.doesNotMatch($("#dkv").innerHTML,/High 26/);
  render.fillSheet({...row,orbitWeeks:[],closedWeeks:6,orbitReason:"insufficient_closed_weeks"});
  assert.match($("#dkv").innerHTML,/6 จาก 43/);
  console.log("Weekly quote, status, SEC balances, missing and stale data UI checks passed");
})().catch(e=>{console.error(e);process.exitCode=1});
