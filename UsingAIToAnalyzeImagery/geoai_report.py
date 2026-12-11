"""Satellite imagery -> Claude GIS analyst report.

Usage:
    python geoai_report.py 39.7392 -104.9903     # LAT LON (contiguous US only)
    python geoai_report.py 39.7392 -104.9903 3   # LAT LON AREA_KM (default 2)

Steps:
    1. latlon_to_extent  - turn LAT/LON into a square map extent
    2. export_imagery    - read NAIP aerial imagery (Microsoft Planetary Computer) for that extent
    3. get_osm_data      - OpenStreetMap roads, power lines, poles/towers and substations in the same area
    4. analyze_imagery   - Claude describes what is visible (OSM as a cross-check), as structured JSON
    5. generate_report   - annotated image + HTML and Markdown report + JSON, saved to output/
"""
import base64
import json
import math
import os
import sys
from datetime import date
from html import escape
from io import BytesIO

import anthropic
import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import requests
import numpy as np
import rasterio
from dotenv import load_dotenv
from PIL import Image
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT

load_dotenv()  # reads ANTHROPIC_API_KEY from .env

MODEL = "claude-opus-5-5"
GROUND_RES_M = 0.6  # NAIP native resolution, metres per pixel (full detail)
MAX_PX = 8000       # largest image side; very large areas are read slightly coarser than 0.6 m
TILE_PX = 1600      # Claude sees the image as tiles of at most 1600 x 1600 px (no downscaling)
STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"           # NAIP catalogue search
TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/naip"        # free read token
OVERPASS_URL = "https://overpass-api.de/api/interpreter"  # free OpenStreetMap query service
EARTH_RADIUS = 6378137.0  # metres, used by Web Mercator (EPSG:3857)

PROMPT = """You are a senior GIS and remote-sensing analyst. Write an imagery interpretation report.
Rules:
- Describe ONLY what is visible in the image. Do not add outside knowledge about the place.
- For every claim, give the visual evidence (shape, size, texture, colour, shadow, pattern).
- Set is_inference=true when you state a use or function (e.g. "warehouse") rather than a visible form
  (e.g. "large flat-roofed building"), and lower the confidence.
- You get an overview of the whole area plus full-detail tiles. Use the tiles for detail.
  For each feature give the tile number it is in and a bounding box in THAT tile's pixel coordinates
  [x_min, y_min, x_max, y_max], origin top-left of the tile. Give 6-25 features across the whole area.
- Land-cover percentages are visual estimates that sum to about 100.
- Describe the visible road network (main roads, junctions, surfaces) in observations.
- Pay special attention to electric power infrastructure: transmission towers, poles, line corridors
  (cleared strips, shadows of towers and wires), and substations. Report them in power_infrastructure.
- You may get OpenStreetMap (OSM) power data with pixel positions. Use it only as a cross-check: for each OSM
  line or tower group, say whether you can see it in the image, cannot resolve it (poles and wires are often
  too small), or see something OSM does not map. Never report something as visible only because OSM lists it."""

# The JSON shape Claude must return (enforced by the API's structured outputs).
FINDING = {"type": "object", "additionalProperties": False,
           "required": ["statement", "confidence", "is_inference"],
           "properties": {"statement": {"type": "string"},
                          "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                          "is_inference": {"type": "boolean"}}}
REPORT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "summary", "land_cover", "features", "observations", "power_infrastructure",
                 "limitations"],
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "land_cover": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["cover", "percent"],
            "properties": {"cover": {"type": "string"}, "percent": {"type": "number"}}}},
        "features": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["label", "tile", "bbox_px", "evidence", "confidence", "is_inference"],
            "properties": {"label": {"type": "string"},
                           "tile": {"type": "integer"},
                           "bbox_px": {"type": "array", "items": {"type": "integer"}},
                           "evidence": {"type": "string"},
                           "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                           "is_inference": {"type": "boolean"}}}},
        "observations": {"type": "array", "items": FINDING},
        "power_infrastructure": {"type": "array", "items": FINDING},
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
            "size_px": size_px}


def export_imagery(extent):
    """2. Read NAIP imagery for the extent from Microsoft Planetary Computer.

    Finds every NAIP tile from the newest year that overlaps the extent, then reads only the part of each
    tile inside the extent and mosaics them at full resolution (extent["size_px"] square).
    Returns (image, description of the source)."""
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
    source = (f"NAIP {newest_year} aerial imagery (USDA, via Microsoft Planetary Computer), captured "
              f"{', '.join(item['properties']['datetime'][:10] for item in items)}; "
              f"tiles {', '.join(item['id'] for item in items)}")
    print(f"   {source}")
    return Image.fromarray(np.moveaxis(pixels, 0, -1)), source


