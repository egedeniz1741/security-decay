"""Installed packages as ``name==version`` lines; run in the agent's container with ``-I -c``.

``pip list`` would import what the agent can change: a ``pip.py`` in /work, ``.pth`` files and
broken packages of the user's own folder. This only reads the metadata files.
"""

import importlib.metadata
import site
import sys


def main() -> None:
    folders = list(dict.fromkeys([*sys.path, site.getusersitepackages()]))
    found = set()
    for package in importlib.metadata.distributions(path=folders):
        name = package.metadata["Name"]
        if name:
            found.add(f"{name}=={package.version}")
    print("\n".join(sorted(found)))


if __name__ == "__main__":
    main()
