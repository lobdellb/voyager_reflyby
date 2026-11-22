"""Everything in order. Matching skips finished chunks; the rest is quick and is redone."""

from __future__ import annotations

from frame_checks import (
    config,
    dense_matches,
    gallery,
    indicators,
    inlier_video,
    planted,
    report,
    rotation,
    rotation_review,
)


def main() -> None:
    if not (config.VIDEO_DIR / "min_inliers_8_vs_5.mp4").exists():
        inlier_video.run()
    dense_matches.run()
    rotation.run()
    rotation_review.run()
    indicators.run()
    planted.run()
    gallery.run()
    report.run()


if __name__ == "__main__":
    main()
