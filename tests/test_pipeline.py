def test_pipeline_import():
    """Verify that the pipeline module and main function can be imported."""
    from voyager_flyby.pipeline import run_pipeline
    assert callable(run_pipeline)
