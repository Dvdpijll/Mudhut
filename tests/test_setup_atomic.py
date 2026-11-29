"""First-run setup must have one winner, including across app connections."""
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest
from fastapi.testclient import TestClient

from mudhut import auth
from mudhut.main import create_app


@pytest.mark.parametrize("separate_connections", [False, True])
def test_concurrent_setup_has_one_winner(env, monkeypatch, separate_connections):
    other = create_app(env.cfg, docker=env.dk, rcon_cmd=env.rcon) if separate_connections else env.app
    clients = [TestClient(app, headers={"X-Mudhut": "1"}) for app in (env.app, other)]
    code = env.app.state.setup_code
    barrier = threading.Barrier(2, timeout=15)
    original_hash = auth.hash_password

    def concurrent_hash(password):
        # Both requests have passed validation before either can claim setup.
        barrier.wait()
        return original_hash(password)

    monkeypatch.setattr(auth, "hash_password", concurrent_hash)

    def attempt(i):
        return clients[i].post("/api/setup", json={
            "code": code, "username": f"first_{i}", "password": "a real test password",
            "domain": f"winner-{i}.example.com", "eula": True,
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(attempt, range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    users = env.app.state.db.q("SELECT username FROM users")
    assert len(users) == 1
    winner = next(i for i, r in enumerate(responses) if r.status_code == 200)
    assert users[0]["username"] == f"first_{winner}"
    assert env.app.state.db.get_meta("domain") == f"winner-{winner}.example.com"
    assert env.app.state.db.get_meta("eula_accepted_by") == f"first_{winner}"
    assert clients[1 - winner].get("/api/state").json()["user"] is None
    assert not (env.cfg.data_dir / "setup-code").exists()
