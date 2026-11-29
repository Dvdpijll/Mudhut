const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[2],'utf8');
const app=fs.readFileSync(process.argv[3],'utf8');
const esc=app.split('\n').find(l=>l.startsWith('const esc ='));
let confirms=[],allow=true,calls=[];
const p={id:1,name:'<img src=x onerror=alert(1)>',mc_name:'AlexMC',assigned_to:['one'],op_on:[],proven:true,access_states:{one:'active'},claim_expires:Date.now()/1000+86400};
const server={id:'one',name:'One & only'};
const context={icon:()=>'<svg></svg>',playerFace:()=>'<span class="face"></span>',lastSeen:()=> 'last seen yesterday',
  confirm:q=>(confirms.push(q),allow),toast:()=>{},api:async(method,path,body)=>{calls.push({method,path,body});if(body.kind==='op')p.op_on=body.on?['one']:[];else{p.assigned_to=body.on?['one']:[];if(!body.on)p.op_on=[];}},dlg:{}};
vm.runInNewContext(esc+'\n'+source+'\nglobalThis.ui=AccessUI;',context);const ui=context.ui;
const pending={...p,id:2,name:'Pending person',proven:false,access_states:{one:'waiting for first join'}};
assert(ui.matches(p,[server],'access','alexmc'));assert(ui.matches(p,[server],'all','active'));
assert(!ui.matches(p,[server],'none',''));assert(ui.matches(pending,[server],'waiting','pending'));
assert(ui.buttons(pending,server).includes('disabled aria-describedby'));
assert(ui.buttons({...p,assigned_to:[]},server).includes('Give Access first.'));
assert(ui.attention(pending,[server]).includes('day'));assert(ui.attention({...pending,claim_error:'conflict'},[server]).includes('conflict'));
assert(ui.attention({...pending,claim_expires:1},[server]).includes('expired'));
assert(ui.matrix([p],[server]).includes('&lt;img'));
assert(!ui.matrix([p],[server]).includes('<img src=x'));
assert(ui.buttons(p,server).includes('aria-pressed="true"'));

// (the per-server list and the People page are exercised in admin_people_smoke.cjs)
(async()=>{
  let refreshes=0;
  assert.equal(await ui.change(pending,server,'op',async()=>refreshes++),false);assert.equal(calls.length,0);
  allow=false;await ui.change(p,server,'op',async()=>refreshes++);assert.equal(calls.length,0);
  allow=true;await ui.change(p,server,'op',async()=>refreshes++);assert.equal(p.op_on.length,1);assert.equal(confirms.length,2);
  await ui.change(p,server,'op',async()=>refreshes++);assert.equal(p.op_on.length,0);
  await ui.change(p,server,'op',async()=>refreshes++);
  await ui.change(p,server,'whitelist',async()=>refreshes++);assert.equal(p.op_on.length,0);assert.equal(p.assigned_to.length,0);
  assert.equal(calls.at(-1).body.kind,'whitelist');assert.equal(calls.at(-1).body.on,false);
  console.log('PASS: escaped names, disabled Admin, confirmations, toggle requests and Access-off Admin cleanup (DOM/API mocked)');
})().catch(e=>{console.error(e);process.exit(1);});
// the four-number summary above the list
{
  const sv = [server], mk = (o) => ({ ...p, ...o });
  const rows = [mk({ id: 11 }), mk({ id: 12, proven: false, access_states: { one: 'waiting for first join' } }), mk({ id: 13, assigned_to: [], op_on: [], access_states: {} }), mk({ id: 14, op_on: ['one'] })];
  assert.strictEqual(JSON.stringify(ui.summary(rows, sv)), JSON.stringify([['Players', 4], ['Can play', 3], ['Waiting', 1], ['Admins', 1]]));
  assert.strictEqual(JSON.stringify(ui.summary([], sv)), JSON.stringify([['Players', 0], ['Can play', 0], ['Waiting', 0], ['Admins', 0]]));
  console.log('PASS: access summary');
}
