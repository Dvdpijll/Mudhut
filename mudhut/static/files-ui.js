"use strict";
// Files tab: browse a server's folder and edit text files safely. You always see a diff before saving,
// the old version is kept (server side), and a save is refused if the file changed since it was opened.
const FilesUI = (() => {
  const fmtDay = (t) => new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const diffHTML = (d) => esc(d).split("\n").map((l) =>
    l.startsWith("+") && !l.startsWith("+++") ? `<span class="d-add">${l}</span>`
      : l.startsWith("-") && !l.startsWith("---") ? `<span class="d-del">${l}</span>`
        : l.startsWith("@@") ? `<span class="d-hunk">${l}</span>` : l).join("\n");

  async function list(box, sid, path) {
    box.innerHTML = `<p class="muted">Loading…</p>`;
    let r;
    try { r = await api("GET", `/api/servers/${sid}/files?path=${encodeURIComponent(path)}`); }
    catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const parts = r.path ? r.path.split("/") : [];
    const crumbs = [`<a href="#" data-go="">${icon("folder")} server folder</a>`].concat(parts.map((p, i) =>
      `<a href="#" data-go="${esc(parts.slice(0, i + 1).join("/"))}">${esc(p)}</a>`)).join(" / ");
    const join = (n) => (r.path ? r.path + "/" : "") + n;
    const fileUrl = (n) => `/api/servers/${encodeURIComponent(sid)}/file/download?path=${encodeURIComponent(join(n))}`;
    const zipUrl = (rel) => `/api/servers/${encodeURIComponent(sid)}/files/download?path=${encodeURIComponent(rel)}`;
    box.innerHTML = `<div class="card files">
      <div class="files-top"><p class="small files-crumbs">${crumbs}</p>
        <a class="btnlink small" href="${zipUrl(r.path)}" download title="Everything in this folder as one .zip">${icon("download")}Download ${r.path ? "this folder" : "everything"} (.zip)</a></div>
      <p class="muted small">Click a text file to edit it; any file can be downloaded. Changes to the server's settings are better made on the Settings tab. Mudhut writes some of these files itself.
        For a copy of a world you can restore, use the Backups tab: a running server keeps writing to it.</p>
      <ul class="file-list">${r.entries.length ? r.entries.map((e) => `<li>
        ${e.dir ? `<a href="#" data-dir="${esc(e.name)}">${icon("folder")} <b>${esc(e.name)}</b></a>`
          : e.editable ? `<a href="#" data-file="${esc(e.name)}">${icon("file")} ${esc(e.name)}</a>`
            : `<span class="muted" title="Not a text file, or too big to edit here">${icon("file")} ${esc(e.name)}</span>`}
        <span class="muted small">${e.dir ? "" : esc(fmtBytes(e.size)) + " · "}${esc(fmtDay(e.mtime))}</span>
        <a class="file-dl" href="${e.dir ? zipUrl(join(e.name)) : fileUrl(e.name)}" download title="Download ${esc(e.name)}${e.dir ? " as a .zip" : ""}"
          aria-label="Download ${esc(e.name)}">${icon("download")}</a></li>`).join("") : `<li class="muted">Empty folder</li>`}</ul></div>`;
    box.querySelectorAll("[data-go]").forEach((a) => (a.onclick = (ev) => { ev.preventDefault(); list(box, sid, a.dataset.go); }));
    box.querySelectorAll("[data-dir]").forEach((a) => (a.onclick = (ev) => { ev.preventDefault(); list(box, sid, join(a.dataset.dir)); }));
    box.querySelectorAll("[data-file]").forEach((a) => (a.onclick = (ev) => { ev.preventDefault(); edit(box, sid, join(a.dataset.file)); }));
  }

  async function edit(box, sid, path) {
    box.innerHTML = `<p class="muted">Loading…</p>`;
    let f;
    try { f = await api("GET", `/api/servers/${sid}/file?path=${encodeURIComponent(path)}`); }
    catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p><button type="button" class="small" id="f-back">Back</button>`;
      $("#f-back").onclick = () => list(box, sid, path.split("/").slice(0, -1).join("/")); return; }
    const dir = path.split("/").slice(0, -1).join("/");
    let saved = f.text, etag = f.etag, history = f.history;
    box.innerHTML = `<div class="card files">
      <div class="files-top"><p class="small files-crumbs"><a href="#" id="f-back">${icon("folder")} ${esc(dir || "server folder")}</a> / <b>${esc(path.split("/").pop())}</b></p>
        <a class="btnlink small" download href="/api/servers/${encodeURIComponent(sid)}/file/download?path=${encodeURIComponent(path)}">${icon("download")}Download</a></div>
      ${f.warnings.map((w) => `<div class="callout warn"><p class="small" style="margin:0">${esc(w)}</p></div>`).join("")}
      <textarea id="f-text" class="file-text" spellcheck="false" wrap="off" aria-label="File contents"></textarea>
      <div id="f-review" hidden></div>
      <p class="error" id="f-error"></p>
      <div class="dialog-actions files-actions">
        <select id="f-hist" aria-label="Earlier versions" ${history.length ? "" : "hidden"}></select>
        <button type="button" id="f-cancel">Close</button>
        <button type="button" class="primary" id="f-review-btn">Review changes</button></div></div>`;
    const ta = $("#f-text"), err = $("#f-error"), review = $("#f-review");
    ta.value = f.text;
    const dirty = () => ta.value !== saved;
    // Save writes exactly the text the diff was made from. Typing after Review closes the review, so what you
    // saw is always what gets saved.
    const closeReview = () => { if (!review.hidden) { review.hidden = true; review.innerHTML = ""; } };
    ta.addEventListener("input", closeReview);
    const put = async (text) => {
      const r = await api("PUT", `/api/servers/${sid}/file`, { path, text, etag });
      saved = text; etag = r.etag; history = r.history; fillHistory();
      return r;
    };
    const conflict = (e) => {
      err.innerHTML = `${esc(e.message)} ${/changed since/.test(e.message) ? `<button type="button" class="small" id="f-reload">Reload the file</button>` : ""}`;
      const rl = $("#f-reload"); if (rl) rl.onclick = () => { S.unsaved = null; edit(box, sid, path); };
    };
    // Switching tab or server with edits here asks Save / Discard / Stay (the guard in app.js). Its Save also checks
    // the file is still the version you opened, and that JSON is still JSON; any problem keeps you here.
    const mine = { count: () => (box.isConnected && dirty() ? 1 : 0), where: path,
      save: async () => { err.textContent = ""; try { await put(ta.value); return true; } catch (e) { conflict(e); return false; } } };
    S.unsaved = mine;
    const release = () => { if (S.unsaved === mine) S.unsaved = null; };
    const fillHistory = () => {
      const h = $("#f-hist");
      h.hidden = !history.length;
      h.innerHTML = `<option value="">Earlier versions (${history.length})…</option>` +
        history.map((x) => `<option value="${esc(x.id)}">${esc(fmtDay(x.saved_at))}</option>`).join("");
    };
    fillHistory();
    const leave = () => { if (dirty() && !confirm("Throw away your unsaved changes?")) return; release(); list(box, sid, dir); };
    $("#f-back").onclick = (ev) => { ev.preventDefault(); leave(); };
    $("#f-cancel").onclick = leave;
    $("#f-hist").onchange = async (ev) => {
      if (!ev.target.value) return;
      try {
        const v = await api("GET", `/api/servers/${sid}/file/version?path=${encodeURIComponent(path)}&version=${encodeURIComponent(ev.target.value)}`);
        ta.value = v.text; closeReview(); err.textContent = "";
        toast("Loaded that version - review it, then save to bring it back");
      } catch (e) { err.textContent = e.message; }
      ev.target.value = "";
    };
    $("#f-review-btn").onclick = async () => {
      err.textContent = "";
      const reviewed = ta.value;            // the exact text this diff is of; Save sends this, not the box
      try {
        const d = await api("POST", `/api/servers/${sid}/file/diff`, { path, text: reviewed, etag });
        if (ta.value !== reviewed) return;  // typed again while the diff was on its way: review again
        if (!d.changed) { closeReview(); err.textContent = "No changes to save."; return; }
        review.hidden = false;
        review.innerHTML = `<h4>Your changes</h4><pre class="log file-diff">${diffHTML(d.diff)}</pre>
          ${d.note ? `<p class="callout small">${esc(d.note)}</p>` : ""}
          ${d.problem ? `<p class="error">${esc(d.problem)} It can't be saved like this.</p>` : ""}
          <div class="dialog-actions"><button type="button" id="f-keep">Keep editing</button>
            <button type="button" class="primary" id="f-save" ${d.problem ? "disabled" : ""}>Save</button></div>`;
        $("#f-keep").onclick = closeReview;
        $("#f-save").onclick = async () => {
          if (ta.value !== reviewed) { closeReview(); err.textContent = "The text changed after you reviewed it. Review it again."; return; }
          $("#f-save").disabled = true;
          try {
            await put(reviewed);
            closeReview();
            toast("Saved - the old version is kept under Earlier versions. Most files are read again when the server restarts.");
          } catch (e) {
            conflict(e);
            if ($("#f-save")) $("#f-save").disabled = false;
          }
        };
      } catch (e) { conflict(e); }
    };
  }

  return { open: (box, sid) => list(box, sid, "") };
})();
