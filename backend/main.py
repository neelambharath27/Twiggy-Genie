from contextlib import asynccontextmanager
import asyncio, json, os
from pathlib import Path
from typing import Annotated
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.routing import Mount
from .store import Profile, create, login, authenticate, init, user, DomainError
from .mcp_server import mcp, BearerMCP, TOOLS, uid_var
from . import commerce as c
from .agent import run, llm_parse
mcp_app=mcp.streamable_http_app()
@asynccontextmanager
async def lifespan(app):
    init()
    async with mcp.session_manager.run():yield
app=FastAPI(title='Twiggy Commerce API',version='1.0.0',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=os.getenv('CORS_ORIGINS','http://localhost:5173,http://127.0.0.1:5173').split(','),allow_methods=['GET','POST','PUT','DELETE','OPTIONS'],allow_headers=['Authorization','Content-Type'])
@app.exception_handler(DomainError)
async def error(request,exc):return JSONResponse({'detail':str(exc)},status_code=400)
def auth(request:Request):
    h=request.headers.get('authorization','')
    uid=authenticate(h[7:] if h.lower().startswith('bearer ') else '')
    if not uid:raise HTTPException(401,'Invalid bearer token')
    return uid
UID=Annotated[str,Depends(auth)]
class Signup(BaseModel):
    email:str=Field(min_length=5,max_length=200,pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
    password:str=Field(min_length=8,max_length=200)
    profile:Profile
class Login(BaseModel):
    email:str=Field(max_length=200)
    password:str=Field(max_length=200)
class Message(BaseModel):message:str=Field(min_length=1,max_length=2000)
class ToolArgs(BaseModel):arguments:dict=Field(default_factory=dict)
@app.get('/api/health')
def health():return {'status':'ok','restaurants':len(c.R),'dishes':len(c.D)}
@app.post('/api/eval/token')
def evaluation(p:Profile):
    if os.getenv('ENABLE_EVAL_TOKEN','true').lower()!='true':raise HTTPException(403,'Eval disabled')
    return {'token':create(p)}
@app.post('/api/auth/signup')
def signup(a:Signup):return {'token':create(a.profile,a.email,a.password)}
@app.post('/api/auth/login')
def signin(a:Login):return {'token':login(a.email,a.password)}
@app.get('/api/profile')
def profile(uid:UID):
    with user(uid) as(p,s):return p
@app.put('/api/profile')
def update_profile(p:Profile,uid:UID):
    with user(uid,True) as(old,s):
        if old.model_dump()!=p.model_dump():
            s['cart']={};s['preview']=None;s['chat']={}
        for k,v in p.model_dump().items():setattr(old,k,v)
    return p
@app.get('/api/restaurants')
def search(uid:UID,query:str='',cuisine:str|None=None,max_price:int|None=None,min_rating:float|None=None,max_eta:int|None=None,veg:bool|None=None):
    return c.search(uid,query,cuisine,veg=veg,max_price=max_price,min_rating=min_rating,max_eta=max_eta)
@app.get('/api/restaurants/{restaurant_id}/menu')
def menu(restaurant_id:str,uid:UID):return c.menu(uid,restaurant_id)
@app.get('/api/cart')
def cart(uid:UID):return c.view(uid)
@app.get('/api/orders')
def orders(uid:UID):return c.history(uid)
@app.post('/api/tools/{name}')
def tool(name:str,a:ToolArgs,uid:UID):
    if name not in TOOLS:raise HTTPException(404,'Unknown tool')
    # Validate using the SDK-generated schema, including quantity/range constraints.
    from pydantic import ValidationError
    mark=uid_var.set(uid)
    try:
        tool=mcp._tool_manager.get_tool(name)
        args=tool.fn_metadata.arg_model.model_validate(a.arguments).model_dump()
        return TOOLS[name](**args)
    except (ValueError,TypeError,ValidationError) as e:raise HTTPException(422,str(e))
    finally:uid_var.reset(mark)
@app.post('/api/chat')
async def chat(a:Message,uid:UID):
    extra,used=await llm_parse(a.message)
    result=await asyncio.to_thread(run,uid,a.message,extra)
    return {**result,'llm_used':used}
@app.post('/api/chat/stream')
async def chat_stream(a:Message,uid:UID):
    async def events():
        def ev(obj):return 'data: '+json.dumps(obj,ensure_ascii=False)+'\n\n'
        yield ev({'type':'status','text':'Genie is checking your request…'})
        extra,used=await llm_parse(a.message)
        loop=asyncio.get_running_loop();queue=asyncio.Queue()
        def notify(row):loop.call_soon_threadsafe(queue.put_nowait,{'type':'tool',**row})
        async def worker():
            try:return await asyncio.to_thread(run,uid,a.message,extra,notify)
            finally:await queue.put(None)
        task=asyncio.create_task(worker())
        while True:
            row=await queue.get()
            if row is None:break
            yield ev(row)
        out=await task
        for word in out['reply'].split(' '):
            yield ev({'type':'delta','text':word+' '});await asyncio.sleep(.013)
        yield ev({'type':'done',**out,'llm_used':used})
    return StreamingResponse(events(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
@app.get('/api/orders/{oid}/stream')
async def tracking(oid:str,request:Request,uid:UID):
    c.track(uid,oid)
    async def events():
        last=None
        while not await request.is_disconnected():
            o=await asyncio.to_thread(c.track,uid,oid)
            if last!=o['status']:yield 'data: '+json.dumps(o)+'\n\n';last=o['status']
            if last in ['DELIVERED','CANCELLED']:break
            await asyncio.sleep(2)
    return StreamingResponse(events(),media_type='text/event-stream')
dist=Path(__file__).resolve().parents[1]/'frontend'/'dist'
if dist.exists():
    app.mount('/assets',StaticFiles(directory=dist/'assets'),name='assets')
    @app.get('/')
    def index():return FileResponse(dist/'index.html')
else:
    @app.get('/')
    def index():return {'message':'Start frontend with npm run dev or build frontend first.','docs':'/docs','mcp':'/mcp'}
app.router.routes.append(Mount('/',app=BearerMCP(mcp_app)))
