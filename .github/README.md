# Apple Mail for Claude: read, draft, archive and trash

A fork of [patrickfreyer/apple-mail-mcp](https://github.com/patrickfreyer/apple-mail-mcp) that can read Apple Mail, prepare drafts, archive, and move mail to Trash. It can't send or erase anything. You press Send yourself, in Mail.

| | Tools |
|---|---|
| **Can** | read, search and list mail, threads, attachments, accounts and mailboxes; count and sort what needs a reply; write new drafts, replies and forwards as drafts |
| **Can, after asking you each time** | `archive_emails` and `trash_emails`: move emails from an inbox to the same account's Archive or Trash |
| **Can't** | send, erase, empty the Trash, move mail anywhere else, mark, flag, create mailboxes, export mail, save attachments, force a sync |

There is no setting that turns the rest back on.

## How it is kept that way

`plugin/apple_mail_mcp/fork_guard.py` does it in three layers, and each holds without the others:

1. **Tools.** Only the tools on its list exist. Anything new upstream stays off until someone adds it.
2. **Choices.** The drafting tools have no "send" or "delete" choice.
3. **Scripts.** Every script is read just before macOS runs it, and refused if it would change mail. The one exception is the exact move script of the two tools below.

While it runs, the server also can't open an internet connection, so what it reads goes only to Claude.

Upstream's code is unchanged except for one line in `server.py` and one in `plugin.json`, so updates merge easily. They come in every weekend, and merge by themselves only when every check passes: [`fork/WEEKLY.md`](../fork/WEEKLY.md).

## How archive and trash work

These two are this fork's own. Upstream's move and delete tools stay off.

- Claude Code asks before every call and shows the subjects, even if you allowed the whole server. The tools carry its "always ask" mark, `anthropic/requiresUserInteraction`. The server can't ask by itself, so don't connect it to an app that ignores that mark.
- Each email is named by its number and its exact subject. If one doesn't match what is in Mail, nothing is moved.
- They take mail only from the inbox, at most 50 at a time, and only to the same account's Archive or Trash, found by name. Gmail's archive is All Mail.
- Afterwards they look at the inbox again and say which emails really left. Some people report that Mail ignores or undoes a move to Gmail's All Mail.
- To undo, move the email back in Mail.

## Start it from this folder

Use `plugin/fork/start.sh`. It runs the code in this folder with the exact library files in `plugin/fork/requirements.lock`, and needs Python 3.11 to 3.14.

Don't use the `uvx mcp-apple-mail` command from upstream's README. It downloads upstream's full version, which can send and delete. Upstream's `start_mcp.sh` and `.mcpb` bundle use other library versions, which this fork isn't tested with.

Upstream's own guide is in the [main README](../README.md). The license is MIT, as upstream.
