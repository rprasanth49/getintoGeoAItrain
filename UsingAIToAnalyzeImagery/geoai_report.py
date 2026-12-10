#!/usr/bin/env python3
"""Satellite imagery -> Claude GIS analyst report.

Pipeline (modelled on "How we built a geospatial AI that analyzes satellite
images and writes reports"):

  1. Place name or lat/lon -> coordinates (ArcGIS World Geocoder)
  2. Export an Esri World Imagery image of the area (ArcGIS REST export)
  3. Reverse-geocode the centre for an address
  4. Claude analyzes the image as a GIS analyst, returning a structured report in
     which every finding has visible evidence, a confidence level and an
     is_inference flag that marks guesses
  5. Annotated image, charts, and Markdown / HTML / JSON report on disk

Usage:
  python geoai_report.py "Port of Rotterdam, Netherlands"
  python geoai_report.py --lat 51.95 --lon 4.05 --area-km 3 --out output/rotterdam
"""
from __future__ import annotations

import argparse
import base64
import datetime
import html as _html
import io
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Literal

import anthropic
import matplotlib

matplotlib.use("Agg")  # write files, no GUI window needed
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import requests
from PIL import Image
from pydantic import BaseModel, Field

try:  # optional: load ANTHROPIC_API_KEY / ARCGIS_API_KEY from a .env file
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).with_name(".env"))
    load_dotenv()
except ImportError:
    pass

DEFAULT_MODEL = "claude-opus-5-5"
IMAGERY_URL = "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer"
IMAGERY_SOURCE = "Esri World Imagery (Maxar, Earthstar Geographics, and the GIS User Community)"
R = 6378137.0  # Web Mercator sphere radius (m)


# --------------------------------------------------------------------------- ArcGIS REST
def arcgis_key() -> str | None:
    return os.environ.get("ARCGIS_API_KEY") or None


def geocoder_url() -> str:
    host = "https://geocode-api.arcgis.com" if arcgis_key() else "https://geocode.arcgis.com"
    return f"{host}/arcgis/rest/services/World/GeocodeServer"


def arcgis_get(url: str, **params) -> dict:
    params.setdefault("f", "json")
    if arcgis_key():
        params["token"] = arcgis_key()
    r = requests.get(url, params=params, timeout=60)
    r.raise_for_status()
    data = r.json()
    if "error" in data:
        raise RuntimeError(f"ArcGIS error from {url}: {data['error']}")
    return data


def geocode(place: str) -> tuple[float, float, str]:
    c = arcgis_get(f"{geocoder_url()}/findAddressCandidates", SingleLine=place, maxLocations=1, outSR=4326)[
        "candidates"
    ]
    if not c:
        raise SystemExit(f"No geocoding result for {place!r}")
    return c[0]["location"]["y"], c[0]["location"]["x"], c[0]["address"]


def reverse_geocode(lat: float, lon: float) -> dict:
    try:
        return arcgis_get(f"{geocoder_url()}/reverseGeocode", location=f"{lon},{lat}", outSR=4326, langCode="EN").get(
            "address", {}
        )
    except Exception as e:  # address is nice-to-have
        print(f"  reverse geocode failed: {e}")
        return {}


def lonlat_to_merc(lon, lat):
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def merc_to_lonlat(x, y):
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def export_image(lat: float, lon: float, area_km: float, size_px: int) -> tuple[Image.Image, dict]:
    half = area_km * 1000 / 2 / math.cos(math.radians(lat))  # Web Mercator scale correction
    cx, cy = lonlat_to_merc(lon, lat)
    bbox = f"{cx - half},{cy - half},{cx + half},{cy + half}"
    res = arcgis_get(f"{IMAGERY_URL}/export", bbox=bbox, bboxSR=3857, imageSR=3857, size=f"{size_px},{size_px}",
                     format="png")
    r = requests.get(res["href"], timeout=60)
    r.raise_for_status()
    image = Image.open(io.BytesIO(r.content)).convert("RGB")
    e = res["extent"]
    xmin, ymin = merc_to_lonlat(e["xmin"], e["ymin"])
    xmax, ymax = merc_to_lonlat(e["xmax"], e["ymax"])
    clat, clon = (ymin + ymax) / 2, (xmin + xmax) / 2
    width_m = (e["xmax"] - e["xmin"]) * math.cos(math.radians(clat))
    meta = {
        "source": IMAGERY_SOURCE,
        "bbox_lonlat": (xmin, ymin, xmax, ymax),
        "center": (clat, clon),
        "area_km": round(width_m / 1000, 2),
        "ground_res_m": width_m / image.width,
    }
    return image, meta


