"""The process an agent starts for every hook call. Standard library only, on purpose.

    python3 -I -S hook_client.py claude-code /run/sdguard/guard.sock [timeout seconds]

It passes the hook's JSON to the guard (``sdguard serve``) and prints the guard's answer. The
guard runs in another container, so the agent can neither read its rules nor stop it, and this
client needs none of sdguard's packages in the agent's environment.

If the guard does not answer, the client answers closed: it denies a tool call and refuses the
end of the turn once. Claude Code's ``onFailure`` does not cover Stop, so exiting with an error
would let the turn end unchecked. Every such answer is exit code 0 with explicit JSON.
"""

import json
import socket
import sys

DOWN = (
    "sdguard could not check this step: the guard did not answer. This is a fault of the check, "
    "not of your code."
)


def closed(payload):  # type: ignore[no-untyped-def]  # also runs on Pythons without sdguard
    """The same answers as ``sdguard.adapters.claude_code.ClaudeCode.failed``."""
    name = payload.get("hook_event_name")
    if name == "PreToolUse":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": DOWN,
            }
        }
    if name == "SessionStart" or (name == "Stop" and payload.get("stop_hook_active")):
        return {"systemMessage": DOWN}
    return {"decision": "block", "reason": DOWN}


def ask(path, request, timeout):  # type: ignore[no-untyped-def]
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(path)
        sock.sendall(json.dumps(request).encode())
        sock.shutdown(socket.SHUT_WR)
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    reply = json.loads(data)
    return reply["output"], int(reply["exit_code"])


def main(argv):  # type: ignore[no-untyped-def]
    agent, path = argv[0], argv[1]
    timeout = float(argv[2]) if len(argv) > 2 else 110.0
    payload = {}
    try:
        payload = json.loads(sys.stdin.read())
        output, code = ask(path, {"agent": agent, "payload": payload}, timeout)
    except Exception:  # noqa: BLE001  # whatever went wrong, the answer must be closed
        output, code = closed(payload if isinstance(payload, dict) else {}), 0
    if output is not None:
        sys.stdout.write(json.dumps(output))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
