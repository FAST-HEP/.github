#!/usr/bin/env python3
"""Install a FAST-HEP package's dependencies for alpha CI: FAST-HEP ones from Git `main`.

Reads ``pyproject.toml`` in the current directory, takes ``project.dependencies`` plus the chosen
optional-dependency groups (``--extras test,distributed``; a missing group is ignored) and the dev
tools (ruff, mypy, build), rewrites every ``fasthep-*`` requirement to
``<name>[extras] @ git+https://github.com/FAST-HEP/<name>.git@main`` (a pin or version range
is dropped: alpha CI tests against the development head), and runs ``pip install``. The package
itself is skipped; install it afterwards with ``pip install -e . --no-deps``.

FAST-HEP packages that the dependencies pull in are followed: each ``fasthep-*`` requirement's
``pyproject.toml`` is read from Git ``main`` (with the extras asked of it), and its own ``fasthep-*``
requirements get the same Git form, down to the last level. Without that, pip would take a package
that only a dependency declares (``fasthep-toolbench`` through ``fasthep-flow``) from PyPI, whose
release may lag. A ``pyproject.toml`` that cannot be read is reported and not followed.
``--direct-only`` turns the walk off.

``--extra-packages`` adds FAST-HEP distributions the package does not declare. ``--print`` shows the
requirements instead of installing them. Standard library only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
import urllib.request
from collections.abc import Callable
from pathlib import Path

FASTHEP_RE = re.compile(
    r"^\s*(?P<name>fasthep[-_.][A-Za-z0-9_.-]+)(?P<extras>\[[^\]]+\])?", re.IGNORECASE
)
DEV_TOOLS = ("ruff", "mypy", "build")
PYPROJECT_URL = "https://raw.githubusercontent.com/FAST-HEP/{name}/main/pyproject.toml"
Fetch = Callable[[str], "dict | None"]


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def git_requirement(name: str, extras: str = "", marker: str = "") -> str:
    requirement = f"{name}{extras} @ git+https://github.com/FAST-HEP/{name}.git@main"
    return f"{requirement} ; {marker}" if marker else requirement


def resolve(requirement: str, own_name: str) -> str | None:
    """The requirement to install, or None to skip it (the package itself)."""
    match = FASTHEP_RE.match(requirement)
    if not match:
        return requirement
    name = normalise(match["name"])
    if name == own_name:
        return None
    marker = requirement.partition(";")[2].strip()
    return git_requirement(name, match["extras"] or "", marker)


def fetch_pyproject(name: str) -> dict | None:
    """The ``pyproject.toml`` of FAST-HEP package ``name`` on Git main, or None when unreadable."""
    try:
        with urllib.request.urlopen(PYPROJECT_URL.format(name=name), timeout=30) as response:
            return tomllib.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        print(f"alpha_install: cannot read the pyproject.toml of {name} on main ({exc}); "
              "its FAST-HEP dependencies are not followed", file=sys.stderr)
        return None


def fasthep_requirements(pyproject: dict, groups: list[str]) -> list[str]:
    """The ``fasthep-*`` requirements in ``project.dependencies`` and the given optional groups."""
    project = pyproject.get("project", {})
    optional = project.get("optional-dependencies", {})
    wanted = list(project.get("dependencies", []))
    for group in groups:
        wanted.extend(optional.get(group, []))
    return [item for item in wanted if FASTHEP_RE.match(item)]


def followed(start: list[str], own_name: str, fetch: Fetch) -> list[str]:
    """Git requirements of the FAST-HEP packages that ``start`` requires, directly or not."""
    pyprojects: dict[str, dict | None] = {}
    found: list[str] = []
    seen: set[str] = set()
    queue = list(start)
    while queue:
        requirement = queue.pop(0)
        item = resolve(requirement, own_name)
        if item is None or item in seen:
            continue
        seen.add(item)
        found.append(item)
        match = FASTHEP_RE.match(requirement)
        name = normalise(match["name"])
        if name not in pyprojects:
            pyprojects[name] = fetch(name)
        pyproject = pyprojects[name]
        if pyproject is not None:
            groups = [group.strip() for group in (match["extras"] or "").strip("[]").split(",") if group.strip()]
            queue.extend(fasthep_requirements(pyproject, groups))
    return found


def requirements(
    pyproject: dict, extras: list[str], extra_packages: list[str], fetch: Fetch | None = None
) -> list[str]:
    """The requirements to install; with ``fetch``, FAST-HEP packages that dependencies pull in too."""
    project = pyproject["project"]
    own_name = normalise(project["name"])
    optional = project.get("optional-dependencies", {})
    wanted = list(project.get("dependencies", []))
    for group in extras:
        wanted.extend(optional.get(group, []))
    wanted.extend(extra_packages)
    resolved: list[str] = []
    for requirement in wanted:
        item = resolve(requirement, own_name)
        if item is not None and item not in resolved:
            resolved.append(item)
    if fetch is not None:
        direct = [item for item in wanted if FASTHEP_RE.match(item)]
        resolved.extend(item for item in followed(direct, own_name, fetch) if item not in resolved)
    resolved.extend(tool for tool in DEV_TOOLS if tool not in resolved)
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pyproject", default="pyproject.toml")
    parser.add_argument("--extras", default="test", help="comma-separated optional-dependency groups")
    parser.add_argument("--extra-packages", nargs="*", default=[], help="more FAST-HEP distributions")
    parser.add_argument("--print", action="store_true", help="print the requirements, install nothing")
    parser.add_argument(
        "--direct-only", action="store_true", help="do not follow the FAST-HEP dependencies of dependencies"
    )
    args = parser.parse_args(argv)

    with Path(args.pyproject).open("rb") as handle:
        pyproject = tomllib.load(handle)
    extras = [group.strip() for group in args.extras.split(",") if group.strip()]
    fetch = None if args.direct_only else fetch_pyproject
    resolved = requirements(pyproject, extras, args.extra_packages, fetch=fetch)
    if args.print:
        print("\n".join(resolved))
        return 0
    return subprocess.call([sys.executable, "-m", "pip", "install", *resolved])


if __name__ == "__main__":
    sys.exit(main())
