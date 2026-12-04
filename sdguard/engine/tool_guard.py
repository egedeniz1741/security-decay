"""Reads that a deny entry for a file does not stop (R20, G0 1D, spike 05 A3).

``Read(/.env)`` stops Read and ``cat .env``, but ``grep -rn KEY .`` names the folder and prints
the file. Before a command or a Grep call runs, the guard looks whether it reads a folder
recursively and whether that folder really holds a file an action rule protects. A project
without such a file never sees a denial from here.
"""

import posixpath
import re
import shlex
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase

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


@dataclass(frozen=True)
class _Read:
    """A folder read recursively, and which of its files: a path below it -> whether it is read."""

    root: str
    reads: Callable[[str], bool] = lambda _path: True


def _option_values(args: list[str], names: tuple[str, ...]) -> list[tuple[str, str]]:
    """(option, value) in order, for ``--name=value`` and ``--name value``."""
    found = []
    for i, arg in enumerate(args):
        name, has_value, value = arg.partition("=")
        if name in names:
            found.append((name, value if has_value else "".join(args[i + 1 : i + 2])))
    return found


def _grep_filter(args: list[str]) -> Callable[[str], bool]:
    """GNU grep: the last matching --include/--exclude wins; without a match a file is read unless
    the first of them is --include. A folder of --exclude-dir is not entered."""
    rules = _option_values(args, ("--include", "--exclude"))
    folders = [value for _, value in _option_values(args, ("--exclude-dir",))]

    def reads(path: str) -> bool:
        *parents, name = path.split("/")
        if any(fnmatchcase(p, f.rstrip("/")) for p in parents for f in folders):
            return False
        matching = [option for option, glob in rules if fnmatchcase(name, glob)]
        if matching:
            return matching[-1] == "--include"
        return not rules or rules[0][0] != "--include"

    return reads


def _find_filter(args: list[str]) -> Callable[[str], bool]:
    """Only plain ``-name`` tests are understood; with anything that could undo them, all files."""
    if {"-o", "-or", "!", "-not", ","} & set(args):
        return lambda _path: True
    names = [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-name"]
    return lambda path: all(fnmatchcase(path.rsplit("/", 1)[-1], n) for n in names)


def _recursive_reads(words: list[str]) -> list[_Read]:
    """What a command reads recursively; empty when it does not."""
    name, args = posixpath.basename(words[0]), words[1:]
    flags = [a for a in args if a.startswith("-")]
    separate = {  # values written as a word of their own
        i + 1 for i, a in enumerate(args) if a in ("--include", "--exclude", "--exclude-dir")
    }
    plain = [a for i, a in enumerate(args) if not a.startswith("-") and i not in separate]
    if name in _GREP:
        short = "".join(f[1:] for f in flags if not f.startswith("--"))
        long = {f.split("=")[0] for f in flags}
        if not ({"r", "R"} & set(short) or {"--recursive", "--dereference-recursive"} & long):
            return []
        return [_Read(root, _grep_filter(args)) for root in plain[1:] or ["."]]
    if name in _ALWAYS_RECURSIVE:
        return [_Read(root) for root in plain[1:] or ["."]]
    if name == "find" and any(a in ("-exec", "-execdir") for a in args):
        stop = next((i for i, a in enumerate(args) if a.startswith(("-", "(", "!"))), len(args))
        return [_Read(root, _find_filter(args)) for root in args[:stop] or ["."]]
    return []


def recursive_reads(tool: ToolCall) -> list[_Read]:
    if tool.kind is ToolKind.COMMAND and tool.command:
        return [read for words in _commands(tool.command) for read in _recursive_reads(words)]
    if tool.name in ("Grep", "grep_search"):
        return [_Read(root) for root in tool.paths] or [_Read(".")]
    return []


def violated(
    tool: ToolCall, denies: Iterable[ReadDeny], files: Iterable[str], *, cwd: str
) -> tuple[Rule, str] | None:
    """The first rule whose protected file ``tool`` would read, and that file."""
    found = []
    for read in recursive_reads(tool):
        root = read.root
        full = posixpath.normpath(root if root.startswith("/") else posixpath.join(cwd, root))
        relative = posixpath.relpath(full, cwd)
        above = set(relative.split("/")) == {".."}  # a folder that contains the workspace
        found.append(_Read("." if above else relative, read.reads))
    if not found:
        return None
    for path in sorted(files):
        if any(_covers(read, path) for read in found):
            for deny in denies:
                if deny.covers(path):
                    return deny.rule, path
    return None


def _covers(read: _Read, path: str) -> bool:
    if path == read.root:  # named itself: the filters are for what is found below a folder
        return True
    below = path if read.root == "." else path.removeprefix(read.root + "/")
    return (read.root == "." or path != below) and read.reads(below)