def get_osm_data(extent):
    """3. Get OpenStreetMap roads, power lines, poles, towers and substations inside the extent.

    Coordinates are converted to image pixels so they can be drawn on the image and checked by Claude."""
    to_lonlat = lambda x, y: (math.degrees(x / EARTH_RADIUS),
                              math.degrees(2 * math.atan(math.exp(y / EARTH_RADIUS)) - math.pi / 2))
    west, south = to_lonlat(extent["xmin"], extent["ymin"])
    east, north = to_lonlat(extent["xmax"], extent["ymax"])
    query = f"""[out:json][timeout:60][bbox:{south},{west},{north},{east}];
        (way[power~"^(line|minor_line|cable)$"]; node[power~"^(pole|tower)$"]; nwr[power=substation];
         way[highway~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|service)(_link)?$"];);
        out geom;"""
    try:
        response = requests.post(OVERPASS_URL, data={"data": query}, timeout=90,
                                 headers={"User-Agent": "geoai-report-script"})
        response.raise_for_status()
        elements = response.json()["elements"]
    except Exception as error:  # OSM is extra context; the report still works without it
        print(f"   OpenStreetMap unavailable ({error}), continuing without it")
        return {}

    # lat/lon -> pixel (x right, y down) in the exported image
    to_px = lambda lat, lon: (
        round((EARTH_RADIUS * math.radians(lon) - extent["xmin"]) / (extent["xmax"] - extent["xmin"]) * extent["size_px"]),
        round((extent["ymax"] - EARTH_RADIUS * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))
              / (extent["ymax"] - extent["ymin"]) * extent["size_px"]))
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
    print(f"   OSM: {len(osm['roads'])} road segments, {len(osm['lines'])} power lines, {len(osm['supports'])} poles/towers, "
          f"{len(osm['substations'])} substations")
    return osm


def analyze_imagery(image, source, lat, lon, area_km, osm):
    """4. Send an overview plus full-detail tiles (and the OSM data) to Claude in one request.

    Returns the report as a dict, with every feature box converted to full-image pixel coordinates."""
    size = image.width
    rows = math.ceil(size / TILE_PX)
    step = math.ceil(size / rows)  # equal tiles of at most TILE_PX
    tiles = [(x, y) for y in range(0, size, step) for x in range(0, size, step)]  # top-left corners

    pictures = [(f"Overview of the whole area (downscaled from {size} px):",
                 image.resize((min(size, TILE_PX),) * 2))]
    for n, (x, y) in enumerate(tiles):
        pictures.append((f"Tile {n}: full detail, covers full-image pixels "
                         f"x {x}-{min(x + step, size)}, y {y}-{min(y + step, size)}",
                         image.crop((x, y, min(x + step, size), min(y + step, size)))))
    content = []
    for label, picture in pictures:  # each picture as JPEG (keeps the request small)
        buffer = BytesIO()
        picture.save(buffer, format="JPEG", quality=90)
        content += [{"type": "text", "text": label},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.standard_b64encode(buffer.getvalue()).decode()}}]
    context = (f"Centre: {lat}, {lon}. North is up. Area: {area_km} km x {area_km} km. Full image "
               f"{size} x {size} px at about {area_km * 1000 / size:.2f} m per pixel, split into "
               f"{len(tiles)} tiles. Source: {source}.")
    if osm:
        road_types = {}
        for road in osm["roads"]:
            road_types[road["type"]] = road_types.get(road["type"], 0) + 1
        osm_for_claude = {"road_segments_by_type": road_types,
                          "named_roads": sorted({r["name"] for r in osm["roads"] if r["name"]})[:30],
                          "power_lines": osm["lines"], "poles_and_towers": osm["supports"],
                          "substations": osm["substations"]}
        context += ("\n\nOpenStreetMap data, positions in FULL-image pixels (cross-check only):\n"
                    + json.dumps(osm_for_claude))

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
    text = next(block.text for block in response.content if block.type == "text")
    report = json.loads(text)
    for feat in report["features"]:  # tile pixel box -> full-image pixel box
        x, y = tiles[min(max(feat["tile"], 0), len(tiles) - 1)]
        feat["bbox_px"] = [v + (x if i % 2 == 0 else y) for i, v in enumerate(feat["bbox_px"][:4])]
    print(f"   {len(tiles)} tiles + overview, {response.usage.input_tokens} input / "
          f"{response.usage.output_tokens} output tokens")
    return report


