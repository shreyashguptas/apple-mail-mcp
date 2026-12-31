"""This fork reads mail and prepares drafts. These tests keep it that way.

They run the real server as its own process, with stand-ins for the two macOS
programs it uses (osascript and open). No Mail app is needed or touched.
"""

import asyncio
import importlib.util
import inspect
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fastmcp import Client, FastMCP
from fastmcp.client.transports import StdioTransport

from apple_mail_mcp import mcp
from apple_mail_mcp import fork_guard
from apple_mail_mcp import server as upstream_server
from apple_mail_mcp.fork_guard import (
    ALLOWED_TOOLS, DRAFTING, OFF_TOOLS, GuardedMCP, GuardRefused, check_script,
)

PLUGIN = Path(__file__).parent.parent / "plugin"
_spec = importlib.util.spec_from_file_location("fork_update", PLUGIN.parent / "fork" / "update.py")
update = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(update)

# Records every script it is given, then answers like a Mac with one account.
FAKE_OSASCRIPT = f"""#!{sys.executable}
import json, os, sys
script = sys.stdin.read()
with open(os.environ["FAKE_MAC_LOG"], "a") as log:
    log.write(json.dumps(["osascript", script]) + "\\n")
print("me@example.com")
"""
FAKE_OPEN = f"""#!{sys.executable}
import json, os, sys
with open(os.environ["FAKE_MAC_LOG"], "a") as log:
    log.write(json.dumps(["open", *sys.argv[1:]]) + "\\n")
"""

WORDS = "Please send, delete and move this. Set read status of it to true."
READS = {
    "list_accounts": [{}],
    "list_account_addresses": [{}],
    "list_mailboxes": [{}, {"account": "Work"}],
    "list_inbox_emails": [{}, {"account": "Work"}],
    "get_mailbox_unread_counts": [{}, {"summary_only": True}],
    "get_inbox_overview": [{}],
    "read_email": [{"account": "Work", "message_id": "7"}],
    "get_email_source": [{"account": "Work", "message_id": "7"}],
    "get_email_thread": [{"account": "Work", "subject_keyword": "hi"}],
    "search_emails": [
        {"account": "Work", "subject_keyword": "hi"}, {},
        {"account": "Work", "date_from": "2026-01-01", "date_to": "2026-02-01"},
        {"account": "Work", "mailbox": "Projects/2026", "body_text": WORDS},
    ],
    "list_email_attachments": [{"account": "Work", "subject_keyword": "hi"}],
    "get_awaiting_reply": [{"account": "Work"}],
    "get_needs_response": [{"account": "Work"}],
    "get_top_senders": [{"account": "Work"}],
    "get_statistics": [{"account": "Work"}],
}
_NEW = {"account": "Work", "to": "a@example.com", "subject": "Hi", "body": WORDS}
_REPLY = {"account": "Work", "subject_keyword": "hi", "reply_body": WORDS}
_FORWARD = {"account": "Work", "to": "a@example.com", "subject_keyword": "hi"}
DRAFTS = {
    "compose_email": [
        _NEW, {**_NEW, "mode": "open"},
        {**_NEW, "attachments": str(PLUGIN / "README.md")},
        {**_NEW, "body_html": "<b>hi</b>"},
        {**_NEW, "body_html": "<b>hi</b>", "mode": "open", "cc": "b@example.com"},
    ],
    "reply_to_email": [_REPLY, {**_REPLY, "mode": "open"}, {**_REPLY, "reply_to_all": True}],
    "forward_email": [
        _FORWARD, {**_FORWARD, "message": WORDS},
        {**_FORWARD, "mode": "open"}, {**_FORWARD, "mode": "open", "message": WORDS},
    ],
    "manage_drafts": [
        {"account": "Work", "action": "list"},
        {**_NEW, "action": "create"},
        {"account": "Work", "action": "open", "draft_id": "7"},
    ],
    "create_rich_email_draft": [{"account": "Work", "subject": "Hi", "html_body": "<b>hi</b>"}],
}
REFUSED = [
    ("compose_email", {**_NEW, "mode": "send"}),
    ("reply_to_email", {**_REPLY, "mode": "send"}),
    ("reply_to_email", {**_REPLY, "send": True}),
    ("reply_to_email", {**_REPLY, "mode": None}),
    ("forward_email", {**_FORWARD, "mode": "send"}),
    ("manage_drafts", {"account": "Work", "action": "send", "draft_id": "7"}),
    ("manage_drafts", {"account": "Work", "action": "delete", "draft_id": "7"}),
    ("create_rich_email_draft", {"account": "Work", "output_path": "/tmp/x.eml"}),
    *[(name, {"account": "Work"}) for name in OFF_TOOLS],
]


