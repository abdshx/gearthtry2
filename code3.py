import xml.etree.ElementTree as ET
import pandas as pd
import simplekml
import os
import time
from shapely.geometry import Polygon, box
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

# -----------------------
# CONFIGURATION
# -----------------------
ROOT_FOLDER = "."  # watch current folder
AREA_THRESHOLD = 0.5  # Minimum % of grid cell that must overlap (0.5 = 50%)
TARGET_GRID_COUNT = 100  # Aim for ~100 grids (10x10)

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

    # Merge multiple polygons into one (union)
    main_polygon = polygons[0]
    for p in polygons[1:]:
        main_polygon = main_polygon.union(p)

    return main_polygon

# -----------------------
# FUNCTION: CALCULATE DYNAMIC GRID SIZE
# -----------------------
def calculate_dynamic_grid_size(polygon):
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    lat_span = max_lat - min_lat
    lon_span = max_lon - min_lon

    # Target ~sqrt(TARGET_GRID_COUNT) cells in each direction
    lat_cells = lon_cells = int(TARGET_GRID_COUNT ** 0.5)

    grid_size_lat = lat_span / lat_cells
    grid_size_lon = lon_span / lon_cells
    grid_size = min(grid_size_lat, grid_size_lon)

    # Clamp to avoid degenerate cases
    grid_size = max(grid_size, 0.0001)  # avoid too tiny grids
    return grid_size

# -----------------------
# FUNCTION: PROCESS KML
# -----------------------
def process_kml(kml_path):
    try:
        print(f"\n📂 Processing {kml_path}...")
        polygon = parse_polygon_from_kml(kml_path)
        min_lon, min_lat, max_lon, max_lat = polygon.bounds
        print(f"✅ Bounds: {min_lat},{min_lon} to {max_lat},{max_lon}")

        grid_size = calculate_dynamic_grid_size(polygon)
        print(f"📏 Dynamic grid size: {grid_size:.6f} degrees")

        # Generate grids
        grids = []
        lat = min_lat
        while lat < max_lat:
            lon = min_lon
            while lon < max_lon:
                cell = box(lon, lat, lon + grid_size, lat + grid_size)
                if cell.intersects(polygon):
                    intersection = cell.intersection(polygon)
                    if intersection.area / cell.area >= AREA_THRESHOLD:
                        grids.append({
                            "bottom_left_lat": lat,
                            "bottom_left_lon": lon,
                            "top_right_lat": min(lat + grid_size, max_lat),
                            "top_right_lon": min(lon + grid_size, max_lon)
                        })
                lon += grid_size
            lat += grid_size

        # Save to Excel
        excel_out = os.path.splitext(kml_path)[0] + "_grids.xlsx"
        df = pd.DataFrame(grids)
        df.to_excel(excel_out, index=False)
        print(f"✅ Saved {len(grids)} grids to {excel_out}")

        # Save KML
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
            # Transparent fill, dark red border
            pol.style.polystyle.color = '00FFFFFF'
            pol.style.linestyle.color = 'ff0000ff'
            pol.style.linestyle.width = 2

        kml_out = os.path.splitext(kml_path)[0] + "_grids.kml"
        kml.save(kml_out)
        print(f"✅ Generated {kml_out} - Open in Google Earth to view.")
    except Exception as e:
        print(f"❌ Error processing {kml_path}: {e}")

# -----------------------
# WATCHER HANDLER
# -----------------------
class KMLHandler(FileSystemEventHandler):
    last_processed = {}

    def should_process(self, path):
        now = time.time()
        last_time = self.last_processed.get(path, 0)
        if now - last_time > 2:  # debounce
            self.last_processed[path] = now
            return True
        return False

    def on_created(self, event):
        if event.is_directory:
            return
        if event.src_path.endswith(".kml") and not event.src_path.endswith("_grids.kml"):
            if self.should_process(event.src_path):
                process_kml(event.src_path)

    def on_modified(self, event):
        if event.is_directory:
            return
        if event.src_path.endswith(".kml") and not event.src_path.endswith("_grids.kml"):
            if self.should_process(event.src_path):
                process_kml(event.src_path)

# -----------------------
# MAIN WATCHER LOOP
# -----------------------
if __name__ == "__main__":
    print(f"👀 Watching folder: {ROOT_FOLDER} for .kml changes...")
    event_handler = KMLHandler()
    observer = Observer()
    observer.schedule(event_handler, ROOT_FOLDER, recursive=False)
    observer.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()
