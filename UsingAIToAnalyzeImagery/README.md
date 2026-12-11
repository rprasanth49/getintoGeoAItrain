# Satellite imagery → GIS analyst report (Claude)

`geoai_report.py` takes a latitude and longitude, downloads an Esri World Imagery satellite image of the area, has Claude analyze it as a GIS analyst, and writes a report. The approach follows *[How we built a geospatial AI that analyzes satellite images and writes reports](https://medium.com/geospatial-intelligence/how-we-built-a-geospatial-ai-that-analyzes-satellite-images-and-writes-reports-9485ba217124)*.

The script has five functions, run in order:

| # | Function | What it does |
|---|---|---|
| 1 | `latlon_to_extent(lat, lon, area_km)` | Turns LAT/LON into a square map extent (Web Mercator) of `area_km` × `area_km` |
| 2 | `export_imagery(extent)` | Downloads the satellite image for that extent (1024 × 1024 px) |
| 3 | `get_osm_data(extent)` | Gets OpenStreetMap **roads, power lines, poles/towers and substations** for the same area (free Overpass API), with positions converted to image pixels. If OSM is unreachable the run continues without it. |
| 4 | `analyze_imagery(image, lat, lon, area_km, osm)` | Sends the image and the OSM data to Claude. Claude returns JSON: title, summary, land cover, features with pixel boxes, and observations and a power-infrastructure check (which OSM lines/towers it can actually see). Each finding has a confidence level and an `is_inference` flag that marks guesses. OSM is used only as a cross-check, never as proof something is visible. |
| 5 | `generate_report(image, report, lat, lon, area_km, osm)` | Saves the annotated image, `report.html`, `report.md` and `report.json` |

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

Get your API key at https://platform.claude.com. API access is separate from a claude.ai subscription. `.env` is git-ignored, so the key never goes to GitHub. `ARCGIS_API_KEY` is optional.

## Run

```bash
python geoai_report.py 51.95 4.05        # LAT LON (2 km × 2 km area)
python geoai_report.py 51.95 4.05 3      # LAT LON AREA_KM
```

Results go to `output/<lat>_<lon>_<date>/` (git-ignored):

- `report.html`: the full report with the image built in. Open it in any browser (`open output/*/report.html`).
- `report.md`: the same report in Markdown. In VS Code, press Cmd+Shift+V to preview it.
- `annotated.png`: the image with Claude's numbered feature boxes (dashed = inferred use), OSM overlays (white roads, cyan power lines and poles/towers, magenta substations), a 500 m scale bar, and a land-cover chart.
- `report.json`: Claude's structured output plus the OSM data.
- `scene.png`: the raw satellite image.

A run costs roughly 10 to 30 cents on Claude Opus 5.5.
