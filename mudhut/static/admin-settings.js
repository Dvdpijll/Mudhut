/* Admin server Settings: the sections, and the draft (what has been edited but not saved yet).
   Drafts hold the form's raw values and are only turned into real values when saved, so a half-typed
   number or an unfinished KEY=value line never throws while someone is typing. */

// [key, name, one line, how it saves]: "draft" collects in the bar, "instant" saves as you use it, "view" never saves.
const SERVER_SECTIONS = [
  ["server", "Server", "Name, message of the day and address", "draft"],
  ["version", "Version", "Server type, game version and Java", "draft"],
  ["resources", "Memory and sleep", "Memory, start-up wait, sleep when empty", "draft"],
  ["gameplay", "Gameplay", "Game mode, difficulty, players and distances", "draft"],
  ["rules", "Game rules", "Rules that change the running world", "instant"],
  ["access", "Access", "Whitelist and online mode", "draft"],
  ["playerpage", "Player page", "What players see about this server", "draft"],
  ["picture", "Picture", "The picture on the player page", "instant"],
  ["backups", "Backups", "How often, and how many to keep", "draft"],
  ["schedule", "Schedule", "Restarts and other timed tasks", "instant"],
  ["safety", "Crash guard", "Stop a server that keeps crashing", "instant"],
  ["compose", "Docker compose", "The generated Docker file, read-only", "view"],
  ["advanced", "Advanced", "Apply waits and extra environment", "draft"],
  ["remove", "Remove server", "Take this server out of Mudhut", "instant"],
];

// Which FIELDS group (by title) each draft section shows.
const SECTION_FIELDS = {
  server: "Server", version: "Version", resources: "Resources", gameplay: "Gameplay",
  access: "Access", playerpage: "Player page", backups: "Backups", advanced: "Advanced",
};

// What a person may open. `can(perm)` is the same check the rest of the page uses; admins pass isMod = false.
function sectionsFor(can, isMod) {
  return SERVER_SECTIONS.filter(([key]) => {
    const perm = SECTION_PERM[key];
    if (!isMod) return true;
    return perm !== null && can(perm);
  });
}

const Drafts = (() => {
  const all = new Map();      // server id -> Map(field key -> raw value)
  const of = (sid) => all.get(sid);
  return {
    // Record an edit. Back to the saved value means no edit, so it leaves the draft.
    edit(sid, key, raw, savedRaw) {
      let d = of(sid);
      if (raw === savedRaw) { if (d) { d.delete(key); if (!d.size) all.delete(sid); } return; }
      if (!d) all.set(sid, (d = new Map()));
      d.set(key, raw);
    },
    count: (sid) => (of(sid) ? of(sid).size : 0),
    keys: (sid) => (of(sid) ? [...of(sid).keys()] : []),
    raw: (sid, key) => (of(sid) ? of(sid).get(key) : undefined),
    clear(sid) { all.delete(sid); },
    clearAll() { all.clear(); },
  };
})();

// A form value to the real value. Throws today's message on a bad environment line.
function coerceField(f, raw) {
  if (f.type === "bool") return !!raw;
  if (f.type === "number") return raw === "" || raw == null ? null : Number(raw);
  if (f.type === "csv") return String(raw).split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
  if (f.type === "env") {
    const env = {};
    for (const line of String(raw).split("\n")) {
      const t = line.trim();
      if (!t) continue;
      const i = t.indexOf("=");
      if (i < 1) throw new Error(`Extra environment: "${t}" needs KEY=value`);
      env[t.slice(0, i).trim()] = t.slice(i + 1).trim();
    }
    return env;
  }
  return raw;
}

// A saved value as the form shows it.
function rawOfField(f, value) {
  if (f.type === "bool") return !!value;
  if (f.type === "csv") return (value || []).join(", ");
  if (f.type === "env") return Object.entries(value || {}).map(([k, v]) => `${k}=${v}`).join("\n");
  return value == null ? "" : String(value);
}

// The settings to send on Save: the latest saved settings, with only the edited fields replaced.
function draftBody(saved, sid, fields, blockedKeys) {
  const out = { ...saved };
  for (const f of fields) {
    const raw = Drafts.raw(sid, f.key);
    if (raw === undefined || blockedKeys.includes(f.key)) continue;
    out[f.key] = coerceField(f, raw);
  }
  return out;
}
