"""The CUSTOM server type (a server pack with its own launcher, e.g. GregTech New Horizons on 1.7.10)
and the old-Minecraft wording that Mudhut used to assume was modern."""
import tarfile

import pytest
import yaml
from pydantic import ValidationError

from conftest import wait_job
from mudhut import backups, compose, composeimport, custom_server, health, importer, rcon, startup
from mudhut.models import ServerSettings


def settings(**kw):
    base = dict(name="GTNH", subdomain="gtnh", data_path="/srv/gtnh", type="CUSTOM", version="1.7.10", java="21",
                custom_jar="lwjgl3ify-forgePatches.jar", memory_gb=6)
    base.update(kw)
    return ServerSettings(**base)


def render(s, **kw):
    return compose.render("gtnh", s, rcon_password="pw", network="mudhut", domain="mc.example.com", eula=True, **kw)


# ---- rcon: `list` in every era --------------------------------------------------------
@pytest.mark.parametrize("text,online,limit,names", [
    ("There are 2 of a max of 20 players online: Steve, Alex", 2, 20, ["Steve", "Alex"]),     # 1.13+
    ("There are 0 of a max of 20 players online: ", 0, 20, []),
    ("There are 1 of a max 20 players online: Steve", 1, 20, ["Steve"]),                      # 1.14-1.16
    ("There are 0/20 players online:", 0, 20, []),                                            # 1.7-1.12
    ("There are 2/20 players online:\nSteve, Alex", 2, 20, ["Steve", "Alex"]),
    ("There are 1/20 players online:\r\nSteve\r\n", 1, 20, ["Steve"]),
    ("§6There are §c1/20§r players online:\nSteve".replace("§6", "").replace("§c", "").replace("§r", ""), 1, 20, ["Steve"]),
])
def test_parse_list_every_wording(text, online, limit, names):
    assert rcon.parse_list(text) == {"online": online, "max": limit, "players": names}


def test_parse_list_ignores_trailing_console_text():
    got = rcon.parse_list("There are 1/20 players online:\nSteve\n[Forge] some other line, with a comma")
    assert got["players"] == ["Steve"]
    assert rcon.parse_list("There are 1 of a max of 20 players online: Steve\nstray")["players"] == ["Steve"]


def test_parse_list_unknown_text_is_not_zero():
    assert rcon.parse_list("Unknown command") == {"online": None, "max": None, "players": []}
    assert rcon.parse_list("") == {"online": None, "max": None, "players": []}


def test_save_replies_old_and_new():
    assert rcon.saving_disabled("Automatic saving is now disabled") and rcon.saving_disabled("Turned off world auto-saving")
    assert rcon.saving_disabled("Automatic saving is already turned off")
    assert rcon.saving_enabled("Automatic saving is now enabled") and rcon.saving_enabled("Turned on world auto-saving")
    assert rcon.world_saved("Saved the game") and rcon.world_saved("Saving...\nSaved the world")
    assert not rcon.saving_disabled("") and not rcon.world_saved("Saving the game (this may take a moment!)")
    assert not rcon.saving_enabled(None) and not rcon.world_saved(None)


# ---- health / log wording -------------------------------------------------------------
def test_lag_line_from_1_7_is_counted():
    old = "[12:00:01] [Server thread/WARN]: Can't keep up! Did the system time change, or is the server overloaded? Running 2500ms behind, skipping 50 tick(s)"
    new = "[12:00:01] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 2500ms or 50 ticks behind"
    for line in (old, new):
        lag = health.analyze_logs(line)["lag"]
        assert (lag["count"], lag["ticks"], lag["max_ms"]) == (1, 50, 2500)


def test_1_7_error_lines_and_watchdog_still_parsed():
    log = ("[12:00:01] [Server thread/ERROR] [FML]: Something broke\n"
           "[12:00:02] [Server Watchdog/FATAL] [Minecraft]: A single server tick took 60.00 seconds (should be max 0.05)\n")
    out = health.analyze_logs(log)
    assert out["errors"]["count"] == 1 and out["watchdog"] == [60.0]


