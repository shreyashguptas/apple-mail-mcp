#!/usr/bin/env python3
"""Bring upstream's new changes into this fork, and say if anyone needs to look.

    python fork/update.py            merge upstream on a new branch, then check it
    python fork/update.py --check    check the merge on this branch again

Ends with one word: NOTHING NEW, CLEAN, LOOK or STUCK. It only works in this
copy: it never pushes, and it never changes main. See fork/WEEKLY.md.

Run it with a Python that has the libraries in plugin/fork/requirements.lock,
and pytest.
"""

import argparse
import ast
import difflib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = "https://github.com/patrickfreyer/apple-mail-mcp"
PLUGIN_JSON = "plugin/.claude-plugin/plugin.json"
LAUNCHER = "${CLAUDE_PLUGIN_ROOT}/fork/start.sh"
GUARD = "plugin/apple_mail_mcp/fork_guard.py"
GUARD_TEST = "tests/test_fork_guard.py"
GUARD_LINE = "from apple_mail_mcp.fork_guard import GuardedMCP as FastMCP"

# Files that decide what gets installed or run, or that Claude Code loads by
# itself. The tests can't judge a change to these, so a person looks.
SENSITIVE = (".github/workflows/", ".claude/", ".mcp.json", "CLAUDE.md", "AGENTS.md", "conftest.py")
# Everything in plugin/ is sensitive too, except its Python code (the tests
# cover that) and these.
PLUGIN_HARMLESS = ("plugin/README.md", "plugin/LICENSE", "plugin/skills/", "plugin/ui/", PLUGIN_JSON)
PLUGIN_JSON_KEYS = {
    "name", "description", "version", "author", "homepage", "repository", "license", "keywords", "mcpServers",
}


def git(*args, check=True):
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if check and done.returncode:
        raise SystemExit(f"git {' '.join(args)} failed:\n{done.stderr}{done.stdout}")
    return done.stdout if check else done


def tools_at(ref):
    """{tool name: (arguments, code)} for every @mcp.tool in *ref*."""
    tools = {}
    for path in git("ls-tree", "-r", "--name-only", ref, "plugin/").split():
        if not path.endswith(".py"):
            continue
        for node in ast.walk(ast.parse(git("show", f"{ref}:{path}"))):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                call = deco.func if isinstance(deco, ast.Call) else deco
                if ast.unparse(call).split(".")[-1] == "tool":
                    name = next((ast.literal_eval(k.value) for k in getattr(deco, "keywords", [])
                                 if k.arg == "name"), node.name)
                    spec = node.args
                    names = [a.arg for a in spec.posonlyargs + spec.args + spec.kwonlyargs]
                    tools[name] = (names, "\n".join(ast.unparse(b) for b in node.body))
    return tools


def tool_news(old, new):
    """Plain sentences on tools and arguments that came, went or were renamed."""
    news, gone, came = [], sorted(old.keys() - new.keys()), sorted(new.keys() - old.keys())
    for name in gone:
        alike = [(difflib.SequenceMatcher(None, old[name][1], new[c][1], autojunk=False).ratio(), c) for c in came]
        score, match = max(alike, default=(0, ""))
        if score > 0.6:
            came.remove(match)
            news.append(f"tool renamed: {name} is now {match} ({score:.0%} the same code)")
        else:
            news.append(f"tool gone: {name}")
    news += [f"new tool: {name}" for name in came]
    for name in sorted(old.keys() & new.keys()):
        before, after = old[name][0], new[name][0]
        news += [f"{name}: argument gone: {a}" for a in before if a not in after]
        news += [f"{name}: new argument: {a}" for a in after if a not in before]
    return news


def use_our_launcher():
    """Upstream's plugin.json starts upstream's server from PyPI. Start ours."""
    path = ROOT / PLUGIN_JSON
    text, found = re.subn(r'("command":\s*)"[^"]*"', lambda m: m.group(1) + json.dumps(LAUNCHER),
                          path.read_text(encoding="utf-8"))
    if found != 1:
        raise SystemExit(f"STUCK: {PLUGIN_JSON} no longer has exactly one command to replace.")
    path.write_text(text, encoding="utf-8")


def installs(ref):
    """pyproject.toml at *ref*, without the parts that are only words."""
    data = tomllib.loads(git("show", f"{ref}:pyproject.toml"))
    for words in ("version", "description", "keywords", "classifiers", "readme"):
        data["project"].pop(words, None)
    return data


def is_sensitive(path, old, new):
    if path == "pyproject.toml":
        return installs(old) != installs(new)
    if path.startswith("plugin/"):
        return path == "plugin/apple_mail_mcp.py" or not (
            path.endswith(".py") or path.startswith(PLUGIN_HARMLESS))
    return path.startswith(SENSITIVE) or path.endswith(SENSITIVE)


