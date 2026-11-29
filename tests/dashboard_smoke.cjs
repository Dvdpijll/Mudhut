const fs=require('fs'),vm=require('vm'),assert=require('assert');
const ctx={requestAnimationFrame:fn=>fn(),esc:v=>String(v).replaceAll('<','&lt;'),fmtBytes:v=>String(v)+' B',agoAt:()=> 'just now'};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[2],'utf8')+';this.D=Dashboard;',ctx);
assert(ctx.D.shell().includes('aria-pressed="true"'));
assert(ctx.D.shell().includes('14d'));
assert(ctx.D.health({latest:null}).includes('have not arrived'));
const data={latest:{at:1,load1:2,cpu_pct:null,ram_used:20,ram_available:30},series:{ram_used:[null,20],load1:[1,2]},scope:'<script>'};
const html=ctx.D.health(data);assert(!html.includes('Swap</div>'));assert(!html.includes('Servers disk</div>'));assert(html.includes('&lt;script>'));assert(html.includes('Load'));assert(!html.includes('0%'));
assert(!ctx.D.spark([null,null]));assert(ctx.D.spark([0,null,2]).includes('M120.0'));
// Exercise actual async mount/error/retry/range handlers with a minimal DOM.
(async()=>{
 const els={};for(const k of ['#dash-health','#dash-host-charts','#dash-server-charts'])els[k]={innerHTML:'',replaceChildren(){this.innerHTML='';}};
 const buttons=['1h','24h','7d','14d'].map(r=>({dataset:{dashRange:r},setAttribute(k,v){this[k]=v;}}));
 const retry={};const root={isConnected:true,querySelectorAll:()=>buttons,querySelector:k=>k==='[data-dash-retry]'?retry:els[k]};
 ctx.api=async()=>{throw Error('<broken>');};await ctx.D.mount(root,true);assert(els['#dash-health'].innerHTML.includes('&lt;broken>'));assert(retry.onclick);
 ctx.api=async(method,url)=>({host:{range:url.split('=')[1],latest:null,series:{t:[]}},servers:[]});
 // Stub chart renderer through actual global drawChart and document node creation.
 let queued=[],cards=0,drawn=0;ctx.requestAnimationFrame=fn=>queued.push(fn);
 ctx.document={createElement:()=>({isConnected:true,className:'',querySelector:()=>null})};ctx.drawChart=()=>{assert.equal(cards,4);drawn++;};els['#dash-host-charts'].appendChild=()=>{cards++;};
 await ctx.D.mount(root,true);assert(els['#dash-server-charts'].innerHTML.includes('No servers yet'));
 assert.equal(queued.length,0);assert.equal(els['#dash-host-charts'].innerHTML,'');   // no host readings: no empty charts
 ctx.api=async(method,url)=>({host:{range:url.split('=')[1],latest:{at:1,load1:1},series:{t:[],load1:[1]}},servers:[]});
 await ctx.D.mount(root,true);
 assert.equal(queued.length,4);assert.equal(drawn,0);queued.forEach(fn=>fn());assert.equal(drawn,4);cards=0;queued=[];
 buttons[2].onclick();await new Promise(r=>setTimeout(r,0));assert.equal(buttons[2]['aria-pressed'],true);
 console.log('PASS: ranges, missing/empty/error/retry, escaping, unavailable readings, sparklines');
})().catch(e=>{console.error(e);process.exit(1)});