def test_java_hint_on_custom_does_not_offer_auto():
    ev = [{"kind": "java", "severity": "bad", "detail": {"too_new": 21}}]
    recs = health.recommend(settings(), ev, mem_pct=None, mods=[])
    assert recs[0]["id"] == "java" and recs[0]["patch"] == {}
    plain = health.recommend(ServerSettings(name="x", subdomain="x", data_path="/srv/x", java="21"), ev, mem_pct=None, mods=[])
    assert plain[0]["patch"] == {"java": "auto"}


def test_java_25_is_a_choice():
    assert health._java_option(25) == "25" and health._java_option(21) == "21"


def test_lag_advice_for_custom_has_no_chunky_or_spark():
    ev = [{"kind": "lag", "severity": "warn", "detail": {"count": 12, "ticks": 900, "max_ms": 3000}}]
    steps = " ".join(health.recommend(settings(), ev, mem_pct=None, mods=[])[0]["steps"])
    assert "Chunky" not in steps and "spark" not in steps


# ---- startup wait ---------------------------------------------------------------------
def test_1_7_10_done_line_is_recognised():
    class Docker:
        def status(self, sid): return {"state": "running"}
        def boot_logs(self, sid, since):
            return '[12:01:09] [Server thread/INFO]: Done (187.446s)! For help, type "help" or "?"'
    startup.wait_for_start(Docker(), "s", lambda m: None, timeout=0)


def test_wait_message_names_the_configured_minutes():
    msgs, ticks = [], iter(range(0, 10000, 400))

    class Docker:
        def status(self, sid): return {"state": "running"}
        def boot_logs(self, sid, since): return ""
    with pytest.raises(RuntimeError, match="no Done line within 1500"):
        startup.wait_for_start(Docker(), "s", msgs.append, timeout=1500, clock=lambda: next(ticks), sleep=lambda s: None)
    assert msgs and all("up to 25 minutes" in m for m in msgs)


def test_crash_report_line_from_1_7_fails_the_wait():
    class Docker:
        def status(self, sid): return {"state": "running"}
        def boot_logs(self, sid, since): return "[12:00:00] [Server thread/ERROR]: This crash report has been saved to: /data/crash-reports/c.txt"
    with pytest.raises(RuntimeError, match="failed to start"):
        startup.wait_for_start(Docker(), "s", lambda m: None, timeout=5)


# ---- settings -------------------------------------------------------------------------
def test_custom_settings_are_valid_and_normalised():
    s = settings(jvm_args="  -Dfml.readTimeout=180   @java9args.txt ")
    assert s.custom_jar == "/data/lwjgl3ify-forgePatches.jar"
    assert s.jvm_args == "-Dfml.readTimeout=180 @java9args.txt"
    assert s.start_timeout_minutes == 10 and settings(start_timeout_minutes=30).start_timeout_minutes == 30
    assert ServerSettings.model_validate_json(s.model_dump_json()) == s    # round trips (saved settings are re-read)


@pytest.mark.parametrize("kw,msg", [
    ({"java": "auto"}, "Java version chosen"),
    ({"java": "latest"}, "Java version chosen"),
    ({"version": "LATEST"}, "Minecraft version"),
    ({"custom_jar": ""}, "which jar"),
    ({"custom_jar": "../evil.jar"}, "Custom server jar"),
    ({"custom_jar": "/etc/passwd"}, "Custom server jar"),
    ({"custom_jar": "http://insecure.example/x.jar"}, "Custom server jar"),
    ({"jvm_args": "-Xmx8G"}, "Memory setting"),
    ({"jvm_args": "-Xms2G"}, "Memory setting"),
    ({"jvm_args": "-XX:MaxHeapSize=8g"}, "Memory setting"),
    ({"jvm_args": "-Xmn2g"}, "Memory setting"),
    ({"gamemode": "spectator"}, "Spectator"),
    ({"jvm_args": "-jar other.jar"}, "jar"),
    ({"jvm_args": "rm -rf"}, "start with"),
    ({"jvm_args": "-Dx=$(id)"}, "letters"),
    ({"jvm_args": "@../../etc/passwd"}, "letters"),
    ({"pack_source": "packwiz", "pack_url": "https://x.example/pack.toml"}, "modpack source"),
    ({"live_map": True}, "Live maps"),
    ({"extra_env": {"JVM_OPTS": "-Dx=1"}}, "managed by Mudhut"),
    ({"extra_env": {"CUSTOM_SERVER": "x"}}, "managed by Mudhut"),
    ({"start_timeout_minutes": 0}, "greater than or equal"),
    ({"start_timeout_minutes": 500}, "less than or equal"),
])
def test_custom_settings_refuse_bad_input(kw, msg):
    with pytest.raises(ValidationError, match=msg):
        settings(**kw)


