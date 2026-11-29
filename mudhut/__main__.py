"""python -m mudhut                          run the web app (admin on MUDHUT_PORT, player page on MUDHUT_PLAYER_PORT)
python -m mudhut reset-password [USERNAME]  forgotten admin password: sets a new random one

In the installation folder:  docker compose exec mudhut python -m mudhut reset-password
"""
import os
import secrets
import sys

from . import auth
from .config import load
from .db import DB


def reset_password(username: str = "") -> int:
    db = DB(load().data_dir / "mudhut.db")
    users = [r["username"] for r in db.q("SELECT username FROM users ORDER BY id")]
    if not users:
        print("No admin account yet - open Mudhut and run the setup page.")
        return 1
    if not username:
        if len(users) > 1:
            print("More than one admin - name one:", ", ".join(users))
            return 1
        username = users[0]
    match = next((u for u in users if u.lower() == username.lower()), None)
    if match is None:
        print(f"No admin called {username}. Admins: {', '.join(users)}")
        return 1
    new = secrets.token_urlsafe(12)
    # Whoever can run this on the host already controls Docker, so it also clears two-factor:
    # otherwise a lost phone would lock the only admin out for good.
    db.x("UPDATE users SET pw_hash=?, session_ver=session_ver+1, totp_enabled=0, totp_secret='', totp_last=0, "
         "recovery_codes='[]' WHERE username=?", (auth.hash_password(new), match))
    print(f"New password for {match}: {new}\nSign in with it, then change it under Settings > Your password.\n"
          "Every existing admin session has been signed out, and two-factor sign-in is off "
          "(set it up again under Settings).")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["reset-password"]:
        return reset_password(argv[1] if len(argv) > 1 else "")
    if argv:
        print(__doc__)
        return 2
    import threading

    import uvicorn

    from .main import create_app, player_only
    host = os.environ.get("MUDHUT_HOST", "0.0.0.0")
    app = create_app()
    # The player page on its own port (point the public host at this one). It runs
    # in a background thread: only the main thread's server handles Ctrl-C/SIGTERM,
    # and the process exits with it.
    player_port = int(os.environ.get("MUDHUT_PLAYER_PORT", "8081"))
    if player_port:
        player = uvicorn.Server(uvicorn.Config(player_only(app), host=host, port=player_port,
                                               proxy_headers=True, lifespan="off"))
        threading.Thread(target=player.run, name="player-port", daemon=True).start()
    uvicorn.run(app, host=host, port=int(os.environ.get("MUDHUT_PORT", "8080")), proxy_headers=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
