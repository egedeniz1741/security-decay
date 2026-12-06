"""The process an agent starts for every hook call. Standard library only, on purpose.

    python3 -I -S hook_client.py claude-code /run/sdguard/guard.sock [timeout seconds]
    python3 -I -S hook_client.py antigravity /run/sdguard/guard.sock <timeout> <event name>

Antigravity does not write the event's name into its JSON, so the command in ``hooks.json`` says
which one it is and the client adds it.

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


def closed(payload, agent="claude-code"):  # type: ignore[no-untyped-def]  # no sdguard here
    """The same answers as the adapters' ``failed``."""
    name = payload.get("hook_event_name")
    if agent == "antigravity":
        if name in ("PostToolUse", "PostInvocation"):
            return {}
        if name == "Stop":
            if payload.get("executionNum") != 0:
                return {"decision": "stop"}
            return {"decision": "continue", "reason": DOWN}
        return {"decision": "deny", "reason": DOWN}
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
    event = {"hook_event_name": argv[3]} if len(argv) > 3 else {}
    payload = dict(event)
    try:
        payload = {**json.loads(sys.stdin.read()), **event}
        output, code = ask(path, {"agent": agent, "payload": payload}, timeout)
    except Exception:  # noqa: BLE001  # whatever went wrong, the answer must be closed
        output, code = closed(payload, agent), 0
    if output is not None:
        sys.stdout.write(json.dumps(output))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
