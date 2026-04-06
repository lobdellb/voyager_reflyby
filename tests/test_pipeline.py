import pytest
from pathlib import Path
from voyager_flyby.pipeline import (
    find_archives,
    extract_flat_fields,
    get_field_any_case,
    should_skip_ingest,
    run_pipeline
)

def test_pipeline_import():
    """Verify that the pipeline module and main function can be imported."""
    assert callable(run_pipeline)

def test_find_archives(tmp_path):
    (tmp_path / "valid1.tar.gz").touch()
    (tmp_path / "valid2.tar.gz").touch()
    (tmp_path / "invalid.txt").touch()
    (tmp_path / "invalid.tar").touch()
    
    archives = find_archives(str(tmp_path))
    assert len(archives) == 2
    names = {p.name for p in archives}
    assert names == {"valid1.tar.gz", "valid2.tar.gz"}

def test_extract_flat_fields():
    # Test nested mappings
    lbl_data = {
        "A": 1,
        "GROUP": {
            "B": 2,
            "SUBGROUP": {
                "C": 3
            }
        },
        "LIST": [1, 2, 3],
        "PRIMITIVE_FLOAT": 10.5
    }
    
    flat = extract_flat_fields(lbl_data)
    
    assert flat["A"] == 1
    assert flat["GROUP_B"] == 2
    assert flat["GROUP_SUBGROUP_C"] == 3
    assert flat["LIST"] == '[1, 2, 3]'
    assert flat["PRIMITIVE_FLOAT"] == 10.5
    
def test_extract_flat_fields_edge_cases():
    assert extract_flat_fields(None) == {}
    assert extract_flat_fields("not_a_dict") == {}

def test_get_field_any_case():
    data_dict = {"Target_Name": "SATURN", "other": "val"}
    
    # Exact case missing, matched lowercase/mixed
    assert get_field_any_case(data_dict, "TARGET_NAME") == "SATURN"
    assert get_field_any_case(data_dict, "target_name") == "SATURN"
    
    # Existing get
    assert get_field_any_case(data_dict, "other") == "val"
    
    # Missing completely
    assert get_field_any_case(data_dict, "MISSING") is None
    
    # Invalid object
    assert get_field_any_case(None, "TARGET_NAME") is None

class DummyWithKeys:
    def get(self, k):
        return None
    def keys(self):
        return ["My_Key"]
    def __getitem__(self, k):
        if k == "My_Key": return "Value"

def test_get_field_any_case_no_get():
    # PVL objects might not strictly have .get if custom typed
    data = DummyWithKeys()
    assert get_field_any_case(data, "my_key") == "Value"
