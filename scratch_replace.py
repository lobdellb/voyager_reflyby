import os

# Update pipeline.py
with open("src/voyager_flyby/pipeline.py", "r") as f:
    content = f.read()

replacements = [
    ("from voyager_flyby import cache\n", "from voyager_flyby import cache, filters\n"),
    ("cache.get_wanted_images(archive_path.name)", " [r['img_member'] for r in cache.get_images(filters.FILTER_WANTED_IMAGES, params=(archive_path.name,), select=\"m.img_member\")]"),
    ("if cache.has_missing_pickles():", "if any(cache.get_images(filters.FILTER_MISSING_PICKLES, select=\"1\")):\n"),
    ("cache.get_ordered_target_images()", "cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by=\"ORDER BY m.START_TIME ASC\")"),
    ("cache.get_unprocessed_centering_images()", "cache.get_images(filters.FILTER_UNPROCESSED_CENTERING)"),
    ("cache.get_unprocessed_revised_centering_images()", "cache.get_images(filters.FILTER_UNPROCESSED_REVISED_CENTERING)"),
    ("cache.get_unprocessed_histogram_images()", "cache.get_images(filters.FILTER_UNPROCESSED_HISTOGRAMS, joins=\"LEFT JOIN image_analysis a USING(img_member) LEFT JOIN image_histograms h ON m.img_member = h.img_member\")"),
    ("cache.get_unprocessed_normalization_images()", "cache.get_images(filters.FILTER_UNPROCESSED_NORMALIZATION)"),
    ("cache.get_unprocessed_quality_images()", "cache.get_images(filters.FILTER_UNPROCESSED_QUALITY)"),
    
    # Update analysis functions
    ("cache.update_image_analysis(", "cache.update_image_analysis_fields("),
    ("x=float(best_circle[0]), \n                y=float(best_circle[1]), \n                r=float(best_circle[2])", "saturn_center_x=float(best_circle[0]), \n                saturn_center_y=float(best_circle[1]), \n                saturn_radius=float(best_circle[2])"),
    ("x=-1.0, \n                y=-1.0, \n                r=-1.0", "saturn_center_x=-1.0, \n                saturn_center_y=-1.0, \n                saturn_radius=-1.0"),
    
    ("cache.update_revised_image_analysis(", "cache.update_image_analysis_fields("),
    ("x=float(best_circle[0]), \n                y=float(best_circle[1]), \n                r=float(best_circle[2])", "revised_saturn_center_x=float(best_circle[0]), \n                revised_saturn_center_y=float(best_circle[1]), \n                revised_saturn_radius=float(best_circle[2])"),
    
    ("cache.update_normalization_parameters(row['img_member'], -1.0, -1.0, 0, 0)", "cache.update_image_analysis_fields(row['img_member'], norm_black_point=-1.0, norm_white_point=-1.0, norm_n_saturn=0, norm_n_bg=0)"),
    ("cache.update_normalization_parameters(row['img_member'], -1.0, -1.0, n_saturn, n_bg)", "cache.update_image_analysis_fields(row['img_member'], norm_black_point=-1.0, norm_white_point=-1.0, norm_n_saturn=n_saturn, norm_n_bg=n_bg)"),
    ("cache.update_normalization_parameters(row['img_member'], black_point, white_point, n_saturn, n_bg)", "cache.update_image_analysis_fields(row['img_member'], norm_black_point=black_point, norm_white_point=white_point, norm_n_saturn=n_saturn, norm_n_bg=n_bg)"),
    
    ("cache.update_quality_metrics(row['img_member'], label, reasons, metrics, render_path)", 
     "import json\n        cache.update_image_analysis_fields(row['img_member'], quality_label=label, quality_reasons=json.dumps(reasons), quality_row_structure_z=metrics.get('row_structure_z'), quality_row_jump_max=metrics.get('row_jump_max'), quality_row_jump_count=metrics.get('row_jump_count'), quality_global_std=metrics.get('global_std'), quality_robust_range=metrics.get('robust_range'), quality_high_clip_frac=metrics.get('high_clip_frac'), quality_low_clip_frac=metrics.get('low_clip_frac'), quality_bright_frac=metrics.get('bright_frac'), quality_background_bright_frac=metrics.get('background_bright_frac'), quality_saturn_robust_range=metrics.get('saturn_robust_range'), quality_flaw_render_path=str(render_path) if render_path else None)"),
]

for old, new in replacements:
    content = content.replace(old, new)

# Handle export query
query_replace = '''conn = cache.get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT * FROM processed_images WHERE is_target = 1 AND {cache.TARGET_FILTER_SQL} AND (flagged_bad IS NULL OR flagged_bad = 0) ORDER BY START_TIME ASC")
    records = c.fetchall()
    conn.close()'''
query_new = '''records = cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by="ORDER BY m.START_TIME ASC")'''

content = content.replace(query_replace, query_new)

with open("src/voyager_flyby/pipeline.py", "w") as f:
    f.write(content)

# Update temporal_centering.py
with open("src/voyager_flyby/temporal_centering.py", "r") as f:
    temp_content = f.read()

temp_content = temp_content.replace("from voyager_flyby import cache", "from voyager_flyby import cache, filters")
temp_content = temp_content.replace("cache.get_temporal_centering_images()", "cache.get_images(filters.FILTER_TEMPORAL_CENTERING, order_by=\"ORDER BY m.START_TIME ASC\")")
temp_content = temp_content.replace(
    '''cache.update_temporal_centering(
            row['img_member'],
            tx=target_x, ty=target_y,
            dx=dx, dy=dy,
            score=score,
            accepted=accepted
        )''',
    '''cache.update_image_analysis_fields(
            row['img_member'],
            temporal_center_x=target_x, temporal_center_y=target_y,
            temporal_dx=dx, temporal_dy=dy,
            temporal_score=score,
            temporal_accepted=1 if accepted else 0
        )'''
)

with open("src/voyager_flyby/temporal_centering.py", "w") as f:
    f.write(temp_content)

print("Replacement complete.")
