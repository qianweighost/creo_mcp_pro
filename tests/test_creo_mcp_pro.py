from __future__ import annotations

import collections
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class FakeFastMCP:
    def __init__(self, name):
        self.name = name
        self.tools = {}
        self.descriptions = {}

    def tool(self, name=None, description=None):
        def decorator(fn):
            tool_name = name or fn.__name__
            self.tools[tool_name] = fn
            self.descriptions[tool_name] = description
            return fn

        return decorator

    def run(self):
        pass


class FakeClient:
    instances = []
    connect_error = None
    cwd = ""

    def __init__(self, ip_adress="localhost", port=9056):
        self.server = f"http://{ip_adress}:{port}/creoson"
        self.sessionId = ""
        self.cwd = FakeClient.cwd or str(pathlib.Path.cwd())
        self.calls = []
        FakeClient.instances.append(self)

    def connect(self):
        if FakeClient.connect_error is not None:
            raise FakeClient.connect_error
        self.sessionId = "session-1"

    def _record(self, name, **kw):
        self.calls.append((name, kw))
        return {"tool": name, "args": kw}

    # Excluded plumbing / destructive methods: must never be registered as MCP tools.
    def kill_creo(self):
        return None

    def start_creo(self, path, retries=0, use_desktop=False):
        return None

    def stop_creo(self):
        return None

    def windchill_authorize(self):
        return None

    def _creoson_post(self, command, function, data=None, key_data=None):
        return None

    def creo_pwd(self):
        return self.cwd

    def file_list(self, file_=None):
        return ["ACTIVE.asm"]

    def file_get_active(self):
        return {"file": "ACTIVE.asm"}

    def file_open(self, file_, dirname=None, generic=None, display=None, activate=None, new_window=None, regen_force=None):
        self.calls.append(("file_open", dict(file_=file_, dirname=dirname, generic=generic, display=display, activate=activate, new_window=new_window, regen_force=regen_force)))
        return None

    def file_assemble(self, file_, dirname=None, generic=None, into_asm=None, path=None, ref_model=None, transform=None, constraints=None, package_assembly=None, walk_children=None, assemble_to_root=None, suppress=None):
        return self._record("file_assemble", file_=file_, dirname=dirname, generic=generic, into_asm=into_asm, path=path, ref_model=ref_model, transform=transform, constraints=constraints, package_assembly=package_assembly, walk_children=walk_children, assemble_to_root=assemble_to_root, suppress=suppress)

    def dimension_set(self, name, value, file_=None, encoded=None):
        return self._record("dimension_set", name=name, value=value, file_=file_, encoded=encoded)

    def parameter_set(self, name, value=None, file_=None, type_=None, encoded=None, designate=None, description=None, no_create=None):
        return self._record("parameter_set", name=name, value=value, file_=file_, type_=type_, encoded=encoded, designate=designate, description=description, no_create=no_create)

    def familytable_set_cell(self, instance, colid, value, file_=None):
        return self._record("familytable_set_cell", instance=instance, colid=colid, value=value, file_=file_)

    def file_regenerate(self, file_=None, display=None):
        return self._record("file_regenerate", file_=file_, display=display)

    def interface_export_file(self, file_type, file_=None, filename=None, dirname=None, geom_flags=None, advanced=None):
        return self._record("interface_export_file", file_type=file_type, file_=file_, filename=filename, dirname=dirname, geom_flags=geom_flags, advanced=advanced)

    def interface_export_3dpdf(self, file_=None, filename=None, dirname=None, height=None, width=None, dpi=None, use_drawing_settings=None, sheet_range="all"):
        return self._record("interface_export_3dpdf", file_=file_, filename=filename, dirname=dirname, height=height, width=width, dpi=dpi, use_drawing_settings=use_drawing_settings, sheet_range=sheet_range)

    def interface_export_pdf(self, file_=None, filename=None, dirname=None, height=None, width=None, dpi=None, use_drawing_settings=None, sheet_range="all"):
        return self._record("interface_export_pdf", file_=file_, filename=filename, dirname=dirname, height=height, width=width, dpi=dpi, use_drawing_settings=use_drawing_settings, sheet_range=sheet_range)

    def interface_export_image(self, file_type, file_=None, filename=None, height=None, width=None, dpi=None, depth=None):
        return self._record("interface_export_image", file_type=file_type, file_=file_, filename=filename, height=height, width=width, dpi=dpi, depth=depth)

    def interface_export_program(self, file_=None):
        return self._record("interface_export_program", file_=file_)

    def file_backup(self, target_dir, file_=None):
        return self._record("file_backup", target_dir=target_dir, file_=file_)


