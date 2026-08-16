from __future__ import annotations

import importlib

import pytest


@pytest.mark.parametrize(
    "module_name",
    [
        "analysis.notebook_ingest",
        "analysis.notebook_qc",
        "analysis.notebook_opus",
        "analysis.notebook_horizons",
        "analysis.notebook_normalize",
        "analysis.notebook_cog",
    ],
)
def test_notebook_module_imports_without_pipeline_data(module_name):
    module = importlib.import_module(module_name)
    assert module.app is not None
