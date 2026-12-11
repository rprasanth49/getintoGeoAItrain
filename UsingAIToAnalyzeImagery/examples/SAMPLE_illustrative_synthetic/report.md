# Aerial corridor inspection – 138 kV and distribution lines, central 5 km x 5 km area (NAIP Aug 2024)

**Imagery captured: 2024-08-20 to 2024-08-28**  
Location: 33.91, -98.49 · Area: 5.0 × 5.0 km · Model: claude-opus-5-5 · Report date: 2026-12-11  
Imagery: NAIP 2024 aerial imagery (USDA, via Microsoft Planetary Computer) · tiles: tx_m_3309805_sw_14_060_20240828 (2024-08-28), tx_m_3309804_se_14_060_20240820 (2024-08-20)  
AI-assisted screening from aerial imagery (about 0.6 m/pixel). It cannot see insulators, hardware or small defects, and tree heights are estimates. Findings marked inference need field verification.  

**Overall risk: HIGH**

## Summary
Seven corridor tiles were reviewed. No leaning, fallen or burnt structures and no down conductors can be seen at 0.62 m/px. Lattice tower footprints in tiles 3, 4 and 23 match OSM positions. The main concern is vegetation. There is a dense tree stand in the east half of the north-south corridor in tile 18. Trees fill the corridor along the north-south line in tile 3, where thin conductor traces cross tree canopy. A tree row lines the pond bank next to the 138 kV line in tile 22. Shrub and tree strips run along the lines in tile 23. Encroachment is also present: an equipment/pipe storage yard sits beside a 138 kV tower (tile 4), a building and a salvage yard sit inside the corridor close to the line (tile 18), and buildings stand near the corridor edge (tiles 8 and 19). Urban street sections (tiles 8, 13 and 18) have street trees and houses inside the nominal 200 ft corridor, which is typical for distribution along streets.

![Annotated image](annotated.png)

## Pole and line deficiencies

| # | Type | Severity | Description | Evidence | Confidence |
|---|---|---|---|---|---|
| D1 | structure encroachment | medium | Storage of dark stacked material (pipe or equipment stacks) and vehicles inside the 138 kV corridor, close to the OSM tower at full-image (7550,1104), which is at tile (1150,1104). | Clusters of dark, regular, elongated objects on bare light-brown ground inside the bright corridor band. They form part of an adjacent industrial yard that extends into the right-of-way. | medium confidence |
| D2 | structure encroachment | low | Small structures or equipment on the south edge of the 138 kV corridor near the industrial yard. | Light rectangular objects with small shadows at the corridor edge, next to fenced yard material. | low confidence, inference |
| D3 | other | low | Active gravel/aggregate yard with trucks and stockpile activity occupying the corridor at the east end of tile 4. Vehicle movement under the conductors creates a clearance and contact risk. | Bright bare graded ground, haul tracks and several vehicles (small white and dark rectangles) inside the corridor band. | medium confidence |
| D4 | structure encroachment | medium | Light-roofed building plus trucks/trailers sitting immediately east of the north-south line, roughly 0-50 ft from the OSM line position (tile x approx 1175-1183). | Bright rectangular roof with a cast shadow, and parked trailers just south of it, all inside the bright corridor next to the line alignment. | medium confidence |
| D5 | structure encroachment | low | Salvage or storage yard with scattered debris and vehicles inside the corridor immediately north of the main east-west road. | Irregular cluttered dark and light objects on bare ground across the full corridor width. | medium confidence |
| D6 | structure encroachment | low | Industrial building whose east part (with a blue-edged roof) lies inside the west half of the corridor. | Grey rectangular roof extending from the darkened area into the bright corridor band. | medium confidence |
| D7 | structure encroachment | low | Buildings on the north side of the east-west 138 kV corridor, about 20-70 ft from the line position (tile y approx 1430). | Light roofed structures with shadows inside the bright corridor band north of the road. | medium confidence |
| D8 | structure encroachment | low | Residential houses and a large commercial building lie inside the nominal 200 ft corridor along the street-side line. This is typical for an urban distribution route and is listed for awareness. | House roofs on both sides of the street within the bright band. A large grey roof at about (1130-1230,1340-1395) overlaps the west edge. | high confidence |
| D9 | osm mismatch | low | OSM has no line segment between full-image y 1814 and 2265 (tile 8 y approx 214-665). The street alignment continues through this gap, so the line probably continues but is unmapped. | The corridor highlight stops and restarts along the same street. Poles and wires cannot be resolved to confirm continuity. | low confidence, inference |

## Vegetation in the corridor

