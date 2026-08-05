from __future__ import annotations

import importlib.util
import re
import shlex
import subprocess
from pathlib import Path

import pytest
from invoke import Collection

ROOT = Path(__file__).parents[1]
README = ROOT / "README.md"
TASKS_PATH = ROOT / "tasks.py"


def _tasks_module():
    spec = importlib.util.spec_from_file_location("readme_invoke_tasks", TASKS_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _bash_commands() -> tuple[tuple[str, ...], ...]:
    text = README.read_text(encoding="utf-8")
    blocks = re.findall(r"```bash\n(.*?)```", text, flags=re.DOTALL)
    return tuple(
        tuple(shlex.split(line))
        for block in blocks
        for line in block.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def test_documented_invoke_tasks_match_the_task_collection() -> None:
    namespace = Collection.from_module(_tasks_module())
    documented: set[str] = set()
    for command in _bash_commands():
        if "inv" not in command:
            continue
        inv_index = command.index("inv")
        arguments = command[inv_index + 1 :]
        if not arguments or arguments[0] == "--list":
            continue
        if arguments[0] == "--help":
            documented.add(arguments[1])
        else:
            documented.add(arguments[0])

    assert documented == set(namespace.task_names)


@pytest.mark.parametrize(
    "task_name",
    sorted(Collection.from_module(_tasks_module()).task_names),
)
def test_documented_invoke_task_help_does_not_execute_a_stage(task_name: str) -> None:
    result = subprocess.run(
        ["uv", "run", "inv", "--help", task_name],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "Usage:" in result.stdout


def test_documented_local_links_exist() -> None:
    text = README.read_text(encoding="utf-8")
    destinations = re.findall(r"\[[^]]+\]\(([^)]+)\)", text)
    assert destinations
    for destination in destinations:
        assert (ROOT / destination).exists(), destination
