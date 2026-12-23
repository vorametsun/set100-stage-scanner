// Run with node tests/strategy-study.cjs from the repository root.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const html = fs.readFileSync("index.html","utf8");
const extract = (start,end) => html.slice(html.indexOf("function "+start+"("),html.indexOf("function "+end+"("));
const study = new Function(extract("stopExit","weeklyDrawdown")+extract("strategyStudy","showStudy")+";return strategyStudy")();
const read = name => JSON.parse(fs.readFileSync("data/replay/"+name,"utf8"));
for(const market of ["th","us"]){
  const d=read(market+".json");
  d.stocks=Object.assign({},...d.parts.map(read));
  const result=study(d), hold=d.weeks.length-104;
  for(const {n,folds} of result){
    assert.equal(folds.length,4);
    for(const [i,x] of folds.entries()){
      assert.equal(x.trainEnd+n+1,x.from);
      assert.ok(x.to+n+1 <= (i===3?d.weeks.length:hold));
      assert.ok(x.eligible<=160);
      if(x.best)assert.ok(x.best.train.count>=30&&x.best.train.active>=15);
    }
  }
  for(const bars of Object.values(d.stocks))bars.fill(null,hold);
  d.reference.fill(null,hold);
  const changed=study(d);
  result.forEach(({folds},i)=>{
    assert.deepEqual(changed[i].folds.slice(0,3),folds.slice(0,3));
    assert.deepEqual(changed[i].folds[3].leaders,folds[3].leaders);
  });
  console.log(market,"holdout isolation passed");
}

// Replay downloads recover once from connection loss, never loop on a missing file.
const loader = new Function("fetch","setTimeout",
  html.slice(html.indexOf("async function replayFile("),html.indexOf("function replayPanel("))+";return replayFile;");
(async()=>{
  for(const status of [0,503,404]){
    let calls=0;
    const get=loader(async url=>{
      assert.equal(url,"data/replay/us-0.json");
      if(++calls===1){
        if(!status)throw new TypeError("connection reset");
        return {ok:false,status};
      }
      return {ok:true,json:async()=>({ok:1})};
    },fn=>fn());
    if(status===404)await assert.rejects(get("us-0.json"));
    else assert.deepEqual(await get("us-0.json"),{ok:1});
    assert.equal(calls,status===404?1:2);
  }
  console.log("Replay transient error recovery passed");
})().catch(error=>{console.error(error);process.exitCode=1});
