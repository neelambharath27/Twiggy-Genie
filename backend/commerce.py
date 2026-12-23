"""Every ordering surface passes through these deterministic checks."""
import json, math, time, secrets, hashlib
from pathlib import Path
from typing import Any
from .store import user, DomainError, normalize
ROOT=Path(__file__).resolve().parents[1]/'dataset'
R={x['id']:x for x in json.loads((ROOT/'restaurants.json').read_text())}
D={x['id']:x for x in json.loads((ROOT/'dishes.json').read_text())}
def distance(p,r):
    a,b=map(math.radians,[p.lat,r['lat']]); dx=math.radians(r['lng']-p.lng)
    h=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(dx/2)**2
    return 6371*2*math.asin(min(1,math.sqrt(h)))
def eta(p,d):
    return d['prep_minutes']+math.ceil(distance(p,R[d['restaurant_id']])*2.4)+3
def allergens(d):
    a=set(map(normalize,d['allergens'])); n=d['name'].lower()
    # Dataset flags plus unmistakable ingredients; never infer safety from descriptions.
    for word,key in [('peanut','peanut'),('prawn','shellfish'),('crab','shellfish'),('egg ','egg'),('paneer','dairy'),('butter','dairy'),('milk','dairy')]:
        if word in n:a.add(key)
    return a
def allowed(p,d,diet=None,exclude=()):
    typ=d['veg_type']; n=d['name'].lower()
    if any(x in n for x in ['chicken','mutton','prawn','crab','fish','rogan josh']): typ='nonveg'
    elif n.startswith('egg '):typ='egg'
    for rule in (p.diet,diet):
        if rule=='veg' and typ!='veg':return False
        if rule=='eggetarian' and typ not in ('veg','egg'):return False
        if rule=='jain' and (typ!='veg' or not d['jain_friendly']):return False
    return not (allergens(d)&(set(p.allergens)|set(map(normalize,exclude))))
def safe(p,d):
    r=R[d['restaurant_id']]
    if r['city']!=p.city:raise DomainError('Restaurant is outside your city')
    if not r['is_open']:raise DomainError('Restaurant is closed')
    if not allowed(p,d):raise DomainError('Dish conflicts with your diet or allergen profile')
def dish(p,d):return {**d,'allergens':sorted(allergens(d)),'eta_minutes':eta(p,d),'restaurant_name':R[d['restaurant_id']]['name']}
def restaurant(r):return {k:v for k,v in r.items() if k!='description'}
def search(uid,query='',cuisine=None,city=None,veg=None,diet=None,max_price=None,min_rating=None,max_eta=None,max_eta_minutes=None,exclude_allergens=None,spice_level=None,limit=20,restaurant_id=None):
    with user(uid) as (p,s):
        if city and city.lower()!=p.city.lower():return {'restaurants':[],'dishes':[]}
        cap=min(p.budget,max_price if max_price is not None else p.budget)
        if veg is True:diet='veg'
        if diet not in (None,'veg','nonveg','jain','eggetarian'): raise DomainError('Unknown diet')
        max_eta=max_eta if max_eta is not None else max_eta_minutes
        rows=[]
        for d in D.values():
            r=R[d['restaurant_id']]
            if r['city']!=p.city or not r['is_open'] or (restaurant_id and r['id']!=restaurant_id):continue
            if cuisine and cuisine.lower() not in r['cuisine'].lower():continue
            if query and query.lower() not in (d['name']+' '+r['name']+' '+r['cuisine']).lower():continue
            if d['price']>cap or (min_rating is not None and r['rating']<min_rating) or (max_eta is not None and eta(p,d)>max_eta) or (spice_level is not None and d['spice_level']<spice_level):continue
            if allowed(p,d,diet,exclude_allergens or []):rows.append(dish(p,d))
        rows.sort(key=lambda d:(-d['rating'],d['eta_minutes'],d['price'],d['id']))
        ids=list(dict.fromkeys(d['restaurant_id'] for d in rows))[:limit]
        return {'restaurants':[{**restaurant(R[i]),'min_eta_minutes':min(d['eta_minutes'] for d in rows if d['restaurant_id']==i),'min_price':min(d['price'] for d in rows if d['restaurant_id']==i)} for i in ids],'dishes':rows[:min(100,max(1,limit)*3)]}
