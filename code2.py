import xml.etree.ElementTree as ET
import pandas as pd
import simplekml
import os
from shapely.geometry import Polygon, box

# -----------------------
# CONFIGURATION
# -----------------------
INPUT_KML = "./kml_input/untitledmap.kml"  # path to input KML
GRID_SIZE = 0.1  # degrees

# -----------------------
# FUNCTION: PARSE POLYGON FROM KML
# -----------------------
def parse_polygon_from_kml(kml_file):
    tree = ET.parse(kml_file)
    root = tree.getroot()
    ns = {'kml': 'http://www.opengis.net/kml/2.2'}

    polygons = []
    for placemark in root.findall(".//kml:Placemark", ns):
        for polygon in placemark.findall(".//kml:Polygon", ns):
            for coord_string in polygon.findall(".//kml:coordinates", ns):
                points = []
                for p in coord_string.text.strip().split():
                    lon, lat, *_ = map(float, p.split(","))
                    points.append((lon, lat))  # shapely uses (x=lon, y=lat)
                polygons.append(Polygon(points))

    if not polygons:
        raise ValueError("No polygon found in KML file.")

    # If multiple polygons exist, merge them into one
    main_polygon = polygons[0]
    for p in polygons[1:]:
        main_polygon = main_polygon.union(p)

    return main_polygon

# -----------------------
# FUNCTION: PROCESS KML
# -----------------------
def process_kml(kml_path):
    print(f"📂 Processing {kml_path}...")
    polygon = parse_polygon_from_kml(kml_path)
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    print(f"✅ Extracted bounds: {min_lat},{min_lon} to {max_lat},{max_lon}")

    # Generate grids, keep only those with >=50% area inside polygon
    grids = []
    lat = min_lat
    while lat < max_lat:
        lon = min_lon
        while lon < max_lon:
            cell = box(lon, lat, lon + GRID_SIZE, lat + GRID_SIZE)
            if cell.intersects(polygon):
                intersection = cell.intersection(polygon)
                if intersection.area / cell.area >= 0.5:
                    grids.append({
                        "bottom_left_lat": lat,
                        "bottom_left_lon": lon,
                        "top_right_lat": min(lat + GRID_SIZE, max_lat),
                        "top_right_lon": min(lon + GRID_SIZE, max_lon)
                    })
            lon += GRID_SIZE
        lat += GRID_SIZE

    # Save to Excel
    df = pd.DataFrame(grids)
    excel_out = os.path.splitext(kml_path)[0] + "_grids.xlsx"
    df.to_excel(excel_out, index=False)
    print(f"✅ Saved {len(grids)} grids to {excel_out}")

    # Generate KML with only valid grids
    kml = simplekml.Kml()
    for g in grids:
        pol = kml.newpolygon(
            name="Grid",
            outerboundaryis=[
                (g["bottom_left_lon"], g["bottom_left_lat"]),
                (g["bottom_left_lon"], g["top_right_lat"]),
                (g["top_right_lon"], g["top_right_lat"]),
                (g["top_right_lon"], g["bottom_left_lat"]),
                (g["bottom_left_lon"], g["bottom_left_lat"]),
            ]
        )
        # Make polygon fully transparent and border dark red
        pol.style.polystyle.color = '00FFFFFF'  # ARGB -> fully transparent fill
        pol.style.linestyle.color = 'ff0000ff'  # ARGB -> dark red border
        pol.style.linestyle.width = 2           # slightly thicker for visibility

    kml_out = os.path.splitext(kml_path)[0] + "_grids.kml"
    kml.save(kml_out)
    print(f"✅ Generated {kml_out} - open this in Google Earth to view grids.")

# -----------------------
# MAIN EXECUTION
# -----------------------
if __name__ == "__main__":
    if not os.path.exists(INPUT_KML):
        raise FileNotFoundError(f"❌ Input file not found: {INPUT_KML}")

    process_kml(INPUT_KML)
    print("🎯 Done. Script executed once and exited.")
