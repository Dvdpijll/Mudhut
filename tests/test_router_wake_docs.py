from pathlib import Path


def test_router_wake_guidance_distinguishes_status_from_login_start():
    path=Path(__file__).parents[1]/'docs'/'router-wake.md'
    assert path.exists(),'router wake behavior needs versioned source-backed documentation'
    text=path.read_text(encoding='utf-8')
    assert 'v1.56.0/server/connector.go' in text and 'v1.56.1/server/connector.go' in text
    assert 'status ping does not wake' in text.lower()
    assert 'Login Start' in text and 'real client join' in text
    assert 'untested' in text.lower()