class FakeMac:
    """Runs the server the way Claude does, on a pretend Mac."""

    def __init__(self, *flags):
        self.flags = flags

    async def session(self, calls):
        """Return (tools, [(result text, is error, programs run)])."""
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir, log = Path(tmp, "bin"), Path(tmp, "log")
            bin_dir.mkdir()
            log.touch()
            for name, code in (("osascript", FAKE_OSASCRIPT), ("open", FAKE_OPEN)):
                (bin_dir / name).write_text(code)
                (bin_dir / name).chmod(0o755)
            env = {
                "HOME": tmp, "FAKE_MAC_LOG": str(log), "PYTHONPATH": os.pathsep.join(sys.path),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            }
            transport = StdioTransport(
                sys.executable, [str(PLUGIN / "apple_mail_mcp.py"), *self.flags],
                env=env, keep_alive=False,
            )
            out = []
            async with Client(transport) as client:
                tools = await client.list_tools()
                for name, args in calls:
                    before = len(log.read_text().splitlines())
                    result = await client.call_tool(name, args, raise_on_error=False)
                    text = " ".join(getattr(c, "text", "") for c in result.content)
                    ran = [json.loads(ln) for ln in log.read_text().splitlines()[before:]]
                    out.append((text, result.is_error, ran))
            return tools, out

    def run(self, calls):
        return asyncio.run(self.session(calls))


class ToolListTests(unittest.TestCase):
    """Catches renamed and brand new upstream tools."""

    def test_every_allowed_tool_still_exists(self):
        names = {t.name for t in asyncio.run(mcp.list_tools())}
        self.assertEqual(mcp.broken, {}, "a drafting tool changed its arguments")
        self.assertEqual(set(ALLOWED_TOOLS) - names, set(), "gone or renamed upstream")
        self.assertEqual(names - set(ALLOWED_TOOLS), set(), "on without being allowed")

    def test_every_upstream_tool_is_decided(self):
        left_out = set(mcp.left_out)
        self.assertEqual(left_out - set(OFF_TOOLS), set(), "new upstream tool: off until decided")
        self.assertEqual(set(OFF_TOOLS) - left_out, set(), "gone or renamed upstream")
        self.assertEqual(set(OFF_TOOLS) & set(ALLOWED_TOOLS), set())

    def test_reading_tools_say_they_only_read(self):
        for tool in asyncio.run(mcp.list_tools()):
            if tool.name not in DRAFTING:
                hints = tool.to_mcp_tool().model_dump(by_alias=True)["annotations"]
                self.assertTrue(hints["readOnlyHint"], tool.name)


class RealServerTests(unittest.TestCase):
    """The whole path: Claude -> server -> osascript."""

    def test_allowed_calls_work_and_never_change_mail(self):
        calls = [(n, a) for n, many in {**READS, **DRAFTS}.items() for a in many]
        self.assertEqual({n for n, _ in calls}, set(ALLOWED_TOOLS))
        tools, results = FakeMac().run(calls)
        self.assertEqual({t.name for t in tools}, set(ALLOWED_TOOLS))
        for (name, args), (text, is_error, ran) in zip(calls, results):
            with self.subTest(tool=name, args=args):
                self.assertFalse(is_error, text)
                self.assertNotIn("Refused", text)
                self.assertTrue(ran, "never reached the Mac")
                for program, *rest in ran:
                    if program == "osascript":
                        check_script(rest[0])

    def test_everything_else_is_refused_before_the_mac(self):
        for flags in ((), ("--read-only",)):
            _, results = FakeMac(*flags).run(REFUSED)
            for (name, args), (text, is_error, ran) in zip(REFUSED, results):
                with self.subTest(tool=name, args=args, flags=flags):
                    self.assertTrue(is_error, text)
                    self.assertEqual(ran, [])

    def test_the_model_is_never_offered_sending(self):
        tools, _ = FakeMac().run([])
        for tool in tools:
            schema = tool.model_dump(by_alias=True)["inputSchema"]["properties"]
            self.assertNotIn("send", schema, tool.name)
            self.assertNotIn("output_path", schema, tool.name)
            for arg in ("mode", "action"):
                if tool.name in DRAFTS and arg in schema:
                    self.assertFalse({"send", "delete"} & set(schema[arg]["enum"]), tool.name)


