"use strict";

// Shared controls for server access, the cross-server matrix and player sheets.
const AccessUI = (() => {
  const views = new Map();
  const filters = [['all', 'All'], ['access', 'Has access here'], ['waiting', 'Waiting'], ['none', 'No access'], ['admins', 'Admins']];
  function state(p, sid) {
    const assigned = (p.assigned_to || []).includes(sid), admin = (p.op_on || []).includes(sid), manager = (p.manager_on || []).includes(sid);
    const status = (p.access_states || {})[sid] || (assigned ? 'waiting for first join' : 'removed');
    return {assigned, admin, manager, waiting: assigned && status !== 'active',
      label: p.disabled ? 'Account off' : !assigned ? 'No access' : status === 'active' ? 'Active' : 'Waiting for first join',
      reason: p.disabled ? 'Account is switched off.' : !assigned ? 'Give Access first.' : !p.proven ? 'Prove the Minecraft name first.' : ''};
  }
  function attention(p, servers) {
    if (p.disabled) return '';
    if (p.claim_error) return 'Name conflict · needs review';
    if (p.proven || !servers.some(s => state(p, s.id).assigned)) return '';
    const days = Math.max(0, Math.ceil(((p.claim_expires || 0) - Date.now() / 1000) / 86400));
    if (!days) return 'Claim expired · reopen it';
    return `${days <= 3 ? 'Expiring' : 'Waiting for first join'} · ${days} day${days === 1 ? '' : 's'} left`;
  }
  function matches(p, servers, filter, query) {
    const states = servers.map(s => state(p, s.id));
    const ok = filter === 'access' ? states.some(s => s.assigned) : filter === 'waiting' ? states.some(s => s.waiting)
      : filter === 'none' ? !states.some(s => s.assigned) : filter === 'admins' ? states.some(s => s.admin) : true;
    const text = [p.name, p.mc_name, p.username, p.claim_error, ...states.map(s => s.label), attention(p, servers)].join(' ').toLowerCase();
    return ok && text.includes(query.trim().toLowerCase());
  }
  // Four numbers for everyone on this server (not narrowed by the search or filter below): everyone, who can play, who is still waiting to prove their name, and who is an admin.
  function summary(players, servers) {
    const rows = players.map(p => servers.map(s => state(p, s.id)));
    const n = (f) => rows.filter(r => r.some(f)).length;
    return [['Players', players.length], ['Can play', n(s => s.assigned)], ['Waiting', n(s => s.waiting)], ['Admins', n(s => s.admin)]];
  }
  function chip(p, sid) {
    const v = state(p, sid), kind = p.claim_error ? 'bad' : v.waiting ? 'warn' : v.assigned ? 'keep' : '';
    return `<span class="tag ${kind}">${esc(p.claim_error ? 'Name conflict' : v.label)}</span>`;
  }
  function identity(p, sid, account = true) {
    return `<div class="au-identity">${playerFace(p)}<div class="au-person-text">
      ${account ? `<button class="au-name" data-person="${p.id}">${esc(p.name)}</button>` : `<strong>${esc(p.name)}</strong>`}
      <span class="au-minecraft">${p.mc_name ? esc(p.mc_name) : 'Minecraft name not added'}</span>
      <span class="au-seen">${lastSeen(p)}</span></div>${sid ? chip(p, sid) : ''}</div>`;
  }
  function buttons(p, server) {
    const v = state(p, server.id), reasonId = `au-reason-${p.id}-${server.id}`;
    return `<div class="au-control-block"><div class="au-toggles" role="group" aria-label="Permissions for ${esc(p.name)} on ${esc(server.name)}">
      <button class="au-toggle${v.assigned ? ' is-on' : ''}" data-permission="whitelist" data-pid="${p.id}" data-sid="${esc(server.id)}"
        aria-label="Access for ${esc(p.name)} on ${esc(server.name)}" aria-pressed="${v.assigned}" ${p.disabled ? 'disabled' : ''}
        title="Access off removes Admin too and kicks the player if online."><span class="au-switch" aria-hidden="true"></span>Access <b>${v.assigned ? 'On' : 'Off'}</b></button>
      <button class="au-toggle au-admin${v.admin ? ' is-on' : ''}" data-permission="op" data-pid="${p.id}" data-sid="${esc(server.id)}"
        aria-label="Admin for ${esc(p.name)} on ${esc(server.name)}" aria-pressed="${v.admin}" ${v.reason ? `disabled aria-describedby="${esc(reasonId)}"` : ''}>
        ${icon('shield')}Admin <b>${v.admin ? 'On' : 'Off'}</b></button>
      <button class="au-toggle au-manager${v.manager ? ' is-on' : ''}" data-permission="manager" data-pid="${p.id}" data-sid="${esc(server.id)}"
        aria-label="Server manager for ${esc(p.name)} on ${esc(server.name)}" aria-pressed="${v.manager}" ${v.reason ? `disabled aria-describedby="${esc(reasonId)}"` : ''}
        title="Lets them start/stop, back up, manage the whitelist and see stats, health and logs for this server from the player page. They cannot change its settings.">
        ${icon('sliders')}Manager <b>${v.manager ? 'On' : 'Off'}</b></button></div>
      ${v.reason ? `<span class="au-disabled-reason" id="${esc(reasonId)}">Admin and Manager: ${esc(v.reason)}</span>` : '<span class="au-disabled-reason">Admin runs in-game commands. Manager can restart, back up and manage the whitelist from the player page.</span>'}</div>`;
  }
  async function change(p, server, kind, refresh) {
    const v = state(p, server.id), on = !(kind === 'op' ? v.admin : kind === 'manager' ? v.manager : v.assigned);
    if (p.disabled || (kind !== 'whitelist' && v.reason)) return false;
    if (kind === 'manager' && !confirm(on ? `Make ${p.name} a manager of ${server.name}? They can restart it, take backups, manage the whitelist and read its logs from the player page. They cannot change its settings, mods or world.` : `Take away ${p.name}'s manager access on ${server.name}?`)) return false;
    if (kind === 'op' && !confirm(on ? `Give ${p.name} admin powers on ${server.name}? They can run server commands.` : `Remove ${p.name}'s admin powers on ${server.name}?`)) return false;
    await api('POST', `/api/players/${p.id}/access`, {server_id:server.id, kind, on});
    toast(kind === 'manager' ? `Manager ${on ? 'on' : 'off'} for ${p.name}` : kind === 'op' ? `Admin ${on ? 'on' : 'off'} for ${p.name}` : on ? `Access given to ${p.name}` : `Access and Admin removed for ${p.name}`);
    await refresh();
    return true;
  }
  function bindButtons(root, players, servers, refresh) {
    root.querySelectorAll('[data-permission]').forEach(b => b.onclick = async () => {
      const p = players.find(p => p.id === Number(b.dataset.pid)), server = servers.find(s => s.id === b.dataset.sid);
      if (!p || !server) return;
      const group = b.closest('.au-toggles'), label = b.getAttribute('aria-label');
      group.querySelectorAll('button').forEach(x => x.disabled = true);
      try { await change(p, server, b.dataset.permission, refresh); }
      catch(e) { toast(e.message, true); }
      finally {
        if (b.isConnected) group.querySelectorAll('button').forEach(x => x.disabled = p.disabled || (x.dataset.permission !== 'whitelist' && !!state(p, server.id).reason));
        const next = Array.from(root.querySelectorAll('[data-permission]')).find(x => x.getAttribute('aria-label') === label);
        if (next && !next.disabled) next.focus();
        else if ($('[data-au-search]',root)) $('[data-au-search]',root).focus();
      }
    });
  }
  function cell(p, server) {
    const v = state(p, server.id);
    // No aria-label: it would replace the button's text, so a screen reader would never hear the On/Off states.
    return `<button class="au-cell" data-cell="${p.id}:${esc(server.id)}"><span class="sr-only">Change permissions for ${esc(p.name)} on ${esc(server.name)}: </span>
      <span class="au-mini${v.assigned ? ' on' : ''}">Access ${v.assigned ? 'On' : 'Off'}</span>
      <span class="au-mini${v.admin ? ' on' : ''}">Admin ${v.admin ? 'On' : 'Off'}</span>
      <span class="au-mini${v.manager ? ' on' : ''}">Manager ${v.manager ? 'On' : 'Off'}</span>
      ${v.waiting ? '<span class="au-cell-note">Waiting for first join</span>' : ''}</button>`;
  }
  function matrix(players, servers) {
    if (!servers.length) return '<div class="au-empty"><h3>No servers yet</h3><p>Add a server to assign player access. Player accounts stay available below.</p></div>' + players.map(p => `<div class="au-row">${identity(p)} </div>`).join('');
    return `<div class="au-matrix-wrap"><table class="au-matrix"><caption class="sr-only">Player access and Admin permissions by server. Choose a cell to edit.</caption>
      <thead><tr><th scope="col">Player</th>${servers.map(s => `<th scope="col">${esc(s.name)}</th>`).join('')}</tr></thead>
      <tbody>${players.map(p => `<tr data-player-row="${p.id}"><th scope="row">${identity(p)}</th>${servers.map(s => `<td>${cell(p,s)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
      <div class="au-mobile-cards">${players.map(p => `<article class="au-player-card" data-player-row="${p.id}" aria-label="${esc(p.name)}">${identity(p)}
        <div class="au-server-rows">${servers.map(s => `<div class="au-server-row"><strong>${esc(s.name)}</strong>${cell(p,s)}</div>`).join('')}</div></article>`).join('')}</div>`;
  }
  // ---- everyone x every server: pick a person (or a server) on the left, switch things on the right ----
  function mountAll(root, config) {
    const view = views.get('all') || {mode:'person', q:'', pick:{person:null, server:null}, pq:'', pf:'all'};
    views.set('all', view);
    let busy = false;
    const assigned = (p, s) => state(p, s.id).assigned;
    const nServers = (p) => config.servers.filter(s => assigned(p, s)).length;
    const nPeople = (s) => config.players.filter(p => assigned(p, s)).length;
    const plural = (n, w) => `${n} ${n === 1 ? w : w === 'person' ? 'people' : w + 's'}`;
    const sub = (s) => s.pack_source && s.pack_source !== 'none' ? (s.pack_label || 'Modpack') : `${(s.type || '').charAt(0)}${(s.type || '').slice(1).toLowerCase()} ${s.version || ''}`.trim();
    async function refresh() { Object.assign(config, await config.reload()); paint(); }
    async function many(pairs, on, done) {
      if (busy || !pairs.length) return;
      busy = true; root.querySelector('.ax')?.setAttribute('aria-busy', 'true');
      let ok = 0, failed = '';
      for (const [p, s] of pairs) {
        try { await api('POST', `/api/players/${p.id}/access`, {server_id:s.id, kind:'whitelist', on}); ok++; }
        catch (e) { failed = e.message; break; }
      }
      busy = false;
      toast(failed ? `${ok} changed, then stopped: ${failed}` : done(ok), !!failed);
      await refresh();
    }
    function rowControls(p, s) {
      const v = state(p, s.id), key = `${p.id}:${s.id}`;
      const roleOff = !v.assigned || !!v.reason;
      const why = !v.assigned ? '' : v.reason;
      return `<span class="ax-roles">${v.waiting ? '<span class="badge warn" title="They join once with their Minecraft account to prove the name is theirs">Waiting for first join</span>' : ''}
          <button class="toggle-chip" aria-pressed="${v.admin}" data-ax="op" data-key="${esc(key)}" ${roleOff ? 'disabled' : ''} title="${esc(why || 'Can run commands in the game')}">Admin</button>
          <button class="toggle-chip" aria-pressed="${v.manager}" data-ax="manager" data-key="${esc(key)}" ${roleOff ? 'disabled' : ''} title="${esc(why || 'Can restart, back up and manage the whitelist from the player page')}">Manager</button></span>
        <button class="switch" role="switch" aria-checked="${v.assigned}" data-ax="whitelist" data-key="${esc(key)}" ${p.disabled ? 'disabled' : ''}
          aria-label="${esc(p.name)} can join ${esc(s.name)}"><span aria-hidden="true"></span></button>`;
    }
    const segs = (on, total) => [['all', `All ${total}`], ['on', `Can join ${on}`], ['off', `Can't ${total - on}`]]
      .map(([k, t]) => `<button data-ax-pf="${k}" aria-pressed="${view.pf === k}">${t}</button>`).join('');
    function personPane(p) {
      const q = view.pq.trim().toLowerCase();
      const rows = config.servers.filter(s => (view.pf === 'all' || (view.pf === 'on') === assigned(p, s)) && `${s.name} ${sub(s)}`.toLowerCase().includes(q));
      const on = nServers(p), note = attention(p, config.servers);
      const others = config.players.filter(o => o.id !== p.id && nServers(o));
      return `<header class="ax-head"><button class="ghost ax-back" data-ax-back aria-label="Back to the list">${icon('back')}</button>
          ${playerFace(p)}<div class="ax-who"><h2>${esc(p.name)}</h2><p>${p.mc_name ? esc(p.mc_name) : 'No Minecraft name yet'} · ${p.disabled ? 'Account switched off' : `can join ${on} of ${config.servers.length}`}</p></div>
          <button data-ax-account>Account</button></header>
        ${note ? `<p class="inline-note warn">${icon('alert')}<span>${esc(note)}</span></p>` : ''}
        ${p.claim_error ? `<p class="inline-note bad">${icon('alert')}<span>${esc(p.claim_error)}</span></p>` : ''}
        <div class="ax-tools"><label class="field-search">${icon('search')}<span class="sr-only">Find a server</span><input type="search" data-ax-pq placeholder="Find a server" value="${esc(view.pq)}"></label>
          <div class="seg" role="group" aria-label="Show">${segs(on, config.servers.length)}</div></div>
        <div class="ax-bulk"><span>${plural(rows.length, 'server')} shown</span>
          <button class="small" data-ax-all="1" ${p.disabled || !rows.some(s => !assigned(p, s)) ? 'disabled' : ''}>Give all shown</button>
          <button class="small" data-ax-all="0" ${!rows.some(s => assigned(p, s)) ? 'disabled' : ''}>Remove all shown</button>
          ${others.length ? `<select class="small" data-ax-copy aria-label="Give the same servers as another person" ${p.disabled ? 'disabled' : ''}><option value="">Same servers as…</option>${others.map(o => `<option value="${o.id}">${esc(o.name)} (${nServers(o)})</option>`).join('')}</select>` : ''}</div>
        <ul class="ax-rows">${rows.map(s => `<li><div class="ax-name"><b>${esc(s.name)}</b><small>${esc(sub(s))}</small></div>${rowControls(p, s)}</li>`).join('') || '<li class="ax-none">No servers match.</li>'}</ul>`;
    }
    function serverPane(s) {
      const q = view.pq.trim().toLowerCase();
      const rows = config.players.filter(p => (view.pf === 'all' || (view.pf === 'on') === assigned(p, s)) && `${p.name} ${p.mc_name || ''}`.toLowerCase().includes(q));
      const on = nPeople(s);
      return `<header class="ax-head"><button class="ghost ax-back" data-ax-back aria-label="Back to the list">${icon('back')}</button>
          <div class="ax-who"><h2>${esc(s.name)}</h2><p>${esc(sub(s))} · ${plural(on, 'person')} can join</p></div>
          <button data-ax-open>Open server</button></header>
        <div class="ax-tools"><label class="field-search">${icon('search')}<span class="sr-only">Find a person</span><input type="search" data-ax-pq placeholder="Find a person" value="${esc(view.pq)}"></label>
          <div class="seg" role="group" aria-label="Show">${segs(on, config.players.length)}</div></div>
        <div class="ax-bulk"><span>${plural(rows.length, 'person')} shown</span>
          <button class="small" data-ax-all="1" ${!rows.some(p => !p.disabled && !assigned(p, s)) ? 'disabled' : ''}>Give all shown</button>
          <button class="small" data-ax-all="0" ${!rows.some(p => assigned(p, s)) ? 'disabled' : ''}>Remove all shown</button></div>
        <ul class="ax-rows">${rows.map(p => `<li>${playerFace(p)}<div class="ax-name"><b>${esc(p.name)}</b><small>${p.disabled ? 'Account switched off' : p.mc_name ? esc(p.mc_name) : 'No Minecraft name yet'}</small></div>${rowControls(p, s)}</li>`).join('') || '<li class="ax-none">Nobody matches.</li>'}</ul>`;
    }
    function listHtml() {
      const q = view.q.trim().toLowerCase();
      if (view.mode === 'person') {
        const people = config.players.filter(p => `${p.name} ${p.mc_name || ''} ${p.username || ''}`.toLowerCase().includes(q));
        return people.map(p => { const note = attention(p, config.servers);
          return `<li><button class="ax-item" data-ax-pick="${p.id}">${playerFace(p)}
            <span class="ax-name"><b>${esc(p.name)}</b><small>${p.mc_name ? esc(p.mc_name) : 'No Minecraft name'}</small></span>
            ${p.disabled ? '<span class="badge">Off</span>' : note || p.claim_error ? `<span class="badge warn" title="${esc(p.claim_error || note)}">Waiting</span>` : ''}
            <span class="ax-count" title="Servers they can join">${nServers(p)}</span></button></li>`; }).join('') || '<li class="ax-none">Nobody matches.</li>';
      }
      const servers = config.servers.filter(s => `${s.name} ${sub(s)}`.toLowerCase().includes(q));
      return servers.map(s => `<li><button class="ax-item" data-ax-pick="${esc(s.id)}">
        <span class="ax-name"><b>${esc(s.name)}</b><small>${esc(sub(s))}</small></span><span class="ax-count" title="People who can join">${nPeople(s)}</span></button></li>`).join('') || '<li class="ax-none">No servers match.</li>';
    }
    function current() {
      return view.mode === 'person' ? config.players.find(p => p.id === view.pick.person) : config.servers.find(s => s.id === view.pick.server);
    }
    function shown(cur) {
      const q = view.pq.trim().toLowerCase();
      return view.mode === 'person'
        ? config.servers.filter(s => (view.pf === 'all' || (view.pf === 'on') === assigned(cur, s)) && `${s.name} ${sub(s)}`.toLowerCase().includes(q)).map(s => [cur, s])
        : config.players.filter(p => (view.pf === 'all' || (view.pf === 'on') === assigned(p, cur)) && `${p.name} ${p.mc_name || ''}`.toLowerCase().includes(q)).map(p => [p, cur]);
    }
    function drawPane(focusKey) {
      const pane = $('.ax-pane', root), cur = current();
      $('.ax-split', root).classList.toggle('has-pick', !!cur);
      const picked = String(view.mode === 'person' ? view.pick.person : view.pick.server);
      root.querySelectorAll('[data-ax-pick]').forEach(b => b.setAttribute('aria-current', String(picked === b.dataset.axPick)));
      pane.innerHTML = cur ? (view.mode === 'person' ? personPane(cur) : serverPane(cur))
        : `<div class="empty-state">${icon('users')}<h3>${view.mode === 'person' ? 'Pick a person' : 'Pick a server'}</h3><p>${view.mode === 'person' ? 'Then switch on the servers they can join.' : 'Then switch on the people who can join it.'}</p></div>`;
      if (!cur) return;
      const pair = (key) => { const [pid, sid] = key.split(':'); return [config.players.find(p => p.id === Number(pid)), config.servers.find(s => s.id === sid)]; };
      pane.querySelectorAll('[data-ax]').forEach(b => b.onclick = async () => {
        const [p, s] = pair(b.dataset.key); if (!p || !s || busy) return;
        b.disabled = true;
        try { await change(p, s, b.dataset.ax, async () => { Object.assign(config, await config.reload()); }); }
        catch (e) { toast(e.message, true); }
        paintKeep(`[data-ax="${b.dataset.ax}"][data-key="${b.dataset.key}"]`);
      });
      const search = $('[data-ax-pq]', pane);
      search.oninput = () => { view.pq = search.value; drawPane('[data-ax-pq]'); };
      pane.querySelectorAll('[data-ax-pf]').forEach(b => b.onclick = () => { view.pf = b.dataset.axPf; drawPane(`[data-ax-pf="${view.pf}"]`); });
      $('[data-ax-back]', pane).onclick = () => { view.pick[view.mode] = null; drawPane(); };
      if ($('[data-ax-account]', pane)) $('[data-ax-account]', pane).onclick = () => config.openPerson(cur.id);
      if ($('[data-ax-open]', pane)) $('[data-ax-open]', pane).onclick = () => select(cur.id);
      pane.querySelectorAll('[data-ax-all]').forEach(b => b.onclick = () => {
        const on = b.dataset.axAll === '1', pairs = shown(cur).filter(([p, s]) => assigned(p, s) !== on && !(on && p.disabled));
        const what = view.mode === 'person' ? `${cur.name} ${on ? 'access to' : 'from'} ${plural(pairs.length, 'server')}` : `${plural(pairs.length, 'person')} ${on ? 'access to' : 'from'} ${cur.name}`;
        if (!confirm(on ? `Give ${what}?` : `Remove ${what}? Anyone playing there now is kicked, and Admin goes with it.`)) return;
        many(pairs, on, n => `${on ? 'Access given' : 'Access removed'}: ${n}`);
      });
      const copy = $('[data-ax-copy]', pane);
      if (copy) copy.onchange = () => {
        const from = config.players.find(p => p.id === Number(copy.value)); copy.value = '';
        if (!from) return;
        const pairs = config.servers.filter(s => assigned(from, s) && !assigned(cur, s)).map(s => [cur, s]);
        if (!pairs.length) { toast(`${cur.name} already has every server ${from.name} has`); return; }
        if (!confirm(`Give ${cur.name} the ${plural(pairs.length, 'server')} ${from.name} has that they don't? Nothing is removed.`)) return;
        many(pairs, true, n => `Access given: ${n}`);
      };
      if (focusKey) { const f = pane.querySelector(focusKey); if (f) { f.focus(); if (f.type === 'search') f.setSelectionRange(f.value.length, f.value.length); } }
    }
    function drawList() {
      $('.ax-list ul', root).innerHTML = listHtml();
      root.querySelectorAll('[data-ax-pick]').forEach(b => b.onclick = () => {
        view.pick[view.mode] = view.mode === 'person' ? Number(b.dataset.axPick) : b.dataset.axPick; view.pq = ''; view.pf = 'all'; drawPane();
        if (matchMedia('(max-width: 899px)').matches) $('.ax-pane', root).focus();
      });
    }
    function paintKeep(focusKey) { const top = $('.ax-pane', root)?.scrollTop || 0; drawList(); drawPane(focusKey); const pane = $('.ax-pane', root); if (pane) pane.scrollTop = top; }
    function paint() {
      const waiting = config.players.filter(p => attention(p, config.servers)).length;
      root.innerHTML = `<section class="ax"><div class="ax-bar"><div class="seg" role="group" aria-label="Arrange by">
          <button data-ax-mode="person" aria-pressed="${view.mode === 'person'}">By person</button><button data-ax-mode="server" aria-pressed="${view.mode === 'server'}">By server</button></div>
          <p class="ax-sum">${plural(config.players.length, 'person')} · ${plural(config.servers.length, 'server')}${waiting ? ` · <b>${waiting} waiting for a first join</b>` : ''}</p></div>
        <div class="ax-split"><div class="ax-list"><label class="field-search">${icon('search')}<span class="sr-only">Search</span><input type="search" data-ax-q placeholder="${view.mode === 'person' ? 'Find a person' : 'Find a server'}" value="${esc(view.q)}"></label><ul></ul></div>
        <div class="ax-pane" tabindex="-1"></div></div></section>`;
      root.querySelectorAll('[data-ax-mode]').forEach(b => b.onclick = () => { view.mode = b.dataset.axMode; view.q = ''; view.pq = ''; view.pf = 'all'; paint(); });
      $('[data-ax-q]', root).oninput = (e) => { view.q = e.target.value; drawList(); };
      if (view.mode === 'person' && !config.players.length) {
        $('.ax-split', root).outerHTML = `<div class="empty-state">${icon('users')}<h3>No people yet</h3><p>Add someone, then choose the servers they can join.</p><button class="primary" data-ax-add>Add a person</button></div>`;
        $('[data-ax-add]', root).onclick = () => config.addPerson(); return;
      }
      if (!current() && matchMedia('(min-width: 900px)').matches) {       // on a wide screen there is always something on the right
        if (view.mode === 'person' && config.players[0]) view.pick.person = config.players[0].id;
        if (view.mode === 'server' && config.servers[0]) view.pick.server = config.servers[0].id;
      }
      drawList(); drawPane();
    }
    paint();
    return {refresh};
  }
  // ---- one server: who is allowed here, with ticks that save straight away ----
  function mount(root, config) {
    if (!config.sid) return mountAll(root, config);
    const sid = config.sid, view = views.get('srv:' + sid) || {q: '', aq: '', adding: false};
    views.set('srv:' + sid, view);
    const server = () => config.servers.find((x) => x.id === sid) || {id: sid, name: sid};
    let busy = false;
    async function refresh() { Object.assign(config, await config.reload()); paint(); }
    const allowed = () => config.players.filter((p) => state(p, sid).assigned);
    const find = (p, q) => `${p.name} ${p.mc_name || ''}`.toLowerCase().includes(q.trim().toLowerCase());
    const online = (p) => (p.online_on || []).includes(sid);
    function lastOn(p) {
      if (online(p)) return ['on now', 'ok'];
      const t = p.mc_name && (config.last_on || {})[p.mc_name.toLowerCase()];
      if (!t) return ['not yet', 'muted'];
      const a = ago(new Date(t * 1000).toISOString());
      return [a === 'just now' ? a : `${a} ago`, 'muted'];
    }
    function tick(p, kind, on, label, off, tip) {
      return `<label class="ax-check"><input type="checkbox" data-sp="${kind}" data-pid="${p.id}" ${on ? 'checked' : ''} ${off ? 'disabled' : ''} aria-label="${label} for ${esc(p.name)}" title="${esc(tip)}"></label>`;
    }
    function row(p) {
      const v = state(p, sid), [when, cls] = lastOn(p), note = attention(p, [server()]);
      const roleOff = p.disabled || !!v.reason;
      return `<tr data-player-row="${p.id}"><td class="ax-t-who"><div class="au-identity">${playerFace(p)}<div class="au-person-text">
          <button class="au-name" data-person="${p.id}">${esc(p.name)}</button><span class="au-minecraft">${p.mc_name ? esc(p.mc_name) : 'Minecraft name not added'}</span></div></div>
          ${p.disabled ? '<span class="badge">Account off</span>' : ''}
          ${p.claim_error ? `<p class="au-row-note error">${esc(p.claim_error)}</p>` : note ? `<p class="au-row-note"><span>${esc(note)}</span> <button class="ghost small" data-reopen="${p.id}">Reopen claim</button></p>` : ''}</td>
        <td class="ax-t-last ${cls}" data-label="Last on">${esc(when)}</td>
        <td data-label="Allowed">${tick(p, 'whitelist', v.assigned, 'Allowed on this server', p.disabled, 'Untick to take their access away. Admin goes with it, and they are kicked if on.')}</td>
        <td data-label="Admin">${tick(p, 'op', v.admin, 'Admin', roleOff, v.reason || 'Can run commands in the game')}</td>
        <td data-label="Manager">${tick(p, 'manager', v.manager, 'Manager', roleOff, v.reason || 'Can restart, back up and manage the whitelist from the player page')}</td>
        <td class="r">${online(p) && p.mc_name ? `<button class="small" data-kick="${p.id}">Kick</button>` : ''}</td></tr>`;
    }
    function addList() {
      const q = view.aq, free = config.players.filter((p) => !state(p, sid).assigned && !p.disabled && find(p, q));
      return free.slice(0, 30).map((p) => `<li><button class="ax-item" data-allow="${p.id}">${playerFace(p)}<span class="ax-name"><b>${esc(p.name)}</b><small>${p.mc_name ? esc(p.mc_name) : 'No Minecraft name yet'}</small></span><span class="ax-count">Allow</span></button></li>`).join('')
        + (free.length > 30 ? `<li class="ax-none">${free.length - 30} more - type to narrow the list.</li>` : '') || '<li class="ax-none">Nobody left to allow.</li>';
    }
    function drawAdd() {
      const ul = $('[data-sp-add] ul', root); if (!ul) return;
      ul.innerHTML = addList();
      ul.querySelectorAll('[data-allow]').forEach((b) => b.onclick = async () => {
        const p = config.players.find((x) => x.id === Number(b.dataset.allow)); if (!p || busy) return;
        busy = true;
        try { await change(p, server(), 'whitelist', refresh); } catch (e) { toast(e.message, true); } finally { busy = false; }
      });
    }
    function drawRows() {
      const all = allowed(), shown = all.filter((p) => find(p, view.q));
      $('[data-sp-count]', root).textContent = all.length ? `${shown.length} of ${all.length} allowed` : '';
      $('[data-sp-body]', root).innerHTML = shown.length ? shown.map(row).join('')
        : `<tr><td colspan="6" class="ax-none">${all.length ? 'Nobody matches.' : 'Nobody is allowed here yet. Use Allow someone.'}</td></tr>`;
      const body = $('[data-sp-body]', root);
      body.querySelectorAll('[data-person]').forEach((b) => b.onclick = () => config.openPerson(Number(b.dataset.person)));
      body.querySelectorAll('[data-sp]').forEach((b) => b.onchange = async () => {
        const p = config.players.find((x) => x.id === Number(b.dataset.pid)); if (!p || busy) return;
        busy = true; body.querySelectorAll('input').forEach((x) => x.disabled = true);
        let ok = false;
        try { ok = await change(p, server(), b.dataset.sp, refresh); } catch (e) { toast(e.message, true); } finally { busy = false; }
        if (!ok) drawRows();                                   // declined or refused: put the tick back
      });
      body.querySelectorAll('[data-kick]').forEach((b) => b.onclick = async () => {
        const p = config.players.find((x) => x.id === Number(b.dataset.kick)); if (!p || busy) return;
        if (!confirm(`Kick ${p.name} from ${server().name}? They can rejoin straight away.`)) return;
        b.disabled = true;
        try { await api('POST', `/api/servers/${sid}/console`, {command: `kick ${p.mc_name}`}); toast(`${p.name} kicked`); await refresh(); } catch (e) { b.disabled = false; toast(e.message, true); }
      });
      body.querySelectorAll('[data-reopen]').forEach((b) => b.onclick = async () => {
        b.disabled = true;
        try { await api('POST', `/api/players/${b.dataset.reopen}/claim`); await refresh(); } catch (e) { b.disabled = false; toast(e.message, true); }
      });
    }
    function paint() {
      const all = allowed(), waiting = all.filter((p) => state(p, sid).waiting).length;
      root.innerHTML = `<section class="au-workspace ax-srv"><div class="ax-srv-head"><div><h2>Allowed on ${esc(server().name)}</h2>
          <p class="muted">${all.length} of ${config.players.length} ${config.players.length === 1 ? 'person' : 'people'} can join${waiting ? ` · <b class="ax-warn">${waiting} waiting for a first join</b>` : ''}</p></div>
          <div class="ax-srv-acts"><button class="primary" data-sp-toggle aria-expanded="${view.adding}">${icon('plus')}Allow someone</button>
          <details class="au-more"><summary aria-label="More access actions">${icon('sliders')}More</summary><div><button data-bulk="true">Give access to all</button><button class="danger" data-bulk="false">Remove all</button></div></details></div></div>
        ${config.online_mode === false ? '<p class="callout">Online mode is off. Name proof and automatic whitelisting are refused on this server.</p>' : ''}
        <div class="ax-add" data-sp-add ${view.adding ? '' : 'hidden'}><label class="field-search">${icon('search')}<span class="sr-only">Find someone to allow</span><input type="search" data-sp-aq placeholder="Find a person to allow" value="${esc(view.aq)}"></label><ul class="ax-add-list"></ul></div>
        <div class="ax-tools"><label class="field-search">${icon('search')}<span class="sr-only">Find an allowed person</span><input type="search" data-sp-q placeholder="Find a person here" value="${esc(view.q)}"></label><span class="muted" data-sp-count aria-live="polite"></span></div>
        <div class="ax-table-wrap"><table class="ax-table"><thead><tr><th>Player</th><th>Last on</th><th>Allowed</th><th>Admin</th><th>Manager</th><th></th></tr></thead><tbody data-sp-body></tbody></table></div>
        <p class="ax-cap">Ticks save straight away. Who can see this server at all is set on the People page. A saved Minecraft name is not proof: an assigned player proves it by joining an online-mode server.</p>
        <details class="au-advanced"><summary>Name claim settings</summary><label>Claim lifetime for new or reopened claims (days)<input data-claim-days type="number" min="1" max="365" value="${config.claim_days || 14}"></label><button data-claim-save>Save lifetime</button></details></section>`;
      $('[data-sp-toggle]', root).onclick = () => { view.adding = !view.adding; $('[data-sp-add]', root).hidden = !view.adding; $('[data-sp-toggle]', root).setAttribute('aria-expanded', String(view.adding)); if (view.adding) { drawAdd(); $('[data-sp-aq]', root).focus(); } };
      $('[data-sp-aq]', root).oninput = (e) => { view.aq = e.target.value; drawAdd(); };
      $('[data-sp-q]', root).oninput = (e) => { view.q = e.target.value; drawRows(); };
      root.querySelectorAll('[data-bulk]').forEach((b) => b.onclick = async () => {
        if (busy || !confirm(b.dataset.bulk === 'true' ? 'Give every enabled player access to this server? Unproven names will wait for first join.' : 'Remove all assigned access and Admin on this server? Players online will be kicked.')) return;
        busy = true; b.disabled = true;
        try { await api('POST', `/api/servers/${sid}/access/all`, {on: b.dataset.bulk === 'true'}); await refresh(); } catch (e) { b.disabled = false; toast(e.message, true); } finally { busy = false; }
      });
      if ($('[data-claim-save]', root)) $('[data-claim-save]', root).onclick = async () => { try { await api('PUT', '/api/access/claims', {days: Number($('[data-claim-days]', root).value)}); toast('Claim lifetime saved'); } catch (e) { toast(e.message, true); } };
      drawRows(); if (view.adding) drawAdd();
    }
    paint();
    return {refresh};
  }
  // Open People > By person on this person the next time that screen is drawn.
  function focusPerson(id) {
    const view = views.get('all') || {mode:'person', q:'', pick:{person:null, server:null}, pq:'', pf:'all'};
    view.mode = 'person'; view.q = ''; view.pq = ''; view.pf = 'all'; view.pick.person = Number(id);
    views.set('all', view);
  }
  return {mount,state,matches,attention,buttons,bindButtons,change,matrix,summary,focusPerson};
})();
