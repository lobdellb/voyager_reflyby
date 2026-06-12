import pytest
import numpy as np
from unittest.mock import patch, MagicMock
from pathlib import Path

from voyager_flyby.pipeline import (
    should_skip_ingest,
    pass_1_metadata,
    pass_2_images,
    analyze_target_images_centering
)
from voyager_flyby import cache

@patch("voyager_flyby.pipeline.cache.get_processed_images_count")
@patch("voyager_flyby.pipeline.find_archives")
@patch("voyager_flyby.pipeline.cache.get_unique_archives")
@patch("voyager_flyby.pipeline.cache.get_images")
def test_should_skip_ingest(mock_missing, mock_unique, mock_find, mock_count):
    # Condition 1: not enough images
    mock_count.return_value = 10000
    assert not should_skip_ingest("/tmp")

    # Condition 2: missing archives
    mock_count.return_value = 15000
    mock_find.return_value = [Path("ARCH1.tar.gz"), Path("ARCH2.tar.gz")]
    mock_unique.return_value = {"ARCH1.tar.gz"}
    assert not should_skip_ingest("/tmp")

    # Condition 3: missing pickles
    mock_unique.return_value = {"ARCH1.tar.gz", "ARCH2.tar.gz"}
    mock_missing.return_value = [{'img_member': 'test.img'}]
    assert not should_skip_ingest("/tmp")

    # Success
    mock_missing.return_value = []
    assert should_skip_ingest("/tmp")

    # Ignore VGISS_5102.tar.gz
    mock_find.return_value = [Path("ARCH1.tar.gz"), Path("VGISS_5102.tar.gz")]
    mock_unique.return_value = {"ARCH1.tar.gz"}
    assert should_skip_ingest("/tmp")

@patch("tarfile.open")
@patch("voyager_flyby.pipeline.cache.is_metadata_processed")
@patch("voyager_flyby.pipeline.cache.record_metadata")
def test_pass_1_metadata(mock_record, mock_is_proc, mock_tarfile):
    mock_tar = MagicMock()
    mock_member = MagicMock()
    mock_member.name = "image1.GEOMED.LBL"
    mock_tar.__iter__.return_value = [mock_member]
    mock_tarfile.return_value.__enter__.return_value = mock_tar

    mock_extracted = MagicMock()
    mock_extracted.read.return_value = b"TARGET_NAME = 'SATURN'\nINSTRUMENT_NAME = 'IMAGING SCIENCE SUBSYSTEM'\n"
    mock_tar.extractfile.return_value = mock_extracted

    mock_is_proc.return_value = False

    pass_1_metadata(Path("test.tar.gz"))

    assert mock_record.called
    args, kwargs = mock_record.call_args
    assert kwargs["is_target"] is True
    assert kwargs["archive"] == "test.tar.gz"

@patch("voyager_flyby.pipeline.cache.get_images")
@patch("tarfile.open")
@patch("voyager_flyby.pipeline.VicarImage")
@patch("voyager_flyby.pipeline.cache.update_pickle_path")
def test_pass_2_images(mock_update, mock_vicar, mock_tarfile, mock_wanted, tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "FILE_CACHE_DIR", tmp_path)

    mock_wanted.return_value = [{'img_member': 'image1.IMG'}]

    mock_tar = MagicMock()
    mock_member = MagicMock()
    mock_member.name = "image1.IMG"
    mock_tar.__iter__.return_value = [mock_member]
    mock_tarfile.return_value.__enter__.return_value = mock_tar

    mock_file = MagicMock()
    mock_file.read.return_value = b"fake data"
    mock_tar.extractfile.return_value = mock_file

    mock_vicar_inst = MagicMock()
    mock_vicar_inst.get_2d_array.return_value = np.zeros((10, 10))
    mock_vicar.from_file.return_value = mock_vicar_inst

    pass_2_images(Path("test.tar.gz"))

    assert mock_update.called
    args, kwargs = mock_update.call_args
    assert args[0] == "image1.IMG"
    assert "image1.pkl" in args[1]


@patch("cv2.HoughCircles")
@patch("voyager_flyby.pipeline.cache.get_images")
@patch("voyager_flyby.pipeline.cache.update_image_analysis_fields")
def test_analyze_target_images_centering(mock_update, mock_get_unproc, mock_hough, tmp_path):
    pkl_path = tmp_path / "test.pkl"
    arr = np.zeros((100, 100), dtype=np.uint8)
    import pickle
    with open(pkl_path, "wb") as f:
        pickle.dump(arr, f)

    mock_get_unproc.return_value = [{"pickle_path": str(pkl_path), "img_member": "image1.IMG"}]
    mock_hough.return_value = np.array([[[50, 50, 10]]])

    analyze_target_images_centering()

    mock_update.assert_called_with(
        "image1.IMG",
        saturn_center_x=50.0, saturn_center_y=50.0, saturn_radius=10.0,
        dirty_centering=0,
    )

