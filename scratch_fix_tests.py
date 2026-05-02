with open("tests/test_cache.py", "r") as f:
    cache_content = f.read()

# 1. Fix get_image_metadata_count -> get_processed_images_count
cache_content = cache_content.replace("cache.get_image_metadata_count()", "cache.get_processed_images_count()")

# 2. Fix the query in test_update_image_analysis_fields
cache_content = cache_content.replace(
    "SELECT saturn_center_x, saturn_center_y, saturn_radius FROM image_metadata WHERE img_member='t1.img'",
    "SELECT saturn_center_x, saturn_center_y, saturn_radius FROM image_analysis WHERE img_member='t1.img'"
)

# 3. Fix the missed update_image_analysis call in test_get_images_unprocessed_centering
cache_content = cache_content.replace(
    "cache.update_image_analysis(\"t1.img\", 1.0, 1.0, 1.0)",
    "cache.update_image_analysis_fields(\"t1.img\", saturn_center_x=1.0, saturn_center_y=1.0, saturn_radius=1.0)"
)

with open("tests/test_cache.py", "w") as f:
    f.write(cache_content)