# --------------------------------------------------------------------------- report schema
Confidence = Literal["high", "medium", "low"]


class LandCover(BaseModel):
    cover_class: Literal["built_up", "industrial", "roads_paved", "water", "cropland", "grassland",
                         "forest_trees", "bare_soil", "wetland", "sand_beach", "other"]
    approx_percent: float = Field(description="Visual estimate of share of the image, 0-100")
    evidence: str


class Feature(BaseModel):
    label: str = Field(description="Short name, e.g. 'container stacks', 'runway', 'centre-pivot field'")
    category: Literal["transport", "buildings", "industrial", "water", "vegetation", "agriculture",
                      "energy_utilities", "recreation", "construction", "other"]
    bbox_px: List[int] = Field(description="[x_min, y_min, x_max, y_max] in image pixels, origin top-left")
    confidence: Confidence
    evidence: str = Field(description="What in the pixels supports this: shape, texture, colour, shadow, context")
    is_inference: bool = Field(description="True when the label is a guess about function/use rather than directly visible")


class Observation(BaseModel):
    statement: str
    confidence: Confidence
    is_inference: bool


class GISReport(BaseModel):
    title: str
    executive_summary: str = Field(description="3-5 sentences for a non-specialist")
    scene_overview: str
    land_cover: List[LandCover]
    features: List[Feature]
    transport_and_infrastructure: List[Observation]
    settlement_and_land_use: List[Observation]
    environment_and_hydrology: List[Observation]
    notable_or_anomalous: List[Observation]
    image_quality_and_limitations: List[str]
    recommended_follow_up: List[str] = Field(description="Data or analysis that would confirm the inferences")


SYSTEM_PROMPT = """You are a senior GIS and remote-sensing analyst writing an imagery interpretation report.

Rules:
- Describe ONLY what is visible in the supplied image. Do not use outside knowledge of the named place to add
  facts you cannot see (names of companies, populations, history, dates). The place name is context only.
- For every claim, cite the visual evidence (shape, size, texture, colour, shadow, pattern, adjacency).
- Set is_inference=true whenever you state a function or use (e.g. "warehouse", "school") rather than a
  directly visible form (e.g. "large flat-roofed rectangular building"). Lower confidence accordingly.
- Use the ground resolution given to estimate real sizes; say when objects are too small to resolve.
- Bounding boxes are absolute pixel coordinates in this image, origin top-left, [x_min, y_min, x_max, y_max].
  Give 6-15 of the most informative features. Keep boxes tight.
- Land-cover percentages are visual estimates and should sum to roughly 100.
- Prefer "appears to", "consistent with" over certainty. If something cannot be determined, say so."""


def analyze(image: Image.Image, meta: dict, place_name: str, model: str) -> GISReport:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    b64 = base64.standard_b64encode(buf.getvalue()).decode()
    w, s, e, n = meta["bbox_lonlat"]
    context = (f"Location context (for orientation only): {place_name}\n"
               f"Centre: {meta['center'][0]:.5f}, {meta['center'][1]:.5f}. North is up.\n"
               f"Footprint: {meta['area_km']} km x {meta['area_km']} km; bounds W {w:.5f} S {s:.5f} E {e:.5f} N {n:.5f}.\n"
               f"Image: {image.width}x{image.height} px, ~{meta['ground_res_m']:.2f} m per pixel.\n"
               f"Source: {meta['source']}; capture date unknown.\n\n"
               "Write the GIS imagery interpretation report.")
    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY, or an `ant auth login` profile
    resp = client.beta.messages.parse(
        model=model,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={"effort": "high"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # retry on a fallback model if a policy classifier declines
        system=SYSTEM_PROMPT,
        output_format=GISReport,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
            {"type": "text", "text": context},
        ]}],
    )
    if resp.stop_reason == "refusal":
        raise SystemExit(f"Model declined: {resp.stop_details}")
    if resp.stop_reason == "max_tokens":
        raise SystemExit("Report was cut off; raise max_tokens")
    print(f"  model {resp.model}: {resp.usage.input_tokens} input / {resp.usage.output_tokens} output tokens")
    return resp.parsed_output


