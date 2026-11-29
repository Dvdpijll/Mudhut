const assert = require('assert');
const { makeEnv, world, state } = require('./play_vm.cjs');
const e = makeEnv({hash: '#plain/setup'});
e.load('play.js', 'play-shell.js', 'play-home.js', 'play-world.js', 'play-setup.js');
const s = { ...world('plain'), id: 'plain', name: 'Plain', type: 'VANILLA', personal_extras: true,
  join: {kind:'vanilla', download:null}, mine: {enabled:true, items:[{id:'SSSSSS',title:'Shader',kind:'shader',state:'ready',size:42,needs:[]}], used:1, bytes:42,max:20,mb:250,
  ticks:[],ticks_saved:false,link:{exists:false},client:{minecraft:'26.1.2',loader:'FABRIC',editable:true,
  loaders:['FABRIC','FORGE','QUILT','NEOFORGE','VANILLA'],download:'zip',auto_update:false}}};
e.ctx.S = state([s]);
assert.equal(e.run('installAction(S.servers[0]).href'), '#plain/setup');
assert.equal(e.run('mineUrl(S.servers[0])'), '/api/play/plain/mine.zip');
let html = e.run('setupHtml(S.servers[0], S, [])');
assert(html.includes('Download extras ZIP'), 'the overlay is named accurately');
assert(html.includes('existing instance') && !html.includes('Make my link'), 'no incomplete auto-updating pack is offered');
assert(html.includes('Client loader') && html.includes('data-client-loader'), 'player chooses their own loader');
assert(!html.includes('Drag the file onto Prism'), 'an extras ZIP is not a new Prism instance');
e.ctx.S.servers[0].join = {kind:'curseforge',label:'Required pack',page:'https://www.curseforge.com/minecraft/modpacks/required/files/123',download:null};
html = e.run('setupHtml(S.servers[0], S, [])');
assert(html.includes('https://www.curseforge.com/minecraft/modpacks/required/files/123'), 'original pack link stays available');
assert(html.includes('Download extras ZIP'));
console.log('client extras UI: vanilla entry, loader choice, overlay ZIP, original pack and private-link guards pass');

// Staff must not have to select a different pack source to manage extras.
const fs = require('fs'), path = require('path'), vm = require('vm');
const app = fs.readFileSync(path.join(__dirname, '..', 'mudhut', 'static', 'app.js'), 'utf8');
const tabPack = app.slice(app.indexOf('function tabPack() {'), app.indexOf('// ---- server pack (a zip'));
for (const source of ['none', 'curseforge', 'packwiz']) {
  const tab = {innerHTML:'',querySelectorAll:()=>[]}, body={innerHTML:''};
  let visible=false;
  const context = {S:{current:'plain',detail:{settings:{type:'PAPER',pack_source:source}},me:{has_cf_key:false}},
    SOURCES:[],icon:()=>'',esc:String,packSummary:()=>'',
    $:selector=>selector==='#tab'?tab:selector==='#pack-body'?body:{},
    loadPersonal:()=>{visible=tab.innerHTML.includes('id="personal-card"');}};
  vm.runInNewContext(tabPack+';tabPack();',context);
  assert(visible, 'staff controls stay available for '+source+' without changing pack source');
}
console.log('staff extras controls: vanilla, CurseForge and packwiz tabs pass');