def test_other_types_ignore_the_new_fields():
    s = ServerSettings(name="x", subdomain="x", data_path="/srv/x", type="PAPER", version="1.21.1", jvm_args="whatever goes")
    assert s.type == "PAPER"       # only CUSTOM validates the custom fields; old stored settings still load


def test_jar_forms():
    assert custom_server.normalise_jar("a.jar") == "/data/a.jar"
    assert custom_server.normalise_jar("/data/sub/a.jar") == "/data/sub/a.jar"
    assert custom_server.normalise_jar("https://github.com/o/r/releases/download/1/a.jar").startswith("https://")


# ---- compose --------------------------------------------------------------------------
def env_of(doc):
    return doc["services"]["server"]["environment"]


def test_compose_for_a_gtnh_server():
    s = settings(jvm_args="-Dfml.readTimeout=180 @java9args.txt -XX:+UseZGC", gamemode="survival", motd="GT:NH")
    doc = render(s)
    svc, env = doc["services"]["server"], env_of(doc)
    assert svc["image"] == "itzg/minecraft-server:java21"
    assert env["TYPE"] == "CUSTOM" and env["CUSTOM_SERVER"] == "/data/lwjgl3ify-forgePatches.jar"
    assert env["VERSION"] == "1.7.10"
    assert env["JVM_OPTS"] == "-Dfml.readTimeout=180 @java9args.txt" and env["JVM_XX_OPTS"] == "-XX:+UseZGC"
    assert env["USE_AIKAR_FLAGS"] == "false" and env["MODE"] == "0"
    assert env["MAX_MEMORY"] == "6G"
    assert "MODRINTH_PROJECTS" not in env and "CF_SLUG" not in env
    assert svc["mem_limit"] == "7680m"                  # heap + 25%
    assert yaml.safe_load(compose.to_yaml(doc)) == doc  # the file the user would run is valid YAML


def test_compose_java_choice_and_no_jvm_vars_when_blank():
    assert render(settings(java="25"))["services"]["server"]["image"].endswith(":java25")
    assert render(settings(java="8"))["services"]["server"]["image"].endswith(":java8")
    env = env_of(render(settings()))
    assert "JVM_OPTS" not in env and "JVM_XX_OPTS" not in env


def test_compose_gamemode_digits():
    assert env_of(render(settings(gamemode="creative")))["MODE"] == "1"
    assert env_of(render(settings(gamemode="adventure")))["MODE"] == "2"


def test_other_types_are_untouched():
    s = ServerSettings(name="x", subdomain="x", data_path="/srv/x", type="PAPER", version="1.21.1")
    env = env_of(render(s))
    assert env["USE_AIKAR_FLAGS"] == "true" and env["MODE"] == "survival" and "CUSTOM_SERVER" not in env
    assert compose.java_tag(ServerSettings(name="x", subdomain="x", data_path="/srv/x", version="1.7.10")) == "java8"
    assert compose.java_tag(ServerSettings(name="x", subdomain="x", data_path="/srv/x", version="1.21.1", java="25")) == "java25"


