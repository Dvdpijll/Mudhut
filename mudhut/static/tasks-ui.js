"use strict";
// Schedule tab: timed restarts (with a warning to players), messages, commands and backups.
const TasksUI = (() => {
  const KINDS = [
    ["restart", "Restart the server", "run"],
    ["stop", "Stop the server", "run"],
    ["start", "Start the server", "run"],
    ["message", "Send a message to players", "run"],
    ["command", "Run a console command", "run"],
    ["backup", "Back up the world", "backups_create"],
  ];
  const KIND_LABEL = Object.fromEntries(KINDS.map(([k, l]) => [k, l]));
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const PRESETS = { all: 127, weekdays: 31, weekends: 96 };
  const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

  async function open(box, sid) {
    box.innerHTML = `<p class="muted">Loading…</p>`;
    let data;
    try { data = await api("GET", `/api/servers/${sid}/tasks`); }
    catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    draw(box, sid, data);
  }

  function draw(box, sid, data) {
    box.innerHTML = `<div class="card tasks">
      <div class="tasks-head"><h3>${icon("clock")} Timed tasks</h3>
        <button type="button" class="primary small" id="task-add">${icon("plus")}Add a task</button></div>
      <p class="muted small">Times are in <b>${esc(data.timezone)}</b> (change it under Mudhut settings). If Mudhut is down at the time, a task that's
        more than ten minutes late is skipped, not run later.</p>
      <ul class="task-list">${data.tasks.length ? data.tasks.map((t) => row(t)).join("")
        : `<li class="muted">Nothing scheduled yet. A common one: restart every night at 04:00, with a warning 10, 5 and 1 minutes before.</li>`}</ul>
      <div id="task-form-box"></div></div>`;
    const reload = () => open(box, sid);
    $("#task-add").onclick = () => form(box, sid, data, null, reload);
    box.querySelectorAll("[data-run]").forEach((b) => (b.onclick = async () => {
      const t = data.tasks.find((x) => x.id === Number(b.dataset.run));
      if (!confirm(`Run "${t.name}" right now?`)) return;
      b.disabled = true;
      try { const r = await api("POST", `/api/servers/${sid}/tasks/${t.id}/run`); toast(`${t.name}: ${r.result}`); reload(); }
      catch (e) { toast(e.message, true); b.disabled = false; }
    }));
    box.querySelectorAll("[data-toggle]").forEach((b) => (b.onclick = async () => {
      const t = data.tasks.find((x) => x.id === Number(b.dataset.toggle));
      try { await api("PUT", `/api/servers/${sid}/tasks/${t.id}`, { ...t, enabled: !t.enabled }); reload(); }
      catch (e) { toast(e.message, true); }
    }));
    box.querySelectorAll("[data-edit]").forEach((b) => (b.onclick = () => form(box, sid, data, data.tasks.find((x) => x.id === Number(b.dataset.edit)), reload)));
    box.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
      const t = data.tasks.find((x) => x.id === Number(b.dataset.del));
      if (!confirm(`Delete "${t.name}"?`)) return;
      try { await api("DELETE", `/api/servers/${sid}/tasks/${t.id}`); reload(); } catch (e) { toast(e.message, true); }
    }));
  }

  function row(t) {
    const warn = t.warn.length ? ` · warns ${t.warn.join(", ")} min before` : "";
    const detail = t.arg ? ` <code>${esc(t.arg)}</code>` : "";
    const next = t.enabled ? `Next: ${esc(when(t.next_run))}` : `<span class="tag">Paused</span>`;
    const last = t.last_run ? `Last: ${esc(when(t.last_run))} - ${esc(t.last_result)}` : "Hasn't run yet";
    return `<li class="${t.enabled ? "" : "paused"}">
      <div class="task-main"><b>${esc(t.name)}</b>
        <span class="muted small">${esc(KIND_LABEL[t.kind] || t.kind)}${detail} · ${esc(t.when)}${esc(warn)}</span>
        <span class="muted small">${next} · ${last}</span></div>
      <div class="task-btns">
        <button type="button" class="small ghost" data-run="${t.id}">Run now</button>
        <button type="button" class="small ghost" data-toggle="${t.id}">${t.enabled ? "Pause" : "Resume"}</button>
        <button type="button" class="small ghost" data-edit="${t.id}">Edit</button>
        <button type="button" class="small ghost danger" data-del="${t.id}" aria-label="Delete ${esc(t.name)}">${icon("trash")}</button></div></li>`;
  }

  function form(box, sid, data, t, done) {
    const cur = t || { name: "", kind: "restart", arg: "", days: 127, at: "04:00", warn: [10, 5, 1], enabled: true };
    const kinds = KINDS.filter(([k, , perm]) => can(perm) || k === cur.kind);       // a moderator only sees what they may schedule
    const holder = $("#task-form-box");
    holder.innerHTML = `<form class="task-form" id="task-form"><h4>${t ? "Edit task" : "New task"}</h4>
      <label>Name <input name="name" required maxlength="60" value="${esc(cur.name)}" placeholder="Nightly restart"></label>
      <label>What should happen <select name="kind">${kinds.map(([k, l]) => `<option value="${k}" ${k === cur.kind ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label data-text><span data-text-label></span>
        <input name="arg" maxlength="256" value="${esc(cur.arg)}"></label>
      <fieldset class="days"><legend>Days</legend>
        <div class="day-row">${DAYS.map((d, i) => `<label class="check"><input type="checkbox" data-day="${i}" ${cur.days & (1 << i) ? "checked" : ""}><span>${d}</span></label>`).join("")}</div>
        <div class="day-presets"><button type="button" class="small ghost" data-days="all">Every day</button>
          <button type="button" class="small ghost" data-days="weekdays">Weekdays</button>
          <button type="button" class="small ghost" data-days="weekends">Weekends</button></div></fieldset>
      <label>At <input name="at" type="time" required value="${esc(cur.at)}"><small>${esc(data.timezone)} time</small></label>
      <fieldset data-warn><legend>Warn players first</legend>
        <div class="day-row">${data.warn_choices.map((m) => `<label class="check"><input type="checkbox" data-warnmin="${m}" ${cur.warn.includes(m) ? "checked" : ""}><span>${m} min</span></label>`).join("")}</div>
        <small class="muted">Sends "Server restarting in N minutes" in chat. Players see it only if the server is running.</small></fieldset>
      <label class="check"><input type="checkbox" name="enabled" ${cur.enabled ? "checked" : ""}><span>Switched on</span></label>
      <p class="error" data-error></p>
      <div class="dialog-actions"><button type="button" id="task-cancel">Cancel</button><button class="primary" type="submit">${t ? "Save" : "Add task"}</button></div></form>`;
    const f = $("#task-form");
    const sync = () => {
      const k = f.elements.kind.value;
      const text = $("[data-text]", f);
      text.hidden = !(k === "message" || k === "command");
      $("[data-text-label]", f).textContent = k === "message" ? "Message (sent as /say)" : "Command (without the slash)";
      $("[data-warn]", f).hidden = !(k === "restart" || k === "stop");
      f.elements.arg.required = !text.hidden;
    };
    f.elements.kind.onchange = sync;
    sync();
    f.querySelectorAll("[data-days]").forEach((b) => (b.onclick = () => {
      const mask = PRESETS[b.dataset.days];
      f.querySelectorAll("[data-day]").forEach((i) => (i.checked = !!(mask & (1 << Number(i.dataset.day)))));
    }));
    $("#task-cancel").onclick = () => (holder.innerHTML = "");
    f.onsubmit = async (e) => {
      e.preventDefault();
      const k = f.elements.kind.value;
      const days = [...f.querySelectorAll("[data-day]:checked")].reduce((m, i) => m | (1 << Number(i.dataset.day)), 0);
      const body = { name: f.elements.name.value, kind: k, arg: f.elements.arg.value, days, at: f.elements.at.value,
                     warn: k === "restart" || k === "stop" ? [...f.querySelectorAll("[data-warnmin]:checked")].map((i) => Number(i.dataset.warnmin)) : [],
                     enabled: f.elements.enabled.checked };
      try {
        await api(t ? "PUT" : "POST", `/api/servers/${sid}/tasks${t ? "/" + t.id : ""}`, body);
        toast(t ? "Task saved" : "Task added");
        done();
      } catch (ex) { $("[data-error]", f).textContent = ex.message; }
    };
    f.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return { open };
})();
