import pytest
from test_access import server,new_player,prove,whitelist
from test_join_proof import assign


def test_admin_requires_assigned_access_even_if_proven_elsewhere(admin):
    a,b=server(admin),server(admin,'creative');pid,_=new_player(admin,mc='JoshMC')
    assign(admin,pid,a);prove(admin,a,pid)
    r=admin.c.post(f'/api/players/{pid}/access',json={'server_id':b,'kind':'op','on':True})
    assert r.status_code==409 and 'Access' in r.json()['detail']
    assign(admin,pid,b)
    assert admin.c.post(f'/api/players/{pid}/access',json={'server_id':b,'kind':'op','on':True}).status_code==200
    assert admin.app.state.db.people(b,'op')
    assign(admin,pid,b,False)
    assert not admin.app.state.db.people(b,'op') and not whitelist(admin,b)
    assert whitelist(admin,a)==['JoshMC']
    assert 'kick JoshMC Server access removed' in admin.rcon.sent


def test_assigned_unproven_and_revoked_players_cannot_get_admin(admin):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid)
    endpoint=f'/api/players/{pid}/access';body={'server_id':sid,'kind':'op','on':True}
    assert admin.c.post(endpoint,json=body).status_code==409
    prove(admin,sid,pid);admin.c.post(f'/api/players/{pid}/revoke')
    assert admin.c.post(endpoint,json=body).status_code==409
