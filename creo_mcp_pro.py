import os,subprocess,secrets,pathlib,creopyson,sys,threading,time,hashlib,json,uuid
root=pathlib.Path(__file__).resolve().parent
common=pathlib.Path(r'D:\Program Files\CREO2027\Creo 2027.2.0.0\Common Files')
arch=common/'x86e_win64'
def connect():
 global proc
 key=secrets.token_hex(24)
 env=os.environ.copy();env.update(PTCNMSPORT=os.getenv("PTCNMSPORT","21239"),PATH=f"{arch}/lib;{arch}/obj;"+os.environ['PATH'],SystemRoot=os.environ['SystemRoot'],TEMP=os.environ['TEMP'],USERPROFILE=os.environ['USERPROFILE'],LOCAL_KEY=key,PRO_COMM_MSG_EXE=str(arch/'obj/pro_comm_msg.exe'))
 proc=subprocess.Popen([root/'jre/bin/java.exe','-Dsli.jlink.timeout=200','--enable-native-access=ALL-UNNAMED','-cp',f'.;*;{common}/text/java/pfcasync.jar','com.simplifiedlogic.nitro.jshell.Local'],env=env,cwd=root,stdin=-1,stdout=-1,creationflags=subprocess.CREATE_NO_WINDOW)
 for line in proc.stdout:
  if line.startswith(b'PORT='):break
 else:raise RuntimeError('Java startup failed')
 threading.Thread(target=lambda:proc.stdout.read(),daemon=True).start()
 c=creopyson.Client()
 c.server=f'http://127.0.0.1:{int(line[5:])}/{key}'
 c.connect()
 return c

import inspect,typing,atexit
from mcp.server.fastmcp import FastMCP
os.environ['NO_PROXY']='localhost,127.0.0.1'
server=FastMCP('creo_mcp_pro')
__version__='1.4.0'
proc=None
client=None
lock=threading.RLock()
def shutdown():
 if proc and proc.poll() is None:
  proc.stdin.close()
  try:proc.wait(timeout=3)
  except subprocess.TimeoutExpired:proc.terminate()
atexit.register(shutdown)
def invoke(name,/,**kw):
 global client
 with lock:
  if name=="file_open":
   for flag in ("activate","display"):
    if kw.get(flag) is None:kw[flag]=False
  if name=="file_assemble" and kw.get("package_assembly") is None and not kw.get("constraints"):kw["package_assembly"]=True
  if client is None or proc is None or proc.poll()!=None:
   shutdown()
   client=None
   client=connect()
  return getattr(client,name)(**kw)

def run_journal_dir():
 p=pathlib.Path(os.getenv('CREO_MCP_PRO_RUNS',str(pathlib.Path.home()/'.creo_mcp_pro'/'runs')))
 p.mkdir(parents=True,exist_ok=True)
 return p

def append_journal(run_id,record):
 p=run_journal_dir()/(run_id+'.jsonl')
 with p.open('a',encoding='utf-8') as f:
  f.write(json.dumps(record,ensure_ascii=False,default=str)+'\n')
  f.flush();os.fsync(f.fileno())
 return str(p)
catalog={}
def register(name,fn):
 sig=inspect.signature(fn)
 params=list(sig.parameters.values())[1:]
 def call(**kw):
  if name=='file_open':
   kw.setdefault('display',False);kw.setdefault('activate',False)

  result=invoke(name,**kw)
  return {'completed':True} if result is None else result
 call.__signature__=inspect.Signature([p.replace(annotation=typing.Any) for p in params])
 call.__annotations__={p.name:typing.Any for p in params}
 call.__name__=name
 doc=inspect.getdoc(fn) or name
 if name=='file_open':doc+=' MCP default: display=False and activate=False to avoid unnecessary window operations. Pass true explicitly when UI display is needed.'
 if name=='file_assemble':doc+=' MCP default: package_assembly=True so an unconstrained insert does not open an interactive placement prompt.'
 catalog[name]=str(call.__signature__)
 server.tool(name=name,description=doc[:1800])(call)
for name,fn in inspect.getmembers(creopyson.Client,inspect.isfunction):
 if name.startswith(('_','windchill_')) or name in 'connect disconnect start_creo kill_creo stop_creo creo_delete_files creo_rmdir interface_mapkey server_pwd'.split():continue
 register(name,fn)
@server.tool()
def session_summary():
 """Read current Creo directory, loaded file count and active model."""
 with lock:
  return dict(directory=invoke('creo_pwd'),loaded=len(invoke('file_list')),active=invoke('file_get_active').get('file'))
