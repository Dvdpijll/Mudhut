"use strict";
const WorldPlanUI = (() => {
  let timer;
  const when = (v,zone) => { if(!v)return 'None'; try{return new Date(v*1000).toLocaleString([], {timeZone:zone||'UTC'});}catch{return new Date(v*1000).toISOString();} };
  const status = (p,dim) => { const s=p.progress[dim]||{}; return s.state==='done'?'Finished':s.state==='partial'?'Partially built, '+(s.percent||0)+'%':s.state==='running'?'Building, '+(s.percent||0)+'%':'Not built yet'; };
  async function mount(root,sid,built) {
    clearTimeout(timer);
    let data;
    try { data=await api('GET',`/api/servers/${sid}/world/plan`); }
    catch(e){root.innerHTML=`<p class="error">${esc(e.message)}</p><button data-wp-retry>Try again</button>`;root.querySelector('button').onclick=()=>mount(root,sid,built);return;}
    if(!root.isConnected)return;
    const p=data.plan,active=p.state==='running',schedule=data.schedule;
    let draft=p.targets.map(t=>({...t})),dirty=false;
    root.innerHTML=`<section class="card wp-card"><div class="card-head"><div><h2>Build plan</h2><p class="muted small">One backup, one temporary build profile, dimensions built in order. No world border.</p></div><button data-wp-discover ${active?'disabled':''}>Discover dimensions</button></div>
      <p class="muted small">Discovery checks passive candidates against the running dimension registry. Unconfirmed names cannot be queued. Defaults below are adjustable.</p>
      <div class="form-grid wp-defaults">${[['overworld',2000],['nether',1000],['end',500],['other',500]].map(([n,v])=>`<label>${n[0].toUpperCase()+n.slice(1)} default radius<input data-default="${n}" type="number" min="1" max="1000000" value="${v}"></label>`).join('')}</div>
      ${data.discovery.dimensions.length?'':'<div class="callout">No dimensions found yet. Press <b>Discover dimensions</b> first. The server has to be running so Mudhut can confirm each one, then use <b>Build all missing</b>.</div>'}
      <div class="wp-discovery">${data.discovery.dimensions.map(d=>{const a=built.find(a=>a.dimension===d.dimension),state=status(p,d.dimension);return `<article class="wp-dimension"><div><strong>${esc(d.dimension)}</strong><div class="muted small">${esc(d.sources.join(' · '))}</div><div>${d.confirmed?'<span class="tag keep">Confirmed</span>':`<span class="tag warn">${esc(d.status==='server not answering'?'Server not answering':'Not confirmed')}</span>`} ${a?.radius?`Built radius ${esc(a.radius)}, center ${esc(a.x)}, ${esc(a.z)} (${esc(a.source||'recorded')})`:esc(state)}</div></div><button data-wp-add="${esc(d.dimension)}" ${!d.confirmed||active?'disabled':''} ${!d.confirmed?'title="Not confirmed: start the server, wait for Done, then press Discover dimensions again"':''}>Add / edit target</button></article>`;}).join('')||'<p class="muted">No discovery saved. Start the server, then discover its dimensions.</p>'}</div>
      <p class="muted small">${esc(data.discovery.notes.join(' · '))}${data.discovery.at?' · Checked '+esc(when(data.discovery.at,data.timezone)):''}</p>
      <button data-wp-missing ${active?'disabled':''}>Build all missing</button>
      <div data-wp-targets></div><p data-wp-dirty class="muted small"></p>
      <div class="actions"><button class="primary" data-wp-save ${active?'disabled':''}>Save plan</button><button data-wp-run ${active||!p.targets.length?'disabled':''}>Run now</button>${active?'<button class="danger" data-wp-cancel>Cancel and restore normal</button>':''}</div>
      <p role="status"><b>${esc(p.state)}</b> · ${esc(p.message)}</p>
      <p class="muted small">8 GiB temporary container / 4 GiB heap. Requires no players, free memory and no other operation. Paused Chunky tasks are replaced after the backup. Finished targets stay recorded; partial targets rerun their radius and skip saved chunks. Saving edits disables an existing schedule until reviewed.</p>
      <details class="wp-schedule" ${schedule?'open':''}><summary>Schedule this plan</summary><p class="muted small">Timezone: ${esc(data.timezone)}. A repeated clock minute runs at its first occurrence; a missing spring minute moves forward. One-off window pauses require another schedule; recurring windows continue on the next run.</p>
      <form data-wp-schedule><div class="form-grid"><label>Repeat<select name="mode"><option value="once">Once</option><option value="daily">Daily until finished</option><option value="weekly">Weekly until finished</option></select></label>
      <label>Once: local date and time<input name="at" type="datetime-local"></label><label>Recurring: start time<input name="time" type="time" value="02:00" required></label><label>Weekly: day<select name="weekday">${['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'].map((d,i)=>`<option value="${i}">${d}</option>`).join('')}</select></label>
      <label>Stop by (optional)<input name="end" type="time"><small>Earlier than start means the next day.</small></label></div><label class="check"><input type="checkbox" name="guard" checked>Pause for host pressure (up to 5 minutes; then save and restore)</label><label class="check"><input type="checkbox" name="email_start">Email when starting</label>
      <button type="submit" ${active||!p.targets.length?'disabled':''}>Save schedule</button></form>
      ${schedule?`<p><b>${schedule.running?'Running':schedule.enabled?'Enabled':'Disabled'}</b> · Next: ${esc(when(schedule.next_run,schedule.zone))} (${esc(schedule.zone)})<br>Last: ${esc(schedule.last_result||'Not run yet')}</p><div class="actions"><button data-wp-enable>${schedule.running?'Cancel scheduled run':schedule.enabled?'Disable / cancel':'Enable'}</button><button class="danger" data-wp-delete>Delete schedule</button></div>`:'<p class="muted">No schedule saved.</p>'}</details>
      <details ${data.runs.length?'open':''}><summary>Run history (${data.runs.length})</summary><div class="wp-history">${data.runs.map(r=>`<article><b>${esc(r.state)}</b> · ${esc(when(r.started,data.timezone))}<p>${esc(r.message)}</p></article>`).join('')||'<p class="muted">No runs yet.</p>'}</div></details></section>`;
    const q=s=>root.querySelector(s),qa=s=>root.querySelectorAll(s);
    const action=async(method,path,body)=>{try{const r=await api(method,`/api/servers/${sid}/world/${path}`,body);if(r.id)followJobOnce(r);else await mount(root,sid,built);}catch(e){toast(e.message,true);}};
    const redraw=()=>{
      q('[data-wp-targets]').innerHTML=draft.map((t,i)=>`<fieldset class="wp-target"><legend>${i+1}. ${esc(t.dimension)}</legend><div class="form-grid">${[['x','Center X'],['z','Center Z'],['radius','Radius (square)']].map(([key,label])=>`<label>${label}<input data-index="${i}" data-key="${key}" type="number" ${key==='radius'?'min="1" max="1000000"':''} value="${esc(t[key])}" ${active?'disabled':''}></label>`).join('')}</div><div class="actions"><button data-up="${i}" ${i===0||active?'disabled':''}>Move up</button><button data-down="${i}" ${i===draft.length-1||active?'disabled':''}>Move down</button><button data-remove="${i}" ${active?'disabled':''}>Remove</button><span class="muted small">${esc(status(p,t.dimension))}</span></div></fieldset>`).join('')||'<p class="muted wp-empty">The plan is empty. Add confirmed dimensions above.</p>';
      qa('[data-key]').forEach(el=>el.onchange=()=>{draft[+el.dataset.index][el.dataset.key]=Number(el.value);changed();});
      qa('[data-up],[data-down],[data-remove]').forEach(b=>b.onclick=()=>{const i=+(b.dataset.up??b.dataset.down??b.dataset.remove);if(b.hasAttribute('data-remove'))draft.splice(i,1);else{const j=i+(b.hasAttribute('data-up')?-1:1);[draft[i],draft[j]]=[draft[j],draft[i]];}changed();redraw();});
    };
    const changed=()=>{dirty=true;q('[data-wp-dirty]').textContent='Unsaved edits — save the plan before running or scheduling.';q('[data-wp-run]').disabled=true;q('[data-wp-schedule] button[type=submit]').disabled=true;};
    function add(dim){if(draft.some(t=>t.dimension===dim))return;const key=dim==='minecraft:overworld'?'overworld':dim==='minecraft:the_nether'?'nether':dim==='minecraft:the_end'?'end':'other';const a=built.find(a=>a.dimension===dim);draft.push({dimension:dim,x:a?.x||0,z:a?.z||0,radius:+q(`[data-default="${key}"]`).value,shape:'square'});}
    redraw();
    q('[data-wp-discover]').onclick=()=>action('POST','discover');
    qa('[data-wp-add]').forEach(b=>b.onclick=()=>{add(b.dataset.wpAdd);changed();redraw();q('[data-wp-targets]').scrollIntoView({block:'start'});});
    q('[data-wp-missing]').onclick=()=>{data.discovery.dimensions.filter(d=>d.confirmed&&!built.some(a=>a.dimension===d.dimension&&a.radius)).forEach(d=>add(d.dimension));changed();redraw();};
    q('[data-wp-save]').onclick=()=>action('PUT','plan',{targets:draft});
    q('[data-wp-run]').onclick=()=>{if(confirm('Back up once and build this plan? The empty server restarts with temporary memory settings, then returns to normal.'))action('POST','plan/run');};
    if(q('[data-wp-cancel]'))q('[data-wp-cancel]').onclick=()=>action('POST','cancel');
    const form=q('[data-wp-schedule]');
    if(schedule)for(const [k,v] of Object.entries(schedule.spec)){const el=form.elements[k];if(el){if(el.type==='checkbox')el.checked=v;else el.value=v??'';}}
    form.onsubmit=e=>{e.preventDefault();const v=Object.fromEntries(new FormData(form));v.weekday=+v.weekday;v.guard=form.elements.guard.checked;v.email_start=form.elements.email_start.checked;v.end=v.end||null;action('POST','schedule',v);};
    if(schedule){q('[data-wp-enable]').onclick=()=>action('PUT','schedule',{enabled:schedule.running?false:!schedule.enabled});q('[data-wp-delete]').onclick=()=>{if(confirm('Delete this schedule and cancel its active run? Finished dimensions remain recorded.'))action('DELETE','schedule');};}
    const poll=()=>{if(!root.isConnected)return;if(dirty||root.contains(document.activeElement)){timer=setTimeout(poll,5000);return;}mount(root,sid,built);};timer=setTimeout(poll,5000);
  }
  return {mount,status};
})();
