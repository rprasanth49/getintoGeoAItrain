"""Power line corridor inspection from NAIP aerial imagery with Claude.

Usage:
    python geoai_report.py 39.7392 -104.9903     # LAT LON (contiguous US only)
    python geoai_report.py 39.7392 -104.9903 3   # LAT LON AREA_KM (default 2)

Steps:
    1. latlon_to_extent  - turn LAT/LON into a square map extent
    2. export_imagery    - read NAIP aerial imagery (Microsoft Planetary Computer) for that extent
    3. get_osm_data      - OpenStreetMap power lines, poles/towers, substations and roads, and the power line
                           corridor polygon (CORRIDOR_WIDTH_FT wide, centred on the lines)
    4. analyze_imagery   - Claude inspects the corridor for pole/line deficiencies, vegetation and other encroachments
    5. generate_report   - annotated images + HTML, PDF and Markdown report + JSON + corridor GeoJSON, in output/
"""
import base64
import json
import math
import os
import sys
import time
from datetime import date, datetime
from html import escape
from io import BytesIO

import anthropic
import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
import rasterio
import requests
from dotenv import load_dotenv
from fpdf import FPDF, FontFace
from PIL import Image, ImageDraw, ImageFont
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
import shapely
from shapely.geometry import LineString, box, mapping, shape
from shapely.ops import unary_union

load_dotenv()  # reads ANTHROPIC_API_KEY from .env

MODEL = "claude-opus-5-5"
CORRIDOR_WIDTH_FT = 60  # total corridor width, centred on the power line (buffer = 30 ft each side)
GROUND_RES_M = 0.6  # NAIP native resolution, metres per pixel (full detail)
MAX_PX = 8000       # largest image side; very large areas are read slightly coarser than 0.6 m
TILE_PX = 1600      # Claude sees the image as tiles of at most 1600 x 1600 px (no downscaling)
STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"           # NAIP catalogue search
TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/naip"        # free read token
OVERPASS_URL = "https://overpass-api.de/api/interpreter"  # free OpenStreetMap query service
OSM_RETRIES = 3          # if the OpenStreetMap query fails, retry up to 3 times...
OSM_RETRY_WAIT_S = 180   # ...waiting 3 minutes before each retry
EARTH_RADIUS = 6378137.0  # metres, used by Web Mercator (EPSG:3857)

PROMPT = f"""You are a utility vegetation-management and line-inspection analyst reviewing aerial imagery
of an electric power line corridor. The corridor is {CORRIDOR_WIDTH_FT} ft wide in total, centred on the line
({CORRIDOR_WIDTH_FT // 2} ft each side).
Areas outside the corridor are darkened; focus on the bright corridor.

Find and report:
1. Power line and pole deficiencies that can be seen from above: leaning or fallen poles/towers (look at
   shadow direction and length), damaged or burnt structures, sagging, broken or down conductors, missing
   spans, washouts/erosion at structures, blocked access.
2. Vegetation in the corridor: for each corridor section with trees or shrubs, estimate vegetation cover %,
   how close the vegetation gets to the conductors, and a risk level. Trees overhanging or touching the
   conductors, or tall trees that could fall into the line, are high or critical risk.
3. Encroachments: anything other than vegetation that is inside the corridor and should not be there, or
   that limits access, clearance or safe work. Look for buildings and houses, sheds, garages, barns, carports,
   fences and walls, swimming pools, parked vehicles, trailers, RVs, boats, heavy equipment or cranes,
   stored materials, debris or dumping, new construction or earthworks (bare graded soil, foundations, building
   footprints), storage tanks, signs or billboards, antennas, and gardens or other land use built up under the
   line. For each one say what it is, whether it is directly under the conductors or how far from them, and a
   severity: anything under or very close to the conductors, tall, or permanent (buildings, pools, cranes) is
   high or critical; small or movable items near the corridor edge are low or medium. Do not report the utility's
   own poles, towers, substations or access roads, or public roads crossing the corridor, as encroachments.

Rules:
- Describe ONLY what is visible. Give visual evidence for every finding (shape, colour, texture, shadow).
- Be honest about resolution: at about 0.6 m per pixel you cannot see insulators, crossarm cracks, hardware,
  rot or small conductor damage. Do not invent these. Tree heights can only be estimated from shadows.
- Set is_inference=true when a finding is an interpretation rather than directly visible, and lower confidence.
- OpenStreetMap (OSM) power line, pole and tower positions are given in full-image pixels. They show where to
  look but can be outdated: say when the image does not match OSM.
- You get an overview plus full-detail tiles. For each finding give the tile number and a bounding box in
  THAT tile's pixel coordinates [x_min, y_min, x_max, y_max], origin top-left of the tile.
- If nothing is found in a category, return an empty list rather than guessing."""

# The JSON shape Claude must return (enforced by the API's structured outputs).
CONFIDENCE = {"type": "string", "enum": ["high", "medium", "low"]}
RISK = {"type": "string", "enum": ["low", "medium", "high", "critical"]}
LOCATED = {"tile": {"type": "integer"}, "bbox_px": {"type": "array", "items": {"type": "integer"}},
           "evidence": {"type": "string"}, "confidence": CONFIDENCE, "is_inference": {"type": "boolean"}}
