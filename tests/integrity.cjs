const assert=require("node:assert/strict");
const fs=require("node:fs");
const html=fs.readFileSync("index.html","utf8");
new Function(html.split("<script>")[1].split("</script>")[0]);
function section(a,b){
  const i=html.indexOf(a),j=html.indexOf(b,i);
  assert.ok(i>=0&&j>i,a);
  return html.slice(i,j);
}
const fields={},$=k=>fields[k]??={value:"",dataset:{}};
const week="2026-12-11",meta={breadth:[{week}]};
const code=section("function latestOrbitWeek","const trendLabels")+
 section("const stageRatingPoints","function ratingGrade")+
 section("function enrich(","const STN=")+section("function highLabel","function card(")+
 section("function chartTimeline","function draw()")+section("function calc()","/* ---------- chart")+
 section("function selectMarket","function openAnalysisSector");
const api=new Function("$","meta","pc","f",`
 let market="us", rows=[],idxRows=[],srcInfo={},view="sizing";
 const MK={us:{cur:"USD",lot:1},th:{cur:"บาท",lot:100}},ls={set(){}},loadMarket=()=>{};
 ${code}
 return {enrich,calc,selectMarket,highLabel,chartTimeline};
`)($,meta,String,String);
const row={date:week,c:100,p3:1,p6:2,pY:3,h52:100,orbitWeeks:[{week,stage:2,s30:90,breakout:true}]};
const list=api.enrich([{...row,orbitWeeks:[{...row.orbitWeeks[0],week:"2026-08-14"}]},
 {...row,pY:null},{...row,stale:true},{...row}]);
assert.equal(list[0].st,0);
assert.equal(list[0].d30,null);
assert.equal(list[0].bo,false);
assert.equal(list[0].pick,false);
assert.equal(list[1].rs,null);
assert.equal(list[2].rs,null);
assert.equal(list[3].rs,99);
assert.equal(list[3].st,2);
const mixed=api.enrich([{...row,date:"2026-08-11"}, {...row}, {...row,p3:10}]);
assert.equal(mixed[0].rs,null);
assert.equal(mixed[1].rs,50);
assert.equal(mixed[2].rs,99);
assert.equal(api.enrich([{...row}])[0].rs,null);
assert.equal(api.enrich([{...row,date:"2026-08-11"}],null,mixed)[0].rs,null);
assert.notEqual(api.highLabel(-0.48),"New High");
assert.equal(api.highLabel(0),"New High");
const end=Date.parse(week)/1000;
const bars=Array.from({length:64},(_,i)=>({t:end+(i-62)*604800,c:100}));
bars.splice(31,1);
const line=api.chartTimeline(bars,week);
assert.equal(line[31].c,null);
assert.equal(line[60].avg,null);
assert.equal(line[61].avg,100);
assert.equal(line[63].open,true);
assert.equal(line[63].avg,null);
function size(mx,lot){
 ["pc","pr","pe","ps","pm","pl"].forEach((k,i)=>$("#"+k).value=[500000,1,107,101,mx,lot][i]);
 $("#pres").innerHTML="";
 api.calc();
 return $("#pres").innerHTML;
}
assert.match(size(20,1),/89131 USD/);
api.selectMarket("th");
assert.equal($("#pc").value,"");
assert.equal($("#pe").value,"");
assert.equal($("#ps").value,"");
assert.equal($("#pl").value,100);
assert.doesNotMatch($("#pres").innerHTML,/USD/);
assert.match(size(20,100),/85600 บาท/);
for(const args of [[-10,1],[200,1],[20,1.5],[20,0]])assert.equal(size(...args),"");
const calendar=new Function("$","fetch",`
 let calendarVersion=0,calLoad,calSnap={},view="calendar";
 const MARKETS={us:{fund:"us"},th:{fund:"th"}},renderCalendar=()=>{};
 ${section("async function openCalendar","function goCalendarMonth")}
 return {openCalendar,read:()=>calSnap}
`)($,async (market,opts)=>({ok:true,json:async()=>({market,rows:{cache:opts.cache}})}));
(async()=>{
 await calendar.openCalendar();
 assert.equal(calendar.read().us.cache,"default");
 await calendar.openCalendar(true);
 assert.equal(calendar.read().th.cache,"no-store");
 console.log("Integrity checks passed");
})().catch(e=>{console.error(e);process.exitCode=1});