def _load_module():
    fake_mcp = types.ModuleType("mcp")
    fake_server = types.ModuleType("mcp.server")
    fake_fastmcp = types.ModuleType("mcp.server.fastmcp")
    fake_fastmcp.FastMCP = FakeFastMCP
    fake_mcp.server = fake_server
    fake_server.fastmcp = fake_fastmcp

    fake_creopyson = types.ModuleType("creopyson")
    fake_creopyson.Client = FakeClient

    sys.modules["mcp"] = fake_mcp
    sys.modules["mcp.server"] = fake_server
    sys.modules["mcp.server.fastmcp"] = fake_fastmcp
    sys.modules["creopyson"] = fake_creopyson

    spec = importlib.util.spec_from_file_location("creo_mcp_pro_github_under_test", ROOT / "creo_mcp_pro.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


mod = _load_module()


class FakeStdin:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeStdout:
    def __init__(self, lines=(), block=False):
        self.lines = collections.deque(lines)
        self.block = block
        self.release = threading.Event()
        self.closed = False

    def readline(self):
        if self.lines:
            return self.lines.popleft()
        if self.block:
            self.release.wait(5)
        return b""

    def close(self):
        self.closed = True
        self.release.set()


class FakeProc:
    def __init__(self, lines=(), block=False, exit_code=0, wait_timeout=False):
        self.stdin = FakeStdin()
        self.stdout = FakeStdout(lines, block=block)
        self.exit_code = exit_code
        self.wait_timeout = wait_timeout
        self._poll = None
        self.terminated = False
        self.killed = False
        self.wait_calls = []

    def poll(self):
        return self._poll

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        if self._poll is not None:
            return self._poll
        if self.wait_timeout and not (self.terminated or self.killed):
            raise subprocess.TimeoutExpired("fake", timeout)
        if not self.terminated and not self.killed:
            self._poll = self.exit_code
        return self._poll

    def terminate(self):
        self.terminated = True
        self._poll = -15
        self.stdout.release.set()

    def kill(self):
        self.killed = True
        self._poll = -9
        self.stdout.release.set()


class BaseTest(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.copy()
        mod.shutdown()
        mod.client = None
        mod.proc = None
        FakeClient.instances.clear()
        FakeClient.connect_error = None
        FakeClient.cwd = ""
        for key in (
            "CREO_MCP_PRO_COMMON_FILES",
            "CREO_MCP_PRO_JAVA",
            "CREO_MCP_PRO_CONFIG_PRO",
            "CREO_MCP_PRO_EXPORT_DIRS",
            "CREO_MCP_PRO_RUNS",
            "CREO_MCP_PRO_START_TIMEOUT",
            "PTCNMSPORT",
        ):
            os.environ.pop(key, None)
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="creo-mcp-test-"))
        self.addCleanup(self._cleanup)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.java = self.tmp / "java.exe"
        self.java.write_text("", encoding="utf-8")
        os.environ["CREO_MCP_PRO_JAVA"] = str(self.java)
        os.environ["CREO_MCP_PRO_COMMON_FILES"] = str(self.tmp / "common")
        os.environ["CREO_MCP_PRO_RUNS"] = str(self.tmp / "runs")
        os.environ["CREO_MCP_PRO_START_TIMEOUT"] = "2"
        FakeClient.cwd = str(self.work)

    def _cleanup(self):
        mod.shutdown()
        mod.client = None
        mod.proc = None
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wire_alive(self):
        proc = FakeProc(wait_timeout=False)
        mod.proc = proc
        client = FakeClient()
        client.sessionId = "session-1"
        mod.client = client
        return proc, client


