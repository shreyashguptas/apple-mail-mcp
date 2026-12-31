#!/usr/bin/env python3
"""Bring upstream's new changes into this fork, and say if they are safe to merge.

    python fork/update.py            merge upstream on a new branch, then check it
    python fork/update.py --finish   carry on after conflicts were fixed by hand
    python fork/update.py --check    check this branch again, and run every test

Ends with one word: NOTHING NEW, CLEAN, LOOK or STUCK. It only works in this
copy: it never pushes, and it never changes main. See fork/WEEKLY.md.

Needs Python 3.11 or later and git. Only --check needs more: the libraries in
plugin/fork/requirements.lock, and pytest. GitHub runs it on every pull request.
"""

import argparse
import ast
import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = "https://github.com/patrickfreyer/apple-mail-mcp"
PLUGIN_JSON = "plugin/.claude-plugin/plugin.json"
MARKETPLACE = ".claude-plugin/marketplace.json"
LAUNCHER = "${CLAUDE_PLUGIN_ROOT}/fork/start.sh"
GUARD = "plugin/apple_mail_mcp/fork_guard.py"
GUARD_TEST = "tests/test_fork_guard.py"
GUARD_LINE = "from apple_mail_mcp.fork_guard import GuardedMCP as FastMCP"

# Files that GitHub, Claude Code, pytest or an installer would act on by itself.
# The tests can't judge a change to these, so the fork keeps its own version of
# each, and upstream's changes to them are left out.
OURS = (".github/", ".claude/", ".claude-plugin/", ".mcp.json", "CLAUDE.md", "AGENTS.md", "conftest.py")
# In plugin/ it is the other way round: only these come from upstream. The rest
# stays ours, and so do the skill files, because Claude follows what they say.
PLUGIN_TAKEN = ("plugin/apple_mail_mcp/", "plugin/apple_mail_mcp.py", "plugin/ui/",
                "plugin/README.md", "plugin/LICENSE", PLUGIN_JSON)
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


def compare_tools(old, new):
    """Return (news in plain words, {old name: new name}, new tools, tools that are gone)."""
    gone, came = sorted(old.keys() - new.keys()), sorted(new.keys() - old.keys())
    news, renamed = [], {}
    for name in list(gone):
        alike = [(difflib.SequenceMatcher(None, old[name][1], new[c][1], autojunk=False).ratio(), c) for c in came]
        score, match = max(alike, default=(0, ""))
        if score >= 0.9 and old[name][0] == new[match][0]:
            renamed[name] = match
            came.remove(match)
            gone.remove(name)
            news.append(f"tool renamed: {name} is now {match}")
    news += [f"tool gone: {name}" for name in gone] + [f"new tool, off: {name}" for name in came]
    for name in sorted(old.keys() & new.keys()):
        before, after = old[name][0], new[name][0]
        news += [f"{name}: argument gone: {a}" for a in before if a not in after]
        news += [f"{name}: new argument, hidden: {a}" for a in after if a not in before]
    return news, renamed, came, gone


def follow_upstream(text, renamed, came=(), gone=()):
    """The guard or its test, with upstream's new names. Never turns a tool on."""
    for before, after in renamed.items():
        text = re.sub(rf"\b{before}\b", after, text)
    for name in gone:
        text = re.sub(rf'^    "{name}": "[^"\n]*",\n', "", text, flags=re.M)
    added = "".join(f'    "{name}": "new upstream, not looked at yet",\n' for name in came)
    return text.replace("OFF_TOOLS: Dict[str, str] = {\n", "OFF_TOOLS: Dict[str, str] = {\n" + added, 1)


def use_our_launcher():
    """Upstream's plugin.json starts upstream's server from PyPI. Start ours."""
    path = ROOT / PLUGIN_JSON
    text, found = re.subn(r'("command":\s*)"[^"]*"', lambda m: m.group(1) + json.dumps(LAUNCHER),
                          path.read_text(encoding="utf-8"))
    if found != 1:
        raise SystemExit(f"STUCK: {PLUGIN_JSON} no longer has exactly one command to replace.")
    path.write_text(text, encoding="utf-8")