# --------------------------------------------------------------------------- figures
CAT_COLORS = {"transport": "#e6194B", "buildings": "#f58231", "industrial": "#911eb4", "water": "#4363d8",
              "vegetation": "#3cb44b", "agriculture": "#bfef45", "energy_utilities": "#ffe119",
              "recreation": "#42d4f4", "construction": "#f032e6", "other": "#ffffff"}
LC_COLORS = {"built_up": "#d9534f", "industrial": "#8e44ad", "roads_paved": "#7f8c8d", "water": "#3498db",
             "cropland": "#f1c40f", "grassland": "#a3d977", "forest_trees": "#1e8449", "bare_soil": "#c49a6c",
             "wetland": "#48c9b0", "sand_beach": "#f5deb3", "other": "#bdc3c7"}


def nice_scale(ground_res_m, img_w):
    target = img_w * ground_res_m / 4
    for v in [10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000]:
        if v >= target * 0.6:
            return v
    return 5000


def annotated_figure(image, meta, report, path):
    W, H = image.size
    res = meta["ground_res_m"]
    fig, ax = plt.subplots(figsize=(11, 11), dpi=110)
    ax.imshow(image)
    ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.set_xticks([]); ax.set_yticks([])
    step = 500 / res  # 500 m grid
    for i in range(1, int(W / step) + 1):
        ax.axvline(i * step, color="white", lw=0.4, alpha=0.35)
    for i in range(1, int(H / step) + 1):
        ax.axhline(i * step, color="white", lw=0.4, alpha=0.35)
    for n, f in enumerate(report.features, 1):
        x0, y0, x1, y1 = [max(0, min(v, W if k % 2 == 0 else H)) for k, v in enumerate(f.bbox_px[:4])]
        c = CAT_COLORS.get(f.category, "#ffffff")
        ax.add_patch(patches.Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec=c, lw=2.2,
                                       ls="--" if f.is_inference else "-"))
        ax.text(x0 + 3, y0 + 3, str(n), color="black", fontsize=9, fontweight="bold", va="top",
                bbox=dict(boxstyle="round,pad=0.15", fc=c, ec="none", alpha=0.9))
    sb_m = nice_scale(res, W); sb_px = sb_m / res
    ax.add_patch(patches.Rectangle((30, H - 55), sb_px, 10, fc="white", ec="black"))
    ax.add_patch(patches.Rectangle((30, H - 55), sb_px / 2, 10, fc="black", ec="black"))
    ax.text(30 + sb_px / 2, H - 62, f"{sb_m:g} m" if sb_m < 1000 else f"{sb_m / 1000:g} km",
            ha="center", color="white", fontsize=10, fontweight="bold", bbox=dict(fc="black", alpha=0.5, ec="none"))
    ax.annotate("N", xy=(W - 45, 40), xytext=(W - 45, 100), color="white", ha="center", fontsize=14,
                fontweight="bold", arrowprops=dict(arrowstyle="-|>", color="white", lw=2.5))
    used = sorted({f.category for f in report.features})
    handles = [patches.Patch(fc="none", ec=CAT_COLORS[c], lw=2, label=c.replace("_", " ")) for c in used]
    handles.append(patches.Patch(fc="none", ec="white", lw=2, ls="--", label="inferred use"))
    ax.legend(handles=handles, loc="upper left", fontsize=9, framealpha=0.75)
    ax.set_title(f"{report.title}\nCentre {meta['center'][0]:.4f}, {meta['center'][1]:.4f} · "
                 f"{meta['area_km']} km × {meta['area_km']} km · ~{res:.1f} m/px · grid 500 m", fontsize=11)
    ax.set_xlabel(f"Imagery: {meta['source']}. AI interpretation; verify before use.", fontsize=8, color="gray")
    fig.tight_layout(); fig.savefig(path, bbox_inches="tight"); plt.close(fig)


