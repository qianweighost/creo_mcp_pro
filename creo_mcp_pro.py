import atexit
import collections
import inspect
import json
import os
import pathlib
import re
import secrets
import subprocess
import threading
import time
import typing
import uuid

import creopyson
from mcp.server.fastmcp import FastMCP

ROOT = pathlib.Path(__file__).resolve().parent
DEFAULT_COMMON_FILES = r'D:\Program Files\CREO2027\Creo 2027.2.0.0\Common Files'
DEFAULT_PTC_CONFIG_PRO = r'D:\PTC\config.pro'
DEFAULT_START_TIMEOUT = 30.0
DEFAULT_SHUTDOWN_GRACE = 3.0
MAX_BATCH_STEPS = 5
MAX_BATCH_PAYLOAD = 100_000
BATCH_TOOLS = ('dimension_set', 'parameter_set', 'familytable_set_cell', 'file_assemble', 'file_regenerate')
EXPORT_TOOL_ARGS = {
    'interface_export_file': 'dirname',
    'interface_export_3dpdf': 'dirname',
    'interface_export_pdf': 'dirname',
    'interface_export_image': None,
    'interface_export_program': None,
    'file_backup': 'target_dir',
}

os.environ['NO_PROXY'] = 'localhost,127.0.0.1'
server = FastMCP('creo_mcp_pro')
__version__ = '1.4.0'
proc = None
client = None
lock = threading.RLock()


def common_files():
    """Creo Common Files directory. Override with CREO_MCP_PRO_COMMON_FILES."""
    return pathlib.Path(os.getenv('CREO_MCP_PRO_COMMON_FILES') or DEFAULT_COMMON_FILES)


def java_executable():
    """Java executable used for the local CREOSON bridge. Override with CREO_MCP_PRO_JAVA."""
    override = os.getenv('CREO_MCP_PRO_JAVA')
    return pathlib.Path(override).expanduser() if override else ROOT / 'jre' / 'bin' / 'java.exe'


def startup_timeout():
    raw = (os.getenv('CREO_MCP_PRO_START_TIMEOUT') or '').strip()
    if not raw:
        return DEFAULT_START_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f'CREO_MCP_PRO_START_TIMEOUT must be a positive number, got {raw!r}') from None
    if not value > 0:
        raise ValueError(f'CREO_MCP_PRO_START_TIMEOUT must be a positive number, got {raw!r}')
    return value


def config_pro_files():
    files = [ROOT / 'config.pro']
    extra = (os.getenv('CREO_MCP_PRO_CONFIG_PRO') or '').strip()
    if extra:
        files += [pathlib.Path(p.strip()).expanduser() for p in extra.split(os.pathsep) if p.strip()]
    else:
        files.append(pathlib.Path(DEFAULT_PTC_CONFIG_PRO))
    files.append(common_files() / 'text' / 'config.pro')
    seen, unique = set(), []
    for path in files:
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def allowed_export_dirs():
    raw = os.getenv('CREO_MCP_PRO_EXPORT_DIRS') or ''
    dirs = []
    for part in raw.split(os.pathsep):
        part = part.strip()
        if part:
            dirs.append(os.path.realpath(os.path.expandvars(os.path.expanduser(part))))
    return dirs


def _within_dir(target, roots):
    norm = os.path.normcase(os.path.realpath(str(target)))
    for root in roots:
        root_norm = os.path.normcase(os.path.realpath(root))
        try:
            if os.path.commonpath([norm, root_norm]) == root_norm:
                return True
        except ValueError:
            continue
    return False


def _resolve_path(value, base):
    p = pathlib.Path(os.path.expandvars(os.path.expanduser(str(value))))
    if not p.is_absolute():
        p = pathlib.Path(base) / p
    return pathlib.Path(os.path.realpath(str(p)))


def _guard_export_dir(name, kw):
    allowed = allowed_export_dirs()
    if not allowed:
        return
    cwd = client.creo_pwd() or os.getcwd()
    if name == 'file_backup':
        dest = _resolve_path(kw['target_dir'], cwd)
    elif name == 'interface_export_program':
        dest = _resolve_path(cwd, os.getcwd())
    else:
        base = cwd
        dirname = kw.get('dirname') if name != 'interface_export_image' else None
        if dirname:
            base = _resolve_path(dirname, cwd)
        filename = kw.get('filename')
        if filename:
            dest = _resolve_path(filename, base).parent
        else:
            dest = _resolve_path(base, cwd)
    if not _within_dir(dest, allowed):
        raise PermissionError(f"{name}: destination {str(dest)!r} is outside CREO_MCP_PRO_EXPORT_DIRS ({os.pathsep.join(allowed)})")