# ---- launcher check -------------------------------------------------------------------
def test_launcher_problem(tmp_path):
    jar = "/data/lwjgl3ify-forgePatches.jar"
    assert "not in the server folder" in custom_server.launcher_problem(str(tmp_path), jar, "")
    (tmp_path / "lwjgl3ify-forgePatches.jar").write_bytes(b"x")
    assert custom_server.launcher_problem(str(tmp_path), jar, "") is None
    assert "arguments file" in custom_server.launcher_problem(str(tmp_path), jar, "-Dx=1 @java9args.txt")
    (tmp_path / "java9args.txt").write_text("--add-opens=java.base/java.lang=ALL-UNNAMED")
    assert custom_server.launcher_problem(str(tmp_path), jar, "@java9args.txt") is None
    assert custom_server.launcher_problem(str(tmp_path), "https://x.example/a.jar", "") is None   # the image downloads it


def test_unsupported_features_only_for_custom():
    assert set(custom_server.unsupported("CUSTOM", "1.7.10")) == {"chunky", "live_map", "updates", "dimensions"}
    assert custom_server.unsupported("FORGE", "1.20.1") == {}


# ---- backups keep the launcher --------------------------------------------------------
def make_pack(folder):
    (folder / "world").mkdir(parents=True)
    (folder / "world" / "level.dat").write_bytes(b"d")
    (folder / "lwjgl3ify-forgePatches.jar").write_bytes(b"patched")
    (folder / "libraries" / "net").mkdir(parents=True)
    (folder / "libraries" / "net" / "lib.jar").write_bytes(b"lib")
    (folder / "mods").mkdir()
    (folder / "mods" / "gt.jar").write_bytes(b"mod")
    (folder / "logs").mkdir()
    (folder / "logs" / "latest.log").write_text("noise")
    (folder / "server.properties").write_text("level-name=world\n")


def names(archive):
    with tarfile.open(archive) as tar:
        return set(tar.getnames())


def test_backup_of_a_custom_server_keeps_launcher_and_libraries(tmp_path):
    src = tmp_path / "gtnh"; make_pack(src)
    plain, _ = backups.create(str(src), tmp_path / "b1", "x", "manual", lambda m: None)
    kept, _ = backups.create(str(src), tmp_path / "b2", "x", "manual", lambda m: None, keep_launcher=True)
    assert "lwjgl3ify-forgePatches.jar" not in names(plain) and "libraries/net/lib.jar" not in names(plain)
    got = names(kept)
    assert {"lwjgl3ify-forgePatches.jar", "libraries/net/lib.jar", "mods/gt.jar", "world/level.dat"} <= got
    assert not any(n.startswith("logs") for n in got)           # noise is still left out
    # and a restore into a bare folder brings a runnable server back
    live = tmp_path / "live"; (live / "world").mkdir(parents=True)
    backups.restore(kept, str(live), lambda m: None)
    assert (live / "lwjgl3ify-forgePatches.jar").read_bytes() == b"patched"


# ---- import ---------------------------------------------------------------------------
def test_importing_a_gtnh_folder_proposes_custom(tmp_path):
    make_pack(tmp_path)
    (tmp_path / "java9args.txt").write_text("--add-opens=java.base/java.lang=ALL-UNNAMED")
    (tmp_path / "forge-1.7.10-10.13.4.1614-1.7.10-universal.jar").write_bytes(b"f")
    out = importer.inspect(str(tmp_path))["settings"]
    assert out["type"] == "CUSTOM" and out["custom_jar"] == "lwjgl3ify-forgePatches.jar"
    assert out["jvm_args"] == "-Dfml.readTimeout=180 @java9args.txt"
    assert out["version"] == "1.7.10" and out["java"] == "21" and out["memory_gb"] == 6
    ServerSettings(name="g", subdomain="g", **out)          # the proposal is a valid server


def test_args_file_alone_does_not_make_a_custom_server(tmp_path):
    (tmp_path / "world").mkdir()
    (tmp_path / "java9args.txt").write_text("-Dx=1")
    (tmp_path / "forge-1.7.10-10.13.4.1614-1.7.10-universal.jar").write_bytes(b"f")
    assert importer.inspect(str(tmp_path))["settings"]["type"] == "FORGE"


def test_importing_a_plain_forge_folder_is_still_forge(tmp_path):
    (tmp_path / "world").mkdir()
    (tmp_path / "forge-1.20.1-47.2.0-server.jar").write_bytes(b"f")
    assert importer.inspect(str(tmp_path))["settings"]["type"] == "FORGE"