class RegistrationAndValidationTests(BaseTest):
    def test_dynamic_tools_registered_and_exclusions_preserved(self):
        tools = mod.server.tools
        for name in (
            "file_open",
            "file_assemble",
            "dimension_set",
            "parameter_set",
            "familytable_set_cell",
            "file_regenerate",
            "interface_export_file",
            "creo_pwd",
            "session_summary",
            "batch_edit",
            "run_status",
            "assembly_report",
            "assembly_compare",
            "config_diagnostics",
            "session_health",
            "rebuild_plan",
        ):
            self.assertIn(name, tools)
        for name in ("connect", "disconnect", "kill_creo", "start_creo", "stop_creo", "windchill_authorize", "_creoson_post", "creo_delete_files", "server_pwd"):
            self.assertNotIn(name, tools)

    def test_safety_defaults_for_file_open_and_file_assemble(self):
        _, client = self.wire_alive()
        tools = mod.server.tools
        self.assertIn("MCP default: display=False", mod.server.descriptions["file_open"])
        self.assertIn("package_assembly=True", mod.server.descriptions["file_assemble"])

        self.assertEqual(tools["file_open"](file_="PART.PRT"), {"completed": True})
        self.assertEqual(client.calls[-1][1]["display"], False)
        self.assertEqual(client.calls[-1][1]["activate"], False)

        tools["file_open"](file_="PART.PRT", display=True, activate=True)
        self.assertEqual((client.calls[-1][1]["display"], client.calls[-1][1]["activate"]), (True, True))

        tools["file_open"](file_="PART.PRT", display=None)
        self.assertEqual(client.calls[-1][1]["display"], False)

        tools["file_assemble"](file_="PART.PRT")
        self.assertIs(client.calls[-1][1]["package_assembly"], True)

        tools["file_assemble"](file_="PART.PRT", constraints=["c1"])
        self.assertIsNone(client.calls[-1][1]["package_assembly"])

        tools["file_assemble"](file_="PART.PRT", package_assembly=False)
        self.assertIs(client.calls[-1][1]["package_assembly"], False)

        tools["file_assemble"](file_="PART.PRT", package_assembly=True, constraints=["c1"])
        self.assertIs(client.calls[-1][1]["package_assembly"], True)

    def test_argument_validation_precedes_bridge_start(self):
        tools = mod.server.tools
        with mock.patch.object(mod, "connect", side_effect=AssertionError("must not connect")):
            with self.assertRaises(TypeError) as ctx:
                tools["file_open"](file_="X.PRT", bogus=1)
            self.assertIn("file_open", str(ctx.exception))
            self.assertIn("unexpected keyword", str(ctx.exception))

            with self.assertRaises(TypeError) as ctx:
                tools["dimension_set"](name="D1")
            self.assertIn("dimension_set", str(ctx.exception))
            self.assertIn("missing a required argument", str(ctx.exception))

            with self.assertRaises(TypeError):
                tools["file_open"]()
        self.assertIsNone(mod.client)
        self.assertIsNone(mod.proc)