def _stop_process(p, grace=DEFAULT_SHUTDOWN_GRACE):
    try:
        if p.stdin is not None:
            p.stdin.close()
    except (OSError, ValueError):
        pass
    try:
        if p.poll() is None:
            p.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        try:
            p.terminate()
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
                p.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                pass
        except OSError:
            pass
    except OSError:
        pass


def _close_stream(stream):
    try:
        if stream is not None:
            stream.close()
    except (OSError, ValueError):
        pass


def shutdown():
    global proc, client
    p, proc = proc, None
    client = None
    if p is None:
        return
    _stop_process(p)
    _close_stream(p.stdout)


atexit.register(shutdown)


def connect():
    global proc
    java = java_executable()
    if not java.is_file():
        raise RuntimeError(f'Java executable not found: {java}. Install the bundled JRE or set CREO_MCP_PRO_JAVA.')
    common = common_files()
    arch = common / 'x86e_win64'
    key = secrets.token_hex(24)
    timeout = startup_timeout()
    env = os.environ.copy()
    env.update(
        PTCNMSPORT=os.getenv('PTCNMSPORT', '21239'),
        PATH=f'{arch}/lib;{arch}/obj;' + os.environ.get('PATH', ''),
        SystemRoot=os.environ.get('SystemRoot', r'C:\Windows'),
        TEMP=os.environ.get('TEMP', os.path.expanduser('~')),
        USERPROFILE=os.environ.get('USERPROFILE', os.path.expanduser('~')),
        LOCAL_KEY=key,
        PRO_COMM_MSG_EXE=f'{arch}/obj/pro_comm_msg.exe',
    )
    command = [
        str(java),
        '-Dsli.jlink.timeout=200',
        '--enable-native-access=ALL-UNNAMED',
        '-cp',
        f'.;*;{common}/text/java/pfcasync.jar',
        'com.simplifiedlogic.nitro.jshell.Local',
    ]
    creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    p = subprocess.Popen(command, env=env, cwd=ROOT, stdin=-1, stdout=-1, stderr=subprocess.STDOUT, creationflags=creationflags)

    port_found = threading.Event()
    port_line = []
    recent = collections.deque(maxlen=12)

    def pump():
        try:
            for raw in iter(p.stdout.readline, b''):
                text = raw.decode('utf-8', 'replace').rstrip()
                if not port_line and text.startswith('PORT='):
                    port_line.append(text)
                    port_found.set()
                elif not port_line:
                    recent.append(text)
        except (OSError, ValueError):
            pass
        finally:
            port_found.set()

    threading.Thread(target=pump, daemon=True).start()
    ready = port_found.wait(timeout)
    if not ready or not port_line:
        if not ready:
            _stop_process(p, grace=0.5)
            reason = f'timed out after {timeout:g}s waiting for PORT='
        else:
            try:
                code = p.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                code = p.poll()
            _stop_process(p, grace=0.5)
            reason = f'exited with code {code}' if code is not None else 'closed output before announcing PORT='
        _close_stream(p.stdout)
        detail = '; '.join(x for x in recent if x)
        raise RuntimeError(f'Java startup failed: {reason}.' + (f' Recent output: {detail}' if detail else ''))

    match = re.fullmatch(r'PORT=(\d+)', port_line[0].strip())
    if not match or not 1 <= int(match.group(1)) <= 65535:
        _stop_process(p, grace=0.5)
        _close_stream(p.stdout)
        raise RuntimeError(f'Java startup returned an invalid port line: {port_line[0]!r}')
    port = int(match.group(1))
    try:
        c = creopyson.Client()
        c.server = f'http://127.0.0.1:{port}/{key}'
        c.connect()
    except Exception as e:
        _stop_process(p, grace=1.0)
        _close_stream(p.stdout)
        raise RuntimeError(f'Failed to connect to the CREOSON bridge at 127.0.0.1:{port}: {e}') from e
    proc = p
    return c


def invoke(name, /, **kw):
    global client
    with lock:
        if name == 'file_open':
            for flag in ('activate', 'display'):
                if kw.get(flag) is None:
                    kw[flag] = False
        if name == 'file_assemble' and kw.get('package_assembly') is None and not kw.get('constraints'):
            kw['package_assembly'] = True
        if client is None or proc is None or proc.poll() is not None:
            shutdown()
            client = connect()
        if name in EXPORT_TOOL_ARGS:
            _guard_export_dir(name, kw)
        return getattr(client, name)(**kw)


