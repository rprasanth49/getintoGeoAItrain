# Power line corridor inspection from aerial imagery (Claude)

`geoai_report.py` takes a latitude and longitude, reads **NAIP** aerial imagery of the area from [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/dataset/naip), finds the power lines in OpenStreetMap, builds a **60 ft wide corridor** along them, and has Claude inspect the corridor for **pole and line deficiencies**, **vegetation**, and **other encroachments** (buildings, sheds, fences, pools, vehicles, equipment, debris, new construction). It writes an HTML report with an annotated image. The idea started from *[How we built a geospatial AI that analyzes satellite images and writes reports](https://medium.com/geospatial-intelligence/how-we-built-a-geospatial-ai-that-analyzes-satellite-images-and-writes-reports-9485ba217124)*.

The script has five functions, run in order:

| # | Function | What it does |
|---|---|---|
| 1 | `latlon_to_extent(lat, lon, area_km)` | Turns LAT/LON into a square map extent of `area_km` × `area_km`, at full NAIP detail (0.6 m per pixel, so 2 km = 3333 px; capped at `MAX_PX` = 8000 px) |
| 2 | `export_imagery(extent)` | Searches the Planetary Computer NAIP catalogue, takes every tile from the newest year that overlaps the extent, reads only the part inside the extent and mosaics it. Returns the image and its source (year, capture dates, tile IDs). |
| 3 | `get_osm_data(extent)` | Gets OpenStreetMap power lines, poles/towers, substations and roads (free Overpass API). Buffers the overhead lines into the **corridor polygon** (`CORRIDOR_WIDTH_FT` = 60 ft total, 30 ft each side of the line). |
| 4 | `analyze_imagery(image, source, lat, lon, area_km, osm)` | Darkens everything outside the corridor, cuts the image into tiles of at most 1600 px, and sends Claude an overview plus only the tiles that contain corridor, in one request. Claude returns deficiencies and vegetation sections, each with a risk level, confidence, evidence and an `is_inference` flag. If OSM has no lines here, Claude looks for visible lines itself. |
| 5 | `generate_report(image, source, report, lat, lon, area_km, osm)` | Saves the annotated images, `report.html`, `report.pdf`, `report.md`, `report.json` and `corridor.geojson` |

The inspection prompt (`PROMPT`) and the JSON shape Claude must follow (`REPORT_SCHEMA`) are at the top of the file. To change the corridor width, edit `CORRIDOR_WIDTH_FT`.

### What Claude looks for

- **Deficiencies:** leaning or fallen poles/towers (from shadows), damaged structures, sagging or down conductors, erosion or access problems, and places where the image doesn't match OSM.
- **Vegetation:** for each corridor section, the vegetation type, cover %, how close it gets to the conductors (overhanging, within 10 ft, 10 to 20 ft, 20 to 30 ft), and a risk level from low to critical.
- **Encroachments:** non-vegetation objects in the corridor, such as buildings, sheds, fences and walls, pools, vehicles and trailers, heavy equipment, stored material or debris, new construction or earthworks, tanks and signs. Each gets its distance to the conductors (directly under, within 10 ft, 10 to 20 ft, 20 to 30 ft) and a severity. They are marked E1, E2, … on the image and get their own table in the report.

**Limits:** at 0.6 m per pixel the imagery can't show insulators, crossarm cracks, hardware or small conductor damage, and tree heights are only estimates from shadows. The prompt tells Claude not to invent these. Treat the output as a screening tool to decide where to send crews, not as a field inspection.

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

NAIP covers only the **contiguous United States**. It is aerial photography at 0.6 to 1 m resolution, refreshed every 2 to 3 years per state. For a location outside the US the script stops with a clear message. Pick a location on or near a power line; OSM power data is good for transmission lines and patchy for distribution lines.

## Run

```bash
python geoai_report.py 39.7392 -104.9903        # LAT LON (2 km × 2 km area)
python geoai_report.py 39.7392 -104.9903 3      # LAT LON AREA_KM
```

Each run gets its own folder, `output/<lat>_<lon>_<YYYYmmdd-HHMMSS>/` (git-ignored), so runs never overwrite each other:

- `report.html`: the full report with the image built in. The imagery capture date (per tile, and the range if tiles differ) is shown at the top. Open it in any browser (`open output/*/report.html`).
- `annotated.png`: the image with the corridor (cyan), OSM lines and poles, deficiency boxes (D1, D2, …) and vegetation boxes (V1, V2, …) coloured by risk, a legend with the counts, plus a vegetation-cover chart.
- `annotated_encroachments.png`: the same map with only the encroachment boxes (E1, E2, …) coloured by severity, plus a list of the encroachments. Shown next to the encroachments table in every report.
- `closeups/E1.png`, `E2.png`, …: a full-resolution close-up of each encroachment with its box and the OSM power lines, poles, substations, roads and corridor edge drawn (with a legend), shown under the encroachments table in every report.
- `corridor.geojson`: the 60 ft corridor polygon in longitude/latitude, ready for QGIS or ArcGIS.
- `report.pdf`: the same report as a PDF (landscape Letter), for printing or emailing.
- `report.md`: the same report in Markdown (Cmd+Shift+V in VS Code to preview).
- `report.json`: Claude's structured output plus the OSM data.
- `scene.png`: the raw NAIP image.

## Example report

[`examples/SAMPLE_illustrative_synthetic/`](examples/SAMPLE_illustrative_synthetic/) shows what a run produces ([report.md](examples/SAMPLE_illustrative_synthetic/report.md), [annotated.png](examples/SAMPLE_illustrative_synthetic/annotated.png); download `report.html` to view it in a browser). **It is an illustrative sample only**: it was made from a synthetic image and hand-written example findings to show the layout, not from real NAIP imagery or a real Claude analysis, and the location, line and operator are fictional. Replace it with a real run from your Mac when you have one.

## Cost and run time

Only tiles that contain corridor are sent to Claude, so cost depends on how much line is in the area. A 2 km area costs roughly 20 to 40 cents and takes 1 to 3 minutes on Claude Opus 5.5. The script prints the token counts after each run.
