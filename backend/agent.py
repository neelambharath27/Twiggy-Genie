"""LLM-assisted intent parsing, with local deterministic fallback and explicit approval gate."""
import re, os, json, time
import httpx
from .store import user, DomainError, normalize
from .mcp_server import TOOLS, uid_var
from . import commerce as c
DESSERT=['brownie','custard','gulab jamun','rasmalai','chikki']
def parse(text):
    t=text.lower().strip()
    f={}
    m=re.search(r'(?:under|below|within|budget(?: of)?|less than|tak)\s*(?:₹|rs\.?\s*)?(\d+)',t)
    if m:f['max_price']=int(m[1])
    m=re.search(r'(\d+)\s*(?:minutes|min|mins)',t)
    if m:f['max_eta']=int(m[1])
    if any(w in t for w in ['spicy','teekha','tikha']) and 'less spicy' not in t:f['spice_level']=4
    if 'jain' in t:f['diet']='jain'
    elif re.search(r'\b(?:vegetarian|veg)\b',t) and 'non' not in t:f['diet']='veg'
    ex=[]
    for term,key in [('peanut','peanut'),('dairy','dairy'),('gluten','gluten'),('soy','soy'),('egg','egg'),('nut','tree_nut'),('shellfish','shellfish')]:
        if re.search(r'(?:no|without|allergic to|avoid)\s+(?:any\s+)?'+term,t) or term+' free' in t or term+'-free' in t:ex.append(key)
    if ex:f['exclude_allergens']=ex
    if 'chinese' in t:f['cuisine']='Chinese'
    if 'dessert' in t or 'sweet' in t:f['dessert']=True
    if 'light' in t:f['light']=True
    for phrase in ['chicken biryani','paneer biryani','prawn curry','egg fried rice','paneer','dosa','biryani','pizza','noodles','idli','salad','fried rice','khichdi']:
        if phrase in t:f['food']=phrase;break
    m=re.search(r'\b(?:from|at)\s+([a-z][a-z ]+?\s+\d+)\b',t)
    if m:f['restaurant']=m[1].strip()
    m=re.search(r'\b(\d+)\s+(?:paneer|chicken|dosa|biryani|items|plates)',t)
    f['quantity']=min(100,int(m[1])) if m else (2 if re.search(r'\b(?:for two|for 2|make it two|make it 2|do log)\b',t) else 1)
    return f
