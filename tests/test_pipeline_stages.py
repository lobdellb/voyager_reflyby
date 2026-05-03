import pytest
import numpy as np
from unittest.mock import patch, MagicMock, mock_open
from pathlib import Path
from PIL import Image

from voyager_flyby.pipeline import (
    should_skip_ingest,
    pass_1_metadata,
    pass_2_images,
    export_noncentered_nonnormalized_images_for_display,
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
    mock_unique.return_value = {"ARCH1.tar.gz"} # DB missing VGISS_5102
    assert should_skip_ingest("/tmp")

@patch("tarfile.open")
@patch("voyager_flyby.pipeline.cache.is_metadata_processed")
@patch("voyager_flyby.pipeline.cache.record_metadata")
def test_pass_1_metadata(mock_record, mock_is_proc, mock_tarfile):
    # Mocking a tar member and file extract
    mock_tar = MagicMock()
    mock_member = MagicMock()
    mock_member.name = "image1.GEOMED.LBL"
    mock_tar.__iter__.return_value = [mock_member]
    mock_tarfile.return_value.__enter__.return_value = mock_tar
    
    # File content mocks target and instrument
    mock_extracted = MagicMock()
    mock_extracted.read.return_value = b"TARGET_NAME = 'SATURN'\nINSTRUMENT_NAME = 'IMAGING SCIENCE SUBSYSTEM'\n"
    mock_tar.extractfile.return_value = mock_extracted
    
    mock_is_proc.return_value = False
    
    pass_1_metadata(Path("test.tar.gz"))
    
    # Ensure it parsed pvl and recorded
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
    # Ensure pickle is dumped
    assert "image1.pkl" in args[1]

@patch("voyager_flyby.pipeline.cache.get_images")
def test_export_noncentered_nonnormalized_images_for_display(mock_get_target, tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "DB_PATH", tmp_path / "cache.sqlite")
    
    # Create fake pickle
    pkl_path = tmp_path / "test.pkl"
    arr = np.zeros((100, 100), dtype=np.uint8)
    arr[50, 50] = 255 # tiny peak
    import pickle
    with open(pkl_path, "wb") as f:
        pickle.dump(arr, f)
        
    mock_get_target.return_value = [{
        "pickle_path": str(pkl_path),
        "saturn_center_x": 50,
        "saturn_center_y": 50,
        "saturn_radius": 10
    }]
    
    export_noncentered_nonnormalized_images_for_display()
    
    out_file = tmp_path / "display_images" / "frame_00000.png"
    assert out_file.exists()
    img = Image.open(out_file)
    assert img.size == (100, 100)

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
    
    # Mock finding a circle
    mock_hough.return_value = np.array([[[50, 50, 10]]])
    
    analyze_target_images_centering()
    
    mock_update.assert_called_with("image1.IMG", saturn_center_x=50.0, saturn_center_y=50.0, saturn_radius=10.0, dirty_centering=0, dirty_centering_revised=1, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1)
    
@patch("cv2.HoughCircles")
@patch("voyager_flyby.pipeline.cache.get_images")
@patch("voyager_flyby.pipeline.cache.update_image_analysis_fields")
def test_analyze_target_images_centering_no_circle(mock_update, mock_get_unproc, mock_hough, tmp_path):
    pkl_path = tmp_path / "test.pkl"
    import pickle
    with open(pkl_path, "wb") as f:
        pickle.dump(np.zeros((100, 100)), f)
        
    mock_get_unproc.return_value = [{"pickle_path": str(pkl_path), "img_member": "image1.IMG"}]
    mock_hough.return_value = None # No circle
    
    analyze_target_images_centering()
    
    mock_update.assert_called_with("image1.IMG", saturn_center_x=-1.0, saturn_center_y=-1.0, saturn_radius=-1.0, dirty_centering=0, dirty_centering_revised=1, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1)