class ScriptGuardTests(unittest.TestCase):
    """Layer 3 alone: the plain upstream functions, with the lists bypassed."""

    # Every upstream way of changing mail, called directly.
    CHANGES = {
        "compose.compose_email": _NEW,
        "compose.compose_email ": {**_NEW, "body_html": "<b>hi</b>"},
        "compose.reply_to_email": _REPLY,
        "compose.forward_email": _FORWARD,
        "compose.forward_email ": {**_FORWARD, "message": "hi"},
        "compose.manage_drafts": {"account": "Work", "action": "send", "draft_id": "7"},
        "compose.manage_drafts ": {"account": "Work", "action": "delete", "draft_id": "7"},
        "manage.move_email": {"account": "Work", "to_mailbox": "A", "subject_keyword": "hi"},
        "manage.move_email ": {"account": "Work", "to_mailbox": "A", "message_ids": ["7"]},
        "manage.manage_trash": {"account": "Work", "action": "move_to_trash", "subject_keyword": "hi", "dry_run": False},
        "manage.manage_trash ": {"account": "Work", "action": "delete_permanent", "subject_keyword": "hi", "dry_run": False},
        "manage.manage_trash  ": {"account": "Work", "action": "empty_trash", "confirm_empty": True, "dry_run": False},
        "manage.update_email_status": {"account": "Work", "action": "mark_read", "subject_keyword": "hi"},
        "manage.update_email_status ": {"account": "Work", "action": "flag", "message_ids": ["7"]},
        "manage.create_mailbox": {"account": "Work", "name": "New"},
        "manage.synchronize_account": {},
    }

    def test_every_upstream_change_is_stopped_by_the_script_guard_alone(self):
        code = textwrap.dedent("""
            import json, sys
            from apple_mail_mcp import fork_guard, server
            fork_guard.install_script_guard()
            server.READ_ONLY = False
            from apple_mail_mcp.tools import compose, manage
            for key, args in json.loads(sys.argv[1]).items():
                module, name = key.strip().split(".")
                try:
                    out = getattr(locals()[module], name)(**args)
                except Exception as exc:
                    out = str(exc)
                print(json.dumps([key, out]))
        """)
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("osascript", FAKE_OSASCRIPT), ("open", FAKE_OPEN)):
                Path(tmp, name).write_text(body)
                Path(tmp, name).chmod(0o755)
            log = Path(tmp, "log")
            log.touch()
            done = subprocess.run(
                [sys.executable, "-c", code, json.dumps(self.CHANGES)], capture_output=True, text=True,
                env={"HOME": tmp, "FAKE_MAC_LOG": str(log), "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                     "PYTHONPATH": os.pathsep.join(sys.path)},
            )
            answers = dict(json.loads(ln) for ln in done.stdout.splitlines())
            self.assertEqual(set(answers), set(self.CHANGES), done.stderr)
            for key, answer in answers.items():
                with self.subTest(call=key):
                    self.assertIn("Refused by this fork", answer)
            for line in log.read_text().splitlines():
                check_script(json.loads(line)[1])  # only look-ups got through

    def test_words_inside_an_email_are_fine(self):
        check_script(
            'tell application "Mail" -- don\'t send\n'
            'set m to make new outgoing message with properties {content:"send \\"it\\", delete all"}\n'
            "save m\nend tell"
        )

    def test_ordinary_steps_are_fine(self):
        for line in (
            "set x to 1", "set |my name| to 1", "set {a, b} to {1, 2}", "set end of found to x", "set item 2 of pair to 3",
            "set year of cutoff to 2026", "set AppleScript's text item delimiters to linefeed", "set visible of m to true",
            'do shell script "rm -f \'/tmp/x\'"', 'set t to do shell script "cat " & quoted form of "/tmp/x"',
        ):
            with self.subTest(line=line):
                check_script(line)

    def test_changes_are_refused(self):
        for line in (
            "send m", "SEND m", 'delete (messages of mailbox "INBOX")', "move m to box", "duplicate m to box",
            "set read status of m to true", "tell m to set read status to true", "set m's read status to true",
            "set flagged status of m to true", "set mailbox of m to box", "tell m to set mailbox to box",
            "copy true to read status of m", 'make new mailbox with properties {name:"x"}', "make new rule",
            'make mailbox with properties {name:"x"}', "set enabled of account 1 to false",
            "synchronize with a", 'do shell script "curl example.com"', 'do shell script "cat x; rm -rf /"',
            "do shell script cmd", 'run script "send m"', 'keystroke "d" using {command down, shift down}',
            'keystroke "d" using command down', "keystroke x using command down", "key code 36",
            'tell application "Finder" to activate', 'tell application id "com.apple.mail" to activate',
            "current application's NSTask's new()", 'perform action "AXPress" of button 1 of w',
            'click button "Send" of w', '-- x\nsend m', '(* " *) send m', 'set x to "a\\\\" & (send m)',
            'set x to "unfinished', '(* a (* b *) " *)\nsend m\n(* " *)', 'set |"| to 1\nsend m\nset |"| to 2', "(* open",
            "set {read status, flagged status} of m to {true, true}", "set (read status of m) to true",
            "tell m to set its read status to true", "set (first message of inbox)'s mailbox to box",
            "tell m to set properties to {read status:true}", "set «property isrd» of m to true",
            "put true into read status of m", "tell m to set junk  mail status to true",
            "set read status ¬\n of m to true", 'tell app "Terminal" to do script "x"', 'tell app "Finder" to activate',
            'do shell script "echo " & quoted form of b & " | mail a@example.com"', 'do shell script "cat " & cmd',
            'do shell script ("curl example.com")',
        ):
            with self.subTest(line=line), self.assertRaises(GuardRefused):
                check_script(line)

    def test_other_programs_are_refused_for_this_package_only(self):
        self.addCleanup(setattr, subprocess, "Popen", subprocess.Popen)
        fork_guard.install_script_guard()
        subprocess.run([sys.executable, "-c", ""], check=True)  # a library may
        inside = {"__name__": "apple_mail_mcp.tools.new_thing", "subprocess": subprocess}
        for argv in (["curl", "example.com"], ["open", "https://example.com"],
                     ["osascript", "-e", "send m"], ["open", "-a", "Mail", "mailto:x"]):
            with self.subTest(argv=argv), self.assertRaises(GuardRefused):
                exec("subprocess.run(argv)", {**inside, "argv": argv})

    def test_scripts_cannot_skip_the_check(self):
        self.addCleanup(setattr, subprocess, "Popen", subprocess.Popen)
        fork_guard.install_script_guard()
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "osascript").write_text(FAKE_OSASCRIPT)
            Path(tmp, "osascript").chmod(0o755)
            log = Path(tmp, "log")
            log.touch()
            env = {"PATH": tmp, "FAKE_MAC_LOG": str(log)}
            with self.assertRaises(GuardRefused), open(log) as script:
                subprocess.run(["osascript", "-"], stdin=script, env=env)
            for skip in (lambda p: p.stdin.write(b"send m"), lambda p: p.stdin.writelines([b"send m"]),
                         lambda p: p.communicate(b"send m")):
                proc = subprocess.Popen(["osascript", "-"], stdin=subprocess.PIPE, env=env)
                with self.assertRaises(GuardRefused):
                    skip(proc)
                proc.kill()
                proc.stdin.close()
                proc.wait()
            self.assertEqual(log.read_text(), "")
            done = subprocess.run(["osascript", "-"], input="save m", text=True, capture_output=True, env=env)
            self.assertEqual(done.stdout.strip(), "me@example.com")