@server.tool()
def batch_edit(steps:list[dict],apply:bool=False):
 """Validate up to five steps, or explicitly apply them serially with a durable per-step journal. No automatic retry or rollback. Allowed tools dimension_set, parameter_set, familytable_set_cell, file_assemble, file_regenerate."""
 with lock:
  if len(steps)>5:raise ValueError('Maximum five edits per batch. Split into checkpointed batches.')
  if len(json.dumps(steps,ensure_ascii=False,default=str))>100_000:raise ValueError('Batch payload exceeds 100 KB. Split it into smaller batches.')
  for step in steps:
   n=step['tool']
   if n not in ('dimension_set','parameter_set','familytable_set_cell','file_assemble','file_regenerate'):raise ValueError(n)
   inspect.signature(getattr(creopyson.Client,n)).bind(None,**step['args'])
  run_id=uuid.uuid4().hex
  journal=append_journal(run_id,{'event':'batch_started','time':time.time(),'count':len(steps),'apply':apply,'steps':steps})
  if apply:
   for i,step in enumerate(steps):
    append_journal(run_id,{'event':'step_started','index':i,'tool':step['tool'],'time':time.time()})
    try:
     result=invoke(step['tool'],**step['args'])
     append_journal(run_id,{'event':'step_completed','index':i,'time':time.time(),'result':result})
    except Exception as e:
     append_journal(run_id,{'event':'step_failed','index':i,'time':time.time(),'error':str(e),'automatic_retry':False})
     raise RuntimeError(f'Batch stopped at step {i+1}; no automatic retry. Journal: {journal}. Error: {e}')
  append_journal(run_id,{'event':'batch_completed','time':time.time(),'applied':len(steps) if apply else 0})
  return dict(run_id=run_id,journal=journal,validated=len(steps),applied=len(steps) if apply else 0,automatic_retry=False)

@server.tool()
def run_status(run_id:str):
 """Read a durable batch journal. A started step without a completion must be manually reconciled before retry."""
 base=run_journal_dir().resolve(); candidate=pathlib.Path(run_id)
 if candidate.is_absolute():
  p=candidate.resolve()
  if p.parent!=base:raise ValueError('Journal must be inside the Creo MCP Pro runs directory')
 else:
  if candidate.name!=run_id:raise ValueError('Pass a journal filename or the exact journal path returned by batch_edit')
  p=base/(run_id if run_id.endswith('.jsonl') else run_id+'.jsonl')
 if p.resolve().parent!=base or not __import__('re').fullmatch(r'[0-9a-f]{32}\.jsonl',p.name):raise ValueError('Invalid journal')
 if not p.is_file():raise FileNotFoundError('Run journal not found')
 rows=[json.loads(x) for x in p.read_text('utf8').splitlines() if x.strip()]
 return {'journal':str(p),'events':rows,'needs_reconciliation':any(x['event']=='step_started' for x in rows) and not any(x['event']=='batch_completed' for x in rows)}
@server.tool()
def assembly_report(file_: str = None):
 """Read-only counts, units, hierarchy depth and bounds for an assembly."""
 f=file_ or invoke('file_get_active').get('file')
 tree=invoke('bom_get_paths',file_=f,paths=True,exclude_inactive=True)
 counts={}; levels={}
 def walk(x,d=1):
  if isinstance(x,list):
   for i in x: walk(i,d)
  elif isinstance(x,dict):
   name=x.get('file')
   if name:
    key=name.lower(); counts[key]=counts.get(key,0)+1; levels[str(d)]=levels.get(str(d),0)+1; d+=1
   walk(x.get('children'),d)
 walk(tree)
 return {'file':f,'instances':sum(counts.values()),'unique_files':len(counts),'max_depth':max(map(int,levels),default=0),'by_depth':levels,'quantities':counts,'units':invoke('file_get_length_units',file_=f),'bounds':invoke('geometry_bound_box',file_=f)}

@server.tool()
def session_health():
 """Read-only connection health. Never starts or closes Creo."""
 with lock:
  alive=proc is not None and proc.poll() is None
  try:
   active=invoke('file_get_active') if alive else None
   return {'bridge_process_alive':alive,'creo_reachable':bool(active is not None),'active':active,'auto_start':False,'checked_at':time.time()}
  except Exception as e: return {'bridge_process_alive':alive,'creo_reachable':False,'error':str(e),'auto_start':False,'checked_at':time.time()}

@server.tool()
def config_diagnostics():
 """Inspect the local MCP and Creo configuration without changing it."""
 files=[pathlib.Path(__file__).with_name('config.pro'),pathlib.Path(r'D:\PTC\config.pro'),common/'text/config.pro']
 hits=[]
 for p in files:
  if p.is_file():
   text=p.read_text(errors='ignore')
   for line in text.splitlines():
    if any(x in line.lower() for x in ('allow_deprecated_config','regen_failure_handling','open_protk_signed_apps','open_protk_unsigned_apps')) and not line.lstrip().startswith('!'): hits.append({'file':str(p),'line':line})
 return {'deprecated_options':hits,'safe':not hits,'auto_start':False,'config_files_checked':[str(p) for p in files]}

@server.tool()
def assembly_compare(first:str,second:str):
 """Compare two assemblies by quantities and envelope sizes."""
 a,b=assembly_report(first),assembly_report(second)
 ka,kb=set(a['quantities']),set(b['quantities'])
 return {'first':first,'second':second,'added':{k:b['quantities'][k] for k in kb-ka},'removed':{k:a['quantities'][k] for k in ka-kb},'sizes':[[(x+'max',a['bounds'][x+'max']-a['bounds'][x+'min']) for x in 'xyz'],[(x+'max',b['bounds'][x+'max']-b['bounds'][x+'min']) for x in 'xyz']],'units':[a['units'],b['units']]}
@server.tool()
def rebuild_plan(file_: str = None, output_name: str = 'TR_REBUILT.asm'):
 """Return a non-destructive rebuild plan. This never writes CAD files."""
 return {'source':file_ or invoke('file_get_active').get('file'),'target':output_name,'actions':['copy source to isolated workspace','group chassis, tracks, suspension and drive into subassemblies','rename generated files','regenerate and validate constraints','run bounds, mass, interference and BOM checks'],'requires_apply_confirmation':True}
if __name__=='__main__':server.run()


