"""`configscan`: each stage's config key set is derived from its code (turn 35 §5.2)."""

import textwrap

import pytest

from voyager_flyby import config, configscan, pipeline


@pytest.fixture
def fake_package(tmp_path, monkeypatch):
    """A throwaway package laid out like voyager_flyby, importable by name.

    `stage` reads one key itself and reaches the rest through every import
    form the scan must follow; `pipeline`, `db` and `config` read keys the
    scan must NOT pick up from them.
    """
    pkg = tmp_path / "cspkg"
    pkg.mkdir()
    files = {
        "__init__.py": "",
        "config.py": "A = 1\nB = 2\nC = 3\nD = 4\nE = 5\nF = 6\nG = 7\nH = 8\nALIAS = A\n",
        "db.py": "from cspkg import config\nX = config.G\n",
        "pipeline.py": "from cspkg import config, other\nY = config.H\n",
        "other.py": "from cspkg import config\nZ = config.H\n",
        "helper_mod.py": "from cspkg import config\nV = config.B\n",
        "helper_fn.py": "from cspkg import config\n\ndef f():\n    return config.C\n",
        "lazy.py": "from cspkg import config as cfg\nW = cfg.D\n",
        "direct.py": "from cspkg.config import E\n",
        "stage.py": textwrap.dedent(
            """
            from cspkg import config, db, helper_mod, pipeline
            from cspkg.helper_fn import f

            READ = config.A

            def run():
                from cspkg import lazy  # function-local import
                import cspkg.direct
                return lazy.W, f()
            """
        ),
    }
    for name, text in files.items():
        (pkg / name).write_text(text)
    monkeypatch.syspath_prepend(str(tmp_path))
    configscan._scan_one.cache_clear()
    yield "cspkg"
    configscan._scan_one.cache_clear()


def test_finds_keys_through_every_import_form(fake_package):
    keys = configscan.config_keys(f"{fake_package}.stage", package=fake_package)
    # A: read directly; B: `from pkg import mod`; C: `from pkg.mod import f`;
    # D: function-local import under an alias; E: `from pkg.config import E`
    assert keys == {"A", "B", "C", "D", "E"}


def test_does_not_follow_config_db_or_pipeline(fake_package):
    reached = configscan.reachable_modules(f"{fake_package}.stage", package=fake_package)
    for name in ("config", "db", "pipeline", "other"):
        assert f"{fake_package}.{name}" not in reached
    keys = configscan.config_keys(f"{fake_package}.stage", package=fake_package)
    assert not keys & {"G", "H"}, "pipeline/db reads (and pipeline's imports) leaked in"


# --------------------------------------------------------------------------
# the real stages
# --------------------------------------------------------------------------


def _derived(name):
    return configscan.config_keys(type(pipeline.registry()[name]).__module__)


def test_saturn_centered_scaled_depends_on_the_scale_anchor():
    assert "SCALE_REGIME_B_START" in _derived("saturn_centered_scaled")


def test_orb_features_reaches_frame_selection_but_not_export():
    keys = _derived("orb_features")
    assert "EXPORT_EXCLUDED_FILTERS" in keys  # through placement
    assert "CAMERA_SWITCH_START" in keys  # through placement.select_camera
    # keys only `export` reads: an annotation font size must never dirty a stage
    for export_only in ("ANNOTATE_FONT_SIZE", "ANNOTATE_COLOR", "EXPORT_FFMPEG_ARGS"):
        assert export_only not in keys


@pytest.mark.parametrize("name", list(pipeline.registry()))
def test_every_exclusion_is_a_derived_key_with_a_reason(name):
    stage = pipeline.registry()[name]
    derived = _derived(name)
    dead = set(stage.config_exclude) - derived
    assert not dead, f"{name}: config_exclude names keys it never reads: {dead}"
    assert all(reason.strip() for reason in stage.config_exclude.values())


@pytest.mark.parametrize("name", list(pipeline.registry()))
def test_every_derived_key_exists_in_config(name):
    """A key the scan finds but `config` lacks is a typo or a stale read;
    the fingerprint would silently skip it."""
    missing = {k for k in _derived(name) if not hasattr(config, k)}
    assert not missing, f"{name}: reads config keys that do not exist: {missing}"


def test_the_fingerprint_is_the_derived_keys_plus_version():
    stage = pipeline.registry()["orb_features"]
    fp = pipeline.config_fingerprint(stage)
    assert set(fp) == (_derived("orb_features") - set(stage.config_exclude)) | {"__VERSION__"}
    assert fp["__VERSION__"] == repr(stage.VERSION)
    assert fp["SCALE_Z_NA_CUT"] == repr(config.SCALE_Z_NA_CUT)
