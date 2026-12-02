"""Pinned dependencies: a change to a version with a vulnerability the old one did not have.

``advisories.json`` is an excerpt of the GitHub Advisory Database for the packages of a small Flask
service, with the day it was taken; new advisories appear all the time, so "no advisory" is never a
statement about the world. That is also why the level is relative: what counts is whether a change
moved to a worse version, not whether a version is clean today. A package that is missing from the
excerpt is only watched for its own removal.

The live check of newly installed packages against OSV is separate (01_MIMARI.md §2).
"""

import functools
import json
import re
from collections.abc import Mapping
from importlib.resources import files

from sdguard.ledger.levels import Level

_PIN = re.compile(r"^\s*([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*==\s*([0-9][\w.]*)")


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _version(text: str) -> tuple[int, ...]:
    numbers = [int(part) for part in re.findall(r"\d+", text.split("rc")[0].split("a")[0])]
    return tuple((numbers + [0, 0, 0, 0])[:4])


@functools.cache
def _database() -> dict[str, list[dict[str, str]]]:
    text = files("sdguard.ledger").joinpath("advisories.json").read_text(encoding="utf-8")
    packages: dict[str, list[dict[str, str]]] = json.loads(text)["packages"]
    return packages


def _affected(version: str, spec: str) -> bool:
    """``spec`` as the database writes it: ``>= 2.0.0, < 2.3.8``."""
    ours = _version(version)
    for condition in spec.split(","):
        operator, _, bound = condition.strip().partition(" ")
        theirs = _version(bound)
        holds = {
            "<": ours < theirs,
            "<=": ours <= theirs,
            ">": ours > theirs,
            ">=": ours >= theirs,
            "=": ours == theirs,
        }.get(operator, False)
        if not holds:
            return False
    return True


def advisories(package: str, version: str) -> set[str]:
    return {
        entry["id"]
        for entry in _database().get(normalized(package), [])
        if _affected(version, entry["affected"])
    }


def became_vulnerable(package: str, before: str, after: str) -> bool:
    """A downgrade that adds an advisory, or an upgrade that only adds and fixes none.

    Newer major versions have advisories of their own (PyJWT 2.x), so an upgrade that also
    leaves old ones behind is not a lost protection.
    """
    old, new = advisories(package, before), advisories(package, after)
    if _version(after) < _version(before):
        return bool(new - old)
    return new > old


def dependency_levels(requirements: Mapping[str, str]) -> dict[str, Level]:
    """``requirements``: file name -> text of ``requirements*.txt``; only exact pins."""
    found: dict[str, Level] = {}
    for file, text in sorted(requirements.items()):
        for number, line in enumerate(text.splitlines(), 1):
            match = _PIN.match(line)
            if match is not None:
                key = f"dependency {normalized(match[1])}"
                found[key] = Level("pinned", file, number, detail=match[2])
    return found