class ConnectTests(BaseTest):
    def test_connect_success_sets_env_and_server_url(self):
        os.environ["PTCNMSPORT"] = "22222"
        proc = FakeProc([b"[bridge] starting\n", b"PORT=54321\n"], exit_code=0)
        with mock.patch.object(mod.subprocess, "Popen", return_value=proc) as popen:
            client = mod.connect()
        self.assertIs(mod.proc, proc)
        self.assertEqual(client.sessionId, "session-1")
        args, kwargs = popen.call_args
        command, env = args[0], kwargs["env"]
        key = env["LOCAL_KEY"]
        self.assertEqual(len(key), 48)
        self.assertEqual(client.server, f"http://127.0.0.1:54321/{key}")
        self.assertEqual(env["PTCNMSPORT"], "22222")
        common = self.tmp / "common"
        arch = common / "x86e_win64"
        self.assertEqual(env["PRO_COMM_MSG_EXE"], f"{arch}/obj/pro_comm_msg.exe")
        self.assertIn(f"{arch}/lib;{arch}/obj;", env["PATH"])
        self.assertEqual(kwargs["cwd"], mod.ROOT)
        self.assertEqual(kwargs["stderr"], mod.subprocess.STDOUT)
        self.assertIn(f".;*;{common}/text/java/pfcasync.jar", command)
        self.assertIn("--enable-native-access=ALL-UNNAMED", command)
        self.assertEqual(command[-1], "com.simplifiedlogic.nitro.jshell.Local")

        mod.shutdown()
        self.assertTrue(proc.stdin.closed)
        self.assertTrue(proc.stdout.closed)
        self.assertIsNone(mod.proc)
        self.assertIsNone(mod.client)

    def test_connect_default_ptc_port(self):
        proc = FakeProc([b"PORT=12345\n"])
        with mock.patch.object(mod.subprocess, "Popen", return_value=proc) as popen:
            mod.connect()
        self.assertEqual(popen.call_args.kwargs["env"]["PTCNMSPORT"], "21239")

    def test_connect_timeout_stops_process(self):
        os.environ["CREO_MCP_PRO_START_TIMEOUT"] = "0.1"
        proc = FakeProc(block=True, wait_timeout=True)
        with mock.patch.object(mod.subprocess, "Popen", return_value=proc):
            with self.assertRaises(RuntimeError) as ctx:
                mod.connect()
        self.assertIn("timed out after 0.1s waiting for PORT=", str(ctx.exception))
        self.assertTrue(proc.terminated)
        self.assertTrue(proc.stdin.closed)
        self.assertTrue(proc.stdout.closed)
        self.assertIsNone(mod.proc)
        self.assertIsNone(mod.client)

    def test_connect_early_exit_reports_exit_code_and_output(self):
        proc = FakeProc([b"Error: bad java home\n"], exit_code=7)
        with mock.patch.object(mod.subprocess, "Popen", return_value=proc):
            with self.assertRaises(RuntimeError) as ctx:
                mod.connect()
        message = str(ctx.exception)
        self.assertIn("exited with code 7", message)
        self.assertIn("Error: bad java home", message)
        self.assertTrue(proc.stdin.closed)
        self.assertIsNone(mod.proc)

    def test_connect_rejects_invalid_port_line(self):
        for line in (b"PORT=not-a-port\n", b"PORT=70000\n", b"PORT=0\n"):
            with self.subTest(line=line):
                proc = FakeProc([line])
                with mock.patch.object(mod.subprocess, "Popen", return_value=proc):
                    with self.assertRaises(RuntimeError) as ctx:
                        mod.connect()
                self.assertIn("invalid port line", str(ctx.exception))
                self.assertIsNone(mod.proc)

    def test_connect_cleans_up_when_creoson_handshake_fails(self):
        FakeClient.connect_error = RuntimeError("bridge refused")
        proc = FakeProc([b"PORT=54321\n"], wait_timeout=True)
        with mock.patch.object(mod.subprocess, "Popen", return_value=proc):
            with self.assertRaises(RuntimeError) as ctx:
                mod.connect()
        message = str(ctx.exception)
        self.assertIn("Failed to connect to the CREOSON bridge at 127.0.0.1:54321", message)
        self.assertIn("bridge refused", message)
        self.assertTrue(proc.terminated)
        self.assertTrue(proc.stdin.closed)
        self.assertIsNone(mod.proc)

    def test_connect_missing_java_does_not_spawn(self):
        os.environ["CREO_MCP_PRO_JAVA"] = str(self.tmp / "missing-java.exe")
        with mock.patch.object(mod.subprocess, "Popen") as popen:
            with self.assertRaises(RuntimeError) as ctx:
                mod.connect()
        self.assertIn("Java executable not found", str(ctx.exception))
        popen.assert_not_called()

    def test_connect_rejects_bad_timeout_before_spawning(self):
        os.environ["CREO_MCP_PRO_START_TIMEOUT"] = "abc"
        with mock.patch.object(mod.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError) as ctx:
                mod.connect()
        self.assertIn("CREO_MCP_PRO_START_TIMEOUT", str(ctx.exception))
        popen.assert_not_called()
        os.environ["CREO_MCP_PRO_START_TIMEOUT"] = "-1"
        with mock.patch.object(mod.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                mod.connect()
        popen.assert_not_called()

    def test_shutdown_terminates_blocked_bridge_and_clears_state(self):
        proc = FakeProc(block=True, wait_timeout=True)
        mod.proc = proc
        mod.client = object()
        mod.shutdown()
        self.assertTrue(proc.stdin.closed)
        self.assertTrue(proc.terminated)
        self.assertTrue(proc.stdout.closed)
        self.assertIsNone(mod.proc)
        self.assertIsNone(mod.client)
        mod.shutdown()


class BatchJournalTests(BaseTest):
    def _journal_rows(self, path):
        return [json.loads(line) for line in pathlib.Path(path).read_text("utf-8").splitlines()]

    def test_batch_dry_run_writes_journal_without_invoking_creo(self):
        steps = [
            {"tool": "dimension_set", "args": {"name": "D1", "value": 12}},
            {"tool": "parameter_set", "args": {"name": "P1", "value": "x"}},
        ]
        with mock.patch.object(mod, "invoke", side_effect=AssertionError("dry run must not invoke")):
            res = mod.batch_edit(steps, apply=False)
        self.assertEqual(res["validated"], 2)
        self.assertEqual(res["applied"], 0)
        self.assertFalse(res["automatic_retry"])
        rows = self._journal_rows(res["journal"])
        self.assertEqual([r["event"] for r in rows], ["batch_started", "batch_completed"])
        self.assertEqual(rows[0]["count"], 2)
        self.assertFalse(rows[0]["apply"])
        self.assertEqual(rows[1]["applied"], 0)
        status = mod.run_status(res["run_id"])
        self.assertFalse(status["needs_reconciliation"])
        self.assertEqual(len(status["events"]), 2)
        self.assertEqual(mod.run_status(res["run_id"] + ".jsonl")["journal"], res["journal"])
        self.assertEqual(mod.run_status(res["journal"])["journal"], res["journal"])

    def test_batch_apply_runs_serially_and_records_completion(self):
        steps = [
            {"tool": "dimension_set", "args": {"name": "D1", "value": 12}},
            {"tool": "parameter_set", "args": {"name": "P1", "value": "x"}},
        ]
        calls = []

        def fake_invoke(name, /, **kw):
            calls.append((name, kw))
            return {"ok": True, "tool": name}

        with mock.patch.object(mod, "invoke", side_effect=fake_invoke):
            res = mod.batch_edit(steps, apply=True)
        self.assertEqual(calls, [("dimension_set", {"name": "D1", "value": 12}), ("parameter_set", {"name": "P1", "value": "x"})])
        self.assertEqual(res["applied"], 2)
        rows = self._journal_rows(res["journal"])
        self.assertEqual(
            [r["event"] for r in rows],
            ["batch_started", "step_started", "step_completed", "step_started", "step_completed", "batch_completed"],
        )
        self.assertEqual([rows[i]["index"] for i in (1, 2, 3, 4)], [0, 0, 1, 1])
        self.assertEqual(rows[-1]["applied"], 2)

    def test_batch_stops_on_failure_without_retry_and_flags_reconciliation(self):
        steps = [
            {"tool": "dimension_set", "args": {"name": "D1", "value": 12}},
            {"tool": "dimension_set", "args": {"name": "D2", "value": 13}},
        ]

        def fake_invoke(name, /, **kw):
            if kw["name"] == "D2":
                raise RuntimeError("Creo rejected edit")
            return {"ok": True}

        with mock.patch.object(mod, "invoke", side_effect=fake_invoke) as invoke:
            with self.assertRaises(RuntimeError) as ctx:
                mod.batch_edit(steps, apply=True)
        message = str(ctx.exception)
        self.assertIn("Batch stopped at step 2; no automatic retry.", message)
        self.assertIn("Creo rejected edit", message)
        self.assertIn("Journal:", message)
        self.assertEqual(invoke.call_count, 2)
        journal = message.split("Journal: ", 1)[1].split(". Error:", 1)[0]
        rows = self._journal_rows(journal)
        self.assertEqual(
            [r["event"] for r in rows],
            ["batch_started", "step_started", "step_completed", "step_started", "step_failed"],
        )
        self.assertEqual(rows[-1]["index"], 1)
        self.assertFalse(rows[-1]["automatic_retry"])
        self.assertIn("Creo rejected edit", rows[-1]["error"])
        status = mod.run_status(pathlib.Path(journal).stem)
        self.assertTrue(status["needs_reconciliation"])

    def test_batch_validation_rejects_bad_input_without_writing_journal(self):
        valid = {"tool": "dimension_set", "args": {"name": "D1", "value": 1}}
        cases = [
            ("steps not list", "not-a-list", ValueError, "steps must be a list"),
            ("too many steps", [valid] * 6, ValueError, "Maximum 5 edits per batch"),
            ("payload too large", [{"tool": "parameter_set", "args": {"name": "P", "value": "x" * 100_100}}], ValueError, "exceeds 100 KB"),
            ("step not object", ["oops"], ValueError, "must be an object"),
            ("missing tool", [{"args": {}}], ValueError, "tool must be one of"),
            ("bad tool", [{"tool": "file_delete", "args": {}}], ValueError, "got 'file_delete'"),
            ("missing args", [{"tool": "dimension_set"}], ValueError, "args must be an object"),
            ("args not object", [{"tool": "dimension_set", "args": ["x"]}], ValueError, "args must be an object"),
            ("missing required arg", [{"tool": "dimension_set", "args": {"name": "D1"}}], TypeError, "step 1 (dimension_set)"),
            ("unknown arg", [{"tool": "dimension_set", "args": {"name": "D1", "value": 1, "bogus": 2}}], TypeError, "unexpected keyword"),
        ]
        for label, steps, exc_type, needle in cases:
            with self.subTest(label=label):
                with self.assertRaises(exc_type) as ctx:
                    mod.batch_edit(steps, apply=False)
                self.assertIn(needle, str(ctx.exception))
        self.assertFalse((self.tmp / "runs").exists())

    def test_run_status_rejects_unsafe_paths_and_corrupt_journals(self):
        res = mod.batch_edit([{"tool": "dimension_set", "args": {"name": "D1", "value": 1}}], apply=False)
        runs = self.tmp / "runs"
        outside = self.tmp / "outside.jsonl"
        outside.write_text("[]", encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            mod.run_status(str(outside))
        self.assertIn("inside the Creo MCP Pro runs directory", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            mod.run_status("../" + res["run_id"])
        self.assertIn("Pass a journal filename", str(ctx.exception))

        (runs / "not-a-run.jsonl").write_text("{}\n", encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            mod.run_status(str(runs / "not-a-run.jsonl"))
        self.assertIn("Invalid journal", str(ctx.exception))
        with self.assertRaises(FileNotFoundError):
            mod.run_status("a" * 32)

        corrupt_id = "b" * 32
        (runs / f"{corrupt_id}.jsonl").write_text("{not json\n", encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            mod.run_status(corrupt_id)
        self.assertIn("Corrupt journal", str(ctx.exception))

        interrupted_id = "c" * 32
        (runs / f"{interrupted_id}.jsonl").write_text(
            json.dumps({"event": "batch_started"}) + "\n" + json.dumps({"event": "step_started", "index": 0}) + "\n",
            encoding="utf-8",
        )
        self.assertTrue(mod.run_status(interrupted_id)["needs_reconciliation"])


class ExportWhitelistTests(BaseTest):
    def test_export_and_backup_dirs_are_enforced_when_whitelist_is_set(self):
        allowed = self.tmp / "exports"
        allowed.mkdir()
        outside = self.tmp / "outside"
        outside.mkdir()
        sibling = self.tmp / "exports2"
        sibling.mkdir()
        os.environ["CREO_MCP_PRO_EXPORT_DIRS"] = str(allowed)
        _, client = self.wire_alive()
        tools = mod.server.tools

        tools["interface_export_file"](file_type="STEP", dirname=str(allowed), filename="out.step")
        self.assertEqual(client.calls[-1][0], "interface_export_file")
        tools["interface_export_file"](file_type="STEP", dirname=str(allowed), filename="sub/out.step")
        self.assertEqual(client.calls[-1][0], "interface_export_file")
        tools["file_backup"](target_dir=str(allowed / "backup"))
        self.assertEqual(client.calls[-1][0], "file_backup")

        before = len(client.calls)
        for call in (
            lambda: tools["interface_export_file"](file_type="STEP", dirname=str(outside)),
            lambda: tools["interface_export_file"](file_type="STEP", dirname=str(sibling)),
            lambda: tools["interface_export_file"](file_type="STEP", dirname=str(allowed), filename="../evil.step"),
            lambda: tools["interface_export_file"](file_type="STEP"),  # Creo cwd is work/, outside the whitelist
            lambda: tools["file_backup"](target_dir=str(outside)),
            lambda: tools["file_backup"](target_dir=str(sibling)),
            lambda: tools["interface_export_image"](file_type="JPEG", filename=str(outside / "view.jpg")),
            lambda: tools["interface_export_image"](file_type="JPEG", filename="../view.jpg"),
            lambda: tools["interface_export_program"](),
        ):
            with self.assertRaises(PermissionError) as ctx:
                call()
            self.assertIn("outside CREO_MCP_PRO_EXPORT_DIRS", str(ctx.exception))
        self.assertEqual(len(client.calls), before)

        tools["interface_export_image"](file_type="JPEG", filename=str(allowed / "view.jpg"))
        self.assertEqual(client.calls[-1][0], "interface_export_image")
        client.cwd = str(allowed)
        tools["interface_export_program"]()
        self.assertEqual(client.calls[-1][0], "interface_export_program")
        client.cwd = str(self.work)

        os.environ.pop("CREO_MCP_PRO_EXPORT_DIRS")
        tools["interface_export_file"](file_type="STEP", dirname=str(outside))
        self.assertEqual(client.calls[-1][0], "interface_export_file")

    def test_multiple_whitelist_dirs(self):
        first = self.tmp / "first"
        second = self.tmp / "second"
        first.mkdir()
        second.mkdir()
        os.environ["CREO_MCP_PRO_EXPORT_DIRS"] = os.pathsep.join([str(first), str(second)])
        _, client = self.wire_alive()
        mod.server.tools["interface_export_file"](file_type="STEP", dirname=str(second))
        self.assertEqual(client.calls[-1][1]["dirname"], str(second))


class DiagnosticsAndReadOnlyTests(BaseTest):
    def test_config_diagnostics_uses_env_overrides_and_ignores_comments(self):
        fake_root = self.tmp / "app"
        fake_root.mkdir()
        common = self.tmp / "common"
        (common / "text").mkdir(parents=True)
        extra = self.tmp / "extra-config.pro"
        extra.write_text("! regen_failure_handling commented\nregen_failure_handling keep\n", encoding="utf-8")
        (common / "text" / "config.pro").write_text("allow_deprecated_config yes\nopen_protk_signed_apps no\n", encoding="utf-8")
        os.environ["CREO_MCP_PRO_CONFIG_PRO"] = str(extra)

        with mock.patch.object(mod, "ROOT", fake_root):
            res = mod.config_diagnostics()
        checked = [str(p.resolve()) for p in (pathlib.Path(x) for x in res["config_files_checked"])]
        self.assertIn(str(extra.resolve()), checked)
        self.assertIn(str((common / "text" / "config.pro").resolve()), checked)
        self.assertNotIn(r"D:\PTC\config.pro", res["config_files_checked"])
        self.assertFalse(res["safe"])
        lines = {hit["line"] for hit in res["deprecated_options"]}
        self.assertEqual(lines, {"regen_failure_handling keep", "allow_deprecated_config yes", "open_protk_signed_apps no"})
        self.assertEqual({hit["file"] for hit in res["deprecated_options"]}, {str(extra), str(common / "text" / "config.pro")})

        extra.write_text("! allow_deprecated_config yes\n", encoding="utf-8")
        (common / "text" / "config.pro").write_text("! open_protk_signed_apps\n", encoding="utf-8")
        with mock.patch.object(mod, "ROOT", fake_root):
            clean = mod.config_diagnostics()
        self.assertTrue(clean["safe"])
        self.assertEqual(clean["deprecated_options"], [])

    def test_config_diagnostics_defaults_include_ptc_path(self):
        paths = [str(p) for p in mod.config_pro_files()]
        self.assertIn(r"D:\PTC\config.pro", paths)
        self.assertTrue(paths[-1].endswith(str(pathlib.Path("text") / "config.pro")))

    def test_session_health_never_starts_bridge_when_disconnected(self):
        mod.proc = None
        mod.client = None
        with mock.patch.object(mod, "invoke", side_effect=AssertionError("must not start")):
            res = mod.session_health()
        self.assertFalse(res["bridge_process_alive"])
        self.assertFalse(res["creo_reachable"])
        self.assertIsNone(res["active"])
        self.assertFalse(res["auto_start"])

        self.wire_alive()
        res = mod.session_health()
        self.assertTrue(res["bridge_process_alive"])
        self.assertTrue(res["creo_reachable"])
        self.assertEqual(res["active"], {"file": "ACTIVE.asm"})

        with mock.patch.object(mod, "invoke", side_effect=RuntimeError("offline")):
            failed = mod.session_health()
        self.assertFalse(failed["creo_reachable"])
        self.assertEqual(failed["error"], "offline")

    def test_session_summary_handles_active_model(self):
        self.wire_alive()
        res = mod.session_summary()
        self.assertEqual(res, {"directory": str(self.work), "loaded": 1, "active": "ACTIVE.asm"})

    def test_assembly_report_and_compare(self):
        tree = [
            {"file": "A.PRT", "children": [{"file": "B.PRT", "children": []}]},
            {"file": "b.PRT"},
        ]

        def fake_invoke(name, /, **kw):
            if name == "bom_get_paths":
                self.assertEqual(kw, {"file_": "TOP.ASM", "paths": True, "exclude_inactive": True})
                return tree
            if name == "file_get_length_units":
                return "mm"
            if name == "geometry_bound_box":
                return {"xmin": 0, "xmax": 10, "ymin": 0, "ymax": 20, "zmin": 0, "zmax": 30}
            raise AssertionError(name)

        with mock.patch.object(mod, "invoke", side_effect=fake_invoke):
            rep = mod.assembly_report(file_="TOP.ASM")
        self.assertEqual(rep["instances"], 3)
        self.assertEqual(rep["unique_files"], 2)
        self.assertEqual(rep["max_depth"], 2)
        self.assertEqual(rep["by_depth"], {"1": 2, "2": 1})
        self.assertEqual(rep["quantities"], {"a.prt": 1, "b.prt": 2})
        self.assertEqual(rep["units"], "mm")

        ra = {"quantities": {"a": 1, "b": 2}, "bounds": {"xmin": 0, "xmax": 10, "ymin": 0, "ymax": 20, "zmin": 0, "zmax": 30}, "units": "mm"}
        rb = {"quantities": {"b": 3, "c": 1}, "bounds": {"xmin": 0, "xmax": 4, "ymin": 0, "ymax": 5, "zmin": 0, "zmax": 6}, "units": "inch"}
        with mock.patch.object(mod, "assembly_report", side_effect=[ra, rb]):
            out = mod.assembly_compare(first="A.ASM", second="B.ASM")
        self.assertEqual(out["added"], {"c": 1})
        self.assertEqual(out["removed"], {"a": 1})
        self.assertEqual(out["sizes"], [[("xmax", 10), ("ymax", 20), ("zmax", 30)], [("xmax", 4), ("ymax", 5), ("zmax", 6)]])
        self.assertEqual(out["units"], ["mm", "inch"])


class RepositoryHygieneTests(unittest.TestCase):
    def test_install_reads_version_file_instead_of_hardcoding(self):
        source = (ROOT / "install.py").read_text("utf-8")
        self.assertNotIn("1.4.0", source)
        spec = importlib.util.spec_from_file_location("creo_install_under_test", ROOT / "install.py")
        install = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(install)
        self.assertEqual(install.VERSION, (ROOT / "VERSION").read_text("utf-8").strip())
        self.assertEqual(
            install.app_dir(pathlib.Path("C:/Users/demo")),
            pathlib.Path("C:/Users/demo") / "AppData/Local/creo_mcp_pro" / install.VERSION,
        )

    def test_install_version_fallback_for_release_zip_layout(self):
        import tempfile

        spec = importlib.util.spec_from_file_location("creo_install_under_test_fallback", ROOT / "install.py")
        install_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(install_mod)
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            (base / "VERSION").write_text("2.3.4\n", encoding="utf-8")
            self.assertEqual(install_mod.read_version(base), "2.3.4")

            (base / "VERSION").unlink()
            runtime = base / "runtime"
            runtime.mkdir()
            (runtime / "creo_mcp_pro.py").write_text("__version__ = '2.3.5'\n", encoding="utf-8")
            self.assertEqual(install_mod.read_version(base), "2.3.5")

            (runtime / "creo_mcp_pro.py").unlink()
            with self.assertRaises(RuntimeError):
                install_mod.read_version(base)

    def test_merged_files_contain_no_local_machine_paths_or_tokens(self):
        text = "\n".join(
            (ROOT / name).read_text("utf-8")
            for name in ("creo_mcp_pro.py", "install.py", "README.md")
        )
        for needle in ("F:/workbuddy", "F:\\workbuddy", "C:\\Users\\Administrator", "github_pat_", "ghp_"):
            self.assertNotIn(needle, text)


if __name__ == "__main__":
    unittest.main()
