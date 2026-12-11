# Satellite imagery → GIS analyst report (Claude)

`geoai_report.py` takes a latitude and longitude, reads **NAIP** aerial imagery of the area from [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/dataset/naip), has Claude analyze it as a GIS analyst, and writes a report. The approach follows *[How we built a geospatial AI that analyzes satellite images and writes reports](https://medium.com/geospatial-intelligence/how-we-built-a-geospatial-ai-that-analyzes-satellite-images-and-writes-reports-9485ba217124)*.

The script has five functions, run in order:

| # | Function | What it does |
|---|---|---|
| 1 | `latlon_to_extent(lat, lon, area_km)` | Turns LAT/LON into a square map extent (Web Mercator) of `area_km` × `area_km`, and picks the image size for full NAIP detail (0.6 m per pixel, so 2 km = 3333 px; capped at `MAX_PX` = 8000 px) |
| 2 | `export_imagery(extent)` | Searches the Planetary Computer NAIP catalogue for the extent, and uses **every tile from the newest year** that overlaps it. It reads the part of each tile inside the extent and mosaics them at full resolution. Returns the image and its source (year, capture dates, tile IDs). |
| 3 | `get_osm_data(extent)` | Gets OpenStreetMap **roads, power lines, poles/towers and substations** for the same area (free Overpass API), with positions converted to image pixels. If OSM is unreachable the run continues without it. |
| 4 | `analyze_imagery(image, source, lat, lon, area_km, osm)` | Cuts the full-detail image into tiles of at most 1600 px (`TILE_PX`; 2 km = 9 tiles) and sends a downscaled overview, the tiles and the OSM data to Claude in **one request**, so it writes one combined report. Claude places each feature box in a tile; the code converts it to full-image pixels. Claude returns JSON: title, summary, land cover, features with pixel boxes, and observations and a power-infrastructure check (which OSM lines/towers it can actually see). Each finding has a confidence level and an `is_inference` flag that marks guesses. OSM is used only as a cross-check, never as proof something is visible. |
| 5 | `generate_report(image, source, report, lat, lon, area_km, osm)` | Saves the annotated image, `report.html`, `report.md` and `report.json` |

The prompt (`PROMPT`) and the JSON shape Claude must follow (`REPORT_SCHEMA`) are defined at the top of the file.

## Setup (Mac, VS Code, Python 3.12)

```bash
cd getintoGeoAItrain/UsingAIToAnalyzeImagery
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then paste your key after ANTHROPIC_API_KEY=
```

In VS Code, select the `.venv` interpreter (Cmd+Shift+P → *Python: Select Interpreter*).

Get your API key at https://platform.claude.com. API access is separate from a claude.ai subscription. `.env` is git-ignored, so the key never goes to GitHub. NAIP and OpenStreetMap need no key.

## Coverage

NAIP covers only the **contiguous United States**. It is aerial photography at 0.6 to 1 m resolution, refreshed every 2 to 3 years per state. For a location outside the US the script stops with a clear message.

## Run

```bash
python geoai_report.py 39.7392 -104.9903        # LAT LON (Denver, 2 km × 2 km area)
python geoai_report.py 39.7392 -104.9903 3      # LAT LON AREA_KM
```

Results go to `output/<lat>_<lon>_<date>/` (git-ignored):

- `report.html`: the full report with the image built in. Open it in any browser (`open output/*/report.html`).
- `report.md`: the same report in Markdown. In VS Code, press Cmd+Shift+V to preview it.
- `annotated.png`: the image with Claude's numbered feature boxes (dashed = inferred use), OSM overlays (white roads, cyan power lines and poles/towers, magenta substations), a 500 m scale bar, and a land-cover chart.
- `report.json`: Claude's structured output plus the OSM data.
- `scene.png`: the raw NAIP image.

## Cost and run time

Claude Opus 5.5 is priced per token, and image tokens grow with the pixel count. A 2 km area (9 tiles plus the overview, about 18,000 image tokens) costs roughly 20 to 40 cents and takes about 1 to 3 minutes. A 5 km area (8000 px, about 25 tiles) uses about 85,000 image tokens, so roughly 50 cents to $1. The script prints the token counts after each run.
