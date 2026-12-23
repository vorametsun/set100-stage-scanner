const fs=require("node:fs"),assert=require("node:assert/strict");
const html=fs.readFileSync("index.html","utf8");
function section(begin,end){
  const start=html.indexOf(begin),stop=html.indexOf(end,start);
  assert.ok(start>=0&&stop>start,begin);
  return html.slice(start,stop);
}
const create=new Function("meta",`
  const market="us",rows=meta.rows,idxRows=meta.indices;
  let usScope="us";
  ${section("const drPriceRows=", "let fSec=")}
  ${section("function latestOrbitWeek(","const trendLabels")}
  ${section("function weeklyComparison(","function weeklyChange(")}
  ${section("const stageRatingPoints","function ratingGrade")}
  ${section("function enrich(","const STN=")}
  ${section("/* US scanner scope */","/* End US scanner scope */")}
  const primary=idxRows.find(r=>r.sym==="^GSPC");
  enrich(rows,primary);
  enrich([...drPriceRows(),...ndxPriceRows()],primary,rows);
  prepareNasdaq(stockRows(),idxRows.find(r=>r.sym==="^NDX"));
  return {list:scope=>{usScope=scope;return scannerRows()},stockRow,stageFlow};
`);
const date="2026-12-22",week="2026-12-18";
const row=(sym,p6,from,to)=>({sym,date,p6,p3:p6,pY:p6,c:100,h52:101,
  orbitWeeks:[{week:"2026-12-11",stage:from},{week,stage:to,s30:94}]});
const data={market:"us",sessionDate:date,breadth:[{week}],nasdaq100:["A","D","N","IPO","OLD","GAP"],
  indices:[{sym:"^NDX",date,p6:12},{sym:"^GSPC",date,p6:10}],
  rows:[row("A",15,1,2),row("B",40,3,4)],drRows:[row("D",8,2,4)],
  ndxRows:[row("N",5,2,2),{sym:"IPO",date,c:45,orbitWeeks:[]},
    {...row("OLD",81,2,3),stale:true},{...row("GAP",40,1,2),date:"2026-12-18"}]};
const api=create(data),ndx=api.list("ndx");
assert.equal(ndx.length,6);
assert.equal(api.list("all-us").length,7);
assert.equal(api.list("us").length,2);
assert.deepEqual(ndx.map(x=>x.rs),[99,66,33,null,null,null]);
assert.deepEqual(ndx.map(x=>x.vsNDX),[3,-4,-7,null,null,null]);
assert.equal(ndx[0].pick,true);
assert.equal(api.stockRow("A").pick,false);
assert.equal(api.stockRow("A").rs,50);
assert.equal(api.stockRow("A").vsB,5);
assert.equal(api.stockRow("N").sym,"N");
assert.equal(api.stageFlow(ndx[0]),"enter");
assert.equal(api.stageFlow(ndx[1]),"exit");
assert.equal(api.stageFlow(ndx[2]),"");
assert.equal(api.stageFlow(ndx[4]),"");
data.indices[0].stale=true;
assert.ok(create(data).list("ndx").every(x=>x.vsNDX===null));
if(!process.argv.includes("--snapshot")){
  console.log("Verified scanner ranking, stale data, transitions and IPO handling");
  process.exit(0);
}
const real=JSON.parse(fs.readFileSync("data/us.json","utf8"));
const scanner=create(real),list=scanner.list("all-us"),subset=scanner.list("ndx");
assert.ok(real.nasdaq100?.length>=100);
assert.equal(list.length,new Set(list.map(x=>x.sym.replaceAll("-","."))).size);
assert.deepEqual(new Set(subset.map(x=>x.sym)),new Set(real.nasdaq100));
assert.equal(subset.filter(x=>x.st===2).length,real.nasdaqBreadth.at(-1).s2);
assert.equal(scanner.list("us").length,real.universeSize);
console.log("Verified US scanner, ranks, stale data, transitions and unique symbols",list.length,subset.length);
