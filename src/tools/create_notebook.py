import nbformat as nbf

nb = nbf.v4.new_notebook()

markdown_intro = """# Voyager 1 Saturn Geometry Visualization
This notebook visualizes the geometry data fetched from OPUS and JPL Horizons for the Voyager 1 Saturn flyby images.
"""

code_setup = """import sqlite3
import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

# Connect to database
conn = sqlite3.connect('data/voyager_cache.___sqlite')

# Load the geometry data
query = '''
    SELECT 
        observation_time_utc,
        phase_angle_deg,
        incidence_angle_deg,
        emission_angle_deg,
        spacecraft_distance_km,
        spacecraft_saturn_radius_rs,
        spacecraft_saturn_longitude_deg,
        spacecraft_saturn_latitude_deg,
        solar_ring_opening_angle_deg,
        observer_ring_opening_angle_deg
    FROM image_geometry
    ORDER BY observation_time_utc
'''
df = pd.read_sql(query, conn)
df['observation_time_utc'] = pd.to_datetime(df['observation_time_utc'])

# Filter out empty records if any
df = df.dropna(subset=['observation_time_utc'])

print(f"Loaded {len(df)} geometry records.")
df.head()
"""

code_plot1 = """# Plot Spacecraft Distance to Saturn over Time
plt.figure(figsize=(12, 6))
plt.plot(df['observation_time_utc'], df['spacecraft_saturn_radius_rs'], '.', markersize=2)
plt.title('Voyager 1 Distance to Saturn (Saturn Radii)')
plt.xlabel('Date')
plt.ylabel('Distance ($R_S$)')
plt.grid(True)
plt.tight_layout()
plt.show()
"""

code_plot2 = """# Plot Phase Angle and Opening Angles over Time
plt.figure(figsize=(12, 6))

valid_phase = df.dropna(subset=['phase_angle_deg'])
plt.plot(valid_phase['observation_time_utc'], valid_phase['phase_angle_deg'], '.', markersize=2, label='Phase Angle')

plt.title('Observation Angles at Saturn')
plt.xlabel('Date')
plt.ylabel('Angle (degrees)')
plt.legend()
plt.grid(True)
plt.tight_layout()
plt.show()
"""

code_plot3 = """# Plot Observer and Solar Ring Opening Angles
plt.figure(figsize=(12, 6))

valid_angles = df.dropna(subset=['observer_ring_opening_angle_deg', 'solar_ring_opening_angle_deg'])
plt.plot(valid_angles['observation_time_utc'], valid_angles['observer_ring_opening_angle_deg'], '.', markersize=2, label='Observer Ring Opening Angle')
plt.plot(valid_angles['observation_time_utc'], valid_angles['solar_ring_opening_angle_deg'], '.', markersize=2, label='Solar Ring Opening Angle')

plt.title('Ring Opening Angles')
plt.xlabel('Date')
plt.ylabel('Angle (degrees)')
plt.legend()
plt.grid(True)
plt.tight_layout()
plt.show()
"""

code_plot4 = """# Plot Spacecraft Latitude and Longitude over Time
fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 10), sharex=True)

ax1.plot(df['observation_time_utc'], df['spacecraft_saturn_latitude_deg'], '.', markersize=2, color='orange')
ax1.set_title('Sub-Spacecraft Latitude')
ax1.set_ylabel('Latitude (degrees)')
ax1.grid(True)

ax2.plot(df['observation_time_utc'], df['spacecraft_saturn_longitude_deg'], '.', markersize=2, color='purple')
ax2.set_title('Sub-Spacecraft Longitude')
ax2.set_ylabel('Longitude (degrees)')
ax2.set_xlabel('Date')
ax2.grid(True)

plt.tight_layout()
plt.show()
"""

nb['cells'] = [
    nbf.v4.new_markdown_cell(markdown_intro),
    nbf.v4.new_code_cell(code_setup),
    nbf.v4.new_code_cell(code_plot1),
    nbf.v4.new_code_cell(code_plot2),
    nbf.v4.new_code_cell(code_plot3),
    nbf.v4.new_code_cell(code_plot4)
]

nbf.write(nb, 'geometry_visualization.ipynb')
print("Notebook created: geometry_visualization.ipynb")
