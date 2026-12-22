// Genera el contenido de las fichas de data/last_scan.json sin navegador y busca undefined/NaN.
// Uso, desde la raíz: node tools/revisar_fichas.js [TICKER ...]   (con tickers imprime su bloque de sector)
// No comprueba el aspecto: eso hay que verlo en pantalla.
const fs=require('fs'),vm=require('vm');
const el=()=>new Proxy(function(){},{get:(t,k)=>k in t?t[k]:k===Symbol.toPrimitive?()=>'':k==='value'||k==='textContent'?'':k==='classList'?{add(){},remove(){},toggle(){},contains:()=>false}:k==='startsWith'?()=>false:()=>el(),set:(t,k,v)=>{t[k]=v;return true}});
const ctx={document:{querySelector:()=>el(),querySelectorAll:()=>[],addEventListener(){},body:{style:{}}},localStorage:{getItem:()=>null,setItem(){}},fetch:()=>new Promise(()=>{}),setInterval(){},clearInterval(){},setTimeout(){},console};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('static/app.js','utf8')+';globalThis.X={sectorBlock,indicatorsBlock,checklist,valBar,qualityText,daysOld,agoText,staleText,oldestPrice};',ctx);
// Antigüedad de los datos: días de calendario y umbrales del aviso.
const A=require('assert'),X=ctx.X,now=new Date('2026-12-22T00:30:00');
A.strictEqual(X.agoText(X.daysOld('2026-12-22T00:10:00',now)),'hoy'); A.strictEqual(X.agoText(X.daysOld('2026-12-21T23:50:00',now)),'ayer');
A.strictEqual(X.daysOld('2026-12-23T10:00:00',now),0); A.strictEqual(X.daysOld('',now),null);
A.strictEqual(X.staleText('2026-12-20T10:00:00',now),''); A.match(X.staleText('2026-12-19T23:00:00',now),/hace 3 días:/); A.match(X.staleText('2026-11-22T10:00:00',now),/actualiza antes/); A.strictEqual(X.staleText(null,now),'');
A.strictEqual(X.oldestPrice([{priceFetchedAt:'2026-12-22T11:00:00'},{},{priceFetchedAt:'2026-12-22T01:00:00'}],'z'),'2026-12-22T01:00:00'); A.strictEqual(X.oldestPrice([{}],'z'),'z');
const R=JSON.parse(fs.readFileSync('data/last_scan.json','utf8')).results; let bad=[];
for(const r of R){try{const h=ctx.X.sectorBlock(r)+ctx.X.indicatorsBlock(r)+ctx.X.checklist(r)+ctx.X.valBar(r)+ctx.X.qualityText(r.dataQuality); if(/undefined|NaN|\[object/.test(h))bad.push(r.ticker)}catch(e){bad.push(r.ticker+e)}}
console.log('fichas',R.length,'con problemas',bad.length,bad.slice(0,5));
const t=h=>h.replace(/<\/(b|p|h3|td|th|tr)>/g,' | ').replace(/<[^>]+>/g,' ').replace(/\s+/g,' ');
for(const k of process.argv.slice(2)){const r=R.find(r=>r.ticker===k);console.log(k,r?t(ctx.X.sectorBlock(r)+ctx.X.indicatorsBlock(r)):'no está en el escaneo')}
process.exitCode=bad.length?1:0;