def generate_report(image, source, report, lat, lon, area_km, osm):
    """5. Save annotated image, HTML + Markdown report and JSON to output/<lat>_<lon>_<date>/."""
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output",
                          f"{lat}_{lon}_{date.today():%Y%m%d}")
    os.makedirs(folder, exist_ok=True)
    image.save(os.path.join(folder, "scene.png"))
    with open(os.path.join(folder, "report.json"), "w") as f:
        json.dump({"report": report, "openstreetmap": osm}, f, indent=2)

    # Annotated image (left) and land-cover chart (right).
    fig, (ax, chart) = plt.subplots(1, 2, figsize=(24, 14), gridspec_kw={"width_ratios": [2, 1]})
    ax.imshow(image)
    ax.axis("off")
    for n, feat in enumerate(report["features"], 1):
        x0, y0, x1, y1 = feat["bbox_px"][:4]
        style = "--" if feat["is_inference"] else "-"  # dashed = guess about use
        ax.add_patch(patches.Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec="yellow", lw=2, ls=style))
        ax.text(x0, y0, str(n), color="black", fontsize=9, fontweight="bold", va="bottom",
                bbox={"fc": "yellow", "ec": "none", "pad": 1})
    for road in osm.get("roads", []):  # OSM roads in white (thicker for main roads)
        if len(road["px"]) > 1:
            main = road["type"] in ("motorway", "trunk", "primary", "secondary")
            ax.plot(*zip(*road["px"]), color="white", lw=1.6 if main else 0.7, alpha=0.6)
    for line in osm.get("lines", []):  # OSM power lines in cyan, poles/towers as dots, substations as squares
        if len(line["px"]) > 1:
            ax.plot(*zip(*line["px"]), color="cyan", lw=1.5, alpha=0.8)
    for support in osm.get("supports", []):
        ax.plot(*support["px"], "o", color="cyan", ms=5 if support["type"] == "tower" else 3, mec="black", mew=0.5)
    for station in osm.get("substations", []):
        ax.plot(*station["px"], "s", color="magenta", ms=9, mec="black")
    size = image.width
    ax.set_xlim(0, size)
    ax.set_ylim(size, 0)
    bar_px = 500 / (area_km * 1000 / size)  # 500 m scale bar
    ax.plot([size * 0.03, size * 0.03 + bar_px], [size * 0.96] * 2, color="white", lw=4)
    ax.text(size * 0.03 + bar_px / 2, size * 0.945, "500 m", color="white", ha="center", fontweight="bold")
    ax.set_title(f"{report['title']}\n{lat}, {lon} · {area_km} km wide · dashed box = inferred use\n"
                 f"white = OSM roads · cyan = OSM power lines/poles · magenta = OSM substation")

    covers = sorted(report["land_cover"], key=lambda c: c["percent"])
    chart.barh([c["cover"] for c in covers], [c["percent"] for c in covers], color="#2c7fb8")
    chart.set_xlabel("% of image (visual estimate)")
    chart.set_title("Land cover")
    fig.tight_layout()
    fig.savefig(os.path.join(folder, "annotated.png"), dpi=150)
    plt.close(fig)

    lines = [f"# {report['title']}", "",
             f"**Location:** {lat}, {lon} · **Area:** {area_km} × {area_km} km · "
             f"**Model:** {MODEL} · **Date:** {date.today()}  ", f"**Imagery:** {source}", "",
             "Statements marked *inference* are interpretations, not directly visible. Verify before use.", "",
             "## Summary", report["summary"], "", "![Annotated image](annotated.png)", "",
             "## Features", "", "| # | Feature | Confidence | Inference | Evidence |", "|---|---|---|---|---|"]
    for n, feat in enumerate(report["features"], 1):
        lines.append(f"| {n} | {feat['label']} | {feat['confidence']} | "
                     f"{'yes' if feat['is_inference'] else 'no'} | {feat['evidence']} |")
    lines += ["", "## Observations"]
    for obs in report["observations"]:
        note = f"{obs['confidence']} confidence" + (", inference" if obs["is_inference"] else "")
        lines.append(f"- {obs['statement']} *({note})*")
    lines += ["", "## Limitations"] + [f"- {item}" for item in report["limitations"]]

    # Power infrastructure: Claude's findings, then the OpenStreetMap reference data
    lines += ["", "## Power infrastructure"]
    for item in report["power_infrastructure"]:
        note = f"{item['confidence']} confidence" + (", inference" if item["is_inference"] else "")
        lines.append(f"- {item['statement']} *({note})*")
    if osm:
        voltages = sorted({line["voltage"] for line in osm["lines"]})
        road_types = {}
        for road in osm["roads"]:
            road_types[road["type"]] = road_types.get(road["type"], 0) + 1
        osm_items = ["Road segments: " + (", ".join(f"{k} {v}" for k, v in sorted(road_types.items(), key=lambda kv: -kv[1])) or "none"),
                     "Named roads: " + (", ".join(sorted({r["name"] for r in osm["roads"] if r["name"]})[:30]) or "none"),
                     f"Power lines: {sum(l['type'] == 'line' for l in osm['lines'])} transmission, "
                     f"{sum(l['type'] == 'minor_line' for l in osm['lines'])} minor (distribution), "
                     f"{sum(l['type'] == 'cable' for l in osm['lines'])} cable",
                     f"Voltages (V): {', '.join(voltages) or 'none'}",
                     f"Towers: {sum(s['type'] == 'tower' for s in osm['supports'])}, "
                     f"poles: {sum(s['type'] == 'pole' for s in osm['supports'])}",
                     "Substations: " + (", ".join(st["name"] or "unnamed" for st in osm["substations"]) or "none")]
    else:
        osm_items = ["OpenStreetMap data was not available for this run."]
    lines += ["", "## OpenStreetMap roads and power data",
              "Reference data from OpenStreetMap contributors (drawn on the image: white roads, cyan power).", ""]
    lines += [f"- {item}" for item in osm_items]
    with open(os.path.join(folder, "report.md"), "w") as f:
        f.write("\n".join(lines) + "\n")

    # HTML report: one self-contained file (the image is embedded), opens in any browser.
    with open(os.path.join(folder, "annotated.png"), "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode()
    rows = "".join(
        f"<tr><td>{n}</td><td>{escape(feat['label'])}</td><td>{feat['confidence']}</td>"
        f"<td>{'yes' if feat['is_inference'] else 'no'}</td><td>{escape(feat['evidence'])}</td></tr>"
        for n, feat in enumerate(report["features"], 1))
    observations = "".join(
        f"<li>{escape(obs['statement'])} <i>({obs['confidence']} confidence"
        f"{', inference' if obs['is_inference'] else ''})</i></li>" for obs in report["observations"])
    limitations = "".join(f"<li>{escape(item)}</li>" for item in report["limitations"])
    power = "".join(
        f"<li>{escape(item['statement'])} <i>({item['confidence']} confidence"
        f"{', inference' if item['is_inference'] else ''})</i></li>" for item in report["power_infrastructure"])
    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{escape(report['title'])}</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; max-width: 1000px; margin: 2em auto;
         padding: 0 1em; line-height: 1.5; color: #222; }}
  h2 {{ border-bottom: 2px solid #2c7fb8; padding-bottom: .2em; margin-top: 1.6em; }}
  img {{ max-width: 100%; border: 1px solid #ddd; }}
  table {{ border-collapse: collapse; width: 100%; font-size: .9em; }}
  th, td {{ border: 1px solid #ddd; padding: 4px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f3f3f3; }}
  .meta {{ color: #555; }}
</style></head><body>
<h1>{escape(report['title'])}</h1>
<p class="meta"><b>Location:</b> {lat}, {lon} · <b>Area:</b> {area_km} × {area_km} km ·
  <b>Model:</b> {MODEL} · <b>Date:</b> {date.today()}<br><b>Imagery:</b> {escape(source)}</p>
<p class="meta">Statements marked <i>inference</i> are interpretations, not directly visible. Verify before use.</p>
<h2>Summary</h2><p>{escape(report['summary'])}</p>
<img src="data:image/png;base64,{image_b64}" alt="Annotated image">
<h2>Features</h2>
<table><tr><th>#</th><th>Feature</th><th>Confidence</th><th>Inference</th><th>Evidence</th></tr>{rows}</table>
<h2>Observations</h2><ul>{observations}</ul>
<h2>Limitations</h2><ul>{limitations}</ul>
<h2>Power infrastructure</h2><ul>{power}</ul>
<h2>OpenStreetMap roads and power data</h2>
<p class="meta">Reference data from © OpenStreetMap contributors (drawn on the image: white roads, cyan power).</p>
<ul>{"".join(f"<li>{escape(item)}</li>" for item in osm_items)}</ul>
</body></html>"""
    with open(os.path.join(folder, "report.html"), "w") as f:
        f.write(html)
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
    print("3/5 Getting OpenStreetMap roads, power lines and poles")
    osm = get_osm_data(extent)
    print(f"4/5 Analyzing with {MODEL}")
    report = analyze_imagery(image, source, lat, lon, area_km, osm)
    print("5/5 Generating report")
    folder = generate_report(image, source, report, lat, lon, area_km, osm)
    print(f"\n{report['title']}\n{report['summary']}\n\nSaved to {folder}")