@patch("cv2.HoughCircles")
@patch("voyager_flyby.pipeline.cache.get_images")
@patch("voyager_flyby.pipeline.cache.update_image_analysis_fields")
def test_analyze_target_images_centering_no_circle(mock_update, mock_get_unproc, mock_hough, tmp_path):
    pkl_path = tmp_path / "test.pkl"
    import pickle
    with open(pkl_path, "wb") as f:
        pickle.dump(np.zeros((100, 100)), f)

    mock_get_unproc.return_value = [{"pickle_path": str(pkl_path), "img_member": "image1.IMG"}]
    mock_hough.return_value = None

    analyze_target_images_centering()

    mock_update.assert_called_with(
        "image1.IMG",
        saturn_center_x=-1.0, saturn_center_y=-1.0, saturn_radius=-1.0,
        dirty_centering=0,
    )


@patch("voyager_flyby.pipeline.cache.get_images")
@patch("voyager_flyby.pipeline.cache.get_db_connection")
@patch("voyager_flyby.pipeline.cache.update_image_analysis_fields")
def test_compute_spring_stabilization(mock_update, mock_get_conn, mock_get_images):
    from voyager_flyby import config
    config.SPRING_STABILIZATION_OBJECTIVE = "mock_obj"
    config.SPRING_K = 0.5
    config.SPRING_MAX_STEP_SIZE = 10.0
    config.SPRING_DISCONTINUITY_THRESHOLD = 60.0
    
    mock_get_images.return_value = [
        {"img_member": "frame0", "cog_x": 500.0, "cog_y": 500.0, "start_time": "1980-08-23 12:43:00"},
        {"img_member": "frame1", "cog_x": 502.0, "cog_y": 498.0, "start_time": "1980-08-23 12:43:30"},
        {"img_member": "frame2", "cog_x": 505.0, "cog_y": 495.0, "start_time": "1980-08-23 12:44:00"},
    ]
    
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchone.return_value = [0]
    mock_cursor.fetchall.return_value = [
        ("frame0", "frame1", 2, -2),
        ("frame1", "frame2", 1, -3),
    ]
    mock_conn.cursor.return_value = mock_cursor
    mock_get_conn.return_value = mock_conn
    
    from voyager_flyby.pipeline import compute_spring_stabilization
    compute_spring_stabilization(recompute=True)
    
    assert mock_update.call_count == 3
    mock_update.assert_any_call("frame0", spring_center_x=500.0, spring_center_y=500.0, dirty_spring=0)
    mock_update.assert_any_call("frame1", spring_center_x=500.0, spring_center_y=500.0, dirty_spring=0)
    mock_update.assert_any_call("frame2", spring_center_x=502.0, spring_center_y=499.0, dirty_spring=0)


@patch("voyager_flyby.pipeline.cache.get_images")
@patch("voyager_flyby.pipeline.cache.get_db_connection")
@patch("voyager_flyby.pipeline.cache.update_image_analysis_fields")
def test_compute_spring_stabilization_clamping(mock_update, mock_get_conn, mock_get_images):
    from voyager_flyby import config
    config.SPRING_STABILIZATION_OBJECTIVE = "mock_obj"
    config.SPRING_K = 0.5
    config.SPRING_MAX_STEP_SIZE = 5.0
    config.SPRING_DISCONTINUITY_THRESHOLD = 60.0
    
    mock_get_images.return_value = [
        {"img_member": "frame0", "cog_x": 500.0, "cog_y": 500.0, "start_time": "1980-08-23 12:43:00"},
        {"img_member": "frame1", "cog_x": 550.0, "cog_y": 500.0, "start_time": "1980-08-23 12:43:30"},
    ]
    
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchone.return_value = [0]
    mock_cursor.fetchall.return_value = [
        ("frame0", "frame1", 0, 0),
    ]
    mock_conn.cursor.return_value = mock_cursor
    mock_get_conn.return_value = mock_conn
    
    from voyager_flyby.pipeline import compute_spring_stabilization
    compute_spring_stabilization(recompute=True)
    
    mock_update.assert_any_call("frame0", spring_center_x=500.0, spring_center_y=500.0, dirty_spring=0)
    mock_update.assert_any_call("frame1", spring_center_x=505.0, spring_center_y=500.0, dirty_spring=0)

