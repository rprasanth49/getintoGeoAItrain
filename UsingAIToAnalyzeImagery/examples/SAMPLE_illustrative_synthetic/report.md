> **ILLUSTRATIVE SAMPLE: this report was generated from a synthetic image and hand-written example findings to show the output format. It is not a real inspection and the location, line and operator are fictional.**

# ILLUSTRATIVE SAMPLE: distribution line corridor inspection

**Imagery captured: n/a (synthetic sample)**  
Location: 39.0, -105.0 · Area: 1.0 × 1.0 km · Model: claude-opus-5-5 · Report date: 2026-12-11  
Imagery: SYNTHETIC illustrative image (not NAIP) · tiles: synthetic (n/a)  
AI-assisted screening from aerial imagery (about 0.6 m/pixel). It cannot see insulators, hardware or small defects, and tree heights are estimates. Findings marked inference need field verification.  

**Overall risk: HIGH**

## Summary
ILLUSTRATIVE SAMPLE built from a synthetic image and example findings to show the report format; it is not a real inspection. The 12.47 kV distribution line runs NW to SE across farmland. Its right-of-way is generally clear, but where it crosses the central woodlot tree crowns reach the conductor path, and a small building and shrub regrowth sit inside the 200 ft corridor further south-east.

![Annotated image](annotated.png)

## Pole and line deficiencies

| # | Type | Severity | Description | Evidence | Confidence |
|---|---|---|---|---|---|
| D1 | structure encroachment | medium | Small building with a driveway inside the corridor, about 40 ft from the line centreline. | Light rectangular roof with a cast shadow to the east, connected to the road by a track. | high confidence |
| D2 | osm mismatch | low | OSM pole positions match the visible pole shadows; no missing spans seen. | Small dark dots with short shadows at regular ~90 m spacing along the line. | medium confidence, inference |

## Vegetation in the corridor

| # | Section | Type | Cover | Closest to conductor | Risk | Evidence | Confidence |
|---|---|---|---|---|---|---|---|
| V1 | Woodlot crossing (poles 5-6) | trees | 70% | overhanging or touching | critical | Continuous tree crowns with shadows run straight across the corridor; no cleared gap is visible under the conductor. | high confidence |
| V2 | Woodlot edge north-west | trees | 35% | 15 to 50ft | medium | Woodlot edge lies 5-15 m from the centreline along this span. | medium confidence |
| V3 | Regrowth south-east (poles 9-10) | shrubs | 25% | within 15ft | medium | Scattered small crowns with short shadows along the line, consistent with shrub regrowth. | medium confidence, inference |
| V4 | Open farmland (poles 1-4, 11-13) | grass | 90% | 50 to 100ft | low | Uniform field texture, no tall vegetation near the line. | high confidence |

## Observations
- Outside the woodlot the corridor crosses open fields with no tall vegetation near the conductor. (medium confidence)
- Pole shadows are short and evenly oriented, so no pole appears to lean noticeably. (low confidence, inference)
- County Road 12 crosses the corridor near the south-east, giving vehicle access to poles 9-11. (high confidence)

## Recommended actions
- Schedule priority tree trimming at the woodlot crossing (V1) before the next storm season.
- Field-verify clearance and ownership of the building inside the corridor (D1).
- Add the south-east regrowth (V3) to the next routine mowing cycle.

## Limitations
- SAMPLE ONLY: synthetic image and hand-written example findings, shown to illustrate the report layout.
- In a real run, 0.6 m NAIP imagery cannot show insulators, crossarm cracks or hardware; tree heights are estimates from shadows.

## OpenStreetMap power data
- Power lines: 0 transmission, 1 distribution, 0 underground cable
- Voltages (V): 12470
- Towers: 0, poles: 13
- Substations: none
- Corridor (200 ft total width along overhead lines): 19.0 acres, saved as corridor.geojson
