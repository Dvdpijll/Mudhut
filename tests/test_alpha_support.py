from pathlib import Path

from test_release_install import installer

ROOT=Path(__file__).parents[1]


def test_alpha_docs_and_installer_decide_curseforge_status():
    docs=(ROOT/'docs'/'install-release.md').read_text(encoding='utf-8')
    assert 'CurseForge pack installation is untested in this alpha' in docs
    text=installer().ALPHA_SUPPORT_GUIDANCE
    assert 'CurseForge' in text and 'UNTESTED' in text and 'API key' in text


def test_missing_curseforge_key_is_an_actionable_non_crashing_response(admin):
    response=admin.c.get('/api/packs/search',params={'source':'curseforge','q':'test'})
    assert response.status_code==502
    assert 'CurseForge API key' in response.json()['detail']
    assert admin.c.get('/api/state').status_code==200
