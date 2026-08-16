"""Regenerate committed binary fixtures deterministically."""

from pathlib import Path

from tests.helpers import build_mini_volume


def main() -> None:
    build_mini_volume(Path(__file__).parent / "fixtures" / "mini_volume.tar.gz")


if __name__ == "__main__":
    main()