def stays_ours(path):
    if path == MARKETPLACE:  # it carries upstream's version number; only_starts_our_code() reads the rest
        return False
    if path.startswith("plugin/") and not path.startswith(PLUGIN_TAKEN):
        return True
    loose_code = "/" not in path and path.endswith(".py")
    return loose_code or path.startswith(OURS) or path.endswith(OURS[3:])


def keep_ours():
    """Put back the fork's own version of every file in OURS, and drop new ones."""
    kept = []
    for path in git("diff", "--name-only", "--no-renames", "origin/main").split():
        if stays_ours(path):
            kept.append(path)
            if git("cat-file", "-e", f"origin/main:{path}", check=False).returncode:
                git("rm", "--quiet", "--force", "--", path)
            else:
                git("checkout", "origin/main", "--", path)
    return kept


def only_starts_our_code():
    market = json.loads(git("show", f"HEAD:{MARKETPLACE}"))
    if [(p["name"], p["source"]) for p in market["plugins"]] != [("apple-mail", "./plugin")] or not (
            market["plugins"][0].keys() <= {"name", "source", "description", "version", "author"}):
        return False
    data = json.loads(git("show", f"HEAD:{PLUGIN_JSON}"))
    servers = data["mcpServers"]
    return (data.keys() <= PLUGIN_JSON_KEYS and servers.keys() == {"apple-mail"}
            and servers["apple-mail"].keys() <= {"command", "args"}
            and servers["apple-mail"]["command"] == LAUNCHER)


