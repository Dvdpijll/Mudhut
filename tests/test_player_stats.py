import json
import time

import pytest

from mudhut import player_stats as ps
from test_access import new_player,server,prove
from test_join_proof import assign,row

A='00000000-0000-0000-0000-000000000001'
B='00000000-0000-0000-0000-000000000002'


def document(ticks=1200):
    return {'stats':{'minecraft:custom':{'minecraft:play_time':ticks,'minecraft:deaths':2,'minecraft:mob_kills':3,
            'minecraft:walk_one_cm':1000,'minecraft:sprint_one_cm':500,'minecraft:fly_one_cm':2000,'minecraft:swim_one_cm':300,'minecraft:aviate_one_cm':4000},
            'minecraft:mined':{'minecraft:stone':10,'mekanism:osmium_ore':5},'minecraft:killed':{'minecraft:zombie':3},
            'minecraft:crafted':{'minecraft:stick':8},'ars_nouveau:magic':{'ars_nouveau:mana_spent':42}}}


def write(root,uid=A,doc=None,level='world'):
    folder=root/level/'stats';folder.mkdir(parents=True,exist_ok=True)
    (folder/(uid+'.json')).write_text(json.dumps(document() if doc is None else doc),encoding='utf-8')
    return folder


def test_stats_totals_distances_and_mod_labels():
    p=ps.parse_stats(document())
    assert [p[k] for k in ['play_seconds','deaths','mobs_killed','blocks_mined','items_crafted']]==[60,2,3,15,8]
    assert p['distances_m']=={'walk':15,'fly':20,'swim':3,'elytra':40}
    assert p['distance_m']==78
    assert any('Mana Spent (Ars Nouveau)' in m['label'] for m in p['mod_stats'])
    assert ps.label('minecraft:stone')=='Stone'
    assert ps.label('mod_id:some_thing')=='Some Thing (Mod Id)'
    assert ps.label('<odd>')=='<odd>'


@pytest.mark.parametrize('value',[None,False,-1,'2',float('inf'),float('nan'),10**500])
def test_bad_numbers_are_bounded(value):assert ps.number(value)==0


def test_advancements_dates_empty_missing_and_modded():
    values=ps.advancements({'DataVersion':3465,'minecraft:story/mine_stone':{'done':True,'criteria':{'a':'2026-10-18 12:00:00 +0000','b':'2026-10-18T13:00:00Z'}},
        'mod:secret':{'done':True,'criteria':{'a':'bad'}},'minecraft:unfinished':{'done':False}})
    assert len(values)==2 and values[0]['at'] and values[1]['at'] is None
    assert not ps.advancements(None) and not ps.advancements({})


def test_reader_level_name_names_advancements_and_cache(tmp_path):
    (tmp_path/'server.properties').write_text('level-name=custom-world\n')
    write(tmp_path,level='custom-world')
    (tmp_path/'usercache.json').write_text(json.dumps([{'uuid':A,'name':'Alice'}]))
    adv=tmp_path/'custom-world'/'advancements';adv.mkdir()
    (adv/(A+'.json')).write_text(json.dumps({'mod:one':{'done':True,'criteria':{'x':'2026-10-18T12:00:00Z'}}}))
    reader=ps.Reader();first=reader.get(tmp_path,100)
    assert first['players'][A]['name']=='Alice' and first['players'][A]['advancement_count']==1
    write(tmp_path,doc=document(2400),level='custom-world')
    assert reader.get(tmp_path,200)['players'][A]['play_seconds']==60 and reader.reads==1
    assert reader.get(tmp_path,401)['players'][A]['play_seconds']==120 and reader.reads==2
    reader.invalidate(tmp_path);reader.get(tmp_path,402);assert reader.reads==3


def test_missing_empty_corrupt_huge_and_old_files_do_not_break_page(tmp_path):
    reader=ps.Reader();assert not reader.get(tmp_path)['players']
    folder=write(tmp_path,A,{})
    (folder/(B+'.json')).write_text('{broken')
    (folder/'OldName.json').write_text('{"stat.playOneMinute":1200}')
    (folder/'00000000-0000-0000-0000-000000000003.json').write_bytes(b' '* (ps.MAX_FILE+1))
    adv=tmp_path/'world/advancements';adv.mkdir()
    (adv/(A+'.json')).write_text('[]')
    (tmp_path/'usercache.json').write_text('null')
    reader.invalidate(tmp_path);result=reader.get(tmp_path)
    assert not result['players'] and len(result['notes'])>=3
    assert 'OldName' not in json.dumps(result['notes']) and str(tmp_path) not in json.dumps(result)


