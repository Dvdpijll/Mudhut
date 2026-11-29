const fs=require('fs'), vm=require('vm'), assert=require('assert');
const source=fs.readFileSync(process.argv[2],'utf8');
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const handlers={};
const root={isConnected:true,innerHTML:'',contains:()=>false,
  querySelector(sel){return handlers[sel]||null;},
  querySelectorAll(sel){return sel==='[data-wq-pick]'?(handlers.picks||[]):sel==='input[name=wq-size]'?[]:[];}};
const plan=(state)=>({plan:{state,message:'msg <b>x</b>',targets:[],progress:{}},schedule:null,
  discovery:{dimensions:[{dimension:'minecraft:overworld',confirmed:true},{dimension:'ad_astra:mars',confirmed:true},{dimension:'bad:unconfirmed',confirmed:false}]}});
const calls=[];let data=plan('ready');
const ctx={clearTimeout,setTimeout:()=>0,document:{activeElement:null},esc,toast:m=>{throw Error(m);},followJobOnce:()=>{},confirm:()=>true,
  api:async(method,path,body)=>{calls.push([method,path,body]);return method==='GET'?data:{};}};
vm.runInNewContext(source+'\nglobalThis.WQ=WorldQuick;',ctx);
(async()=>{
  await ctx.WQ.mount(root,'s1',[{dimension:'minecraft:overworld',radius:3000,x:0,z:0}]);
  assert(root.innerHTML.includes('Build your world'));
  assert(root.innerHTML.includes('Mars (Ad Astra)'));           // friendly name for a mod dimension
  assert(!root.innerHTML.includes('Unconfirmed'));               // unconfirmed dimensions are never offered
  assert(root.innerHTML.includes('Built to 3,000'));             // overworld already beyond Medium (2,000)
  assert(root.innerHTML.includes('Not built yet'));              // mars still to do
  assert(!root.innerHTML.includes('<b>x</b>'));                  // server text is escaped
  assert(root.innerHTML.includes('data-wq-go'));
  assert(root.innerHTML.includes('data-wq-radius')&&root.innerHTML.includes('Grow by')&&root.innerHTML.includes('Huge'));   // growing a built area
  data=plan('running');
  await ctx.WQ.mount(root,'s1',[]);
  assert(root.innerHTML.includes('data-wq-cancel')&&!root.innerHTML.includes('data-wq-go'));
  data={...plan('ready'),discovery:{dimensions:[]}};
  await ctx.WQ.mount(root,'s1',[]);
  assert(root.innerHTML.includes('Find dimensions'));
  data={...plan('draft'),discovery:{dimensions:[]}};
  await ctx.WQ.mount(root,'s1',[]);
  assert(root.innerHTML.includes('Not started') && !root.innerHTML.includes('<b>draft</b>'));
  console.log('PASS: quick-build render states');
})().catch(e=>{console.error(e);process.exit(1);});