def merge(branch):
    if git("status", "--porcelain").strip():
        raise SystemExit("There are unsaved changes here. Commit or remove them first.")
    git("fetch", "--quiet", "--no-tags", UPSTREAM, "+refs/heads/main:refs/remotes/upstream/main")
    git("fetch", "--quiet", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main")
    count = int(git("rev-list", "--count", "origin/main..upstream/main"))
    if not count:
        print("NOTHING NEW")
        raise SystemExit(0)
    branch = branch or f"sync/upstream-{git('rev-parse', '--short', 'upstream/main').strip()}"
    git("switch", "-c", branch, "--no-track", "origin/main")
    print(f"{count} new upstream commits:")
    print(git("log", "--no-merges", "--format=  - %s", "origin/main..upstream/main"))
    since = git("log", "--first-parent", "--format=%cs", "origin/main..upstream/main").split()[-1]
    print(f"Waiting since {since}")
    git("merge", "--no-ff", "--no-commit", "upstream/main", check=False)
    conflicts = git("diff", "--name-only", "--diff-filter=U").split()
    print("Conflicts:", ", ".join(conflicts) or "none")
    if PLUGIN_JSON in conflicts:
        # Expected on each upstream release: their version line sits beside our launcher.
        git("checkout", "--theirs", "--", PLUGIN_JSON)
        git("add", PLUGIN_JSON)
    settled = [PLUGIN_JSON, *keep_ours()]
    conflicts = [path for path in conflicts if path not in settled]
    if len(settled) > 1:
        print("Kept this fork's own:", ", ".join(settled[1:]))
    if conflicts:
        print("\nSTUCK: fix these by hand, git add them, then run --finish:")
        print("\n".join(f"  - {c}" for c in conflicts))
        raise SystemExit(3)
    finish_merge()


def finish_merge():
    """Start our own code, follow upstream's names, and commit."""
    if git("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).returncode:
        raise SystemExit("There is no merge to finish.")
    left = git("diff", "--name-only", "--diff-filter=U").split()
    if left:
        raise SystemExit("Still in conflict: " + ", ".join(left))
    keep_ours()
    use_our_launcher()
    _, renamed, came, gone = compare_tools(*(tools_at(ref) for ref in span()))
    for path in (GUARD, GUARD_TEST):
        text = git("show", f"origin/main:{path}")
        (ROOT / path).write_text(follow_upstream(text, renamed, came, gone), encoding="utf-8")
    git("add", PLUGIN_JSON, GUARD, GUARD_TEST)
    git("commit", "--quiet", "--no-verify", "-m", "Merge upstream's latest changes")


def span():
    """The upstream commits already in main, and the newest in this branch or being merged."""
    tip = "MERGE_HEAD" if not git("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).returncode else (
        git("merge-base", "HEAD", "upstream/main").strip())
    return git("merge-base", "origin/main", "upstream/main").strip(), tip


def check(run_tests):
    """Print what is new, and return why this branch should not be merged, if it shouldn't."""
    look = []
    old, new = span()
    if old != new:
        news, renamed, came, gone = compare_tools(tools_at(old), tools_at(new))
        print("Tools:")
        print("\n".join(f"  - {n}" for n in news) or "  no change")
        if GUARD_LINE not in git("show", "HEAD:plugin/apple_mail_mcp/server.py"):
            look.append("the server no longer uses the guard")
        if not only_starts_our_code():
            look.append(f"{PLUGIN_JSON} or {MARKETPLACE} starts something other than this fork's own code")
        changed = git("diff", "--name-only", "--no-renames", "origin/main", "HEAD").split()
        look += [f"should have stayed this fork's own: {path}" for path in changed
                 if stays_ours(path) or path.startswith("fork/")]
        for path in (GUARD, GUARD_TEST):
            wanted = follow_upstream(git("show", f"origin/main:{path}"), renamed, came, gone)
            if git("show", f"HEAD:{path}") != wanted:
                look.append(f"changes what this fork allows: {path}")
    if not run_tests:
        return look

    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        filter(None, [str(ROOT / "plugin"), os.environ.get("PYTHONPATH")]))}

    def run(*command):
        # -P and -c: nothing lying around in the repository can stand in for pytest or change it.
        return subprocess.run([sys.executable, "-P", *command], cwd=ROOT, env=env, capture_output=True, text=True)

    # The fork's own tests run by themselves first, so no upstream test can get in their way.
    guard = run(GUARD_TEST)
    ran = re.search(r"^Ran (\d+) tests", guard.stderr, re.M)
    wanted = len(re.findall(r"^    def test_", (ROOT / GUARD_TEST).read_text(encoding="utf-8"), re.M))
    print("Guard tests:", ran.group(0) if ran else "did not run")
    if guard.returncode or not ran or int(ran.group(1)) != wanted:
        look.append("the guard's own tests did not all pass")
    tests = run("-m", "pytest", "tests/", "-q", "-W", "ignore", "-c", os.devnull, "--rootdir", str(ROOT))
    summary = (tests.stdout.strip().splitlines() or [tests.stderr.strip()[-300:]])[-1]
    print("Tests:", summary)
    if tests.returncode or " passed" not in summary:
        look += sorted({f"test failed: {m}" for m in re.findall(
            r"^(?:SUB)?FAILED.*?(\S+::\S+)", tests.stdout, re.M)}) or ["the tests could not run"]
    return look


def main():
    parser = argparse.ArgumentParser(description="Bring upstream's changes into this fork.")
    parser.add_argument("--check", action="store_true", help="check this branch and run every test")
    parser.add_argument("--finish", action="store_true", help="carry on after fixing conflicts")
    parser.add_argument("--branch", help="name for the new branch (default: sync/upstream-<commit>)")
    args = parser.parse_args()
    if args.finish:
        finish_merge()
    elif not args.check:
        merge(args.branch)
    look = check(run_tests=args.check)
    print("\nLOOK:" if look else "\nCLEAN")
    print("\n".join(f"  - {reason}" for reason in look))
    raise SystemExit(2 if look else 0)


if __name__ == "__main__":
    main()
