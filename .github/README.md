# Apple Mail for Claude: read and draft only

A fork of [patrickfreyer/apple-mail-mcp](https://github.com/patrickfreyer/apple-mail-mcp) that can read Apple Mail and prepare drafts, and nothing else. You press Send yourself, in Mail.

| | Tools |
|---|---|
| **Can** | read, search and list mail, threads, attachments, accounts and mailboxes; count and sort what needs a reply; write new drafts, replies and forwards as drafts |
| **Can't** | send, delete, trash, move, mark, flag, create mailboxes, export mail, save attachments, force a sync |

There is no setting that turns the rest back on.

## How it is kept that way

`plugin/apple_mail_mcp/fork_guard.py` does it in three layers, and each holds without the others:

1. **Tools.** Only the tools on its list exist. Anything new upstream stays off until someone adds it.
2. **Choices.** The drafting tools have no "send" or "delete" choice.
3. **Scripts.** Every script is read just before macOS runs it, and refused if it would change mail.

While it runs, the server also can't open an internet connection, so what it reads goes only to Claude.

Upstream's code is unchanged except for one line in `server.py` and one in `plugin.json`, so updates merge easily. They come in every weekend, and merge by themselves only when every check passes: [`fork/WEEKLY.md`](../fork/WEEKLY.md).

## Start it from this folder

Use `plugin/fork/start.sh`. It runs the code in this folder with the exact library files in `plugin/fork/requirements.lock`, and needs Python 3.11 to 3.14.

Don't use the `uvx mcp-apple-mail` command from upstream's README. It downloads upstream's full version, which can send and delete. Upstream's `start_mcp.sh` and `.mcpb` bundle use other library versions, which this fork isn't tested with.

Upstream's own guide is in the [main README](../README.md). The license is MIT, as upstream.