def only_starts_our_code():
    data = json.loads(git("show", f"HEAD:{PLUGIN_JSON}"))
    servers = data["mcpServers"]
    return (data.keys() <= PLUGIN_JSON_KEYS and servers.keys() == {"apple-mail"}
            and servers["apple-mail"].keys() <= {"command", "args"}
            and servers["apple-mail"]["command"] == LAUNCHER)


def merge():
    if git("status", "--porcelain").strip():
        raise SystemExit("There are unsaved changes here. Commit or remove them first.")
    git("fetch", "--quiet", "--no-tags", UPSTREAM, "+refs/heads/main:refs/remotes/upstream/main")
    git("fetch", "--quiet", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main")
    count = int(git("rev-list", "--count", "origin/main..upstream/main"))
    if not count:
        print("NOTHING NEW")
        raise SystemExit(0)
    git("switch", "-c", f"sync/upstream-{git('rev-parse', '--short', 'upstream/main').strip()}", "--no-track", "origin/main")
    print(f"{count} new upstream commits:")
    print(git("log", "--no-merges", "--format=  - %s", "origin/main..upstream/main"))
    git("merge", "--no-ff", "--no-commit", "upstream/main", check=False)
    conflicts = git("diff", "--name-only", "--diff-filter=U").split()
    print("Conflicts:", ", ".join(conflicts) or "none")
    if PLUGIN_JSON in conflicts:
        # Expected on each upstream release: their version line sits beside our launcher.
        git("checkout", "--theirs", "--", PLUGIN_JSON)
        conflicts.remove(PLUGIN_JSON)
        print(f"  settled by rule: {PLUGIN_JSON}")
    if conflicts:
        print("\nSTUCK: fix these by hand, commit the merge, then run --check:")
        print("\n".join(f"  - {c}" for c in conflicts))
        raise SystemExit(3)
    use_our_launcher()
    git("add", PLUGIN_JSON)
    git("commit", "--quiet", "--no-verify", "-m", f"Merge {count} upstream commits")


def beyond_off_list(ref):
    """The guard at *ref*, leaving out OFF_TOOLS, which can only name more tools as off."""
    tree = ast.parse(git("show", f"{ref}:{GUARD}"))
    return ast.dump(ast.Module([n for n in tree.body if not (
        isinstance(n, ast.AnnAssign) and ast.unparse(n.target) == "OFF_TOOLS")], []))


def check():
    """Print what is new, and return why someone should look, if they should."""
    # The upstream commit already in main, against the one merged here.
    old, new = git("merge-base", "origin/main", "upstream/main").strip(), "upstream/main"
    if git("merge-base", "--is-ancestor", "upstream/main", "HEAD", check=False).returncode or old == git(
            "rev-parse", "upstream/main").strip():
        raise SystemExit("This branch has no new upstream merge to check.")
    look = []
    print("Tools:")
    print("\n".join(f"  - {n}" for n in tool_news(tools_at(old), tools_at(new))) or "  no change")
    look += [f"changes what is installed or run: {path}"
             for path in git("diff", "--name-only", old, new).split() if is_sensitive(path, old, new)]
    if GUARD_LINE not in git("show", "HEAD:plugin/apple_mail_mcp/server.py"):
        look.append("the server no longer uses the guard")
    if not only_starts_our_code():
        look.append(f"{PLUGIN_JSON} starts something other than this fork's own code")
    if beyond_off_list("origin/main") != beyond_off_list("HEAD"):
        look.append("this update changes what the fork allows")
    own = git("diff", "--name-only", "origin/main", "HEAD", "--", "plugin/fork", "fork", GUARD_TEST).split()
    look += [f"this update edits the fork's own file: {path}" for path in own]

    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        filter(None, [str(ROOT / "plugin"), os.environ.get("PYTHONPATH")]))}
    tests = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "-W", "ignore"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    summary = tests.stdout.strip().splitlines()[-1:] or [tests.stderr.strip()[-300:]]
    print("Tests:", summary[0])
    if tests.returncode:
        look += sorted({f"test failed: {m}" for m in re.findall(
            r"^(?:SUB)?FAILED.*?(\S+::\S+)", tests.stdout, re.M)}) or ["the tests could not run"]
    return look


def main():
    parser = argparse.ArgumentParser(description="Bring upstream's changes into this fork.")
    parser.add_argument("--check", action="store_true", help="only check the merge on this branch")
    if not parser.parse_args().check:
        merge()
    look = check()
    print("\nLOOK:" if look else "\nCLEAN")
    print("\n".join(f"  - {reason}" for reason in look))
    raise SystemExit(2 if look else 0)


if __name__ == "__main__":
    main()
