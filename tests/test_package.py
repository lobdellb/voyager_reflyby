from importlib.metadata import version

import voyager_flyby


def test_package_import_and_version() -> None:
    assert voyager_flyby.__version__ == version("voyager-flyby")