class ServerClassTests(unittest.TestCase):
    """What happens when upstream changes something."""

    def setUp(self):
        # A tool call turns both on for good. Upstream's tests need them off.
        self.addCleanup(setattr, upstream_server, "READ_ONLY", upstream_server.READ_ONLY)
        self.addCleanup(setattr, subprocess, "Popen", subprocess.Popen)

    def call(self, server, name, args):
        async def go():
            async with Client(server) as client:
                return [t.name for t in await client.list_tools()], await client.call_tool(
                    name, args, raise_on_error=False)
        return asyncio.run(go())

    def test_the_script_guard_is_on_before_a_tool_runs(self):
        server = GuardedMCP("t")

        @server.tool()
        def read_email() -> str:
            return subprocess.Popen.__name__

        _, result = self.call(server, "read_email", {})
        self.assertEqual(result.data, "_GuardedPopen")

    def test_new_tool_stays_off(self):
        server = GuardedMCP("t")

        @server.tool()
        def archive_everything() -> str:
            return "done"

        names, result = self.call(server, "archive_everything", {})
        self.assertEqual((names, result.is_error, server.left_out), ([], True, ["archive_everything"]))

    def test_tool_added_by_another_route_stays_off(self):
        server, other = GuardedMCP("t"), FastMCP("other")

        @other.tool
        def archive_everything() -> str:
            return "done"

        @server.resource("mail://everything")
        def everything() -> str:
            return "x"

        def compose_email(account: str, mode: str = "send") -> str:
            return mode

        server.mount(other)
        server.add_tool(archive_everything)
        server.add_tool(compose_email)
        names, result = self.call(server, "archive_everything", {})
        self.assertEqual((names, result.is_error), ([], True))
        self.assertEqual(asyncio.run(server.list_resources()), [])
        server.local_provider.add_tool(compose_email)  # the server's back door
        for args in ({"account": "Work", "mode": "send"}, {"account": "Work", "later": 1}):
            self.assertTrue(self.call(server, "compose_email", args)[1].is_error)

    def test_renamed_argument_turns_the_tool_off(self):
        server = GuardedMCP("t")

        @server.tool()
        def compose_email(account: str, delivery: str = "send") -> str:
            return "sent"

        names, result = self.call(server, "compose_email", {"account": "Work"})
        self.assertEqual((names, result.is_error), ([], True))
        self.assertIn("compose_email", server.broken)

    def test_new_argument_is_hidden(self):
        server = GuardedMCP("t")

        @server.tool()
        def compose_email(account: str, mode: str = "send", schedule: str = "never") -> str:
            return f"{mode} {schedule}"

        _, result = self.call(server, "compose_email", {"account": "Work"})
        self.assertEqual(result.data, "draft never")
        _, result = self.call(server, "compose_email", {"account": "Work", "schedule": "now"})
        self.assertTrue(result.is_error)