def summary_figure(report, path):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 4.5), dpi=110, gridspec_kw={"width_ratios": [1.4, 1]})
    lc = sorted(report.land_cover, key=lambda l: l.approx_percent)
    a1.barh([l.cover_class.replace("_", " ") for l in lc], [l.approx_percent for l in lc],
            color=[LC_COLORS.get(l.cover_class, "#bdc3c7") for l in lc])
    for i, l in enumerate(lc):
        a1.text(l.approx_percent + 0.8, i, f"{l.approx_percent:.0f}%", va="center", fontsize=9)
    a1.set_xlabel("% of image (visual estimate)"); a1.set_title("Land cover")
    a1.spines[["top", "right"]].set_visible(False)
    items = list(report.features)
    for sec in (report.transport_and_infrastructure, report.settlement_and_land_use,
                report.environment_and_hydrology, report.notable_or_anomalous):
        items += sec
    levels = ["high", "medium", "low"]
    direct = [sum(1 for i in items if i.confidence == lv and not i.is_inference) for lv in levels]
    infer = [sum(1 for i in items if i.confidence == lv and i.is_inference) for lv in levels]
    a2.bar(levels, direct, color="#2c7fb8", label="directly visible")
    a2.bar(levels, infer, bottom=direct, color="#fdae61", label="inference")
    a2.set_title("Findings by confidence"); a2.set_ylabel("count"); a2.legend(frameon=False)
    a2.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(path, bbox_inches="tight"); plt.close(fig)


# --------------------------------------------------------------------------- report files
def _tag(o):
    return f"*({o.confidence} confidence{', inference' if o.is_inference else ''})*"


def report_markdown(report, meta, place_name, model):
    w, s, e, n = meta["bbox_lonlat"]
    L = [f"# {report.title}", "",
         f"**Area of interest:** {place_name}  ",
         f"**Centre:** {meta['center'][0]:.5f}, {meta['center'][1]:.5f} · **Footprint:** {meta['area_km']} × "
         f"{meta['area_km']} km (W {w:.4f}, S {s:.4f}, E {e:.4f}, N {n:.4f})  ",
         f"**Imagery:** {meta['source']}, ~{meta['ground_res_m']:.2f} m/px, capture date unknown  ",
         f"**Prepared:** {datetime.date.today().isoformat()} · AI‑assisted interpretation ({model}); "
         "statements marked *inference* are not directly visible and need verification.", "",
         "## Executive summary", report.executive_summary, "",
         "## Scene overview", report.scene_overview, "",
         "![Annotated image](annotated.png)", "",
         "## Land cover (visual estimate)", "", "| Class | % | Evidence |", "|---|---:|---|"]
    for l in sorted(report.land_cover, key=lambda l: -l.approx_percent):
        L.append(f"| {l.cover_class.replace('_', ' ')} | {l.approx_percent:.0f} | {l.evidence} |")
    L += ["", "![Charts](summary_charts.png)", "",
          "## Identified features", "", "| # | Feature | Category | Confidence | Inference? | Evidence |",
          "|---:|---|---|---|---|---|"]
    for i, f in enumerate(report.features, 1):
        L.append(f"| {i} | {f.label} | {f.category.replace('_', ' ')} | {f.confidence} | "
                 f"{'yes' if f.is_inference else 'no'} | {f.evidence} |")
    for title, sec in [("Transport and infrastructure", report.transport_and_infrastructure),
                       ("Settlement and land use", report.settlement_and_land_use),
                       ("Environment and hydrology", report.environment_and_hydrology),
                       ("Notable or anomalous", report.notable_or_anomalous)]:
        L += ["", f"## {title}"] + ([f"- {o.statement} {_tag(o)}" for o in sec] or ["- None observed."])
    L += ["", "## Image quality and limitations"] + [f"- {x}" for x in report.image_quality_and_limitations]
    L += ["", "## Recommended follow‑up"] + [f"- {x}" for x in report.recommended_follow_up]
    return "\n".join(L) + "\n"