def _bind_tool(name, sig, kw):
    try:
        sig.bind(None, **kw)
    except TypeError as e:
        raise TypeError(f'{name}: {e}') from None


catalog = {}


def register(name, fn):
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())[1:]

    def call(**kw):
        _bind_tool(name, sig, kw)
        if name == 'file_open':
            kw.setdefault('display', False)
            kw.setdefault('activate', False)
        result = invoke(name, **kw)
        return {'completed': True} if result is None else result

    call.__signature__ = inspect.Signature([p.replace(annotation=typing.Any) for p in params])
    call.__annotations__ = {p.name: typing.Any for p in params}
    call.__name__ = name
    doc = inspect.getdoc(fn) or name
    if name == 'file_open':
        doc += ' MCP default: display=False and activate=False to avoid unnecessary window operations. Pass true explicitly when UI display is needed.'
    if name == 'file_assemble':
        doc += ' MCP default: package_assembly=True so an unconstrained insert does not open an interactive placement prompt.'
    catalog[name] = str(call.__signature__)
    server.tool(name=name, description=doc[:1800])(call)


for name, fn in inspect.getmembers(creopyson.Client, inspect.isfunction):
    if name.startswith(('_', 'windchill_')) or name in 'connect disconnect start_creo kill_creo stop_creo creo_delete_files creo_rmdir interface_mapkey server_pwd'.split():
        continue
    register(name, fn)


@server.tool()
def session_summary():
    """Read current Creo directory, loaded file count and active model."""
    with lock:
        active = invoke('file_get_active') or {}
        return dict(directory=invoke('creo_pwd'), loaded=len(invoke('file_list') or []), active=active.get('file'))


@server.tool()
def batch_edit(steps: list[dict], apply: bool = False):
    """Validate up to five steps, or explicitly apply them serially with a durable per-step journal. No automatic retry or rollback. Allowed tools dimension_set, parameter_set, familytable_set_cell, file_assemble, file_regenerate."""
    with lock:
        if not isinstance(steps, list):
            raise ValueError('steps must be a list of step objects')
        if len(steps) > MAX_BATCH_STEPS:
            raise ValueError(f'Maximum {MAX_BATCH_STEPS} edits per batch. Split into checkpointed batches.')
        if len(json.dumps(steps, ensure_ascii=False, default=str)) > MAX_BATCH_PAYLOAD:
            raise ValueError('Batch payload exceeds 100 KB. Split it into smaller batches.')
        for i, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                raise ValueError(f'step {i}: must be an object with tool and args')
            n = step.get('tool')
            if n not in BATCH_TOOLS:
                raise ValueError(f'step {i}: tool must be one of {", ".join(BATCH_TOOLS)}; got {n!r}')
            args = step.get('args')
            if not isinstance(args, dict):
                raise ValueError(f'step {i} ({n}): args must be an object')
            _bind_tool(f'step {i} ({n})', inspect.signature(getattr(creopyson.Client, n)), args)
        run_id = uuid.uuid4().hex
        journal = append_journal(run_id, {'event': 'batch_started', 'time': time.time(), 'count': len(steps), 'apply': apply, 'steps': steps})
        if apply:
            for i, step in enumerate(steps):
                append_journal(run_id, {'event': 'step_started', 'index': i, 'tool': step['tool'], 'time': time.time()})
                try:
                    result = invoke(step['tool'], **step['args'])
                    append_journal(run_id, {'event': 'step_completed', 'index': i, 'time': time.time(), 'result': result})
                except Exception as e:
                    append_journal(run_id, {'event': 'step_failed', 'index': i, 'time': time.time(), 'error': str(e), 'automatic_retry': False})
                    raise RuntimeError(f'Batch stopped at step {i+1}; no automatic retry. Journal: {journal}. Error: {e}')
        append_journal(run_id, {'event': 'batch_completed', 'time': time.time(), 'applied': len(steps) if apply else 0})
        return dict(run_id=run_id, journal=journal, validated=len(steps), applied=len(steps) if apply else 0, automatic_retry=False)


