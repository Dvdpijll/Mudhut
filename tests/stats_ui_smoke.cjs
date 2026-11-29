const fs=require('fs'), vm=require('vm'), assert=require('assert');
const source=fs.readFileSync(process.argv[2],'utf8');
const esc=source.split('\n').find(l=>l.startsWith('const esc ='));
const tail=source.slice(source.indexOf('// World/player statistics deliberately'));
const buttons=['world','players'].map(tab=>({dataset:{statsTab:tab},setAttribute(k,v){this[k]=v;}}));
const playerButton={dataset:{playerStats:'opaque-id'}};
const back={};
const plist={innerHTML:''}, pmore={hidden:true,textContent:'',onclick:null}, pcount={textContent:''}, pq={oninput:null};
const content={innerHTML:'',textContent:'',insertAdjacentHTML(_,v){this.innerHTML+=v;},
  querySelector(sel){if(sel==='[data-stats-back]')return back;if(sel==='[data-pl-list]')return plist;if(sel==='[data-pl-more]')return pmore;
    if(sel==='[data-pl-count]')return pcount;if(sel==='[data-pl-q]')return pq;throw Error(sel);},
  querySelectorAll(sel){assert.equal(sel,'[data-player-stats]');return [playerButton];}};
const section={dataset:{statsServer:'test server'},isConnected:true,
  querySelector(sel){assert.equal(sel,'[data-stats-content]');return content;},
  querySelectorAll(sel){assert.equal(sel,'[data-stats-tab]');return buttons;}};
const facts={play_seconds:120,deaths:1,mobs_killed:2,blocks_mined:3,items_crafted:4,distance_m:10,distances_m:{walk:10}};
const data={totals:{...facts,players:1},players:[{id:'opaque-id',name:'<script>bad</script>',play_seconds:120,last_seen:null}],
  leaderboards:{play_seconds:[{id:'a',name:'<b>Top</b>',value:7300},{id:'b',name:'Second',value:60}],distance_m:[{id:'a',name:'Far',value:2500}],furthest:{}},top_mined:[],top_killed:[],built:[],notes:['<script>note</script>'],exploration_note:'Sampled reach'};
const detail={...facts,name:'<script>bad</script>',top_mined:[],top_killed:[],top_crafted:[],advancement_count:1,
  advancements:[{label:'<script>advance</script>',at:123}],furthest:{'minecraft:overworld':40},mod_stats:[],exploration_note:'Sampled reach'};
const calls=[];
const ctx={$:(sel,root)=>root.querySelector(sel),fmtPlay:s=>s+'s',toast:e=>{throw Error(e);},
  api:async(method,path)=>{calls.push(path);return path.includes('/players/')?detail:data;}};
vm.runInNewContext(esc+'\n'+tail+'\nglobalThis.bind=bindStats;',ctx);
(async()=>{
  await ctx.bind(section);
  assert(content.innerHTML.includes('Built dimensions'));assert(content.innerHTML.includes('Leaderboards'));assert(content.innerHTML.includes('Most played, all time'));assert(content.innerHTML.includes('2.5 km'));assert(content.innerHTML.includes('&lt;b&gt;Top'));assert(!content.innerHTML.includes('<script>'));
  buttons[1].onclick();assert(content.innerHTML.includes('data-pl-q')&&plist.innerHTML.includes('&lt;script&gt;bad'));assert.equal(buttons[1]['aria-pressed'],'true');
  await playerButton.onclick();assert(content.innerHTML.includes('Advancements (1)'));assert(content.innerHTML.includes('Mod statistics'));
  assert(!content.innerHTML.includes('<script>'));back.onclick();assert(content.innerHTML.includes('data-pl-list'));assert(plist.innerHTML.includes('data-player-stats'));
  // a big server: 60 players are paged 25 at a time and can be searched
  data.players=Array.from({length:60},(_,i)=>({id:'id'+i,name:'Player'+i,play_seconds:1000-i,last_seen:null}));
  buttons[1].onclick();
  assert.equal(plist.innerHTML.split('<li>').length-1,25);assert.equal(pmore.hidden,false);assert(pmore.textContent.startsWith('Show 25 more')&&pmore.textContent.includes('35 left'));
  assert.equal(pcount.textContent,'60 players, most played first');
  pmore.onclick();assert.equal(plist.innerHTML.split('<li>').length-1,50);pmore.onclick();assert.equal(plist.innerHTML.split('<li>').length-1,60);assert.equal(pmore.hidden,true);
  pq.oninput({target:{value:'player5'}});assert.equal(plist.innerHTML.split('<li>').length-1,11);assert.equal(pcount.textContent,'11 of 60 players');   // Player5, Player50-59
  pq.oninput({target:{value:'nobody'}});assert(plist.innerHTML.includes('Nobody matches that name'));
  // leaderboards: five rows shown, the rest folded; the minor boards sit under 'More leaderboards'
  data.leaderboards={play_seconds:Array.from({length:10},(_,i)=>({id:'p'+i,name:'P'+i,value:100-i})),blocks_mined:[{id:'x',name:'Miner',value:5}],deaths:[{id:'y',name:'Dead',value:2}],furthest:{}};
  buttons[0].onclick();
  const html=content.innerHTML;
  assert(html.includes('Show 5 more'));assert(html.includes('More leaderboards'));assert(html.indexOf('Miner')<html.indexOf('More leaderboards')&&html.indexOf('Dead')>html.indexOf('More leaderboards'));
  // built dimensions: main three in a table, the modded tail folded, names tidy and escaped
  data.built=[{dimension:'ad_astra:mars',shape:'square',radius:500,area_blocks:1000000},{dimension:'minecraft:the_nether',shape:'square',radius:1000,area_blocks:4000000},
    {dimension:'minecraft:overworld',shape:'square',radius:1512,area_blocks:9144576},{dimension:'x:<b>odd</b>',shape:'square',radius:5,area_blocks:100}];
  buttons[0].onclick();
  const bh=content.innerHTML;
  assert(bh.includes('<table class="built">')&&bh.indexOf('Overworld')<bh.indexOf('Nether')&&bh.includes('9.1 million')&&bh.includes('1,512'));
  assert(bh.includes('2 other dimensions')&&bh.indexOf('2 other dimensions')<bh.indexOf('Mars')&&bh.includes('Mars <span class="muted">(ad astra)</span>')&&bh.includes('&lt;b&gt;odd&lt;/b&gt;'));
  assert(!bh.includes('<b>odd</b>')&&!bh.includes('recorded area'));
  assert.deepEqual(calls,['/api/play/test%20server/stats','/api/play/test%20server/stats/players/opaque-id']);
  console.log('PASS: actual World/Players render functions, profile/back navigation, escaping; DOM/API mocked');
})().catch(e=>{console.error(e);process.exit(1);});