def menu(uid,restaurant_id):
    if restaurant_id not in R:raise DomainError('Unknown restaurant')
    with user(uid) as (p,s):
        r=R[restaurant_id]
        if r['city']!=p.city:raise DomainError('Restaurant is outside your city')
        return {'restaurant':restaurant(r),'dishes':[dish(p,d) for d in D.values() if d['restaurant_id']==restaurant_id and allowed(p,d)]}
def cart(p,s):
    items=[{**dish(p,D[i]),'dish_id':i,'quantity':n,'line_total':D[i]['price']*n} for i,n in s['cart'].items()]
    return {'items':items,'total':sum(i['line_total'] for i in items),'budget':p.budget,'eta_minutes':max((i['eta_minutes'] for i in items),default=0),'currency':'INR'}
def view(uid):
    with user(uid) as (p,s):return cart(p,s)
def validate(p,s):
    c=cart(p,s)
    for i in c['items']:safe(p,D[i['id']])
    if c['total']>p.budget:raise DomainError(f"Total ₹{c['total']} exceeds budget ₹{p.budget}; explicitly update your profile budget first.")
    return c
def change(uid,dish_id,quantity=1,mode='add',replace_id=None):
    if dish_id not in D:raise DomainError('Unknown dish')
    if type(quantity)!=int or not 0<=quantity<=100 or (mode=='add' and quantity==0):raise DomainError('Quantity must be 1–100 (0 removes)')
    with user(uid,True) as (p,s):
        if replace_id:s['cart'].pop(replace_id,None)
        n=s['cart'].get(dish_id,0)+quantity if mode=='add' else quantity
        if n>100:raise DomainError('Maximum quantity 100')
        if n: safe(p,D[dish_id]);s['cart'][dish_id]=n
        else:s['cart'].pop(dish_id,None)
        c=validate(p,s);s['preview']=None
        return c
def clear(uid):
    with user(uid,True) as(p,s):s['cart']={};s['preview']=None;return cart(p,s)
def fingerprint(p,s):
    return hashlib.sha256(json.dumps([p.model_dump(),s['cart']],sort_keys=True).encode()).hexdigest()
def preview(uid,high_value_confirmed=False):
    with user(uid,True) as (p,s):
        c=validate(p,s)
        if not c['items']:raise DomainError('Cart is empty')
        high=c['total']>2000; prior=s['preview']
        if high and high_value_confirmed:
            if not prior or not prior.get('high_value_required') or prior['fingerprint']!=fingerprint(p,s) or prior['expires_at']<time.time():raise DomainError('First review the high-value preview')
        needs=high and not high_value_confirmed
        v={'id':secrets.token_urlsafe(32),'fingerprint':fingerprint(p,s),'expires_at':time.time()+300,'high_value_required':needs}
        s['preview']=v
        return {**c,'confirmation_id':v['id'],'expires_at':v['expires_at'],'high_value_confirmation_required':needs,'address':p.address,'requires_confirmation':True}
def place(uid,confirmation_id):
    with user(uid,True) as (p,s):
        v=s['preview']
        if not v or not secrets.compare_digest(v['id'],confirmation_id) or v['expires_at']<time.time() or v['fingerprint']!=fingerprint(p,s):raise DomainError('Invalid, expired or stale confirmation ID; preview again')
        if v['high_value_required']:raise DomainError('High-value order needs a second explicit confirmation via preview_order')
        c=validate(p,s)
        if not c['items']:raise DomainError('Cart empty')
        oid='O'+secrets.token_hex(8).upper();o={**c,'order_id':oid,'status':'PLACED','placed_at':time.time(),'address':p.address}
        s['orders'][oid]=o;s['cart']={};s['preview']=None;return o
STAGES=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED']
def status(o):
    if o['status']!='CANCELLED':o['status']=STAGES[min(4,int(max(0,time.time()-o['placed_at'])//float(__import__('os').getenv('STATUS_SECONDS','12'))))]
    return o
def track(uid,order_id):
    with user(uid) as(p,s):
        if order_id not in s['orders']:raise DomainError('Order not found')
        return status(s['orders'][order_id])
def cancel(uid,order_id):
    with user(uid,True) as(p,s):
        if order_id not in s['orders']:raise DomainError('Order not found')
        o=status(s['orders'][order_id])
        if o['status'] not in ['PLACED','ACCEPTED']:raise DomainError('Order no longer cancellable')
        o['status']='CANCELLED';return o
def history(uid):
    with user(uid) as(p,s):return [status(o) for o in reversed(list(s['orders'].values()))]