@server.tool()
def run_status(run_id: str):
    """Read a durable batch journal. A started step without a completion must be manually reconciled before retry."""
    base = run_journal_dir().resolve()
    candidate = pathlib.Path(run_id)
    if candidate.is_absolute():
        p = candidate.resolve()
        if p.parent != base:
            raise ValueError('Journal must be inside the Creo MCP Pro runs directory')
    else:
        if candidate.name != run_id:
            raise ValueError('Pass a journal filename or the exact journal path returned by batch_edit')
        p = base / (run_id if run_id.endswith('.jsonl') else run_id + '.jsonl')
    if p.resolve().parent != base or not re.fullmatch(r'[0-9a-f]{32}\.jsonl', p.name):
        raise ValueError('Invalid journal')
    if not p.is_file():
        raise FileNotFoundError('Run journal not found')
    try:
        rows = [json.loads(x) for x in p.read_text('utf8').splitlines() if x.strip()]
    except json.JSONDecodeError as e:
        raise ValueError(f'Corrupt journal {p.name}: {e}') from None
    return {'journal': str(p), 'events': rows, 'needs_reconciliation': any(x.get('event') == 'step_started' for x in rows) and not any(x.get('event') == 'batch_completed' for x in rows)}


def run_journal_dir():
    p = pathlib.Path(os.getenv('CREO_MCP_PRO_RUNS', str(pathlib.Path.home() / '.creo_mcp_pro' / 'runs')))
    p.mkdir(parents=True, exist_ok=True)
    return p


def append_journal(run_id, record):
    p = run_journal_dir() / (run_id + '.jsonl')
    with p.open('a', encoding='utf-8') as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + '\n')
        f.flush()
        os.fsync(f.fileno())
    return str(p)


@server.tool()
def assembly_report(file_: str = None):
    """Read-only counts, units, hierarchy depth and bounds for an assembly."""
    f = file_ or invoke('file_get_active').get('file')
    tree = invoke('bom_get_paths', file_=f, paths=True, exclude_inactive=True)
    counts = {}
    levels = {}

    def walk(x, d=1):
        if isinstance(x, list):
            for i in x:
                walk(i, d)
        elif isinstance(x, dict):
            name = x.get('file')
            if name:
                key = name.lower()
                counts[key] = counts.get(key, 0) + 1
                levels[str(d)] = levels.get(str(d), 0) + 1
                d += 1
            walk(x.get('children'), d)

    walk(tree)
    return {'file': f, 'instances': sum(counts.values()), 'unique_files': len(counts), 'max_depth': max(map(int, levels), default=0), 'by_depth': levels, 'quantities': counts, 'units': invoke('file_get_length_units', file_=f), 'bounds': invoke('geometry_bound_box', file_=f)}


@server.tool()
def session_health():
    """Read-only connection health. Never starts or closes Creo."""
    with lock:
        alive = proc is not None and proc.poll() is None
        try:
            active = invoke('file_get_active') if alive else None
            return {'bridge_process_alive': alive, 'creo_reachable': bool(active is not None), 'active': active, 'auto_start': False, 'checked_at': time.time()}
        except Exception as e:
            return {'bridge_process_alive': alive, 'creo_reachable': False, 'error': str(e), 'auto_start': False, 'checked_at': time.time()}


@server.tool()
def config_diagnostics():
    """Inspect the local MCP and Creo configuration without changing it."""
    files = config_pro_files()
    hits = []
    for p in files:
        if p.is_file():
            text = p.read_text(errors='ignore')
            for line in text.splitlines():
                if any(x in line.lower() for x in ('allow_deprecated_config', 'regen_failure_handling', 'open_protk_signed_apps', 'open_protk_unsigned_apps')) and not line.lstrip().startswith('!'):
                    hits.append({'file': str(p), 'line': line})
    return {'deprecated_options': hits, 'safe': not hits, 'auto_start': False, 'config_files_checked': [str(p) for p in files]}


@server.tool()
def assembly_compare(first: str, second: str):
    """Compare two assemblies by quantities and envelope sizes."""
    a, b = assembly_report(first), assembly_report(second)
    ka, kb = set(a['quantities']), set(b['quantities'])
    return {'first': first, 'second': second, 'added': {k: b['quantities'][k] for k in kb - ka}, 'removed': {k: a['quantities'][k] for k in ka - kb}, 'sizes': [[(x + 'max', a['bounds'][x + 'max'] - a['bounds'][x + 'min']) for x in 'xyz'], [(x + 'max', b['bounds'][x + 'max'] - b['bounds'][x + 'min']) for x in 'xyz']], 'units': [a['units'], b['units']]}


@server.tool()
def rebuild_plan(file_: str = None, output_name: str = 'TR_REBUILT.asm'):
    """Return a non-destructive rebuild plan. This never writes CAD files."""
    return {'source': file_ or invoke('file_get_active').get('file'), 'target': output_name, 'actions': ['copy source to isolated workspace', 'group chassis, tracks, suspension and drive into subassemblies', 'rename generated files', 'regenerate and validate constraints', 'run bounds, mass, interference and BOM checks'], 'requires_apply_confirmation': True}


if __name__ == '__main__':
    server.run()
