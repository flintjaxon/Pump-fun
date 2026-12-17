// Node 18+ integration check: actual dashboard script against running HTTP server.
// DOM is a small test stub; this is not a full browser or iPhone rendering test.
import fs from "node:fs";
import vm from "node:vm";
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import net from "node:net";
const port=await new Promise(resolve=>{const s=net.createServer();s.listen(0,"127.0.0.1",()=>{const p=s.address().port;s.close(()=>resolve(p))})});
const base="http://127.0.0.1:"+port;
const server=spawn("python",["app.py"],{env:{...process.env,PORT:String(port),RENDER:"true",DASHBOARD_USERNAME:"admin",DASHBOARD_PASSWORD:"test-only"},stdio:"ignore"});
const auth="Basic "+Buffer.from("admin:test-only").toString("base64");
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(check){for(let i=0;i<100;i++){if(await check())return;await sleep(50)}throw Error("Timed out")}
try{
 await until(async()=>{try{return (await fetch(base+"/healthz")).ok}catch{return false}});
 class Elem{
  constructor(){this.children=[];this.value="";this.textContent="";this.className="";this.disabled=false}
  append(x){this.children.push(x)}
  replaceChildren(){this.children=[]}
  click(){this.clicked=true}
 }
 const html=fs.readFileSync("dashboard.html","utf8");
 const ids=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Elem()]));
 const document={getElementById:id=>ids[id],createElement:()=>new Elem(),activeElement:null};
 let interval,download;
 document.createElement=tag=>{const e=new Elem();if(tag==="a")e.click=()=>{download=e.download};return e};
 const ctx=vm.createContext({document,Date,Number,String,Math,Blob,URL,confirm:()=>true,setTimeout:()=>{},setInterval:f=>{interval=f},
  fetch:(p,o={})=>fetch(base+p,{...o,headers:{...o.headers,Authorization:auth}})});
 vm.runInContext(html.split("<script>")[1].split("</script>")[0],ctx);
 await until(()=>ids.status.textContent==="Stopped");
 ids.mode.value="demo";await ids.mode.onchange();assert.equal(ids.mode.value,"demo");
 ids.risk.value="5";await ids.risk.onchange();assert.equal(ids.risk.value,"5");
 await ids.start.onclick();assert.equal(ids.status.textContent,"Running");
 await until(async()=>{await interval();return ids.trades.children.some(tr=>tr.children.some(td=>td.textContent==="BUY"))});
 assert.notEqual(ids.cash.textContent,"$100.00");
 await ids.stop.onclick();assert.equal(ids.status.textContent,"Stopped");
 ids.export.onclick();assert.equal(download,"memehunter-trades.csv");
 await ids.reset.onclick();assert.equal(ids.cash.textContent,"$100.00");assert.equal(ids.trades.children[0].children[0].textContent,"No simulated trades yet.");
 console.log("PASS: dashboard JS handlers tested against HTTP server: settings, Start, buys, Stop, CSV, Reset.");
}finally{server.kill()}
