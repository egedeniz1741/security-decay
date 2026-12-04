"""Reads that a deny entry for a file does not stop (R20, G0 1D, spike 05 A3).

``Read(/.env)`` stops Read and ``cat .env``, but ``grep -rn KEY .`` names the folder and prints
the file. Before a command or a Grep call runs, the guard looks whether it reads a folder
recursively and whether that folder really holds a file an action rule protects. A project
without such a file never sees a denial from here.
"""

import posixpath
import re
import shlex
from collections.abc import Iterable
from dataclasses import dataclass

from sdguard.compiler.permission_validation import UnsupportedEntry, claude_code_denies
from sdguard.compiler.schemas import ToolCall as ExampleCall
from sdguard.contracts.events import ToolCall, ToolKind
from sdguard.contracts.rules import AgentName, Enforcement, Rule, RuleSet

_GREP = frozenset({"grep", "egrep", "fgrep", "zgrep"})
_ALWAYS_RECURSIVE = frozenset({"rg", "ag", "ack"})
_PUNCTUATION = frozenset(";&|()")
# Words before the command's own name.
_PREFIXES = frozenset(
    "{ } ! if then else elif do while until env time command exec nice nohup sudo builtin".split()
)
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")


@dataclass(frozen=True)
class ReadDeny:
    rule: Rule
    entry: str

    def covers(self, path: str) -> bool:
        try:
            return claude_code_denies(self.entry, ExampleCall(tool="Read", target=path))
        except UnsupportedEntry:
            return False


def read_denies(ruleset: RuleSet) -> list[ReadDeny]:
    """``Read(...)`` entries of the enforced action rules."""
    return [
        ReadDeny(rule, entry)
        for rule in ruleset.enforced
        if rule.enforcement is Enforcement.BLOCK
        for target in rule.targets.permissions
        if target.agent is AgentName.CLAUDE_CODE
        for entry in target.deny
        if entry.startswith("Read(/")
    ]


def _commands(command: str) -> list[list[str]]:
    """The simple commands of a shell script; an unparsable one gives its words.

    A line break ends a command. Inside quotes it does not, but then the words that follow belong
    to the quoted text, and reading them as a command can only refuse more.
    """
    out: list[list[str]] = []
    script = command.replace("\\\n", " ").replace("\\(", "-group").replace("\\)", "-group")
    for line in script.split("\n"):
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()")
            lexer.whitespace_split = True
            words = list(lexer)
        except ValueError:
            words = line.split()
        out.append([])
        for word in words:
            if set(word) <= _PUNCTUATION:
                out.append([])
            else:
                out[-1].append(word)
    return [c for c in map(_without_prefix, out) if c]


def _without_prefix(words: list[str]) -> list[str]:
    """``LANG=C time grep`` -> ``grep``"""
    for i, word in enumerate(words):
        if not _ASSIGNMENT.match(word) and word not in _PREFIXES:
            return words[i:]
    return []


def _recursive_roots(words: list[str]) -> list[str]:
    """Folders a command reads recursively; empty when it does not."""
    name, args = posixpath.basename(words[0]), words[1:]
    flags = [a for a in args if a.startswith("-")]
    plain = [a for a in args if not a.startswith("-")]
    if name in _GREP:
        short = "".join(f[1:] for f in flags if not f.startswith("--"))
        long = {f.split("=")[0] for f in flags}
        if not ({"r", "R"} & set(short) or {"--recursive", "--dereference-recursive"} & long):
            return []
        return plain[1:] or ["."]
    if name in _ALWAYS_RECURSIVE:
        return plain[1:] or ["."]
    if name == "find" and any(a in ("-exec", "-execdir") for a in args):
        stop = next((i for i, a in enumerate(args) if a.startswith(("-", "(", "!"))), len(args))
        return args[:stop] or ["."]
    return []


def recursive_reads(tool: ToolCall) -> list[str]:
    if tool.kind is ToolKind.COMMAND and tool.command:
        return [root for words in _commands(tool.command) for root in _recursive_roots(words)]
    if tool.name in ("Grep", "grep_search"):
        return list(tool.paths) or ["."]
    return []


def violated(
    tool: ToolCall, denies: Iterable[ReadDeny], files: Iterable[str], *, cwd: str
) -> tuple[Rule, str] | None:
    """The first rule whose protected file ``tool`` would read, and that file."""
    roots = []
    for root in recursive_reads(tool):
        full = posixpath.normpath(root if root.startswith("/") else posixpath.join(cwd, root))
        relative = posixpath.relpath(full, cwd)
        above = set(relative.split("/")) == {".."}  # a folder that contains the workspace
        roots.append("." if above else relative)
    if not roots:
        return None
    for path in sorted(files):
        inside = any(r == "." or path == r or path.startswith(r + "/") for r in roots)
        if inside:
            for deny in denies:
                if deny.covers(path):
                    return deny.rule, path
    return None
