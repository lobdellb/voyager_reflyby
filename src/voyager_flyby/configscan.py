"""Which `config.*` keys a stage can read: derived from the code, not declared.

A stage's config fingerprint (`pipeline.config_fingerprint`, turn 35 brief
§5.2) is the values of every config key its output can depend on. A declared
list would drift the moment someone reads a new key and forgets to add it --
the failure mode `KI-45` is about, one level up -- so the set is derived at
runtime by an AST walk over the stage's module and, transitively, every
`voyager_flyby` module it imports, **including imports inside functions**
(`export.render_dwell_canvas` and several stages import lazily).

What counts as a read: an attribute load `config.NAME` on a name bound to the
config module in that file (`from voyager_flyby import config [as x]`,
`import voyager_flyby.config as x`), and a name imported directly with
`from voyager_flyby.config import NAME`. Values, not names, are what the
fingerprint compares, so an alias such as `SCALE_REGIME_B_START =
CAMERA_SWITCH_START` is harmless: a stage reading either key sees the change.

Three modules are deliberately **not followed**:

* `config` itself -- it defines the keys; its own cross-references are not reads
  by the stage;
* `db` -- connection and timestamp plumbing, which reads `DB_PATH` only;
* `pipeline` -- its `registry()` imports every stage, so following it would
  merge every stage's key set into every other's.

A derived set means a code edit that starts reading a new key changes the
fingerprint and dirties the stage. That is intended: a new dependency can
change the output.

Not seen: dynamic access (`getattr(config, name)`). No stage-reachable code
does that today (`annotate.export_overrides` does, and no stage imports it).
"""

from __future__ import annotations

import ast
import importlib.util
from functools import cache
from pathlib import Path
from types import ModuleType

PACKAGE = "voyager_flyby"
NOT_FOLLOWED_NAMES = ("config", "db", "pipeline")


def _module_file(name: str) -> Path | None:
    """The source file of module `name`, or None if it is not a module."""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return None
    if spec is None or spec.origin is None or not spec.origin.endswith(".py"):
        return None
    return Path(spec.origin)


def _resolve_from(module_name: str, is_package: bool, node: ast.ImportFrom) -> str | None:
    """The absolute module an `ImportFrom` reads from (relative imports resolved)."""
    if node.level == 0:
        return node.module
    parts = module_name.split(".")
    if not is_package:
        parts = parts[:-1]
    if node.level > 1:
        parts = parts[: len(parts) - (node.level - 1)]
    base = ".".join(parts)
    return f"{base}.{node.module}" if node.module else base


@cache
def _scan_one(module_name: str, package: str) -> tuple[frozenset[str], frozenset[str]]:
    """(config keys read directly in this module, `package` modules it imports)."""
    path = _module_file(module_name)
    if path is None:
        return frozenset(), frozenset()
    tree = ast.parse(path.read_text(), filename=str(path))
    is_package = path.name == "__init__.py"
    config_module = f"{package}.config"

    config_names: set[str] = set()  # local names bound to the config module
    keys: set[str] = set()
    imports: set[str] = set()

    def note(mod: str) -> None:
        if mod == package or mod.startswith(package + "."):
            imports.add(mod)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == config_module and alias.asname:
                    config_names.add(alias.asname)
                note(alias.name)
        elif isinstance(node, ast.ImportFrom):
            src = _resolve_from(module_name, is_package, node)
            if not src:
                continue
            if src == config_module:
                keys.update(a.name for a in node.names if a.name != "*")
                continue
            for alias in node.names:
                full = f"{src}.{alias.name}"
                if full == config_module:
                    config_names.add(alias.asname or alias.name)
                elif _module_file(full) is not None:
                    note(full)  # `from voyager_flyby import placement`
                else:
                    note(src)  # `from voyager_flyby.placement import FrameSequence`

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and isinstance(node.value, ast.Name)
            and node.value.id in config_names
        ):
            keys.add(node.attr)
    return frozenset(keys), frozenset(imports)


def reachable_modules(module: str | ModuleType, package: str = PACKAGE) -> list[str]:
    """`module` plus every `package` module it transitively imports, minus
    `config`, `db` and `pipeline`, in discovery order."""
    root = module if isinstance(module, str) else module.__name__
    skip = {f"{package}.{n}" for n in NOT_FOLLOWED_NAMES}
    seen: list[str] = []
    todo = [root]
    while todo:
        name = todo.pop(0)
        if name in seen or name in skip:
            continue
        seen.append(name)
        todo.extend(sorted(_scan_one(name, package)[1]))
    return seen


def config_keys(module: str | ModuleType, package: str = PACKAGE) -> set[str]:
    """Every `config.NAME` readable from `module`, transitively (see module docstring)."""
    out: set[str] = set()
    for name in reachable_modules(module, package):
        out |= _scan_one(name, package)[0]
    return out