GTNH_COMPOSE = """
services:
  mc:
    image: itzg/minecraft-server:java25
    environment:
      EULA: "TRUE"
      TYPE: CUSTOM
      GENERIC_PACKS: GT_New_Horizons_2.8.0_Server_Java_17-25
      MEMORY: 6G
      JVM_OPTS: "-Dfml.readTimeout=180 @java9args.txt"
      CUSTOM_SERVER: "https://github.com/GTNewHorizons/lwjgl3ify/releases/download/2.1.16/lwjgl3ify-2.1.16-forgePatches.jar"
      MODE: 0
      DIFFICULTY: hard
    volumes:
      - /srv/mc/gtnh:/data
"""


def test_compose_import_drops_heap_and_quoted_java_arguments():
    text = GTNH_COMPOSE.replace('JVM_OPTS: "-Dfml.readTimeout=180 @java9args.txt"',
                                'JVM_OPTS: "-Xms6G -Xmx8G -Dfml.readTimeout=180 -Dfoo=\\"a b\\" @java9args.txt"')
    out = composeimport.parse(text, "/srv/mc")
    assert out["settings"]["jvm_args"] == "-Dfml.readTimeout=180 @java9args.txt"
    assert any("-Xmx8G" in n for n in out["notes"])
    ServerSettings(name="g", subdomain="g", data_path="/srv/mc/g", version="1.7.10", **{
        k: v for k, v in out["settings"].items() if k in ("type", "custom_jar", "jvm_args", "java")})


def test_compose_import_reads_a_gtnh_service():
    out = composeimport.parse(GTNH_COMPOSE, "/srv/mc")
    st = out["settings"]
    assert st["type"] == "CUSTOM" and st["java"] == "25" and st["memory_gb"] == 6
    assert st["custom_jar"].startswith("https://github.com/GTNewHorizons/lwjgl3ify")
    assert st["jvm_args"] == "-Dfml.readTimeout=180 @java9args.txt"
    assert any("unzip the pack" in n for n in out["notes"])
    assert not any("JVM_OPTS" in n or "CUSTOM_SERVER" in n for n in out["notes"])


# ---- API ------------------------------------------------------------------------------
def create_custom(env, sub="gtnh", **kw):
    path = env.root / sub
    make_pack(path)
    body = {"name": "GTNH", "subdomain": sub, "data_path": str(path).replace("\\", "/"), "type": "CUSTOM", "version": "1.7.10",
            "java": "21", "custom_jar": "lwjgl3ify-forgePatches.jar", "jvm_args": "-Dfml.readTimeout=180", "memory_gb": 6, **kw}
    r = env.c.post("/api/servers", json={"settings": body})
    assert r.status_code == 200, r.text
    return r.json()["id"], path


def test_api_refuses_a_bad_custom_server(admin):
    path = admin.root / "bad"; path.mkdir()
    r = admin.c.post("/api/servers", json={"settings": {"name": "Bad", "subdomain": "bad", "data_path": str(path).replace("\\", "/"),
                                                        "type": "CUSTOM", "version": "1.7.10"}})
    assert r.status_code == 422


def test_apply_a_custom_server(admin, monkeypatch):
    seen = {}
    real = startup.wait_for_start
    monkeypatch.setattr("mudhut.main.wait_for_start", lambda dk, sid, progress, **kw: seen.update(kw) or real(dk, sid, progress, **kw))
    sid, path = create_custom(admin, start_timeout_minutes=25)
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    assert seen["timeout"] == 25 * 60
    doc = yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text())
    env = doc["services"]["server"]["environment"]
    assert doc["services"]["server"]["image"] == "itzg/minecraft-server:java21"
    assert env["CUSTOM_SERVER"] == "/data/lwjgl3ify-forgePatches.jar" and env["JVM_OPTS"] == "-Dfml.readTimeout=180"
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == []


def test_apply_says_when_the_pack_is_not_unzipped_yet(admin):
    sid, path = create_custom(admin)
    (path / "lwjgl3ify-forgePatches.jar").unlink()
    r = admin.c.post(f"/api/servers/{sid}/apply")
    assert r.status_code == 400 and "Server pack tab" in r.json()["detail"] and "unzip it into" in r.json()["detail"]
    # the usual case: the pack zip was copied in but not unpacked - say which one, and where to install it
    (path / "GT_New_Horizons_2.9.0_Server.zip").write_bytes(b"PK")
    detail = admin.c.post(f"/api/servers/{sid}/apply").json()["detail"]
    assert "GT_New_Horizons_2.9.0_Server.zip is" in detail and "press Install" in detail and "keeps your whitelist" in detail


def test_old_minecraft_players_and_backup_work(admin):
    admin.rcon.old = True
    sid, path = create_custom(admin)
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert d["players"] == {"online": 1, "max": 10, "players": ["Steve"]}          # was "unavailable" before
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])
    assert j["state"] == "ok", j                                                   # was refused before
    assert admin.rcon.sent.count("save-on") >= 1
    b = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]
    got = names(b.get("file") or next((admin.cfg.backups_dir / sid).glob("*manual*.tar.gz")))
    assert "lwjgl3ify-forgePatches.jar" in got and "libraries/net/lib.jar" in got


def test_unsupported_tools_are_explained_not_broken(admin):
    sid, path = create_custom(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert set(d["unsupported"]) == {"chunky", "live_map", "updates", "dimensions"}
    w = admin.c.get(f"/api/servers/{sid}/world").json()
    assert w["supported"] is False and "Chunky" in w["reason"] and w["tracking"] is False
    assert admin.c.post(f"/api/servers/{sid}/world/chunky").status_code == 409
    body = {"dimension": "minecraft:overworld", "x": 0, "z": 0, "radius": 200, "shape": "square"}
    r = admin.c.post(f"/api/servers/{sid}/world/build", json=body)
    assert r.status_code == 409 and "Chunky" in r.json()["detail"]
    m = admin.c.get(f"/api/servers/{sid}/map").json()
    assert "modern" in m["unsupported"]
    # switching the live map on is refused up front
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**s, "live_map": True}).status_code == 422
    u = admin.c.get(f"/api/servers/{sid}/updates")
    assert u.status_code in (200, 409)       # whatever the route says, it must not be a 500


def test_normal_servers_report_nothing_unsupported(admin):
    from test_api import create
    sid = create(admin)
    assert admin.c.get(f"/api/servers/{sid}").json()["unsupported"] == {}
    assert admin.c.get(f"/api/servers/{sid}/map").json()["unsupported"] == ""
    assert admin.c.get(f"/api/servers/{sid}/world").json()["reason"] == ""


def test_old_wording_works_for_modern_servers_too(admin):
    from test_api import create
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert admin.c.get(f"/api/servers/{sid}").json()["players"]["online"] == 1
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])["state"] == "ok"


def test_version_list_for_custom_uses_the_release_list(admin, monkeypatch):
    from mudhut import versions
    monkeypatch.setitem(versions.MC_SOURCES, "CUSTOM", lambda: ["1.12.2", "1.7.10"])
    versions._cache.clear()
    assert "1.7.10" in admin.c.get("/api/versions?type=CUSTOM").json()["minecraft"]


def test_custom_type_settings_form_ui_smoke():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which('node')
    if not node:
        pytest.skip('Optional Node UI smoke runner is not installed')
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run([node, str(root / 'tests/custom_type_smoke.cjs'), str(root / 'mudhut/static/app.js')],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_replies_captured_from_a_real_1_7_10_server():
    """Captured with rcon-cli from itzg/minecraft-server:java17 running the stock 1.7.10 server.jar (2026-10-25)."""
    assert rcon.parse_list("There are 0/10 players online:") == {"online": 0, "max": 10, "players": []}
    assert rcon.saving_disabled("Turned off world auto-saving")
    assert rcon.saving_enabled("Turned on world auto-saving")
    assert rcon.world_saved("Saving...commands.save.flushStartcommands.save.flushEndSaved the world")
    assert startup.DONE.search('[12:21:46] [Server thread/INFO]: Done (16.452s)! For help, type "help" or "?"')