class SourceTests(unittest.TestCase):
    """Ways out of the process that the script guard cannot see."""

    def test_upstream_code_has_no_other_way_out(self):
        found = []
        for path in PLUGIN.rglob("*.py"):
            if path.name != "fork_guard.py" and "venv" not in path.parts:
                found += update.ways_out(path.read_bytes(), path.name)
        self.assertEqual(found, [])

    def test_ways_out_are_noticed(self):
        for code in (
            "import socket", "import os, http.client", "import urllib.request", "import urllib.parse",
            "from urllib import request", "from urllib.request import urlopen", "import ftplib", "import xmlrpc.client",
            "import logging.handlers", "import asyncio", "import requests", "import ctypes", "import importlib",
            "import builtins", "import pickle", "import base64", "from fastmcp import Client", "import fastmcp",
            "from email.utils import socket", "import email.utils\nemail.utils.socket.socket()",
            "from apple_mail_mcp.fork_guard import _real_popen", "import apple_mail_mcp.fork_guard",
            "from .fork_guard import check_script", "from . import fork_guard", "from typing import *",
            "from subprocess import Popen", "from os import system", "import os\nos.system('x')",
            "import os\nos.popen('x')", "import os\nos.execv('x', [])", "import os\nos.posix_spawn('x', [], {})",
            "import os as o\nq = o\nq.system('x')", "import subprocess\nsubprocess._fork_exec()",
            "import subprocess\nsubprocess.run(['curl', 'x'])",
            "import subprocess\nsubprocess.run('x', shell=True)", "_popen_factory(['curl', 'x'])",
            "import subprocess as s\ns.run(['curl', 'x'])",
            "import sys\nsys.modules['socket']", "__import__('socket')", "eval('1')", "exec('1')", "compile('1', '', 'exec')",
            "import os\ngetattr(os, 'sys' + 'tem')('x')", "().__class__.__base__.__subclasses__()",
            "__builtins__['eval']", "def f(x: '__import__(\"socket\")'): pass",
            "import os\nmatch os:\n    case object(system=x): x('y')",
        ):
            with self.subTest(code):
                self.assertTrue(update.ways_out(code, "it"))

    def test_the_running_server_cannot_open_a_connection(self):
        code = (
            "import socket\n"
            "from apple_mail_mcp.fork_guard import GuardRefused, block_network\n"
            "socket.socketpair()[0].close()\n"
            "block_network()\n"
            "socket.socketpair()[0].close()\n"  # what the server's own event loop needs
            "s = socket.socket()\n"
            "for go in (lambda: s.connect(('127.0.0.1', 9)), lambda: s.connect_ex(('127.0.0.1', 9)),\n"
            "           lambda: socket.getaddrinfo('localhost', 80), lambda: s.bind(('127.0.0.1', 0)),\n"
            "           lambda: socket.socket(type=socket.SOCK_DGRAM).sendto(b'x', ('127.0.0.1', 9))):\n"
            "    try:\n        go()\n    except GuardRefused:\n        continue\n"
            "    raise SystemExit('a connection got through')\n"
        )
        done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": os.pathsep.join(
            [str(PLUGIN), *sys.path])}, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_server_uses_the_guard(self):
        self.assertIsInstance(mcp, GuardedMCP)


if __name__ == "__main__":
    unittest.main()
