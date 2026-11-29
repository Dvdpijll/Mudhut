"""Assignments and authenticated join proof; a name lookup is never ownership proof."""
import datetime as dt
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

from .models import ServerSettings

UUID = r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
PREFIX = r'^\s*(?:\d{4}-\d\d-\d\dT\S+\s+)?\[\d\d:\d\d:\d\d\] \[[^\]\r\n]+/INFO\](?: \[[^\]\r\n]+\])?: '
AUTH = re.compile(PREFIX + r'UUID of player ([A-Za-z0-9_]{3,16}) is (' + UUID + r')\s*$', re.I)
REJECT = re.compile(PREFIX + r'(?:Disconnecting )?([A-Za-z0-9_]{3,16})(?: \([^\r\n]*\))?(?::| lost connection:) (?:You are not white-?listed on this server[.!]?|multiplayer\.disconnect\.not_whitelisted)\s*$', re.I)
JOIN = re.compile(PREFIX + r'([A-Za-z0-9_]{3,16})\[[^\r\n]*\] logged in with entity id ',re.I)
PROFILE_REJECT = re.compile(PREFIX + r'Disconnecting (?:com\.mojang\.authlib\.)?GameProfile@[^\r\n]*\[id=('+UUID+r'),name=([A-Za-z0-9_]{3,16}),[^\r\n]*\] \([^\r\n]*\): You are not white-?listed on this server[.!]?\s*$',re.I)


def online(row):
    s=ServerSettings.model_validate_json(row.get('applied') or row['settings'])
    if not s.online_mode:
        return False
    p=Path(s.data_path)/'server.properties'
    try:
        if p.is_symlink() or p.stat().st_size>131072:
            return False
        for line in p.read_text(encoding='utf-8',errors='replace').splitlines():
            if re.match(r'^\s*online-mode\s*=',line) and line.split('=',1)[1].strip().lower()!='true':
                return False
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


