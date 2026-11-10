import pytest

from voyager_flyby import db, pipeline


class FakeStage(pipeline.Stage):
    """Processes a fixed input list, skipping done work, logging what it does."""

    def __init__(self, name, depends_on, inputs, log):
        self.name = name
        self.depends_on = depends_on
        self.inputs = inputs
        self.log = log

    def run(self, conn):
        done = db.done_ids(conn, self.name)
        for pid in self.inputs:
            if pid in done:
                continue
            self.log.append((self.name, pid))
            db.mark_done(conn, self.name, pid)
        conn.commit()


@pytest.fixture
def fake_pipeline():
    log = []
    inputs = ["P1", "P2"]
    stages = {
        "a": FakeStage("a", (), inputs, log),
        "b": FakeStage("b", ("a",), inputs, log),
        "c": FakeStage("c", ("b",), inputs, log),
        "d": FakeStage("d", ("a",), inputs, log),
    }
    return stages, log


def test_run_with_deps_runs_upstream_first(conn, fake_pipeline):
    stages, log = fake_pipeline
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert log == [
        ("a", "P1"), ("a", "P2"),
        ("b", "P1"), ("b", "P2"),
        ("c", "P1"), ("c", "P2"),
    ]  # fmt: skip


def test_second_run_does_no_work(conn, fake_pipeline):
    stages, log = fake_pipeline
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert log == []


def test_mark_dirty_single_stage(conn, fake_pipeline):
    stages, log = fake_pipeline
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    deleted = pipeline.mark_dirty(conn, "b", stages=stages)
    assert deleted == {"b": 2}
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert log == [("b", "P1"), ("b", "P2")]


def test_mark_dirty_cascade(conn, fake_pipeline):
    stages, log = fake_pipeline
    pipeline.run_with_deps(conn, "c", stages=stages)
    pipeline.run_with_deps(conn, "d", stages=stages)
    log.clear()
    deleted = pipeline.mark_dirty(conn, "a", cascade=True, stages=stages)
    assert deleted == {"a": 2, "b": 2, "c": 2, "d": 2}
    pipeline.run_with_deps(conn, "c", stages=stages)
    pipeline.run_with_deps(conn, "d", stages=stages)
    assert sorted(log) == [
        ("a", "P1"), ("a", "P2"),
        ("b", "P1"), ("b", "P2"),
        ("c", "P1"), ("c", "P2"),
        ("d", "P1"), ("d", "P2"),
    ]  # fmt: skip


def test_mark_dirty_single_product_cascade(conn, fake_pipeline):
    stages, log = fake_pipeline
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    deleted = pipeline.mark_dirty(conn, "a", product_id="P1", cascade=True, stages=stages)
    assert deleted == {"a": 1, "b": 1, "c": 1, "d": 0}
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert log == [("a", "P1"), ("b", "P1"), ("c", "P1")]


def test_unknown_stage_raises(conn, fake_pipeline):
    stages, _ = fake_pipeline
    with pytest.raises(KeyError, match="unknown stage"):
        pipeline.run_with_deps(conn, "nope", stages=stages)
    with pytest.raises(KeyError, match="unknown stage"):
        pipeline.mark_dirty(conn, "nope", stages=stages)


def test_dependents_of(fake_pipeline):
    stages, _ = fake_pipeline
    assert pipeline.dependents_of(stages, "a") == {"b", "c", "d"}
    assert pipeline.dependents_of(stages, "b") == {"c"}
    assert pipeline.dependents_of(stages, "c") == set()


def test_real_registry_matches_spec():
    stages = pipeline.registry()
    assert list(stages) == [
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
        "spice",
        "saturn_centered_scaled",
        "register",
        "register_jump",
        "orb_features",
        "orb_blemishes",
        "orb_matches",
        "rotation_fix",
        "orb_links",
        "orb_solve",
    ]
    assert stages["ingest"].depends_on == ()
    assert stages["qc"].depends_on == ("ingest",)
    assert stages["opus"].depends_on == ("ingest",)
    assert stages["horizons"].depends_on == ("ingest",)
    assert stages["normalize"].depends_on == ("ingest", "qc", "spice")
    assert stages["cog"].depends_on == ("ingest", "qc")
    assert stages["spice"].depends_on == ("ingest", "qc")
    assert stages["saturn_centered_scaled"].depends_on == ("ingest", "qc", "spice")
    assert stages["register"].depends_on == (
        "ingest",
        "qc",
        "spice",
        "normalize",
        "cog",
        "saturn_centered_scaled",
    )
    assert stages["register_jump"].depends_on == ("register",)
    assert stages["orb_features"].depends_on == (
        "ingest",
        "qc",
        "normalize",
        "saturn_centered_scaled",
    )
    assert stages["orb_blemishes"].depends_on == ("orb_features",)
    assert stages["orb_matches"].depends_on == ("orb_blemishes",)
    assert stages["rotation_fix"].depends_on == ("orb_matches", "normalize", "cog")
    assert stages["orb_links"].depends_on == ("rotation_fix",)
    assert stages["orb_solve"].depends_on == ("orb_links", "cog")
    assert [n for n, s in stages.items() if s.expensive and n.startswith("orb")] == [
        "orb_features",
        "orb_matches",
    ]