def md_to_html(md_text: str, out_dir: Path) -> str:
    """Minimal Markdown -> self-contained HTML (images embedded as base64)."""
    out, in_table, in_list = [], False, False

    def inline(t):
        t = _html.escape(t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        return re.sub(r"\*(.+?)\*", r"<i>\1</i>", t)

    for line in md_text.splitlines():
        if in_list and not line.startswith("- "):
            out.append("</ul>"); in_list = False
        if in_table and not line.startswith("|"):
            out.append("</table>"); in_table = False
        m = re.match(r"!\[(.*?)\]\((.*?)\)", line)
        if m:
            data = base64.b64encode((out_dir / m.group(2)).read_bytes()).decode()
            out.append(f'<img alt="{m.group(1)}" src="data:image/png;base64,{data}">')
        elif line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
        elif line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.startswith("- "):
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append(f"<li>{inline(line[2:])}</li>")
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if set("".join(cells)) <= set("-:"):
                continue
            tag = "th" if not in_table else "td"
            if not in_table:
                out.append("<table>"); in_table = True
            out.append("<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in cells) + "</tr>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    if in_list:
        out.append("</ul>")
    if in_table:
        out.append("</table>")
    css = ("body{font-family:-apple-system,system-ui,sans-serif;max-width:960px;margin:2em auto;padding:0 1em;"
           "line-height:1.5;color:#222}img{max-width:100%;border:1px solid #ddd;margin:1em 0}"
           "table{border-collapse:collapse;width:100%;font-size:.9em}th,td{border:1px solid #ddd;padding:4px 8px;"
           "text-align:left;vertical-align:top}th{background:#f3f3f3}"
           "h2{border-bottom:2px solid #2c7fb8;padding-bottom:.2em;margin-top:1.6em}")
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>GIS report</title><style>{css}</style>"
            f"</head><body>{''.join(out)}</body></html>")


# --------------------------------------------------------------------------- main
def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "report"


def main(argv=None):
    p = argparse.ArgumentParser(description="Satellite image -> Claude GIS analyst report")
    p.add_argument("location", nargs="?", help='Place name, e.g. "Port of Rotterdam, Netherlands"')
    p.add_argument("--lat", type=float); p.add_argument("--lon", type=float)
    p.add_argument("--area-km", type=float, default=2.0, help="Width of the square area (default 2 km)")
    p.add_argument("--size", type=int, default=1024, help="Image size in px (default 1024)")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--out", help="Output folder (default output/<place>-<date>)")
    p.add_argument("--open", action="store_true", help="Open the HTML report when done (macOS)")
    a = p.parse_args(argv)

    if a.lat is not None and a.lon is not None:
        lat, lon, label = a.lat, a.lon, a.location or f"{a.lat:.5f}, {a.lon:.5f}"
    elif a.location:
        print(f"1/5 Geocoding {a.location!r}")
        lat, lon, label = geocode(a.location)
    else:
        p.error("give a place name or --lat and --lon")

    out = Path(a.out or Path(__file__).parent / "output" / f"{slug(label)}-{datetime.date.today():%Y%m%d}")
    out.mkdir(parents=True, exist_ok=True)

    print(f"2/5 Exporting imagery around {lat:.5f}, {lon:.5f} ({a.area_km} km)")
    image, meta = export_image(lat, lon, a.area_km, a.size)
    image.save(out / "scene.png")

    print("3/5 Reverse geocoding")
    address = reverse_geocode(*meta["center"])
    place_name = address.get("LongLabel") or label
    meta["address"] = address

    print(f"4/5 Analyzing with {a.model}")
    report = analyze(image, meta, place_name, a.model)
    (out / "report.json").write_text(json.dumps({"meta": meta, "report": report.model_dump()}, indent=2))

    print("5/5 Writing figures and report")
    annotated_figure(image, meta, report, out / "annotated.png")
    summary_figure(report, out / "summary_charts.png")
    md_text = report_markdown(report, meta, place_name, a.model)
    (out / "report.md").write_text(md_text)
    (out / "report.html").write_text(md_to_html(md_text, out))

    print(f"\n{report.title}\n{report.executive_summary}\n\nSaved to {out}/")
    if a.open and sys.platform == "darwin":
        subprocess.run(["open", str(out / "report.html")], check=False)


if __name__ == "__main__":
    main()
