"""A transactional per-user aggregate. SQLite locally; PostgreSQL in deployment."""
import os, sqlite3, json, hashlib, secrets, time, threading
from contextlib import contextmanager
from pathlib import Path
from pydantic import BaseModel, Field, field_validator
from typing import Literal

CITIES={'Bengaluru':(12.9716,77.5946),'Mumbai':(19.076,72.8777),'Delhi':(28.6139,77.209),'Hyderabad':(17.385,78.4867),'Chennai':(13.0827,80.2707),'Pune':(18.5204,73.8567)}
ALIASES={'peanuts':'peanut','groundnuts':'peanut','groundnut':'peanut','tree_nuts':'tree_nut','shell fish':'shellfish','milk':'dairy','nuts':'tree_nut','tree nuts':'tree_nut','tree nut':'tree_nut','eggs':'egg','wheat':'gluten','prawns':'shellfish','shrimp':'shellfish','soya':'soy'}
def normalize(a): return ALIASES.get(a.strip().lower(),a.strip().lower().replace(' ','_'))
class Profile(BaseModel):
    city: str='Hyderabad'
    diet: Literal['veg','jain','eggetarian','nonveg']='veg'
    allergens: list[str]=Field(default_factory=list,max_length=30)
    budget: int=Field(500,ge=1,le=100000)
    address: str=Field('',max_length=300)
    lat: float|None=Field(None,ge=-90,le=90)
    lng: float|None=Field(None,ge=-180,le=180)
    @field_validator('city')
    @classmethod
    def valid_city(cls,v):
        match=next((c for c in CITIES if c.lower()==v.strip().lower()),None)
        if not match: raise ValueError('Unsupported city')
        return match
    @field_validator('allergens')
    @classmethod
    def valid_allergens(cls,v): return sorted(set(normalize(a) for a in v if a.strip()))
    def model_post_init(self,ctx):
        if self.lat is None or self.lng is None: self.lat,self.lng=CITIES[self.city]
        if not self.address: self.address=f'{self.city} (demo city centre)'

class DomainError(Exception): pass
URL=os.getenv('DATABASE_URL','')
PG=URL.startswith(('postgres://','postgresql://'))
LOCK=threading.RLock()
def connect():
    if PG:
        import psycopg
        return psycopg.connect(URL.replace('postgres://','postgresql://',1))
    return sqlite3.connect(os.getenv('SQLITE_PATH',str(Path(__file__).resolve().parents[1]/'twiggy.db')),timeout=20)
def q(c,s,args=()): return c.execute(s.replace('?','%s') if PG else s,args)
@contextmanager
def tx():
    with LOCK:
        c=connect()
        try:
            if not PG: c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except BaseException:
            c.rollback();raise
        finally: c.close()
def init():
    with tx() as c:
        q(c,'CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, profile TEXT NOT NULL, state TEXT NOT NULL)')
        q(c,'CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires BIGINT NOT NULL)')
def digest(v): return hashlib.sha256(v.encode()).hexdigest()
def password_hash(p,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(salt),600000).hex()
def issue(c,uid):
    token=secrets.token_urlsafe(32)
    q(c,'INSERT INTO sessions VALUES (?,?,?)',(digest(token),uid,int(time.time()+86400*7)))
    return token
def create(profile,email=None,password=None):
    uid=secrets.token_hex(16); email=email.strip().lower() if email else f'{uid}@eval.invalid'
    with tx() as c:
        if q(c,'SELECT id FROM users WHERE email=?',(email,)).fetchone(): raise DomainError('Email already registered')
        q(c,'INSERT INTO users VALUES (?,?,?,?,?)',(uid,email,password_hash(password) if password else '',profile.model_dump_json(),json.dumps({'cart':{},'orders':{},'preview':None,'chat':{}})))
        return issue(c,uid)
def login(email,password):
    with tx() as c:
        row=q(c,'SELECT id,password FROM users WHERE email=?',(email.strip().lower(),)).fetchone()
        if not row or not row[1] or not secrets.compare_digest(row[1],password_hash(password,row[1].split(':')[0])): raise DomainError('Invalid credentials')
        return issue(c,row[0])
def authenticate(token):
    if not token: return None
    with tx() as c:
        row=q(c,'SELECT user_id FROM sessions WHERE digest=? AND expires>?',(digest(token),int(time.time()))).fetchone()
        return row[0] if row else None
@contextmanager
def user(uid,write=False):
    with tx() as c:
        row=q(c,'SELECT profile,state FROM users WHERE id=?'+(' FOR UPDATE' if PG else ''),(uid,)).fetchone()
        if not row: raise DomainError('User not found')
        p=Profile.model_validate_json(row[0]);s=json.loads(row[1])
        yield p,s
        if write: q(c,'UPDATE users SET profile=?, state=? WHERE id=?',(p.model_dump_json(),json.dumps(s),uid))
