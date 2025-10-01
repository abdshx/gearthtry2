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
TARGET_GRID_COUNT = 15  # Aim for ~15 grids total (used to compute base grid size)
OVERLAP_FACTOR = 0.75   # <1.0 -> step = grid_size * OVERLAP_FACTOR (controls overlap amount)
MIN_GRID_SIZE = 0.0001  # absolute minimum (fallback safety)
VISIBLE_MIN_GRID_SIZE = 0.01  # ✅ minimum visible square size
REFINE_THRESHOLD = 0.2  # used to decide aggressive subdivision (not final acceptance)
MIN_ACCEPT_COVERAGE = 0.7  # <-- final acceptance threshold: >=70% of square inside polygon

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

    main_polygon = polygons[0]
    for p in polygons[1:]:
        main_polygon = main_polygon.union(p)

    if not main_polygon.is_valid:
        main_polygon = main_polygon.buffer(0)

    return main_polygon

# -----------------------
# FUNCTION: CALCULATE BASE GRID SIZE
# -----------------------
def calculate_dynamic_grid_size(polygon, target_count=TARGET_GRID_COUNT):
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    lat_span = max_lat - min_lat
    lon_span = max_lon - min_lon
    if lat_span <= 0 or lon_span <= 0:
        return MIN_GRID_SIZE
    bbox_area = lat_span * lon_span
    approx_cell_area = bbox_area / max(target_count, 1)
    grid_size = approx_cell_area ** 0.5
    return max(grid_size, MIN_GRID_SIZE)

# -----------------------
# FUNCTION: RECURSIVE QUADTREE GRIDDING
# -----------------------
def subdivide_and_collect(polygon, cell, results, min_size=VISIBLE_MIN_GRID_SIZE):
    inter = cell.intersection(polygon)
    inter_area = inter.area if not inter.is_empty else 0.0

    if inter_area <= 0:
        return  # discard

    cell_area = cell.area
    if cell_area <= 0:
        return

    coverage_ratio = inter_area / cell_area

    if coverage_ratio >= MIN_ACCEPT_COVERAGE:
        results.append(cell)
        return

    cell_size = cell.bounds[2] - cell.bounds[0]
    if cell_size <= min_size:
        return

    # Subdivide into 4 and recurse
    minx, miny, maxx, maxy = cell.bounds
    midx = (minx + maxx) / 2.0
    midy = (miny + maxy) / 2.0
    new_cells = [
        box(minx, miny, midx, midy),
        box(midx, miny, maxx, midy),
        box(minx, midy, midx, maxy),
        box(midx, midy, maxx, maxy),
    ]
    for nc in new_cells:
        subdivide_and_collect(polygon, nc, results, min_size)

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
        step = grid_size * OVERLAP_FACTOR
        if step <= 0:
            step = grid_size

        print(f"📏 Base grid_size: {grid_size:.6f}, step (overlap): {step:.6f}, min visible size: {VISIBLE_MIN_GRID_SIZE}")

        squares = []
        lat = min_lat
        while lat < max_lat:
            lon = min_lon
            while lon < max_lon:
                cell = box(lon, lat, lon + grid_size, lat + grid_size)
                subdivide_and_collect(polygon, cell, squares, VISIBLE_MIN_GRID_SIZE)
                lon += step
            lat += step

        final_squares = []
        for cell in squares:
            inter = cell.intersection(polygon)
            if inter.is_empty:
                continue
            coverage = inter.area / (cell.area if cell.area > 0 else 1)
            if coverage >= MIN_ACCEPT_COVERAGE:
                final_squares.append(cell)

        unique = {}
        for sq in final_squares:
            key = tuple(round(v, 12) for v in sq.bounds)
            unique[key] = sq
        final_squares = list(unique.values())

        # ✅ Save to Excel (only bottom-left + top-right)
        excel_out = os.path.splitext(kml_path)[0] + "_grids.xlsx"
        rows = []
        for i, geom in enumerate(final_squares, start=1):
            minx, miny, maxx, maxy = geom.bounds
            rows.append({
                "Grid": i,
                "BottomLeft_Lon": minx,
                "BottomLeft_Lat": miny,
                "TopRight_Lon": maxx,
                "TopRight_Lat": maxy
            })
        df = pd.DataFrame(rows)
        df.to_excel(excel_out, index=False)
        print(f"✅ Saved {len(rows)} square grids (BL & TR coords only) to {excel_out}")

        # ✅ Save KML
        k = simplekml.Kml()
        for i, geom in enumerate(final_squares, start=1):
            coords = [(x, y) for (x, y) in geom.exterior.coords]
            pol = k.newpolygon(name=f"Grid {i}", outerboundaryis=coords)
            pol.style.polystyle.color = '00FFFFFF'  # transparent fill
            pol.style.linestyle.color = 'ff0000ff'  # dark red border
            pol.style.linestyle.width = 1.2
        kml_out = os.path.splitext(kml_path)[0] + "_grids.kml"
        k.save(kml_out)
        print(f"✅ Generated {kml_out}")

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
        if now - last_time > 2:
            self.last_processed[path] = now
            return True
        return False
    def on_created(self, event):
        if not event.is_directory and event.src_path.endswith(".kml") and not event.src_path.endswith("_grids.kml"):
            if self.should_process(event.src_path):
                process_kml(event.src_path)
    def on_modified(self, event):
        if not event.is_directory and event.src_path.endswith(".kml") and not event.src_path.endswith("_grids.kml"):
            if self.should_process(event.src_path):
                process_kml(event.src_path)

# -----------------------
# MAIN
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
