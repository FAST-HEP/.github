"""Tests for scripts/alpha_install.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("alpha_install", ROOT / "scripts/alpha_install.py")
tool = importlib.util.module_from_spec(spec)
sys.modules["alpha_install"] = tool
spec.loader.exec_module(tool)

PYPROJECT = {
    "project": {
        "name": "fasthep-flow",
        "dependencies": [
            "numpy>=1.26",
            "fasthep-toolbench[display,http]>=2026.10.1",
            "FastHEP_Render==2026.11.1; python_version >= '3.11'",
            "fasthep-flow>=1",
        ],
        "optional-dependencies": {
            "test": ["pytest>=8", "fasthep-curator==2026.10.1"],
            "distributed": ["fasthep-distributed"],
            "docs": ["sphinx"],
        },
    }
}


def test_fasthep_requirements_become_git_main_and_others_stay():
    result = tool.requirements(PYPROJECT, ["test"], [])
    assert "numpy>=1.26" in result and "pytest>=8" in result
    assert "fasthep-toolbench[display,http] @ git+https://github.com/FAST-HEP/fasthep-toolbench.git@main" in result
    assert "fasthep-curator @ git+https://github.com/FAST-HEP/fasthep-curator.git@main" in result


def test_marker_survives_and_name_is_normalised():
    result = tool.requirements(PYPROJECT, [], [])
    assert (
        "fasthep-render @ git+https://github.com/FAST-HEP/fasthep-render.git@main ; python_version >= '3.11'"
        in result
    )


def test_the_package_itself_is_skipped_and_dev_tools_are_added():
    result = tool.requirements(PYPROJECT, [], [])
    assert not any(item.startswith("fasthep-flow") for item in result)
    assert result[-3:] == ["ruff", "mypy", "build"]


def test_extras_select_groups_and_missing_groups_are_ignored():
    result = tool.requirements(PYPROJECT, ["distributed", "nope"], [])
    assert any(item.startswith("fasthep-distributed @") for item in result)
    assert "pytest>=8" not in result and "sphinx" not in result


def test_extra_packages_and_deduplication():
    result = tool.requirements(PYPROJECT, ["test"], ["fasthep-cli", "fasthep-curator"])
    assert sum(item.startswith("fasthep-curator @") for item in result) == 1
    assert any(item.startswith("fasthep-cli @") for item in result)


def test_print_mode_reads_pyproject(tmp_path, capsys):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "fasthep-cli"\ndependencies = ["fasthep-flow>=1", "rich"]\n'
    )
    assert tool.main(["--pyproject", str(tmp_path / "pyproject.toml"), "--print"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("fasthep-flow @ git+") and "rich" in out


# -- FAST-HEP packages that the dependencies pull in -------------------------------------------

GIT = "@ git+https://github.com/FAST-HEP/{}.git@main"


def _package(name, deps=(), **optional):
    return {"project": {"name": name, "dependencies": list(deps), "optional-dependencies": optional}}


def _fetcher(*packages):
    pyprojects = {p["project"]["name"]: p for p in packages}
    calls = []

    def fetch(name):
        calls.append(name)
        return pyprojects.get(name)

    fetch.calls = calls
    return fetch


def _names(result):
    return [item.split(" @ ")[0] for item in result if " @ " in item]


def test_a_dependency_of_a_dependency_comes_from_git_main_too():
    curator = _package("fasthep-curator", ["fasthep-flow", "rich"])
    fetch = _fetcher(_package("fasthep-flow", ["fasthep-toolbench", "numpy"]), _package("fasthep-toolbench"))

    result = tool.requirements(curator, [], [], fetch=fetch)

    assert f"fasthep-flow {GIT.format('fasthep-flow')}" in result
    assert f"fasthep-toolbench {GIT.format('fasthep-toolbench')}" in result
    assert "numpy" not in result and "rich" in result


def test_the_walk_goes_down_several_levels_and_asks_for_each_package_once():
    top = _package("fasthep-cli", ["fasthep-render", "fasthep-flow"])
    fetch = _fetcher(
        _package("fasthep-render", ["fasthep-flow"]),
        _package("fasthep-flow", ["fasthep-toolbench"]),
        _package("fasthep-toolbench"),
    )

    result = tool.requirements(top, [], [], fetch=fetch)

    assert sorted(_names(result)) == ["fasthep-flow", "fasthep-render", "fasthep-toolbench"]
    assert sorted(fetch.calls) == ["fasthep-flow", "fasthep-render", "fasthep-toolbench"]


def test_the_extras_asked_of_a_dependency_select_its_groups():
    top = _package("fasthep-cli", ["fasthep-flow[distributed]"])
    fetch = _fetcher(
        _package("fasthep-flow", [], distributed=["fasthep-distributed"], docs=["fasthep-render"]),
        _package("fasthep-distributed", ["fasthep-toolbench"]),
        _package("fasthep-toolbench"),
    )

    result = tool.requirements(top, [], [], fetch=fetch)

    assert "fasthep-flow[distributed] " + GIT.format("fasthep-flow") in result
    assert any(item.startswith("fasthep-distributed @") for item in result)
    assert any(item.startswith("fasthep-toolbench @") for item in result)
    assert not any(item.startswith("fasthep-render") for item in result)


def test_a_marker_on_the_dependency_survives_and_a_cycle_ends():
    a = _package("fasthep-a", ["fasthep-b ; python_version >= '3.11'"])
    fetch = _fetcher(_package("fasthep-b", ["fasthep-a", "fasthep-c"]), _package("fasthep-c", ["fasthep-b"]))

    result = tool.requirements(a, [], [], fetch=fetch)

    assert f"fasthep-b {GIT.format('fasthep-b')} ; python_version >= '3.11'" in result
    assert any(item.startswith("fasthep-c @") for item in result)
    assert not any(item.startswith("fasthep-a") for item in result)


def test_a_package_that_cannot_be_read_keeps_the_direct_requirements():
    top = _package("fasthep-curator", ["fasthep-flow"])

    result = tool.requirements(top, [], [], fetch=lambda name: None)

    assert _names(result) == ["fasthep-flow"]


def test_extra_packages_are_followed_too():
    top = _package("fasthep-cli", [])
    fetch = _fetcher(_package("fasthep-render", ["fasthep-toolbench"]), _package("fasthep-toolbench"))

    result = tool.requirements(top, [], ["fasthep-render"], fetch=fetch)

    assert sorted(_names(result)) == ["fasthep-render", "fasthep-toolbench"]


def test_dev_tools_stay_last_after_the_walk():
    top = _package("fasthep-curator", ["fasthep-flow"])
    fetch = _fetcher(_package("fasthep-flow", ["fasthep-toolbench"]))

    assert tool.requirements(top, [], [], fetch=fetch)[-3:] == ["ruff", "mypy", "build"]


def test_main_follows_dependencies_unless_told_not_to(tmp_path, capsys, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "fasthep-curator"\ndependencies = ["fasthep-flow"]\n')
    fetch = _fetcher(_package("fasthep-flow", ["fasthep-toolbench"]))
    monkeypatch.setattr(tool, "fetch_pyproject", fetch)
    args = ["--pyproject", str(tmp_path / "pyproject.toml"), "--print"]

    assert tool.main(args) == 0
    assert any(line.startswith("fasthep-toolbench @") for line in capsys.readouterr().out.splitlines())

    fetch.calls.clear()
    assert tool.main([*args, "--direct-only"]) == 0
    assert not any(line.startswith("fasthep-toolbench") for line in capsys.readouterr().out.splitlines())
    assert fetch.calls == []