REPORT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "summary", "overall_risk", "deficiencies", "vegetation", "encroachments", "observations",
                 "recommended_actions", "limitations"],
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "overall_risk": RISK,
        "deficiencies": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["type", "description", "severity", *LOCATED],
            "properties": {"type": {"type": "string", "enum": [
                               "leaning_or_fallen_structure", "damaged_structure", "sagging_or_down_conductor",
                               "erosion_or_access_issue", "osm_mismatch", "other"]},
                           "description": {"type": "string"}, "severity": RISK, **LOCATED}}},
        "vegetation": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["section", "vegetation_type", "cover_percent", "closest_to_conductor", "risk", *LOCATED],
            "properties": {"section": {"type": "string"},
                           "vegetation_type": {"type": "string", "enum": ["trees", "shrubs", "grass", "mixed"]},
                           "cover_percent": {"type": "number"},
                           "closest_to_conductor": {"type": "string", "enum": [
                               "overhanging_or_touching", "within_10ft", "10_to_20ft", "20_to_30ft"]},
                           "risk": RISK, **LOCATED}}},
        "encroachments": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["type", "description", "distance_to_conductor", "severity", *LOCATED],
            "properties": {"type": {"type": "string", "enum": [
                               "building", "shed_or_outbuilding", "fence_or_wall", "pool", "vehicle_or_equipment",
                               "stored_material_or_debris", "new_construction_or_earthworks", "tank",
                               "sign_or_tower", "other"]},
                           "description": {"type": "string"},
                           "distance_to_conductor": {"type": "string", "enum": [
                               "directly_under", "within_10ft", "10_to_20ft", "20_to_30ft"]},
                           "severity": RISK, **LOCATED}}},
        "observations": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["statement", "confidence", "is_inference"],
            "properties": {"statement": {"type": "string"}, "confidence": CONFIDENCE,
                           "is_inference": {"type": "boolean"}}}},
        "recommended_actions": {"type": "array", "items": {"type": "string"}},
        "limitations": {"type": "array", "items": {"type": "string"}},
    },
}


def latlon_to_extent(lat, lon, area_km=2.0):
    """1. Square extent (Web Mercator metres) of area_km x area_km centred on lat/lon."""
    x = EARTH_RADIUS * math.radians(lon)
    y = EARTH_RADIUS * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    half = area_km * 1000 / 2 / math.cos(math.radians(lat))  # Web Mercator stretches by 1/cos(lat)
    size_px = min(MAX_PX, round(area_km * 1000 / GROUND_RES_M))  # image size in pixels (square)
    return {"xmin": x - half, "ymin": y - half, "xmax": x + half, "ymax": y + half, "wkid": 3857,
            "size_px": size_px, "m_per_px": area_km * 1000 / size_px}


def export_imagery(extent):
    """2. Read NAIP imagery for the extent from Microsoft Planetary Computer.

    Finds every NAIP tile from the newest year that overlaps the extent, then reads only the part of each
    tile inside the extent and mosaics them at full resolution (extent["size_px"] square).
    Returns (image, source) where source holds the description and the capture date of each tile."""
    west, south = (math.degrees(extent["xmin"] / EARTH_RADIUS),
                   math.degrees(2 * math.atan(math.exp(extent["ymin"] / EARTH_RADIUS)) - math.pi / 2))
    east, north = (math.degrees(extent["xmax"] / EARTH_RADIUS),
                   math.degrees(2 * math.atan(math.exp(extent["ymax"] / EARTH_RADIUS)) - math.pi / 2))
    search = requests.post(STAC_URL, timeout=60, json={
        "collections": ["naip"], "bbox": [west, south, east, north], "limit": 100,
        "sortby": [{"field": "datetime", "direction": "desc"}]})
    search.raise_for_status()
    items = search.json()["features"]
    if not items:
        sys.exit("No NAIP imagery here. NAIP only covers the contiguous United States.")
    newest_year = items[0]["properties"]["naip:year"]
    items = [item for item in items if item["properties"]["naip:year"] == newest_year]

    token = requests.get(TOKEN_URL, timeout=60).json()["token"]  # signs the download URLs
    size = extent["size_px"]
    transform = from_bounds(extent["xmin"], extent["ymin"], extent["xmax"], extent["ymax"], size, size)
    pixels = np.zeros((3, size, size), dtype=np.uint8)
    for item in items:
        with rasterio.open(f"{item['assets']['image']['href']}?{token}") as tile, \
             WarpedVRT(tile, crs="EPSG:3857", transform=transform, width=size, height=size) as view:
            rgb = view.read([1, 2, 3])  # NAIP bands: 1 red, 2 green, 3 blue, 4 near-infrared
        empty = pixels.sum(axis=0) == 0
        pixels[:, empty] = rgb[:, empty]  # fill gaps where the previous tile had no data
    tile_dates = {item["id"]: item["properties"]["datetime"][:10] for item in items}  # capture date per tile
    first, last = min(tile_dates.values()), max(tile_dates.values())
    source = {"name": f"NAIP {newest_year} aerial imagery (USDA, via Microsoft Planetary Computer)",
              "capture_date": first if first == last else f"{first} to {last}",
              "tile_dates": tile_dates}
    source["description"] = f"{source['name']}, captured {source['capture_date']}"
    print(f"   {source['description']} ({len(items)} tiles)")
    return Image.fromarray(np.moveaxis(pixels, 0, -1)), source


