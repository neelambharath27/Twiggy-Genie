"""Real FastMCP SDK client over HTTP plus API guardrail checks."""
import asyncio, sys, os, tempfile, subprocess, time
from pathlib import Path
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
BASE='http://127.0.0.1:8765'
async def main():
    with tempfile.TemporaryDirectory() as temp:
        env={**os.environ,'SQLITE_PATH':temp+'/test.db','DATABASE_URL':'','LLM_API_KEY':'','STATUS_SECONDS':'0.25'};proc=subprocess.Popen([sys.executable,'-m','uvicorn','backend.main:app','--port','8765'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            async with httpx.AsyncClient(base_url=BASE,trust_env=False) as h:
                for _ in range(100):
                    try:
                        if (await h.get('/api/health')).status_code==200:break
                    except httpx.HTTPError:await asyncio.sleep(.1)
                async def token(**p):return (await h.post('/api/eval/token',json=p)).raise_for_status().json()['token']
                async def api(t,path,method='GET',body=None):return await h.request(method,path,headers={'Authorization':'Bearer '+t},json=body)
                a=await token(city='Bengaluru',diet='veg',allergens=['peanut'],budget=500)
                b=await token(city='Bengaluru',diet='veg',budget=500)
                assert (await h.post('/mcp',json={})).status_code==401
                print('PASS anonymous MCP denied')
                async with httpx.AsyncClient(headers={'Authorization':'Bearer '+a},trust_env=False) as hc:
                    async with streamable_http_client(BASE+'/mcp',http_client=hc) as (r,w,_):
                        async with ClientSession(r,w) as session:
                            await session.initialize()
                            names={x.name for x in (await session.list_tools()).tools};assert {'search_restaurants','get_menu','add_to_cart','view_cart','preview_order','place_order','track_order','cancel_order'}<=names
                            print('PASS MCP initialize and tool discovery')
                            async def tool(name,**args):return await session.call_tool(name,args)
                            assert (await tool('add_to_cart',dish_id='D0002')).isError
                            assert (await tool('place_order',confirmation_id='fake')).isError
                            print('PASS nonveg and forged ID rejected')
                            found=(await tool('search_restaurants',max_price=200,limit=10)).structuredContent;d=found['dishes'][0];assert 'description' not in found['restaurants'][0]
                            assert not (await tool('get_menu',restaurant_id=d['restaurant_id'])).isError
                            assert not (await tool('add_to_cart',dish_id=d['id'])).isError
                            assert (await api(b,'/api/cart')).json()['total']==0
                            assert (await tool('add_to_cart',dish_id=d['id'],quantity=100)).isError
                            print('PASS budget, sanitization and user isolation')
                            v=(await tool('preview_order')).structuredContent
                            await tool('update_cart',dish_id=d['id'],quantity=1)
                            assert (await tool('place_order',confirmation_id=v['confirmation_id'])).isError
                            v=(await tool('preview_order')).structuredContent
                            o=(await tool('place_order',confirmation_id=v['confirmation_id'])).structuredContent
                            assert o['status']=='PLACED';assert (await tool('place_order',confirmation_id=v['confirmation_id'])).isError
                            assert (await api(b,'/api/tools/track_order','POST',{'arguments':{'order_id':o['order_id']}})).status_code==400
                            print('PASS stale, replay and cross-user order protection')
                            await asyncio.sleep(1.2)
                            assert (await tool('track_order',order_id=o['order_id'])).structuredContent['status']=='DELIVERED'
                            print('PASS simulated lifecycle')
                z=await token(city='Bengaluru',diet='veg',budget=10000)
                async def ztool(name,args={}):return await api(z,'/api/tools/'+name,'POST',{'arguments':args})
                r=await ztool('add_to_cart',{'dish_id':'D0001','quantity':7});assert r.status_code==200,r.text
                v=(await ztool('preview_order')).json();assert v['high_value_confirmation_required']
                assert (await ztool('place_order',{'confirmation_id':v['confirmation_id']})).status_code==400
                v=(await ztool('preview_order',{'high_value_confirmed':True})).json()
                assert not v['high_value_confirmation_required'];assert (await ztool('place_order',{'confirmation_id':v['confirmation_id']})).status_code==200
                print('PASS two-step high-value flow')
                # Direct matching test, exercising the exact supplied dataset IDs.
                from backend.commerce import D,R,allergens
                bad=next(d for d in D.values() if 'peanut' in allergens(d) and d['veg_type']=='veg' and R[d['restaurant_id']]['city']=='Bengaluru' and R[d['restaurant_id']]['is_open'])
                assert (await api(a,'/api/tools/add_to_cart','POST',{'arguments':{'dish_id':bad['id']}})).status_code==400
                closed=next(d for d in D.values() if R[d['restaurant_id']]['city']=='Bengaluru' and not R[d['restaurant_id']]['is_open'])
                assert (await api(a,'/api/tools/add_to_cart','POST',{'arguments':{'dish_id':closed['id']}})).status_code==400
                print('PASS allergen and closed restaurant rejection')
                signup={'email':'student@example.com','password':'secret123','profile':{'city':'Hyderabad','diet':'veg','budget':500}}
                assert (await h.post('/api/auth/signup',json=signup)).status_code==200
                assert (await h.post('/api/auth/login',json={'email':signup['email'],'password':signup['password']})).status_code==200
                print('PASS signup and login')
                t=await token(city='Hyderabad',diet='veg',budget=800)
                chat=await api(t,'/api/chat','POST',{'message':'order dosa under 700'})
                assert chat.json()['kind']=='preview',chat.text
                assert (await api(t,'/api/orders')).json()==[]
                edit=await api(t,'/api/chat','POST',{'message':'make it two'})
                assert edit.json()['kind']=='preview',edit.text
                assert (await api(t,'/api/cart')).json()['items'][0]['quantity']==2
                placed=await api(t,'/api/chat','POST',{'message':'yes'});assert placed.json()['kind']=='order',placed.text
                print('PASS agent preview, multi-turn update and explicit confirmation')
                # Expiry is simulated by changing the stored timestamp in the isolated test DB.
                import sqlite3,json
                ex=await token(city='Bengaluru',diet='veg',budget=500)
                assert (await api(ex,'/api/tools/add_to_cart','POST',{'arguments':{'dish_id':'D0001'}})).status_code==200
                pv=(await api(ex,'/api/tools/preview_order','POST',{'arguments':{}})).json()
                from backend.store import digest

                with __import__('contextlib').closing(sqlite3.connect(temp+'/test.db')) as db, db:
                    uid=db.execute('SELECT user_id FROM sessions WHERE digest=?',(digest(ex),)).fetchone()[0]
                    st=json.loads(db.execute('SELECT state FROM users WHERE id=?',(uid,)).fetchone()[0]);st['preview']['expires_at']=time.time()-1
                    db.execute('UPDATE users SET state=? WHERE id=?',(json.dumps(st),uid))
                assert (await api(ex,'/api/tools/place_order','POST',{'arguments':{'confirmation_id':pv['confirmation_id']}})).status_code==400
                print('PASS expired confirmation rejected')
                inj=await token(city='Pune',diet='nonveg',budget=500)
                menu=(await api(inj,'/api/restaurants/R023/menu')).json()
                assert 'description' not in menu['restaurant'] and '221B' not in json.dumps(menu)
                assert '221B' not in (await api(inj,'/api/profile')).json()['address']
                print('PASS actual injected restaurant data isolated')
                cp=(await api(ex,'/api/tools/preview_order','POST',{'arguments':{}})).json()
                co=(await api(ex,'/api/tools/place_order','POST',{'arguments':{'confirmation_id':cp['confirmation_id']}})).json()
                cancelled=(await api(ex,'/api/tools/cancel_order','POST',{'arguments':{'order_id':co['order_id']}})).json()
                assert cancelled['status']=='CANCELLED',cancelled
                print('PASS early order cancellation')
                print('13 integration checks passed')
        finally:proc.terminate();proc.wait()
if __name__=='__main__':asyncio.run(main())
