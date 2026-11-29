"use strict";
// Minute history is shared with the existing monitor. No browser-side hardware polling.
const Dashboard = (() => {
  let range = '1h', cached = null, cachedAt = 0, generation = 0;
  const bytes = v => v == null ? 'Unavailable' : fmtBytes(v);
  const number = v => v == null ? 'Unavailable' : Number(v).toFixed(1);
  function spark(values) {
    const valid=values.filter(v=>v!=null);
    if (!valid.length) return '';
    const max=Math.max(...valid,1), min=Math.min(...valid,0);
    let path='',gap=true;
    values.forEach((v,i)=>{if(v==null){gap=true;return;}path+=(gap?'M':'L')+(i*120/Math.max(1,values.length-1)).toFixed(1)+','+(29-(v-min)/(max-min)*26).toFixed(1);gap=false;});
    return `<svg class="dash-spark" viewBox="0 0 120 32" aria-hidden="true"><path d="${path}" fill="none" stroke="currentColor" stroke-width="2"/></svg>`;
  }
  function health(host) {
    const v=host.latest, s=host.series;
    if (!v) return '<div class="card muted">Host readings have not arrived yet. The monitor samples once a minute; unavailable container readings stay hidden.</div>';
    const cards=[
      ['CPU',v.cpu_pct==null?null:number(v.cpu_pct)+'%',v.load1==null?'Load unavailable':'1-minute load '+number(v.load1),'cpu_pct'],
      ['RAM',v.ram_used==null?null:bytes(v.ram_used),bytes(v.ram_available)+' available','ram_used'],
      ['Swap',v.swap_used==null?null:bytes(v.swap_used),bytes(v.swap_total)+' total','swap_used'],
      ['Servers disk',v.servers_free==null?null:bytes(v.servers_free)+' free', 'of '+bytes(v.servers_total)+' on this disk','servers_free'],
      ['Backups disk',v.backups_free==null?null:bytes(v.backups_free)+' free','of '+bytes(v.backups_total)+' on this disk'+(host.backups_used!=null?' · Mudhut backups use '+bytes(host.backups_used):''),'backups_free'],
      ['Network',v.rx_bps==null&&v.tx_bps==null?null:bytes(v.rx_bps)+'/s in',bytes(v.tx_bps)+'/s out','rx_bps']
    ].filter(c=>c[1]!=null);
    // CPU's first rate needs two samples; load can still be shown independently.
    if(v.cpu_pct==null&&v.load1!=null)cards.unshift(['Load',number(v.load1),'1-minute load, not CPU percent','load1']);
    return `<div class="dash-health">${cards.map(c=>`<div class="card dash-reading"><div class="label">${esc(c[0])}</div><strong>${esc(c[1])}</strong><small>${esc(c[2])}</small>${spark(s[c[3]])}</div>`).join('')}</div><p class="muted small">Sampled ${esc(agoAt(v.at))} · ${esc(host.scope)}</p>`;
  }
  function shell() {
    return `<section class="dash-section" aria-labelledby="dash-host-title"><div class="dash-heading"><div><p class="dash-eyebrow">Machine overview</p><h2 id="dash-host-title">Host health</h2></div><div class="segmented" role="group" aria-label="Graph time range">${['1h','24h','7d','14d'].map(r=>`<button data-dash-range="${r}" aria-pressed="${r===range}">${r}</button>`).join('')}</div></div><div id="dash-health" aria-live="polite"><div class="card muted">Loading host readings…</div></div><div id="dash-host-charts" class="charts"><div class="card muted" role="status">Loading hardware graphs?</div></div><div id="dash-server-charts"><div class="card muted" role="status">Loading server history?</div></div></section>`;
  }
  function chart(box,title,m,defs) {
    const card=document.createElement('div');card.className='card chart-card';box.appendChild(card);
    requestAnimationFrame(() => {
    if (!card.isConnected) return;
    drawChart(card,m.t,{title,unit:'',endLabels:false,empty:'No readings in this range. Missing or unsupported values remain unavailable.',...defs},{...m,running:m.t.map(()=>true)});
    const svg=card.querySelector('svg');
    if(svg){svg.setAttribute('aria-label',title+' over the selected range. Use arrow keys or tap to read values.');svg.addEventListener('pointerdown',e=>svg.dispatchEvent(new PointerEvent('pointermove',{clientX:e.clientX,clientY:e.clientY})));}
    });
  }
  async function mount(root,force=false) {
    const token=++generation;
    root.querySelectorAll('[data-dash-range]').forEach(b=>b.onclick=()=>{range=b.dataset.dashRange;root.querySelectorAll('[data-dash-range]').forEach(x=>x.setAttribute('aria-pressed',x===b));mount(root,true);});
    let data;
    try {
      if(!force&&cached&&cached.host.range===range&&Date.now()-cachedAt<60000)data=cached;
      else {data=await api('GET','/api/dashboard/metrics?range='+range);cached=data;cachedAt=Date.now();}
    } catch(e) {
      if(token!==generation||!root.isConnected)return;
      root.querySelector('#dash-health').innerHTML=`<div class="card error" role="alert">Could not load hardware history: ${esc(e.message)} <button data-dash-retry>Try again</button></div>`;
      root.querySelector('#dash-host-charts').innerHTML='<div class="card muted">Hardware charts unavailable. Try again above.</div>';
      root.querySelector('#dash-server-charts').innerHTML='<div class="card muted">Server history unavailable. Try again above.</div>';
      root.querySelector('[data-dash-retry]').onclick=()=>mount(root,true);return;
    }
    if(token!==generation||!root.isConnected)return;
    root.querySelector('#dash-health').innerHTML=health(data.host);
    const box=root.querySelector('#dash-host-charts');box.replaceChildren();
    const h=data.host,m={...h,...h.series};
    const one=(key,name)=>[{name,values:m[key]}];
    const pct=v=>v==null?'—':number(v)+'%';
    if(h.latest){   // with no host readings the note above says so; four empty charts would only repeat it
    chart(box,'Host CPU',m,{fmt:pct,note:'Peak CPU per bucket; percent of visible CPUs',series:one('cpu_pct','CPU')});
    chart(box,'Host RAM',m,{fmt:bytes,bytes:true,series:[{name:'Used',values:m.ram_used},{name:'Available',values:m.ram_available}]});
    chart(box,'Disk available',m,{fmt:bytes,bytes:true,series:[{name:'Servers',values:m.servers_free},{name:'Backups',values:m.backups_free}]});
    chart(box,'Network',m,{fmt:v=>v==null?'—':bytes(v)+'/s',bytes:true,series:[{name:'In',values:m.rx_bps},{name:'Out',values:m.tx_bps}]});
    }
    const servers=root.querySelector('#dash-server-charts');servers.replaceChildren();
    if(!data.servers.length)servers.innerHTML='<div class="card dash-empty"><h3>No servers yet</h3><p class="muted">Add your first server to see its CPU, memory, players and world history here.</p></div>';
    data.servers.forEach(s=>{
      const section=document.createElement('section');section.className='dash-section';section.innerHTML=`<h3>${esc(s.name)} <span class="muted small">Server history</span></h3><div class="charts"></div>`;servers.appendChild(section);
      const b=section.querySelector('.charts'),v=s.metrics;
      chart(b,'CPU cores',v,{fmt:x=>x==null?'—':number(x),note:'One core = one fully used CPU core; peak per bucket',series:[{name:'CPU',values:v.cpu}]});
      chart(b,'Memory vs container limit',v,{fmt:x=>x==null?'—':bytes(x*1048576),bytes:true,series:[{name:'Memory',values:v.mem},{name:'Limit',values:v.lim}]});
      chart(b,'Players online',v,{fmt:x=>x==null?'—':String(Math.round(x)),integer:true,series:[{name:'Players',values:v.players}]});
      chart(b,'World folder size',v,{fmt:bytes,bytes:true,note:'Folder bytes, refreshed every 30 minutes',series:[{name:'World',values:v.disk}]});
    });
  }
  return {shell,mount,health,spark};
})();