def test_file_count_and_read_byte_budgets(tmp_path,monkeypatch):
    folder=write(tmp_path)
    write(tmp_path,B)
    monkeypatch.setattr(ps,'MAX_FILES',1)
    assert any('count limit' in n for n in ps.Reader().get(tmp_path)['notes'])
    monkeypatch.setattr(ps,'MAX_FILES',1000);monkeypatch.setattr(ps,'MAX_BYTES',1)
    assert not ps.Reader().get(tmp_path)['players']


def test_nested_level_name_and_unknown_names(tmp_path):
    (tmp_path/'server.properties').write_text('level-name=saves/nested')
    write(tmp_path,level='saves/nested')
    assert A in ps.Reader().get(tmp_path)['players']


def test_cache_admission_and_concurrent_invalidation_during_view(admin,monkeypatch):
    sid,pid,pc,uid,folder=setup(admin);reader=admin.app.state.stats_reader
    original=reader.get
    def invalidated(path,now=None):
        value=original(path,now);reader.invalidate(path);return value
    monkeypatch.setattr(reader,'get',invalidated)
    assert pc.get(f'/api/play/{sid}/stats').status_code==200
    monkeypatch.setattr(ps,'MAX_CACHE_BYTES',1)
    separate=ps.Reader();separate.get(admin.root/sid)
    separate.get(admin.root/'other')
    assert len(separate.cache)==1


@pytest.mark.parametrize('level',['../outside','/absolute','..',''])
def test_unsafe_level_names_refused(tmp_path,level):
    (tmp_path/'server.properties').write_text('level-name='+level)
    data=ps.Reader().get(tmp_path)
    assert not data['players'] and 'not supported' in data['notes'][0]


def setup(admin):
    sid=server(admin);pid,pc=new_player(admin,mc='JoshMC');assign(admin,pid,sid);prove(admin,sid,pid)
    own=admin.app.state.db.one('SELECT mc_uuid FROM players WHERE id=?',(pid,))['mc_uuid']
    folder=write(admin.root/sid,own)
    write(admin.root/sid,B,document(2400))
    (admin.root/sid/'usercache.json').write_text(json.dumps([{'uuid':own,'name':'JoshMC'},{'uuid':B,'name':'VisibleFriend'}]))
    return sid,pid,pc,own,folder


def test_active_assignment_only_and_unassigned_server_denied(admin):
    sid,pid,pc,uid,_=setup(admin);other=server(admin,'other')
    assert pc.get(f'/api/play/{sid}/stats').status_code==200
    assert pc.get(f'/api/play/{other}/stats').status_code==404
    _,pending=new_player(admin,name='Sam',username='sam');assert pending.get(f'/api/play/{sid}/stats').status_code==404
    assign(admin,pid,sid,False);assert pc.get(f'/api/play/{sid}/stats').status_code==404
    assert admin.c.get(f'/api/servers/{sid}/world-stats').status_code==200


def test_optout_immediate_cached_totals_anonymous_and_admin_can_see(admin):
    sid,pid,pc,uid,_=setup(admin)
    original=pc.get(f'/api/play/{sid}/stats').json();own=next(p for p in original['players'] if p['name']=='JoshMC')
    reader=admin.app.state.stats_reader;reads=reader.reads
    assert pc.post('/api/play/stats-privacy',json={'hidden':True}).status_code==200
    hidden=pc.get(f'/api/play/{sid}/stats').json()
    assert reader.reads==reads and hidden['totals']==original['totals']
    assert 'JoshMC' not in json.dumps(hidden) and uid not in json.dumps(hidden)
    assert pc.get(f'/api/play/{sid}/stats/players/{own["id"]}').status_code==404
    assert any(p['hidden'] for p in admin.c.get(f'/api/servers/{sid}/world-stats').json()['players'])
    assert admin.c.get(f'/api/play/{sid}/stats/players/{own["id"]}').status_code==200
    pc.post('/api/play/stats-privacy',json={'hidden':False})
    assert any(p['name']=='JoshMC' for p in pc.get(f'/api/play/{sid}/stats').json()['players'])


def test_no_locations_admin_paths_or_operational_world_fields(admin):
    sid,pid,pc,uid,_=setup(admin);db=admin.app.state.db
    db.x("INSERT INTO exploration VALUES(?,?,?,?,?)",(sid,'minecraft:the_nether','JoshMC',150,123))
    db.x("INSERT INTO built_areas VALUES(?,?,?,?,?,?,?,?)",(sid,'minecraft:the_nether',12345,67890,1000,'square','manual',123))
    result=pc.get(f'/api/play/{sid}/stats').json()
    assert result['built']==[{'dimension':'minecraft:the_nether','radius':1000,'shape':'square','area_blocks':4000000}]
    detail=pc.get(f'/api/play/{sid}/stats/players/'+next(p['id'] for p in result['players'] if p['name']=='JoshMC')).json()
    assert detail['furthest']=={'minecraft:the_nether':150}
    payload=json.dumps(result)+json.dumps(detail)
    for forbidden in ['12345','67890','world_warning_pct','percentage','data_path','mc_uuid','current_dimension','"x"','"z"','"Pos"']:
        assert forbidden not in payload


