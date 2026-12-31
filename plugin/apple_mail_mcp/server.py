"""FastMCP server instance and user preferences."""

import os
from apple_mail_mcp.fork_guard import GuardedMCP as FastMCP  # fork: read and draft only

# Initialize FastMCP server
mcp = FastMCP("Apple Mail MCP")

# Load user preferences from environment
USER_PREFERENCES = os.environ.get("USER_EMAIL_PREFERENCES", "")

# Read-only mode flag — set via --read-only CLI argument.
# When enabled, tools that send email are disabled. Drafts remain available.
READ_ONLY = False
