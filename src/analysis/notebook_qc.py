import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    import random

    import matplotlib.pyplot as plt

    from analysis.notebook_common import rows, thumbnail_grid
    from voyager_flyby import config

    metadata = rows(
        """
        SELECT * FROM image_metadata
        WHERE is_hand_flagged_bad IS NOT NULL
        ORDER BY product_id
        """
    )
    if not metadata:
        dashboard = mo.md(
            "# QC diagnostics\n\nNo QC results are available. Run `inv qc` first."
        )
    else:
        reasons = {
            "hand flagged": lambda item: item["is_hand_flagged_bad"] == 1,
            "not Saturn": lambda item: item["is_saturn_target"] == 0,
            "no image time": lambda item: item["has_image_time"] == 0,
            "unexpected shape": lambda item: item["is_expected_shape"] == 0,
        }
        reason_table = [
            {
                "reason": reason,
                "count": sum(predicate(item) for item in metadata),
            }
            for reason, predicate in reasons.items()
        ]
        reason_table.append(
            {
                "reason": "fails multiple reasons",
                "count": sum(
                    sum(predicate(item) for predicate in reasons.values()) > 1
                    for item in metadata
                ),
            }
        )

        daily = rows(
            """
            SELECT date(image_time) AS day,
                   SUM(CASE WHEN is_used = 1 THEN 1 ELSE 0 END) AS used,
                   SUM(CASE WHEN is_used = 0 THEN 1 ELSE 0 END) AS excluded
            FROM image_metadata
            WHERE image_time IS NOT NULL
            GROUP BY date(image_time)
            ORDER BY day
            """
        )
        figure_timeline, timeline_axis = plt.subplots(figsize=(14, 4))
        days = [item["day"] for item in daily]
        used = [item["used"] for item in daily]
        excluded_counts = [item["excluded"] for item in daily]
        timeline_axis.bar(days, used, label="used")
        timeline_axis.bar(days, excluded_counts, bottom=used, label="excluded")
        timeline_axis.tick_params(axis="x", rotation=75)
        timeline_axis.legend()
        timeline_axis.set_title("QC outcome per day")
        figure_timeline.tight_layout()

        excluded = [item for item in metadata if item["is_used"] == 0]
        sample = random.Random(0).sample(
            excluded,
            min(config.NOTEBOOK_SAMPLE_SIZE, len(excluded)),
        )

        def exclusion_title(item):
            item_reasons = [
                reason for reason, predicate in reasons.items() if predicate(item)
            ]
            return f"{item['product_id']}\n{', '.join(item_reasons)}"

        figure_excluded = thumbnail_grid(sample, title=exclusion_title)
        dashboard = mo.vstack(
            [
                mo.md("# QC diagnostics"),
                mo.ui.table(reason_table),
                figure_timeline,
                mo.md("## Excluded image sample"),
                figure_excluded,
            ]
        )
    dashboard
    return


if __name__ == "__main__":
    app.run()
