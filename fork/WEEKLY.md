# The weekly update

Brings upstream's changes into this fork without bringing back what the fork leaves out.

## Steps

1. Get this repository with its full history (not a shallow clone), and switch to `main`.
2. In a new virtual environment (Python 3.11 or later), install `plugin/fork/requirements.lock` with `pip install --require-hashes`, and pytest.
3. Run `python fork/update.py`. It merges upstream on a new `sync/` branch, runs every test, and ends with one word:

| Result | Meaning | What to do |
|---|---|---|
| **NOTHING NEW** | Upstream has not changed. | Stop. Say nothing. |
| **CLEAN** | Merged, every test passed, nothing new is allowed. | Push the branch and open a pull request into this fork's `main`. |
| **LOOK** | Merged, but something needs a decision. | Fix what the table below allows, commit, run `python fork/update.py --check`, then open the pull request. |
| **STUCK** | Upstream changed the same lines as this fork. | Resolve the files it names, commit the merge, run `--check`. |

Always open the pull request in this fork, never upstream. Push no tags.

## Fixing a LOOK

| What it found | Fix | Wait for the owner? |
|---|---|---|
| A new tool | Add it to `OFF_TOOLS` with a reason. It stays off. | No. Mention it in one line. |
| A tool that is off was renamed | Rename it in `OFF_TOOLS`. | No. |
| An allowed tool was renamed | Read the new code, then rename it in `ALLOWED_TOOLS`. | Yes |
| A drafting choice the fork relies on is gone | That tool turned itself off. Read the new code, then update its rule. | Yes |
| The guard refused a script | Find out why. Never loosen a rule only to make a test pass. | Yes |
| Libraries, start scripts or workflows changed | Say what changed. | Yes |
| One of upstream's own tests fails | Say which. Never skip or edit it. | Yes |

`--check` keeps saying LOOK after a fix that changes what the fork allows, or when libraries, start scripts or workflows changed, so those can't pass by accident.

A new argument on a tool is not a LOOK. It shows under "Tools:", and stays hidden from Claude until someone adds it to that tool's rule.

## What counts as news

A new tool or argument that is now off or hidden (one line, in case it is wanted), anything in the "Yes" rows, STUCK, or the update failing to run. A CLEAN week with no change under "Tools:" is not news.

## After the merge

The copy on the Mac changes only when someone runs `git pull` there and restarts the server. If `requirements.lock` changed, the next start sets the libraries up again by itself.

## Access it needs

Read access to upstream (public), write access to this fork, and the Python package index. It never needs a Mac, Apple Mail or any email.

## How it did on real history

Tried on December 31, 2026: this fork's changes on upstream's v3.3.0, then the 66 upstream commits up to December 30 in seven steps, one per week that had changes. Three small settings had to match v3.3.0 first; for example, forwarding could only send back then, so it was off.

| Step | Commits | Conflict | Result |
|---|---|---|---|
| Nov 4 | 6 | none | CLEAN |
| Nov 11 | 7 | none | CLEAN, 1 new argument hidden |
| Nov 18 | 14 | `plugin.json`, settled by rule | CLEAN, 2 new arguments |
| Nov 25 | 13 | none | CLEAN, 3 new arguments |
| Dec 2 | 6 | none | CLEAN |
| Dec 23 | 13 | none | CLEAN |
| Dec 30 | 7 | none | LOOK: upstream added a GitHub workflow |

Made-up bad updates were tried too, and none came out CLEAN: a renamed tool, a new tool that archives mail while claiming to only read, a reading tool that quietly marks mail as read, a second server added to the plugin, a script started around the guard, and a change to the same line as this fork's.
