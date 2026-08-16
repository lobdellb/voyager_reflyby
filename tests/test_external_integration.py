from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import requests

from voyager_flyby import config
from voyager_flyby.stages import horizons, opus


@pytest.mark.integration
def test_live_opus_metadata_response():
    response = requests.get(
        config.OPUS_METADATA_URL.format(opus_id=opus.opus_id("C3473306_GEOMED")),
        timeout=config.HTTP_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    assert "Saturn Surface Geometry Constraints" in response.json()


@pytest.mark.integration
def test_live_horizons_vector_response():
    start = datetime(1980, 11, 1, tzinfo=UTC)
    response = requests.get(
        config.HORIZONS_API_URL,
        params=horizons.request_parameters(start, start + timedelta(minutes=10)),
        timeout=config.HTTP_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    assert horizons.parse_vectors(response.text)