| # | Section | Type | Cover | Closest to conductor | Risk | Evidence | Confidence |
|---|---|---|---|---|---|---|---|
| V1 | NW-SE 138 kV line, west of the line junction (tile 3) | mixed | 30% | 15 to 50ft | medium | Rows of rounded green tree and shrub crowns along both corridor edges, with a cleared tan dirt track down the centre. | medium confidence |
| V2 | North-south line, north segment (tile 3) | trees | 45% | within 15ft | high | Continuous tree crowns line both sides of a narrow cleared strip. The canopy edge is very close to the thin line traces along the centre. | medium confidence, inference |
| V3 | North-south line south of the junction, dense tree band (tile 3) | trees | 60% | within 15ft | high | Dense dark-green canopy fills most of the corridor width. Thin linear conductor traces run diagonally through or alongside the canopy. Overhang cannot be confirmed at this resolution. | medium confidence, inference |
| V4 | North-south line, south of the dirt-road clearing (tile 3) | mixed | 25% | within 15ft | medium | Scattered individual tree crowns with NW-cast shadows on dry grass, some adjacent to the faint conductor traces near x approx 1275-1285. | medium confidence |
| V5 | NW-SE 138 kV river crossing (tile 4) | trees | 50% | within 15ft | medium | Riparian tree crowns along the brown river channel inside the corridor at the west tile edge. | low confidence, inference |
| V6 | NW-SE 138 kV across the open river-bend meadow (tile 4) | mixed | 10% | 15 to 50ft | low | Isolated small tree and shrub crowns with short shadows on dry grass. Most of the corridor is open grassland. | medium confidence |
| V7 | Street-side line, residential (tile 8) | trees | 20% | within 15ft | medium | Street and yard tree crowns on both sides of the road. Several crowns, e.g. around (1215-1260,1065-1140), reach the street edge near the line alignment. | medium confidence, inference |
| V8 | Street-side line, residential/commercial (tile 13) | trees | 20% | within 15ft | medium | Tree crowns with dark NW shadows along both kerbs, e.g. west side at (1210-1250,180-400) and east side at (1280-1300,430-560). | medium confidence, inference |
| V9 | South-west bend, rail and river crossing, east stub (tile 13) | mixed | 20% | within 15ft | medium | Diagonal row of tree crowns along the line at (1230-1280,1170-1270). Shrubs and trees appear in the east stub at (1440-1530,1400-1440). | medium confidence |
| V10 | North-south line, dense tree stand north of residential blocks (tile 18) | trees | 70% | within 15ft | high | A continuous dark-green canopy occupies the east half of the corridor, directly beside the light dirt track and line alignment at x approx 1170-1180. Canopy shadows indicate mature trees. | medium confidence, inference |
| V11 | East-west line by pond and wetland (tile 18) | mixed | 50% | 15 to 50ft | medium | Brushy green and brown vegetation and small trees surround a dark pond inside the corridor. | medium confidence |
| V12 | East-west 138 kV, west end, north edge tree row (tile 19) | trees | 25% | 15 to 50ft | low | Row of tree crowns along the northern corridor edge. The centre is open dry grass. | medium confidence |
| V13 | 138 kV line along pond bank (tile 22) | trees | 50% | within 15ft | high | A continuous line of tree crowns along the pond's east bank runs parallel to and immediately west of the line position (x approx 1567-1572). | medium confidence, inference |
| V14 | 138 kV east-west corridor, northern band (tile 23) | mixed | 45% | within 15ft | medium | Dense green shrubs and small trees across most of the corridor width. | medium confidence |
| V15 | 138 kV east-west corridor, southern band (tile 23) | mixed | 30% | 15 to 50ft | medium | Patches of tree and shrub crowns along the north part of the band, with open grass between. | medium confidence |
| V16 | 138 kV north-south corridor along the flood channel (tile 23) | mixed | 35% | within 15ft | medium | A strip of green shrubs and small trees east of the tan dirt access track that follows the line alignment (x approx 1170). | medium confidence |

## Observations
- Lattice tower footprints and pale squares are visible at OSM tower positions, e.g. tile 4 (540,792), tile 3 (1155,285), and tile 23 top-left at about (20,115). Their shadows look normal, with no sign of leaning or collapse. (medium confidence)
- No down or broken conductors, missing spans or burnt structures are visible in any tile. (medium confidence)
- Dirt access tracks run along most rural corridor sections (tiles 3, 4 and 23) and appear passable. A bare reddish soil patch at tile 3 (1340,800)-(1430,870) appears to be a road junction or clearing, not erosion. (medium confidence, inference)
- Substation yards appear intact at tile 17 (1370,1410)-(1600,1600), with gravel and equipment. (medium confidence)
- Corridors cross major highways (tile 22), rail lines (tile 13) and a concrete- or riprap-lined flood channel (tiles 13 and 23). No washout is visible at the structures. (medium confidence)
- The imagery is late August, with dry grass throughout. Tree canopy is in full leaf. (high confidence)

## Recommended actions
- Schedule a ground or LiDAR clearance check, followed by trimming or removal, for the dense tree stand beside the north-south line in tile 18 (y 90-445).
- Patrol the tile 3 north-south corridor (y 0-830), where trees fill the corridor and conductor traces cross canopy, and clear as required.
- Check clearance of the pond-bank tree row next to the 138 kV line in tile 22, and of the riparian trees at the tile 4 river crossing.
- Contact the owner of the storage/industrial yard in tile 4 about material and vehicles inside the right-of-way near the tower. Confirm tower base access and the clearance of any tall equipment.
- Verify the building next to the line in tile 18 (1175-1225,1145-1225) against clearance and easement requirements, and review the salvage yard in the corridor.
- Do routine street-tree trimming cycles along the urban distribution sections (tiles 8, 13 and 18).
- Update OSM for the unmapped line gap in tile 8 after field confirmation.

## Limitations
- At 0.62 m/px, insulators, crossarms, hardware, wood-pole condition and small conductor damage cannot be assessed.
- Conductor positions are taken from OSM and faint linear traces. Actual tree-to-conductor distances and tree heights are estimates from crown position and shadows only.
- The 200 ft corridor is a nominal buffer around OSM lines. In urban street sections it includes houses and trees that may be outside the actual easement.
- Only the bright corridor areas were analysed. Hazard trees just outside the corridor that could fall into the line were not assessed.
- The imagery is a single-date snapshot from August 2024, and conditions may have changed since then.

## OpenStreetMap power data
- Power lines: 10 transmission, 0 distribution, 0 underground cable
- Voltages (V): 138000, unknown
- Towers: 36, poles: 0
- Substations: unnamed, unnamed
- Corridor (200 ft total width along overhead lines): 172.7 acres, saved as corridor.geojson
