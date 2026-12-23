// US breadth comparison uses the same closed-week eligibility as scanner transitions.
const assert=require("node:assert/strict"), fs=require("node:fs");
const script=fs.readFileSync("index.html","utf8").split("<script>")[1].split("</script>")[0];
function section(begin,end){
  const start=script.indexOf(begin), stop=script.indexOf(end,start);
  assert(start!==-1&&stop>start,begin);
  return script.slice(start,stop);
}
const week="2026-12-18",prior="2026-12-11",old="2026-12-04",historical="2026-11-20";
const bar=(week,s2,staged)=>({week,s2,staged});
const row=(sym,from,to,before=prior)=>({sym,orbitWeeks:[{week:before,stage:from},{week,stage:to}]});
const rows=[row("A",1,2),row("B",2,4),{...row("C",3,2),stale:true},{sym:"D",orbitWeeks:[]}];
const extra=[row("N",2,1,old),row("M",2,2),row("DR",2,3)];
const meta={
  market:"us",universeSize:rows.length,nasdaq100:["A","C","D","M","N"],
  breadth:[bar(historical,1,2),bar(old,1,3),bar(prior,1,4),bar(week,1,2)],
  nasdaqBreadth:[bar(historical,2,3),bar(old,3,3),bar(prior,2,4),bar(week,2,3)]
};
const views={"#us-compare-market":{},"#us-compare-analysis":{}};
const render=new Function("market","meta","rows","stockRows","$","esc","f",[
  section("function latestOrbitWeek(","const trendLabels"),
  section("function weeklyComparison(","function weeklyChange("),
  section("function marketBreadth(","function sample4("),
  section("function renderUsComparison(","/* End US breadth comparison */"),
  "renderUsComparison();"
].join("\n"));
function paint(market="us"){
  render(market,meta,rows,()=>rows.concat(extra),k=>views[k],String,(x,n)=>x.toFixed(n));
  assert.deepEqual(views["#us-compare-market"],views["#us-compare-analysis"]);
  return views["#us-compare-market"].innerHTML;
}
const html=paint();
assert.match(html,/50\.0%/);
assert.match(html,/66\.7%/);
assert.match(html,/\+25\.0 จุดเปอร์เซ็นต์/);
assert.match(html,/\+16\.7 จุดเปอร์เซ็นต์/);
assert.match(html,/จัด Stage ได้ 2\/4 ตัว/);
assert.match(html,/จัด Stage ได้ 3\/5 ตัว/);
assert.match(html,/data-us-open="us" data-us-transition="exit"[^>]*ออก Stage 2 1 ตัว/);
assert.match(html,/data-us-open="ndx" data-us-transition="enter"[^>]*เข้า Stage 2 1 ตัว/);
assert.match(html,/data-us-open="ndx" data-us-transition="exit"[^>]*ออก Stage 2 0 ตัว" disabled/);
assert.match(html,/ย้อนหลัง 5 สัปดาห์/);
assert.match(html,/<path class="uc-ndx" d="M[^"]*M/); // leave the missing week blank
assert.doesNotMatch(html,/NaN|Infinity|undefined/);
meta.nasdaqBreadth[2]=bar(prior,0,0);
assert.match(paint(),/รอเทียบสัปดาห์ก่อน/);
meta.nasdaqBreadth.pop();
assert.match(paint(),/สัปดาห์เดียวกัน/);
assert.equal(paint("th"),"");
assert(views["#us-compare-market"].hidden);
console.log("US breadth, paired Stage transitions, history gaps and coverage passed");
