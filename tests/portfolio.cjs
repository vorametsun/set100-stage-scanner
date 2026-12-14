const assert=require("node:assert/strict");
const fs=require("node:fs");
const html=fs.readFileSync("index.html","utf8");
const code=html.slice(html.indexOf("function portfolioLots("),html.indexOf("const openPortfolio=portfolioPanel()"));
const fields=Object.fromEntries([...html.matchAll(/id="(pf-[^"]+)"/g)].map(m=>["#"+m[1],{value:"",scrollIntoView(){},focus(){}}]));
const el=k=>fields["#pf-"+k];
el("kind").value="th";
let saved=null;
const storage={getItem:()=>saved,setItem:(key,s)=>{assert.equal(key,"ss_portfolio_v1");saved=s}};
const {portfolioLots,positionValues,portfolioPanel}=new Function("$","localStorage","fetch","market","esc","f","SEC_TH","confirm",code+";return {portfolioLots,positionValues,portfolioPanel}")(
  k=>fields[k],storage,async path=>({ok:true,json:()=>JSON.parse(fs.readFileSync(path,"utf8"))}),"us",String,String,{},()=>true);
const day="2025-01-03",end="2025-01-10";
const tech={week:end,fx:{[day]:30,[end]:35},prices:{[day]:100,[end]:110},
  assets:{ABC:{first:day,week:end,trail:[[day,15],[end,10]],rs:[85,65],gap:[1,-1]}}};
const row={date:end,c:12,orbitWeeks:[{week:day,stage:2},{week:end,stage:3}]};
const feed={us:new Map([["ABC",row]]),usTech:tech,dr:new Map([["ABC01","ABC"]])};
const lot={kind:"us",symbol:"ABC",cost:10,date:day,qty:2};
const dr={...lot,kind:"dr",symbol:"ABC01",price:8,asof:end};
const [us,thai,missing]=positionValues(portfolioLots([lot,dr,{...lot,symbol:"XYZ"}],end),feed);
assert.equal(us.capital,600);assert.equal(us.value,840);assert.equal(us.equivalent,770);
assert.equal(us.stop,15);assert.equal(us.alerts.length,4);assert.equal(thai.value,16);
assert.equal(thai.capital,20);assert.equal(thai.stop,15);assert.equal(missing.value,null);
assert.throws(()=>portfolioLots([{...lot,qty:-1}],end));
assert.throws(()=>portfolioLots([{...lot,date:"2025-02-30"}],end));
(async()=>{
  const open=portfolioPanel();
  await open();
  const submit=()=>el("form").onsubmit({preventDefault(){}});
  for(const [kind,symbol] of [["us","AAPL"],["th","TTB"],["dr","AAPL01"]]){
    el("add").onclick();
    for(const [k,v] of Object.entries({kind,symbol,date:day,cost:10,qty:2,price:11,asof:end}))el(k).value=v;
    submit();
  }
  const backup=saved;
  assert.equal(JSON.parse(backup).length,3);
  await open();
  assert.ok(el("total").innerHTML.includes("3/3"));
  const click=dataset=>el("list").onclick({target:{closest:()=>({dataset})}});
  click({pfedit:"0"});el("qty").value=5;submit();assert.equal(JSON.parse(saved)[0].qty,5);
  click({pfdelete:"1"});assert.equal(JSON.parse(saved).length,2);
  const restore=async lots=>el("file").onchange({target:{files:[{size:80,text:()=>JSON.stringify({version:1,lots})}]}});
  await restore([{}]);assert.equal(JSON.parse(saved).length,2);
  await restore(JSON.parse(backup));assert.equal(saved,backup);
  console.log("Portfolio checks passed");
})().catch(err=>{console.error(err);process.exitCode=1});
