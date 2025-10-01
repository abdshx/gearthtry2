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
TARGET_GRID_COUNT = 15  # Aim for ~15 grids total (will be used to compute grid_size)
MIN_GRID_SIZE = 0.0001  # clamp minimum grid size in degrees
FILTER_BY_CENTROID = True  # ✅ NEW: if True, only keep squares whose centroid is inside polygon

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

    # Merge multiple polygons into one
    main_polygon = polygons[0]
    for p in polygons[1:]:
        main_polygon = main_polygon.union(p)

    if not main_polygon.is_valid:
        main_polygon = main_polygon.buffer(0)

    return main_polygon

# -----------------------
# FUNCTION: CALCULATE DYNAMIC GRID SIZE
# -----------------------
def calculate_dynamic_grid_size_for_coverage(polygon, target_count=TARGET_GRID_COUNT):
    """
    Compute grid cell size so that roughly `target_count` cells cover the bounding box.
    """
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    lat_span = max_lat - min_lat
    lon_span = max_lon - min_lon

    if lat_span <= 0 or lon_span <= 0:
        return MIN_GRID_SIZE

    bbox_area = lat_span * lon_span
    approx_cell_area = bbox_area / max(target_count, 1)
    grid_size = approx_cell_area ** 0.5

    if grid_size < MIN_GRID_SIZE:
        grid_size = MIN_GRID_SIZE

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

        grid_size = calculate_dynamic_grid_size_for_coverage(polygon)
        if grid_size <= 0:
            grid_size = MIN_GRID_SIZE
        print(f"📏 Computed grid_size: {grid_size:.6f}")

        # ✅ CHANGED: Generate perfect square grids (no clipping)
        grid_cells = []
        lat = min_lat
        while lat < max_lat:
            lon = min_lon
            while lon < max_lon:
                cell = box(lon, lat, lon + grid_size, lat + grid_size)
                if FILTER_BY_CENTROID:
                    if polygon.contains(cell.centroid):
                        grid_cells.append(cell)
                else:
                    grid_cells.append(cell)
                lon += grid_size
            lat += grid_size

        # Save to Excel
        excel_out = os.path.splitext(kml_path)[0] + "_grids.xlsx"
        rows = []
        for i, geom in enumerate(grid_cells, start=1):
            minx, miny, maxx, maxy = geom.bounds
            cx, cy = geom.centroid.x, geom.centroid.y
            rows.append({
                "Grid": i,
                "min_lon": minx,
                "min_lat": miny,
                "max_lon": maxx,
                "max_lat": maxy,
                "centroid_lon": cx,
                "centroid_lat": cy,
                "area": geom.area
            })
        df = pd.DataFrame(rows)
        df.to_excel(excel_out, index=False)
        print(f"✅ Saved {len(rows)} square grid cells to {excel_out}")

        # Save KML
        k = simplekml.Kml()
        for i, geom in enumerate(grid_cells, start=1):
            coords = [(x, y) for (x, y) in geom.exterior.coords]
            pol = k.newpolygon(name=f"Grid {i}", outerboundaryis=coords)
            pol.style.polystyle.color = '00FFFFFF'
            pol.style.linestyle.color = 'ff0000ff'
            pol.style.linestyle.width = 1.5
        kml_out = os.path.splitext(kml_path)[0] + "_grids.kml"
        k.save(kml_out)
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
        if now - last_time > 2:  # debounce interval (seconds)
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