def test_save_log_and_console_invalidate_cache(admin):
    # The app's reader re-reads in the background: a save marks the entry stale and the NEXT page is served
    # without waiting, while one worker reads the world again. So "invalidated" = read again, not "emptied".
    sid,pid,pc,uid,folder=setup(admin);reader=admin.app.state.stats_reader
    pc.get(f'/api/play/{sid}/stats');assert reader.cache
    reads=reader.reads
    admin.dk.log_text[sid]='[Server thread/INFO]: Saved the game'
    runtime=row(admin,sid)
    from mudhut.models import ServerSettings
    admin.app.state.monitor.check_health(sid,runtime,ServerSettings.model_validate_json(runtime['settings']),time.time())
    reader.settle();assert reader.reads==reads+1
    pc.get(f'/api/play/{sid}/stats');assert reader.cache
    assert admin.c.post(f'/api/servers/{sid}/console',json={'command':'save-all flush'}).status_code==200
    reader.settle();assert reader.reads==reads+2


def test_hidden_rename_aliases_and_old_weekly_board_do_not_leak(admin):
    sid,pid,pc,uid,_=setup(admin);db=admin.app.state.db
    db.x('INSERT OR IGNORE INTO player_names VALUES(?,?)',(uid,'OldJosh'))
    db.x('INSERT INTO player_seen VALUES(?,?,?)',(sid,'OldJosh',123))
    db.x('INSERT INTO playtime VALUES(?,?,?,?)',(sid,'OldJosh','2026-10-18',600))
    pc.post('/api/play/stats-privacy',json={'hidden':True})
    result=pc.get(f'/api/play/{sid}/stats').json()
    assert 'OldJosh' not in json.dumps(result) and 'JoshMC' not in json.dumps(result)
    board=next(s for s in pc.get('/api/play/state').json()['servers'] if s['id']==sid)['playtime']
    assert 'OldJosh' not in json.dumps(board) and 'JoshMC' not in json.dumps(board)


def test_person_has_advancements_crafted_modstats_and_last_seen(admin):
    sid,pid,pc,uid,_=setup(admin);db=admin.app.state.db
    db.x('INSERT INTO player_seen VALUES(?,?,?)',(sid,'JoshMC',123))
    adv=admin.root/sid/'world/advancements';adv.mkdir()
    (adv/(uid+'.json')).write_text(json.dumps({'minecraft:story/root':{'done':True,'criteria':{'a':'2026-10-18T12:00:00Z'}}}))
    result=pc.get(f'/api/play/{sid}/stats').json();person=next(p for p in result['players'] if p['name']=='JoshMC')
    detail=pc.get(f'/api/play/{sid}/stats/players/{person["id"]}').json()
    assert detail['advancement_count']==1 and detail['advancements'][0]['at']
    assert detail['top_crafted'][0]['label']=='Stick' and detail['last_seen']==123 and detail['mod_stats']


def test_symlink_world_is_not_read(tmp_path):
    outside=tmp_path/'outside';write(outside)
    root=tmp_path/'server';root.mkdir()
    try:(root/'world').symlink_to(outside/'world',target_is_directory=True)
    except OSError:pytest.skip('Symlinks require platform privileges')
    assert not ps.Reader().get(root)['players']


def test_leaderboards_cover_more_stats_skip_zeros_and_respect_privacy(admin):
    import datetime as dt
    sid,pid,pc,uid,_=setup(admin);db=admin.app.state.db
    today=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    db.x('INSERT INTO playtime VALUES(?,?,?,?)',(sid,'JoshMC',today,100))
    db.x('INSERT INTO playtime VALUES(?,?,?,?)',(sid,'VisibleFriend',today,500))
    db.x('INSERT INTO playtime VALUES(?,?,?,?)',(sid,'VisibleFriend','2020-01-01',99999))   # too old for "this week"
    boards=pc.get(f'/api/play/{sid}/stats').json()['leaderboards']
    for key in ['week_play_seconds','play_seconds','blocks_mined','mobs_killed','items_crafted','distance_m','deaths']:
        assert boards[key] and all(r['value']>0 for r in boards[key]), key
    assert [r['name'] for r in boards['week_play_seconds']]==['VisibleFriend','JoshMC']
    assert boards['week_play_seconds'][0]['value']==500
    pc.post('/api/play/stats-privacy',json={'hidden':True})
    hidden=pc.get(f'/api/play/{sid}/stats').json()['leaderboards']
    assert 'JoshMC' not in json.dumps(hidden)