class Access:
    def __init__(self,db,rows,grant,remove,rename,notify=lambda p,added:None):
        self.db,self.rows,self.grant,self.remove,self.rename=db,rows,grant,remove,rename
        self.lock=threading.RLock();self.pending={}
        self.notify=notify

    def days(self):
        try:return max(1,min(365,int(self.db.get_meta('claim_days','14'))))
        except ValueError:return 14

    def reopen(self,pid,now=None):
        now=time.time() if now is None else now
        self.db.x('UPDATE players SET claim_started=?,claim_expires=?,claim_error=\'\' WHERE id=? AND proven_at IS NULL',
                  (now,now+self.days()*86400,pid))

    def assign(self,pid,sid,on,who):
        with self.lock:
            p=dict(self.db.one('SELECT * FROM players WHERE id=?',(pid,)))
            if on:
                self.db.x('INSERT OR IGNORE INTO player_servers(player_id,server_id,assigned_at) VALUES(?,?,?)',(pid,sid,time.time()))
                self.apply(p,who)
            else:
                # Remove only this assignment; other servers and manual entries there stay intact.
                if not self.db.one('SELECT 1 FROM player_servers WHERE player_id=? AND server_id=?',(pid,sid)):
                    return
                self.remove(sid,p,who)
                self.db.x('DELETE FROM player_servers WHERE player_id=? AND server_id=?',(pid,sid))
            self.db.log(sid,who,'access assigned' if on else 'access removed',{'player_id':pid})

    def apply(self,p,who='Mudhut'):
        if not p.get('proven_at') or p.get('revoked'):
            return []
        mine={r['server_id'] for r in self.db.q('SELECT server_id FROM player_servers WHERE player_id=?',(p['id'],))}
        added=[]
        for row in self.rows():
            if row['id'] in mine and online(row):
                # Already whitelisted: nothing to do, so don't queue behind a backup and log a deferral every minute.
                if self.db.one("SELECT 1 FROM people WHERE server_id=? AND kind='whitelist' AND uuid=?",(row['id'],p['mc_uuid'])):
                    continue
                try:
                    if self.grant(row['id'],'whitelist',{'uuid':p['mc_uuid'],'name':p['mc_name']},who) is not None:
                        added.append(ServerSettings.model_validate_json(row['settings']).name)
                except Exception as exc:
                    self.db.log(row['id'],'Mudhut','access sync deferred',{'player_id':p['id'],'reason':type(exc).__name__})
        return added

    def status(self,p,sid):
        if not self.db.one('SELECT 1 FROM player_servers WHERE player_id=? AND server_id=?',(p['id'],sid)):
            return 'removed'
        if p.get('proven_at') and not p.get('revoked') and self.db.one("SELECT 1 FROM people WHERE server_id=? AND kind='whitelist' AND uuid=?",(sid,p['mc_uuid'])):
            row=next((r for r in self.rows() if r['id']==sid),None)
            if row and online(row):return 'active'
        return 'waiting for first join'

    def consume(self,sid,row,text,now=None):
        now=time.time() if now is None else now
        if not online(row):
            self.pending.pop(sid,None);return []
        with self.lock:
            pending=self.pending.setdefault(sid,{})
            pending={n:v for n,v in pending.items() if now-v[2]<120};self.pending[sid]=pending
            proven=[]
            for raw in text[-4_000_000:].splitlines():
                line=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',raw).replace('\r','').lstrip('> .')
                stamp=now
                m=re.match(r'^(\d{4}-\d\d-\d\dT\S+)',line)
                if m:
                    try:stamp=dt.datetime.fromisoformat(m[1].replace('Z','+00:00')).timestamp()
                    except ValueError:continue
                auth=AUTH.match(line)
                if auth:
                    name,uuid=auth[1],auth[2].lower()
                    if len(pending)<256:pending[name.lower()]=(name,uuid,stamp)
                    continue
                profile=PROFILE_REJECT.match(line)
                if profile:
                    found=pending.get(profile[2].lower())
                    if not found or found[1]!=profile[1].lower():continue
                match=REJECT.match(line) or JOIN.match(line)
                if profile:
                    name=profile[2]
                elif match:
                    name=match[1]
                else:continue
                if name.lower() not in pending:continue
                name,uuid,at=pending.pop(name.lower())
                if stamp<at or stamp-at>120:continue
                owner=self.db.one('SELECT * FROM players WHERE mc_uuid=? AND proven_at IS NOT NULL',(uuid,))
                if owner:
                    if owner['mc_name']!=name:
                        self.rename(uuid,name)
                        self.db.x('UPDATE players SET mc_name=? WHERE id=?',(name,owner['id']))
                        self.db.log(sid,'Mudhut','Minecraft name changed',{'player_id':owner['id'],'name':name})
                candidates=self.db.q('SELECT p.* FROM players p JOIN player_servers a ON a.player_id=p.id WHERE a.server_id=? AND lower(p.mc_name)=lower(?) AND p.proven_at IS NULL AND p.revoked=0 AND p.claim_expires>=? AND p.claim_started<=?',(sid,name,now,at))
                if not candidates:continue
                if owner or len(candidates)!=1:
                    for candidate in candidates:
                        self.db.x('UPDATE players SET claim_error=? WHERE id=?',('Minecraft identity already proven or claimed by more than one player',candidate['id']))
                    self.db.log(sid,'Mudhut','Minecraft proof refused',{'player_ids':[p['id'] for p in candidates],'reason':'identity conflict'})
                    continue
                p=dict(candidates[0])
                try:
                    changed=self.db.x('UPDATE players SET mc_uuid=?,mc_name=?,proven_at=?,claim_error=\'\' WHERE id=? AND proven_at IS NULL',(uuid,name,now,p['id']))
                except sqlite3.IntegrityError:continue
                if changed:
                    p.update(mc_uuid=uuid,mc_name=name,proven_at=now)
                    self.db.x('INSERT OR IGNORE INTO player_names(uuid,name) VALUES(?,?)',(uuid,name))
                    self.db.log(sid,'Mudhut','Minecraft name proven',{'player_id':p['id'],'name':name})
                    added=self.apply(p);self.notify(p,added);proven.append(p['id'])
            return proven
