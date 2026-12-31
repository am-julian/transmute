#!/usr/bin/env bash
# Claude Code PostToolUse hook: right after Claude opens a pull request, remind it to start a code review in a
# subagent (the CLAUDE.md rule). Matches `gh api .../pulls` calls that create a PR (they send a title and a head)
# and the GitHub MCP create_pull_request tool. Prints nothing for any other call.
input=$(cat)
printf '%s' "$input" | python3 -c '
import json, re, sys
d = json.load(sys.stdin)
tool, args = d.get("tool_name", ""), d.get("tool_input") or {}
cmd = args.get("command", "") if tool == "Bash" else ""
opened = tool.endswith("create_pull_request") or (
    re.search(r"\bgh\s+api\b", cmd) and re.search(r"/pulls(\s|$|\"|\x27)", cmd)
    and re.search(r"\btitle=", cmd) and re.search(r"\bhead=", cmd))
if opened:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
        "You just opened a pull request. Per CLAUDE.md, start a code review of it in a subagent now "
        "(the /code-review skill on the PR), then fix what it confirms or report it to the owner."}}))
' 2>/dev/null
exit 0
