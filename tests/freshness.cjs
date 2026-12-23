const fs=require("node:fs"),assert=require("node:assert/strict");
const text=fs.readFileSync("index.html","utf8");
function section(a,b){
  const i=text.indexOf(a),j=text.indexOf(b,i);
  assert.ok(i>=0&&j>i,a);return text.slice(i,j);
}
const api=new Function(`
  const meta={breadth:[{week:"2026-12-18"}]};
  const market="us",nexusItems=[{date:"2026-12-08"}];
  const calToday=()=>"2026-12-23",calOffset=()=>"2026-12-17";
  const el={},$=()=>el,pc=String,f=String,esc=String;
  ${section("function markPriceDates(","function portfolioPanel(")}
  ${section("function latestOrbitWeek","const trendLabels")}
  ${section("const stageRatingPoints","function ratingGrade")}
  ${section("function enrich(","const STN=")}
  ${section("function currentEvents(","function refreshWatchedFilings(")}
  ${section("function paintDailyBrief(","function renderAnalysis(")}
  return {markPriceDates,enrich,positionValues,currentEvents,paintDailyBrief,el};
`)();
const day="2026-12-22",past="2026-08-11",week="2026-12-18";
const x={date:day,c:12.15,h52:12.25,p3:1,p6:2,pY:3,orbitWeeks:[{week,stage:2,s30:11}]};
const d={rows:[{...x,sym:"A"},{...x,sym:"B"},{...x,sym:"BANPU",date:past,c:14.6,h52:15.3}],
  indices:[{date:week,p6:1}],drRows:[{...x,date:past}],ndxRows:[{...x,date:past}]};
api.markPriceDates(d);
assert.equal(d.sessionDate,day);
assert.ok(d.indices[0].stale&&d.drRows[0].stale&&d.ndxRows[0].stale);
const [ok,,old]=api.enrich(d.rows,d.indices[0]);
assert.equal(ok.vsB,null);assert.ok(ok.nh);
assert.equal(old.st,0);assert.equal(old.nh,false);assert.equal(old.rs,null);
const ref={date:day,p6:-2};
assert.equal(api.enrich(d.rows,ref)[0].vsB,4);
const lot={symbol:"BANPU",qty:100,kind:"th",date:"2026-08-07",cost:10};
const feed={th:new Map([["BANPU",old]]),thSession:day,thTech:{prices:{[week]:10,[lot.date]:10}}};
const [skipped]=api.positionValues([lot],feed);
assert.equal(skipped.value,null);assert.equal(skipped.equivalent,null);
assert.ok(skipped.alerts.some(msg=>msg.includes(past)));
feed.th.set("BANPU",{date:day,c:12.15});
const [latest]=api.positionValues([lot],feed);
assert.equal(latest.value,1215);assert.equal(latest.equivalent,null);
const filing={filed:day,form:"10-Q",url:"https://www.sec.gov/Archives/edgar/data/100/file.htm",end:past};
assert.equal(api.currentEvents({sym:"ABC",secReport:filing}).length,1);
for(const filed of [past,"2026-12-24",null]){
  assert.equal(api.currentEvents({sym:"ABC",secReport:{...filing,filed}}).length,0);
}
api.paintDailyBrief({benchmark:"^GSPC",indices:[],breadth:[{week:"2026-12-11",price:100},{week,price:110,s2:7,s4:3,staged:10}]});
assert.ok(api.el.innerHTML.includes(week)&&api.el.innerHTML.includes("Stage 2 มี 7"));
console.log("Price freshness, portfolio, filing and market brief checks passed");
