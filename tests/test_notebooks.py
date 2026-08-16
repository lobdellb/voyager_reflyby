from importlib import import_module

from analysis.common import open_readonly


def test_notebook_modules_define_marimo_apps(tmp_path) -> None:
    for stage in ("ingest", "qc", "opus", "horizons", "normalize", "cog"):
        module = import_module(f"analysis.notebook_{stage}")
        assert module.app is not None

    assert open_readonly(tmp_path / "missing.sqlite") is None
