const assert=require("node:assert/strict");
const fs=require("node:fs");
const html=fs.readFileSync("index.html","utf8");
function section(start,end){
  const i=html.indexOf(start),j=html.indexOf(end,i);
  assert.ok(i>=0&&j>i,start);
  return html.slice(i,j);
}
const fields={},$=k=>fields[k]??={value:"",dataset:{},scrollIntoView(){},focus(){}};
assert.match(html,/<link rel="icon"[^>]+href="data:image\/svg\+xml,/);
const calc=new Function("$","f",`
  const market="th",MK={th:{cur:"บาท"}};
  ${section("function calc()","/* ---------- chart")}
  return calc;
`)($,String);
function size(cap,risk,entry,stop,max,lot){
  ["pc","pr","pe","ps","pm","pl"].forEach((key,i)=>$("#"+key).value=String([cap,risk,entry,stop,max,lot][i]));
  $("#pres").innerHTML="";
  calc();
  return Number($("#pres").innerHTML.match(/class="big">(\d+)/)[1]);
}
assert.equal(size(1000,1,"1.10","1.00",20,100),100);
assert.equal(size(10000,1,"1.10","1.00",20,100),1000);
assert.equal(size(999.99,1,1.1,1,20,100),0);
assert.equal(size(550,10,"1.10",1,20,100),100);
assert.equal(size(549.99,10,1.1,1,20,100),0);
assert.equal(size("1e3",0.25,"2.05","2.00",50,1),50);

const scan=new Function("$",`
  let market="th",view="scan",meta={},rows=[],idxRows=[],srcInfo={};
  let fStage="3",fSec="Financials",fSub="Banks",preset="bo",limit=120;
  const calc=()=>{},loadMarket=()=>{},ls={set(){}},MK={us:{cur:"USD",lot:1}};
  const go=()=>{},scan=()=>{};
  ${section("function selectMarket","function openAnalysisSector")}
  function click(dataset){
    const e={target:{closest:()=>({dataset})}};
    ${section('const g=e.target.closest("[data-go]")','const c=e.target.closest(".stk')}
  }
  return {click,selectMarket,state:()=>[$("#q").value,fStage,fSec,fSub,preset,limit]};
`)($);
$("#q").value="PTT";
scan.click({go:"scan",stage:"2"});
assert.deepEqual(scan.state(),["","2","all","all","all",60]);
scan.click({go:"scan",sec:"Energy"});
assert.deepEqual(scan.state(),["","all","Energy","all","all",60]);
scan.click({go:"scan",preset:"pick"});
assert.deepEqual(scan.state(),["","all","all","all","pick",60]);
$("#q").value="PTT";
scan.selectMarket("us");
assert.deepEqual(scan.state(),["","all","all","all","all",60]);

const saved=new Map();
const storage={get length(){return saved.size},key:i=>[...saved.keys()][i],getItem:key=>saved.get(key)??null,setItem:(key,value)=>saved.set(key,value)};
function tab(nav={}){
  return new Function("$","localStorage","navigator",`
    const market="th",view="scan",selSym=null,wl=()=>{},checkAlerts=()=>{},$$=()=>[];
    const setTimeout=()=>{},clearTimeout=()=>{};
    let watch=new Set(),onStorage;
    const addEventListener=(type,handler)=>{if(type==="storage")onStorage=handler};
    ${section("let watchErrorTimer;",'$("#cal-prev").onclick')}
    return {toggleWatch,onStorage,list:()=>[...watch]};
  `)($,storage,nav);
}
async function watches(){
  const key="ss_watch_th";
  let chain=Promise.resolve();
  const nav={locks:{request(k,fn){assert.equal(k,key);return chain=chain.then(fn)}}};
  const a=tab(nav),b=tab(nav);
  await Promise.all([a.toggleWatch("ADVANC"),b.toggleWatch("PTT")]);
  assert.deepEqual(JSON.parse(saved.get(key)),["ADVANC","PTT"]);
  a.onStorage({key});
  assert.deepEqual(a.list(),["ADVANC","PTT"]);
  await a.toggleWatch("ADVANC");
  await tab().toggleWatch("TTB");
  b.onStorage({key});
  assert.deepEqual(b.list(),["PTT","TTB"]);
  // Closing the tab before the async legacy write must preserve the click.
  const suspended=tab({locks:{request(){return new Promise(()=>{})}}});
  suspended.toggleWatch("PTTEP");
  const reloaded=tab();
  reloaded.onStorage({key:key+":PTTEP"});
  assert.ok(reloaded.list().includes("PTTEP"));
  suspended.toggleWatch("PTTEP");
  reloaded.onStorage({key:key+":PTTEP"});
  assert.ok(!reloaded.list().includes("PTTEP"));
  const writer=storage.setItem;
  storage.setItem=()=>{throw Error("quota")};
  await b.toggleWatch("PTT");
  assert.deepEqual(b.list(),["PTT","TTB"]);
  assert.match($("#watch-error").textContent,/ไม่สำเร็จ/);
  storage.setItem=writer;
  saved.set(key,"broken");
  await tab().toggleWatch("CPALL");
  assert.equal(saved.get(key),"broken");
  assert.match($("#watch-error").textContent,/อ่านรายการจับตาไม่ได้/);
}
async function portfolio(){
  const el=k=>$("#pf-"+k);
  el("kind").value="th";
  const open=new Function("$","localStorage","fetch","market","esc","f","SEC_TH",`
    ${section("function portfolioLots(","const openPortfolio=portfolioPanel()")}
    return portfolioPanel();
  `)($,storage,async path=>({ok:true,json:()=>JSON.parse(fs.readFileSync(path,"utf8"))}),"th",String,String,{});
  const loading=open();
  el("add").onclick();
  for(const [k,v] of Object.entries({date:"2025-01-03",symbol:"TTB",cost:2,qty:100}))el(k).value=v;
  const submit=()=>el("form").onsubmit({preventDefault(){}});
  assert.equal(el("save").disabled,true);
  assert.match(el("hint").textContent,/กำลังโหลด/);
  submit();
  assert.equal(saved.has("ss_portfolio_v1"),false);
  assert.equal(el("message").textContent,"");
  await loading;
  assert.equal(el("save").disabled,false);
  submit();
  assert.equal(JSON.parse(saved.get("ss_portfolio_v1"))[0].symbol,"TTB");
}
watches().then(portfolio).then(()=>console.log("Interaction checks passed")).catch(err=>{
  console.error(err);process.exitCode=1;
});