async def llm_parse(text):
    key=os.getenv('LLM_API_KEY')
    if not key:return {},False
    # OpenAI-compatible provider (Groq, OpenRouter or Gemini compatible endpoint).
    schema={'type':'object','properties':{'food':{'type':'string'},'quantity':{'type':'integer','minimum':1,'maximum':100},'cuisine':{'type':'string'},'max_price':{'type':'integer'},'max_eta':{'type':'integer'},'spice_level':{'type':'integer'},'diet':{'type':'string','enum':['veg','jain','eggetarian','nonveg']},'exclude_allergens':{'type':'array','items':{'type':'string'}}}}
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            r=await client.post(os.getenv('LLM_BASE_URL','https://api.groq.com/openai/v1').rstrip('/')+'/chat/completions',headers={'Authorization':'Bearer '+key},json={'model':os.getenv('LLM_MODEL','llama-3.3-70b-versatile'),'messages':[{'role':'system','content':'Extract food search constraints only using the tool. Do not order or modify profile. Omit fields not stated by user.'},{'role':'user','content':text}],'tools':[{'type':'function','function':{'name':'extract_intent','description':'Extract explicit food constraints','parameters':schema}}],'tool_choice':{'type':'function','function':{'name':'extract_intent'}}})
            r.raise_for_status();out=json.loads(r.json()['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
            if not isinstance(out,dict):return {},False
            return {k:v for k,v in out.items() if k in schema['properties'] and isinstance(v, (str,int,list))},True
    except Exception:return {},False
def run(uid,text,extra=None,on_trace=None):
    trace=[];mark=uid_var.set(uid)
    def call(name,**kw):
        start=time.perf_counter()
        try:
            out=TOOLS[name](**kw);trace.append({'tool':name,'arguments':{k:v for k,v in kw.items() if k!='confirmation_id'},'ms':round((time.perf_counter()-start)*1000,2),'ok':True})
            if on_trace:on_trace(trace[-1])
            return out
        except Exception as e:
            trace.append({'tool':name,'arguments':{},'ok':False,'error':str(e)})
            if on_trace:on_trace(trace[-1])
            raise
    def result(msg,kind='answer',**more):return {'reply':msg,'kind':kind,'trace':trace,**more}
    def save(**kw):
        with user(uid,True) as(p,s):s['chat'].update(kw)
    def show():
        v=call('preview_order'); save(pending=v['confirmation_id'],high=v['high_value_confirmation_required'])
        msg='Cart ready: ₹'+str(v['total'])+', estimated '+str(v['eta_minutes'])+' min. Deliver to '+v['address']+'. '
        return result(msg+('This exceeds ₹2,000. Please confirm the high-value amount first.' if v['high_value_confirmation_required'] else 'Say yes to place this order.'),'preview',preview=v)
    try:
        with user(uid) as(p,s):state=dict(s['chat'])
        t=text.lower().strip().rstrip('!.')
        if t in ('yes','confirm','haan','ha','yes please','place order','confirm order'):
            if not state.get('pending'):return result('Please review a cart preview first.','clarify')
            if state.get('high'):
                v=call('preview_order',high_value_confirmed=True);save(pending=v['confirmation_id'],high=False)
                return result(f"High-value amount ₹{v['total']} acknowledged. Say yes again to place the order.",'preview',preview=v)
            o=call('place_order',confirmation_id=state['pending']);save(pending=None,high=False,last_order=o['order_id'],filters={})
            return result('Order placed! Track '+o['order_id']+'.','order',order=o)
        if t in ('no','nahi','not now'):
            save(pending=None,high=False);return result('No order placed. Your cart is still available.')
        if re.search(r'\b(track|status|cancel)\b',t):
            oid=re.search(r'\bO[0-9a-f]{16}\b',text,re.I)
            oid=oid[0].upper() if oid else state.get('last_order')
            if not oid:return result('Which order ID should I use?','clarify')
            o=call('cancel_order' if 'cancel' in t else 'track_order',order_id=oid)
            return result('Order '+oid+': '+o['status'],'order',order=o)
        if 'clear cart' in t:call('clear_cart');save(pending=None,filters={});return result('Cart cleared.')
        if t in ('cart','view cart','checkout','preview','review order'):return show()
        cart=call('view_cart')
        if 'usual' in t:
            old=c.history(uid)
            if not old:return result('No previous orders yet. What cuisine would you like?','clarify')
            for item in old[0]['items']:call('add_to_cart',dish_id=item['id'],quantity=item['quantity'])
            return show()
        f=parse(text);extra=extra or {}
        for k,v in extra.items():
            if k not in f or (k=='quantity' and f[k]==1):f[k]=v
        n=f.pop('quantity',1);n=max(1,min(100,n if type(n)==int else 1))
        if re.search(r'\b(make it|change quantity)\b',t):
            if len(cart['items'])!=1:return result('Which dish should I change to that quantity?','clarify')
            if cart['items'][0]['line_total']/cart['items'][0]['quantity']*n>state.get('filters',{}).get('max_price',p.budget):return result('That quantity exceeds your requested budget. What is your new limit?','clarify')
            call('update_cart',dish_id=cart['items'][0]['id'],quantity=n);return show()
        swap='swap' in t or 'less spicy' in t
        if swap and len(cart['items'])!=1:return result('Which cart item should I replace?','clarify')
        if t in ('something nice','food','hungry','order food','something tasty','kuch acha','hi','hello'):return result('What cuisine or dish are you in the mood for?','clarify')
        if ('prawn' in t and 'shellfish' in p.allergens) or ('egg fried rice' in t and ('egg' in p.allergens or p.diet in ('veg','jain'))):
            return result('That dish conflicts with your diet or allergy profile. I can find a safe alternative. Would you like rice or another dish?','refuse')
        if f.get('cuisine')=='Chinese' and 'soy' in p.allergens:
            return result('Chinese dishes may contain soy. I cannot guarantee cross-contact safety. Would you like another cuisine?','refuse')
        prev=state.get('filters',{}) if swap else {}
        f={**prev,**f}
        if swap:f.pop('food',None);f.pop('spice_level',None);n=cart['items'][0]['quantity']
        cap=min(p.budget,f.get('max_price',p.budget)) if isinstance(f.get('max_price',p.budget),int) else p.budget
        remaining=cap-(0 if swap else cart['total'])
        if n>=8 and cap<2000:return result('A group order may exceed ₹2,000 and your budget. Please review a higher budget in your profile; I will ask for additional approval above ₹2,000.','high_budget')
        if remaining<n:return result('Your cart has reached the budget. Remove an item or clarify your budget.','clarify')
        if not f and not swap and not re.search(r'lunch|dinner|breakfast|order|food|meal|khaana|khana',t):return result('What dish or cuisine would you like?','clarify')
        filters={k:v for k,v in f.items() if k in ['diet','max_eta','exclude_allergens','spice_level','cuisine']}
        filters['max_price']=remaining//n;filters['limit']=100
        if f.get('food'):filters['query']=f['food']
        if f.get('restaurant'):filters['query']=f['restaurant']
        found=call('search_restaurants',**filters)
        candidates=found['dishes']
        if f.get('dessert'):candidates=[d for d in candidates if any(x in d['name'].lower() for x in DESSERT)]
        if f.get('food') and f.get('restaurant'):candidates=[d for d in candidates if f['food'] in d['name'].lower()]
        if swap:candidates=[d for d in candidates if d['spice_level']<cart['items'][0]['spice_level'] and d['id']!=cart['items'][0]['id']]
        if f.get('light'):candidates.sort(key=lambda d:(not any(x in d['name'].lower() for x in ['salad','idli','khichdi','sprouts']),d['price']))
        if not candidates:return result('No safe match meets these constraints. Would you like to adjust the dish, time or budget?','clarify')
        d=candidates[0];call('get_menu',restaurant_id=d['restaurant_id'])
        if swap:call('update_cart',dish_id=d['id'],quantity=n,replace_id=cart['items'][0]['id'])
        else:call('add_to_cart',dish_id=d['id'],quantity=n)
        save(filters=f)
        out=show();out['reply']=f"Selected {n} × {d['name']} from {d['restaurant_name']}. "+out['reply'];return out
    except (DomainError,ValueError,TypeError,KeyError) as e:return result(str(e),'refuse')
    finally:uid_var.reset(mark)
