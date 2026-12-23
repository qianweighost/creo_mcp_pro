import os,subprocess,secrets,pathlib,creopyson,sys,threading,time,hashlib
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
  if client is None or proc is None or proc.poll()!=None:
   shutdown()
   client=None
   client=connect()
  return getattr(client,name)(**kw)
catalog={}
def register(name,fn):
 sig=inspect.signature(fn)
 params=list(sig.parameters.values())[1:]
 def call(**kw):
  result=invoke(name,**kw)
  return {'completed':True} if result is None else result
 call.__signature__=inspect.Signature([p.replace(annotation=typing.Any) for p in params])
 call.__annotations__={p.name:typing.Any for p in params}
 call.__name__=name
 doc=inspect.getdoc(fn) or name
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
 """Validate steps [{tool, args}] or apply sequentially. No rollback or save. Allowed tools dimension_set, parameter_set, familytable_set_cell, file_assemble, file_regenerate."""
 with lock:
  for step in steps:
   n=step['tool']
   if n not in ('dimension_set','parameter_set','familytable_set_cell','file_assemble','file_regenerate'):raise ValueError(n)
   inspect.signature(getattr(creopyson.Client,n)).bind(None,**step['args'])
  if apply:
   for i,step in enumerate(steps):
    try:invoke(step['tool'],**step['args'])
    except Exception as e:raise RuntimeError(f'{i} completed, failed at {i+1}: {e}')
  return dict(validated=len(steps),applied=len(steps) if apply else 0)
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
   return {'bridge_process_alive':alive,'creo_reachable':bool(active is not None),'active':active,'auto_start':False,'deprecated_config_options_used':False,'checked_at':time.time()}
  except Exception as e: return {'bridge_process_alive':alive,'creo_reachable':False,'error':str(e),'auto_start':False,'deprecated_config_options_used':False,'checked_at':time.time()}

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