def get_osm_data(extent):
    """3. Get OpenStreetMap power lines, poles, towers, substations and roads inside the extent, and buffer the
    overhead power lines into the corridor polygon (CORRIDOR_WIDTH_FT total width).

    Positions are converted to image pixels so they can be drawn on the image and checked by Claude."""
    to_lonlat = lambda x, y: (math.degrees(x / EARTH_RADIUS),
                              math.degrees(2 * math.atan(math.exp(y / EARTH_RADIUS)) - math.pi / 2))
    west, south = to_lonlat(extent["xmin"], extent["ymin"])
    east, north = to_lonlat(extent["xmax"], extent["ymax"])
    query = f"""[out:json][timeout:60][bbox:{south},{west},{north},{east}];
        (way[power~"^(line|minor_line|cable)$"]; node[power~"^(pole|tower)$"]; nwr[power=substation];
         way[highway~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|service)(_link)?$"];);
        out geom;"""
    for attempt in range(1 + OSM_RETRIES):  # first try, then up to OSM_RETRIES retries
        try:
            response = requests.post(OVERPASS_URL, data={"data": query}, timeout=90,
                                     headers={"User-Agent": "geoai-report-script"})
            response.raise_for_status()
            elements = response.json()["elements"]
            break
        except Exception as error:  # Overpass is often busy (502/504); wait and try again
            if attempt == OSM_RETRIES:  # OSM is extra context; the report still works without it
                print(f"   OpenStreetMap unavailable ({error}), continuing without it")
                return {}
            print(f"   OpenStreetMap unavailable ({error}), retry {attempt + 1} of {OSM_RETRIES} "
                  f"in {OSM_RETRY_WAIT_S // 60} min")
            time.sleep(OSM_RETRY_WAIT_S)

    # lat/lon -> pixel (x right, y down) in the exported image
    size = extent["size_px"]
    to_px = lambda lat, lon: (
        round((EARTH_RADIUS * math.radians(lon) - extent["xmin"]) / (extent["xmax"] - extent["xmin"]) * size),
        round((extent["ymax"] - EARTH_RADIUS * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))
              / (extent["ymax"] - extent["ymin"]) * size))
    osm = {"roads": [], "lines": [], "supports": [], "substations": []}
    for element in elements:
        tags = element.get("tags", {})
        kind = tags.get("power")
        if "highway" in tags:
            osm["roads"].append({"type": tags["highway"].replace("_link", ""), "name": tags.get("name", ""),
                                 "px": [to_px(pt["lat"], pt["lon"]) for pt in element.get("geometry", [])]})
        elif element["type"] == "node" and kind in ("pole", "tower"):
            osm["supports"].append({"type": kind, "px": to_px(element["lat"], element["lon"])})
        elif kind in ("line", "minor_line", "cable"):
            osm["lines"].append({"type": kind, "voltage": tags.get("voltage", "unknown"),
                                 "name": tags.get("name") or tags.get("operator", ""),
                                 "px": [to_px(pt["lat"], pt["lon"]) for pt in element.get("geometry", [])]})
        elif kind == "substation":
            center = element.get("center") or element.get("bounds") or element
            lat = center.get("lat", (center.get("minlat", 0) + center.get("maxlat", 0)) / 2)
            lon = center.get("lon", (center.get("minlon", 0) + center.get("maxlon", 0)) / 2)
            osm["substations"].append({"name": tags.get("name", ""), "voltage": tags.get("voltage", "unknown"),
                                       "px": to_px(lat, lon)})

    # Corridor polygon: overhead lines (not underground cables) buffered by half the corridor width each side.
    overhead = [LineString(line["px"]) for line in osm["lines"]
                if line["type"] in ("line", "minor_line") and len(line["px"]) > 1]
    if overhead:
        buffer_px = CORRIDOR_WIDTH_FT / 2 * 0.3048 / extent["m_per_px"]
        corridor = unary_union(overhead).buffer(buffer_px).intersection(box(0, 0, size, size))
        osm["corridor_px"] = mapping(corridor)
        # same polygon in longitude/latitude, for GIS (saved as corridor.geojson)
        to_lonlat_array = lambda xy: np.column_stack([  # pixel -> Web Mercator -> lon/lat, for all vertices
            np.degrees((extent["xmin"] + xy[:, 0] / size * (extent["xmax"] - extent["xmin"])) / EARTH_RADIUS),
            np.degrees(2 * np.arctan(np.exp((extent["ymax"] - xy[:, 1] / size * (extent["ymax"] - extent["ymin"]))
                                            / EARTH_RADIUS)) - np.pi / 2)])
        osm["corridor_lonlat"] = mapping(shapely.transform(corridor, to_lonlat_array))
        osm["corridor_acres"] = round(corridor.area * extent["m_per_px"] ** 2 / 4046.86, 1)
    print(f"   OSM: {len(osm['lines'])} power lines, {len(osm['supports'])} poles/towers, "
          f"{len(osm['substations'])} substations, {len(osm['roads'])} road segments, "
          f"corridor {osm.get('corridor_acres', 0)} acres")
    return osm


