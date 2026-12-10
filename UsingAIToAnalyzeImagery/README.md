# Satellite imagery → GIS analyst report (Claude)

`geoai_report.py` takes a place name or coordinates, exports an Esri World Imagery image of the area, and has Claude analyze it the way a GIS analyst would. It then writes a report with visual analysis. The approach follows *[How we built a geospatial AI that analyzes satellite images and writes reports](https://medium.com/geospatial-intelligence/how-we-built-a-geospatial-ai-that-analyzes-satellite-images-and-writes-reports-9485ba217124)*.

Each finding comes with the visible evidence behind it, a confidence level (high/medium/low), and an **inference** flag for anything that is a guess about use rather than something directly seen.

## Setup on a Mac (one time)

```bash
# 1. Get the code
git clone https://github.com/rprasanth49/getintoGeoAItrain.git
cd getintoGeoAItrain/UsingAIToAnalyzeImagery

# 2. Python 3.11+ (skip if `python3 --version` already shows 3.11 or later)
brew install python@3.12

# 3. Virtual environment + packages
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Claude credentials

You need a Claude API (Console) account. This is separate from a claude.ai subscription. Choose one option:

- **Sign in with your browser (easiest):** install the Anthropic CLI (`ant`) and run `ant auth login`. The script picks up the sign-in automatically.
- **API key:** create one at https://platform.claude.com, then `cp .env.example .env` and paste it after `ANTHROPIC_API_KEY=`.

`.env` is git-ignored, so your key never ends up on GitHub.

`ARCGIS_API_KEY` is optional. Imagery export and geocoding work anonymously for light use.

## Run

```bash
source .venv/bin/activate            # each new terminal
python geoai_report.py "Port of Rotterdam, Netherlands" --open
python geoai_report.py --lat 51.95 --lon 4.05 --area-km 3
python geoai_report.py --help
```

Output goes to `output/<place>-<date>/` (git-ignored):

| File | What it is |
|---|---|
| `report.html` | Full report with images embedded; open it in a browser (`--open` does this for you) |
| `report.md` | Same report in Markdown |
| `annotated.png` | Image with numbered feature boxes by category (dashed = inferred), scale bar, north arrow, 500 m grid |
| `summary_charts.png` | Land-cover estimate and findings-by-confidence charts |
| `report.json` | Structured data (metadata + every finding) |
| `scene.png` | The raw satellite image |

## Options

| Flag | Default | Meaning |
|---|---|---|
| `--area-km` | 2 | Width of the square area in km. Larger areas show less detail per pixel. |
| `--size` | 1024 | Image size in pixels |
| `--model` | `claude-opus-5-5` | Claude model |
| `--out` | `output/<place>-<date>` | Output folder |
| `--open` | off | Open the HTML report when finished |

## Cost

One run sends one image (about 1,400 image tokens at 1024 px) and gets back a few thousand tokens. With thinking at high effort, expect roughly 10 to 30 cents per run on Claude Opus 5.5. The console prints token counts for each run.

## Notebook

`UsingAIToAnalyzeImagery_Claude.ipynb` runs the same pipeline step by step. To use it locally, run `pip install jupyter && jupyter notebook`.