def analyze_imagery(image, source, lat, lon, area_km, osm):
    """4. Send the corridor (overview plus full-detail tiles) and the OSM data to Claude in one request.

    Outside the corridor is darkened and tiles without corridor are skipped. Returns the report as a dict,
    with every box converted to full-image pixel coordinates."""
    size = image.width
    m_per_px = area_km * 1000 / size
    corridor = shape(osm["corridor_px"]) if osm.get("corridor_px") else None
    if corridor is not None:  # darken everything outside the corridor
        mask = Image.new("L", image.size, 0)
        draw = ImageDraw.Draw(mask)
        for polygon in getattr(corridor, "geoms", [corridor]):
            draw.polygon(list(polygon.exterior.coords), fill=255)
            for hole in polygon.interiors:
                draw.polygon(list(hole.coords), fill=0)
        image = Image.composite(image, Image.eval(image, lambda v: int(v * 0.35)), mask)

    rows = math.ceil(size / TILE_PX)
    step = math.ceil(size / rows)  # equal tiles of at most TILE_PX
    tiles = [(x, y) for y in range(0, size, step) for x in range(0, size, step)]  # top-left corners
    pictures = [(f"Overview of the whole area (downscaled from {size} px):",
                 image.resize((min(size, TILE_PX),) * 2))]
    sent = 0
    for n, (x, y) in enumerate(tiles):
        if corridor is not None and not corridor.intersects(box(x, y, x + step, y + step)):
            continue  # no corridor in this tile
        pictures.append((f"Tile {n}: full detail, covers full-image pixels "
                         f"x {x}-{min(x + step, size)}, y {y}-{min(y + step, size)}",
                         image.crop((x, y, min(x + step, size), min(y + step, size)))))
        sent += 1
    content = []
    for label, picture in pictures:  # each picture as JPEG (keeps the request small)
        buffer = BytesIO()
        picture.save(buffer, format="JPEG", quality=90)
        content += [{"type": "text", "text": label},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.standard_b64encode(buffer.getvalue()).decode()}}]

    context = (f"Centre: {lat}, {lon}. North is up. Area: {area_km} km x {area_km} km. Full image {size} x {size} px, "
               f"{m_per_px:.2f} m ({m_per_px / 0.3048:.1f} ft) per pixel, so {CORRIDOR_WIDTH_FT // 2} ft = "
               f"{CORRIDOR_WIDTH_FT / 2 * 0.3048 / m_per_px:.0f} px. Source: {source['description']}.")
    if corridor is not None:
        context += (f"\nCorridor: OSM overhead power lines, {CORRIDOR_WIDTH_FT} ft total width, "
                    f"{osm['corridor_acres']} acres. Only tiles containing corridor are sent.")
    else:
        context += ("\nNo OpenStreetMap overhead power lines were found here. Find any visible power lines yourself "
                    f"and inspect a {CORRIDOR_WIDTH_FT} ft wide corridor centred on them. If none are visible, say so.")
    if osm:
        context += "\n\nOpenStreetMap power data, positions in FULL-image pixels:\n" + json.dumps(
            {"power_lines": osm["lines"], "poles_and_towers": osm["supports"], "substations": osm["substations"]})

    client = anthropic.Anthropic()  # uses ANTHROPIC_API_KEY
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=PROMPT,
        thinking={"type": "adaptive"},
        output_config={"effort": "high",
                       "format": {"type": "json_schema", "schema": REPORT_SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if the model declines, the API retries on a fallback model
        messages=[{"role": "user", "content": content + [{"type": "text", "text": context}]}],
    )
    if response.stop_reason != "end_turn":
        sys.exit(f"Claude stopped early: {response.stop_reason}")
    report = json.loads(next(block.text for block in response.content if block.type == "text"))
    for finding in report["deficiencies"] + report["vegetation"] + report["encroachments"]:  # tile pixel box -> full-image pixel box
        x, y = tiles[min(max(finding["tile"], 0), len(tiles) - 1)]
        finding["bbox_px"] = [v + (x if i % 2 == 0 else y) for i, v in enumerate(finding["bbox_px"][:4])]
    print(f"   {sent} of {len(tiles)} tiles + overview, {response.usage.input_tokens} input / "
          f"{response.usage.output_tokens} output tokens")
    return report


def generate_report(image, source, report, lat, lon, area_km, osm):
    """5. Save annotated images, HTML + PDF + Markdown report, JSON and corridor GeoJSON to output/<lat>_<lon>_<date-time>/."""
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output",
                          f"{lat}_{lon}_{datetime.now():%Y%m%d-%H%M%S}")  # unique folder per run
    os.makedirs(folder)
    image.save(os.path.join(folder, "scene.png"))
    with open(os.path.join(folder, "report.json"), "w") as f:
        json.dump({"imagery": source, "report": report, "openstreetmap": osm}, f, indent=2)
    if osm.get("corridor_lonlat"):
        with open(os.path.join(folder, "corridor.geojson"), "w") as f:
            json.dump({"type": "FeatureCollection", "features": [{
                "type": "Feature", "geometry": osm["corridor_lonlat"],
                "properties": {"width_ft": CORRIDOR_WIDTH_FT, "acres": osm["corridor_acres"]}}]}, f)

    # Two annotated images, each with a side panel: annotated.png = deficiencies + vegetation (vegetation chart),
    # annotated_encroachments.png = encroachments only (list of encroachments).
    risk_colors = {"low": "#ffd92f", "medium": "#fc8d62", "high": "#e31a1c", "critical": "#990000"}
    names = {"D": "deficiencies", "V": "vegetation sections", "E": "encroachments"}
    veg = report["vegetation"]
    for filename, groups in (("annotated.png", (("V", veg, "risk"), ("D", report["deficiencies"], "severity"))),
                             ("annotated_encroachments.png", (("E", report["encroachments"], "severity"),))):
        fig, (ax, chart) = plt.subplots(1, 2, figsize=(24, 14), gridspec_kw={"width_ratios": [2, 1]})
        ax.imshow(image)
        ax.axis("off")
        if osm.get("corridor_px"):  # corridor polygon, light cyan fill
            corridor = shape(osm["corridor_px"])
            for polygon in getattr(corridor, "geoms", [corridor]):
                ax.add_patch(patches.Polygon(list(polygon.exterior.coords), fc="cyan", alpha=0.12, ec="cyan", lw=1.5))
        for road in osm.get("roads", []):  # OSM roads in white
            if len(road["px"]) > 1:
                ax.plot(*zip(*road["px"]), color="white", lw=0.7, alpha=0.5)
        for line in osm.get("lines", []):  # OSM power lines in cyan, poles/towers as dots, substations as squares
            if len(line["px"]) > 1:
                ax.plot(*zip(*line["px"]), color="cyan", lw=1.5, ls=":" if line["type"] == "cable" else "-")
        for support in osm.get("supports", []):
            ax.plot(*support["px"], "o", color="cyan", ms=5 if support["type"] == "tower" else 3, mec="black", mew=0.5)
        for station in osm.get("substations", []):
            ax.plot(*station["px"], "s", color="magenta", ms=9, mec="black")
        for prefix, findings, level in groups:  # V1.., D1.. or E1.. boxes, coloured by risk
            for n, item in enumerate(findings, 1):
                x0, y0, x1, y1 = item["bbox_px"][:4]
                color = risk_colors[item[level]]
                ax.add_patch(patches.Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec=color,
                                               lw=2 if prefix == "V" else 3, ls="--" if item["is_inference"] else "-"))
                ax.text(x0, y0, f"{prefix}{n}", color="white", fontsize=9 if prefix == "V" else 11,
                        fontweight="bold", va="bottom", bbox={"fc": color, "ec": "none", "pad": 1.5})
        legend = [patches.Patch(fc="cyan", alpha=0.3, ec="cyan", label=f"{CORRIDOR_WIDTH_FT} ft corridor"),
                  plt.Line2D([], [], color="cyan", lw=1.5, label="OSM power line"),
                  plt.Line2D([], [], ls="", marker="o", color="cyan", mec="black", label="OSM pole / tower"),
                  plt.Line2D([], [], ls="", marker="s", color="magenta", mec="black", label="OSM substation"),
                  *[patches.Patch(fill=False, ec="black", lw=3 if p != "V" else 2, label=f"{p} = {names[p]} ({len(f)})")
                    for p, f, _ in groups],
                  patches.Patch(fill=False, ec="black", lw=2, ls="--", label="dashed = inferred"),
                  *[patches.Patch(color=c, label=f"{level} risk") for level, c in risk_colors.items()]]
        ax.legend(handles=legend, loc="upper center", bbox_to_anchor=(0.5, 0), ncol=6, fontsize=10)  # below the image
        size = image.width
        ax.set_xlim(0, size)
        ax.set_ylim(size, 0)
        bar_px = 500 / (area_km * 1000 / size)  # 500 m scale bar
        ax.plot([size * 0.03, size * 0.03 + bar_px], [size * 0.96] * 2, color="white", lw=4)
        ax.text(size * 0.03 + bar_px / 2, size * 0.945, "500 m", color="white", ha="center", fontweight="bold")
        ax.set_title(f"{report['title']}  ·  overall risk: {report['overall_risk'].upper()}  ·  "
                     f"imagery captured {source['capture_date']}\n"
                     + " · ".join(f"{len(f)} {names[p]} ({p})" for p, f, _ in groups) + " · box colour = risk")

        if filename == "annotated.png":  # side panel: vegetation cover chart
            if veg:
                chart.barh([f"V{n} {v['section'][:28]}" for n, v in enumerate(veg, 1)],
                           [v["cover_percent"] for v in veg], color=[risk_colors[v["risk"]] for v in veg])
                chart.invert_yaxis()
                chart.set_xlim(0, 100)
            else:
                chart.text(0.5, 0.5, "No vegetation sections reported", ha="center", transform=chart.transAxes)
            chart.set_xlabel("vegetation cover in corridor section (%)")
            chart.set_title("Vegetation encroachment by section")
        else:  # side panel: list of encroachments, coloured by severity
            chart.axis("off")
            chart.set_title("Encroachments in the corridor")
            for n, e in enumerate(report["encroachments"][:30], 1):
                chart.text(0, 1 - n * 0.032, f"E{n}  {e['type'].replace('_', ' ')} · "
                           f"{e['distance_to_conductor'].replace('_', ' ')} · {e['severity']}",
                           fontsize=11, transform=chart.transAxes,
                           bbox={"fc": risk_colors[e["severity"]], "ec": "none", "alpha": 0.35, "pad": 2})
            if not report["encroachments"]:
                chart.text(0.5, 0.5, "No encroachments reported", ha="center", transform=chart.transAxes)
        fig.tight_layout()
        fig.savefig(os.path.join(folder, filename), dpi=150)
    plt.close(fig)

    # Close-up of each encroachment: a full-resolution crop around its box, saved as closeups/E1.png, E2.png, ...
    os.makedirs(os.path.join(folder, "closeups"))
    closeups = []
    for n, e in enumerate(report["encroachments"], 1):
        x0, y0, x1, y1 = e["bbox_px"][:4]
        pad = max(40, x1 - x0, y1 - y0)  # show the surroundings too
        left, top = max(0, int(x0 - pad)), max(0, int(y0 - pad))
        crop = image.crop((left, top, min(image.width, int(x1 + pad)), min(image.height, int(y1 + pad)))).convert("RGB")
        scale = max(1, round(500 / max(crop.size)))  # enlarge small crops; nearest keeps the real pixels sharp
        crop = crop.resize((crop.width * scale, crop.height * scale), Image.NEAREST)
        draw = ImageDraw.Draw(crop)
        to_crop = lambda pt: ((pt[0] - left) * scale, (pt[1] - top) * scale)  # full-image px -> close-up px
        lw = max(2, crop.width // 250)
        legend = (("cyan", "OSM power line / pole"), ("#66ccff", "corridor edge"), ("white", "road"),
                  ("magenta", "substation"))
        font_size = max(16, crop.width // 35)
        while font_size > 8 and sum(draw.textlength(label, font=ImageFont.load_default(size=font_size))
                                    + font_size * 2.3 for _, label in legend) > crop.width:
            font_size -= 1  # shrink the legend until it fits the close-up width
        font = ImageFont.load_default(size=font_size)
        if osm.get("corridor_px"):  # OSM data on the close-up: corridor edge, roads, power lines, poles, substations
            corridor = shape(osm["corridor_px"])
            for polygon in getattr(corridor, "geoms", [corridor]):
                for ring in [polygon.exterior, *polygon.interiors]:
                    draw.line([to_crop(pt) for pt in ring.coords], fill="#66ccff", width=lw)
        for road in osm.get("roads", []):
            if len(road["px"]) > 1:
                draw.line([to_crop(pt) for pt in road["px"]], fill="white", width=lw)
        for line in osm.get("lines", []):
            if len(line["px"]) > 1:
                draw.line([to_crop(pt) for pt in line["px"]], fill="cyan", width=lw * 2)
        r = lw * 3
        for support in osm.get("supports", []):
            x, y = to_crop(support["px"])
            draw.ellipse([x - r, y - r, x + r, y + r], fill="cyan", outline="black")
        for station in osm.get("substations", []):
            x, y = to_crop(station["px"])
            draw.rectangle([x - r * 2, y - r * 2, x + r * 2, y + r * 2], fill="magenta", outline="black")
        box = [(x0 - left) * scale, (y0 - top) * scale, (x1 - left) * scale, (y1 - top) * scale]
        draw.rectangle(box, outline=risk_colors[e["severity"]], width=max(4, crop.width // 150))
        draw.text((box[0] + 4, box[1] + 2), f"E{n}", fill="white", stroke_width=2, stroke_fill="black",
                  font=ImageFont.load_default(size=max(22, crop.width // 25)))
        legend_h = font.size * 1.6  # legend strip along the bottom
        draw.rectangle([0, crop.height - legend_h, crop.width, crop.height], fill="black")
        x, y = 6, crop.height - legend_h / 2
        for color, label in legend:
            draw.rectangle([x, y - font.size / 3, x + font.size, y + font.size / 3], fill=color)
            draw.text((x + font.size * 1.3, y), label, fill="white", font=font, anchor="lm")
            x += font.size * 1.3 + draw.textlength(label, font=font) + font.size
        crop.save(os.path.join(folder, "closeups", f"E{n}.png"))
        closeups.append((f"closeups/E{n}.png", f"E{n} · {e['type'].replace('_', ' ')} · "
                         f"{e['distance_to_conductor'].replace('_', ' ')} · {e['severity']}"))

    # Shared text for both report formats
    tag = lambda item: f"{item['confidence']} confidence" + (", inference" if item["is_inference"] else "")
    nice = lambda text: text.replace("_", " ")
    deficiency_rows = [[f"D{n}", nice(d["type"]), d["severity"], d["description"], d["evidence"], tag(d)]
                       for n, d in enumerate(report["deficiencies"], 1)]
    vegetation_rows = [[f"V{n}", v["section"], v["vegetation_type"], f"{v['cover_percent']:.0f}%",
                        nice(v["closest_to_conductor"]), v["risk"], v["evidence"], tag(v)]
                       for n, v in enumerate(veg, 1)]
    encroachment_rows = [[f"E{n}", nice(e["type"]), nice(e["distance_to_conductor"]), e["severity"],
                          e["description"], e["evidence"], tag(e)] for n, e in enumerate(report["encroachments"], 1)]
    deficiency_head = ["#", "Type", "Severity", "Description", "Evidence", "Confidence"]
    encroachment_head = ["#", "Type", "Distance to conductor", "Severity", "Description", "Evidence", "Confidence"]
    vegetation_head = ["#", "Section", "Type", "Cover", "Closest to conductor", "Risk", "Evidence", "Confidence"]
    observations = [f"{o['statement']} ({tag(o)})" for o in report["observations"]]
    if osm:
        osm_items = [f"Power lines: {sum(l['type'] == 'line' for l in osm['lines'])} transmission, "
                     f"{sum(l['type'] == 'minor_line' for l in osm['lines'])} distribution, "
                     f"{sum(l['type'] == 'cable' for l in osm['lines'])} underground cable",
                     f"Voltages (V): {', '.join(sorted({l['voltage'] for l in osm['lines']})) or 'none'}",
                     f"Towers: {sum(s['type'] == 'tower' for s in osm['supports'])}, "
                     f"poles: {sum(s['type'] == 'pole' for s in osm['supports'])}",
                     "Substations: " + (", ".join(s["name"] or "unnamed" for s in osm["substations"]) or "none"),
                     f"Corridor ({CORRIDOR_WIDTH_FT} ft total width along overhead lines): "
                     + (f"{osm['corridor_acres']} acres, saved as corridor.geojson" if osm.get("corridor_px")
                        else "no overhead lines in OSM here")]
    else:
        osm_items = ["OpenStreetMap data was not available for this run."]
    header = (f"Imagery captured: {source['capture_date']}",
              f"Location: {lat}, {lon} · Area: {area_km} × {area_km} km · Model: {MODEL} · Report date: {date.today()}",
              f"Imagery: {source['name']} · tiles: "
              + ", ".join(f"{tile} ({day})" for tile, day in source["tile_dates"].items()),
              "AI-assisted screening from aerial imagery (about 0.6 m/pixel). It cannot see insulators, hardware or "
              "small defects, and tree heights are estimates. Findings marked inference need field verification.")

    md = [f"# {report['title']}", "", f"**{header[0]}**  ", *[f"{line}  " for line in header[1:]], "",
          f"**Overall risk: {report['overall_risk'].upper()}**", "", "## Summary", report["summary"], "",
          "![Annotated image](annotated.png)", ""]
    for title, head, rows in (("Pole and line deficiencies", deficiency_head, deficiency_rows),
                              ("Encroachments in the corridor", encroachment_head, encroachment_rows),
                              ("Vegetation in the corridor", vegetation_head, vegetation_rows)):
        md += [f"## {title}", ""]
        if head is encroachment_head:
            md += ["![Encroachments](annotated_encroachments.png)", ""]
        md += ([f"| {' | '.join(head)} |", "|" + "---|" * len(head)] + [f"| {' | '.join(r)} |" for r in rows]
               if rows else ["None found."])
        md.append("")
        if head is encroachment_head and closeups:
            md += ["### Encroachment close-ups", ""] + [f"![{caption}]({path})  \n{caption}\n" for path, caption in closeups]
    for title, items in (("Observations", observations), ("Recommended actions", report["recommended_actions"]),
                         ("Limitations", report["limitations"]), ("OpenStreetMap power data", osm_items)):
        md += [f"## {title}"] + [f"- {item}" for item in items] + [""]
    with open(os.path.join(folder, "report.md"), "w") as f:
        f.write("\n".join(md))

    # HTML report: one self-contained file (the image is embedded), opens in any browser.
    image_b64 = {}
    for name in ("annotated.png", "annotated_encroachments.png", *[path for path, _ in closeups]):
        with open(os.path.join(folder, name), "rb") as f:
            image_b64[name] = base64.b64encode(f.read()).decode()
    body = [f"<h1>{escape(report['title'])}</h1>", f'<p class="date">{escape(header[0])}</p>',
            *[f'<p class="meta">{escape(line)}</p>' for line in header[1:]],
            f'<p class="risk {report["overall_risk"]}">Overall risk: {report["overall_risk"].upper()}</p>',
            f"<h2>Summary</h2><p>{escape(report['summary'])}</p>",
            f'<img src="data:image/png;base64,{image_b64["annotated.png"]}" alt="Annotated image">']
    for title, head, rows in (("Pole and line deficiencies", deficiency_head, deficiency_rows),
                              ("Encroachments in the corridor", encroachment_head, encroachment_rows),
                              ("Vegetation in the corridor", vegetation_head, vegetation_rows)):
        body.append(f"<h2>{title}</h2>")
        if head is encroachment_head:
            body.append(f'<img src="data:image/png;base64,{image_b64["annotated_encroachments.png"]}" alt="Encroachments">')
        body.append("<table><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
                    + "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in rows)
                    + "</table>" if rows else "<p>None found.</p>")
        if head is encroachment_head and closeups:
            body.append("<h3>Encroachment close-ups</h3>" + "".join(
                f'<figure><img src="data:image/png;base64,{image_b64[path]}" alt="{escape(caption)}">'
                f"<figcaption>{escape(caption)}</figcaption></figure>" for path, caption in closeups))
    for title, items in (("Observations", observations), ("Recommended actions", report["recommended_actions"]),
                         ("Limitations", report["limitations"]), ("OpenStreetMap power data", osm_items)):
        body.append(f"<h2>{title}</h2><ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>")
    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{escape(report['title'])}</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; max-width: 1100px; margin: 2em auto;
         padding: 0 1em; line-height: 1.5; color: #222; }}
  h2 {{ border-bottom: 2px solid #2c7fb8; padding-bottom: .2em; margin-top: 1.6em; }}
  img {{ max-width: 100%; border: 1px solid #ddd; }}
  figure {{ display: inline-block; width: 31%; margin: 0 1% 1em 0; vertical-align: top; }}
  figcaption {{ font-size: .85em; color: #444; }}
  table {{ border-collapse: collapse; width: 100%; font-size: .9em; }}
  th, td {{ border: 1px solid #ddd; padding: 4px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f3f3f3; }}
  .meta {{ color: #555; margin: .2em 0; }}
  .date {{ font-size: 1.15em; font-weight: bold; margin: .2em 0; }}
  .risk {{ display: inline-block; padding: .3em .8em; border-radius: 4px; font-weight: bold; color: #fff; }}
  .low {{ background: #b8a000; }} .medium {{ background: #e66a2c; }} .high {{ background: #e31a1c; }}
  .critical {{ background: #990000; }}
</style></head><body>
{chr(10).join(body)}
</body></html>"""
    with open(os.path.join(folder, "report.html"), "w") as f:
        f.write(html)

    # PDF report: same content as the HTML. Uses the DejaVu font that ships with matplotlib (handles any text).
    fonts = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    pdf = FPDF(orientation="landscape", format="letter")
    pdf.add_font("DejaVu", "", os.path.join(fonts, "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", os.path.join(fonts, "DejaVuSans-Bold.ttf"))
    pdf.set_margins(12, 12)
    pdf.set_auto_page_break(True, margin=12)
    pdf.add_page()
    for text, style, size in ((report["title"], "B", 16), (header[0], "B", 11), *[(h, "", 9) for h in header[1:]]):
        pdf.set_font("DejaVu", style, size)
        pdf.multi_cell(0, size * 0.5, text, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("DejaVu", "B", 12)
    pdf.set_fill_color(risk_colors[report["overall_risk"]])
    pdf.set_text_color(255)
    pdf.cell(text=f" Overall risk: {report['overall_risk'].upper()} ", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0)
    pdf.set_fill_color(255)
    sections = [("Summary", "text", report["summary"]), ("Annotated image", "image", "annotated.png"),
                ("Pole and line deficiencies", deficiency_head, deficiency_rows),
                ("Encroachments map", "image", "annotated_encroachments.png"),
                ("Encroachments in the corridor", encroachment_head, encroachment_rows),
                *([("Encroachment close-ups", "closeups", closeups)] if closeups else []),
                ("Vegetation in the corridor", vegetation_head, vegetation_rows),
                ("Observations", "list", observations), ("Recommended actions", "list", report["recommended_actions"]),
                ("Limitations", "list", report["limitations"]), ("OpenStreetMap power data", "list", osm_items)]
    for title, kind, content in sections:
        if kind == "image" or pdf.will_page_break(60):
            pdf.add_page()  # each annotated image gets a page of its own; no headings alone at a page bottom
        pdf.set_font("DejaVu", "B", 13)
        pdf.cell(text=title, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("DejaVu", "", 9)
        if kind == "image":
            pdf.image(os.path.join(folder, content), w=pdf.epw)
        elif kind == "text":
            pdf.multi_cell(0, 5, content, new_x="LMARGIN", new_y="NEXT")
        elif kind == "closeups":  # three per row, caption under each
            w = (pdf.epw - 10) / 3
            for i, (path, caption) in enumerate(content):
                if i % 3 == 0:
                    if i:
                        pdf.set_y(y + w + 8)
                    if pdf.will_page_break(w + 8):
                        pdf.add_page()
                    y = pdf.get_y()
                x = pdf.l_margin + (i % 3) * (w + 5)
                pdf.image(os.path.join(folder, path), x=x, y=y, w=w, h=w, keep_aspect_ratio=True)
                pdf.set_xy(x, y + w + 1)
                pdf.cell(w, 5, caption)
            pdf.set_y(y + w + 8)
        elif kind == "list":
            for item in content:
                pdf.multi_cell(0, 5, f"•  {item}", new_x="LMARGIN", new_y="NEXT")
        elif content:  # table
            pdf.set_font("DejaVu", "", 8)
            widths = [4 if h == "#" else 30 if h in ("Description", "Evidence") else 12 for h in kind]
            with pdf.table(col_widths=widths, text_align="LEFT",
                           headings_style=FontFace(emphasis="BOLD", fill_color=(243, 243, 243))) as table:
                for row in [kind, *content]:
                    table.row(row)
        else:
            pdf.cell(text="None found.", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)
    pdf.output(os.path.join(folder, "report.pdf"))
    return folder


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("Usage: python geoai_report.py LAT LON [AREA_KM]")
    lat, lon = float(sys.argv[1]), float(sys.argv[2])
    area_km = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0

    print("1/5 Converting lat/lon to extent")
    extent = latlon_to_extent(lat, lon, area_km)
    print("2/5 Reading NAIP imagery")
    image, source = export_imagery(extent)
    print(f"3/5 Getting OpenStreetMap power data and building the {CORRIDOR_WIDTH_FT} ft corridor")
    osm = get_osm_data(extent)
    print(f"4/5 Inspecting the corridor with {MODEL}")
    report = analyze_imagery(image, source, lat, lon, area_km, osm)
    print("5/5 Generating report")
    folder = generate_report(image, source, report, lat, lon, area_km, osm)
    print(f"\n{report['title']} (overall risk: {report['overall_risk']})\n{report['summary']}\n\nSaved to {folder}")
