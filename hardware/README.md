# hardware/

| Folder | What | Notes |
|---|---|---|
| `mechanical/manufacture/` | Print-ready STL of the Duet bar v3: `left.stl`, `right.stl`, `lid.stl` | Printed by JLC3DP in MJF PA12-HP nylon, black |
| `mechanical/cad/` | STEP model of the WS2812B strip | `Casio_PX-S1100_detailed.step`, which the simulation meshes were built from, is over GitHub's 100 MB limit and is git-ignored |
| `mechanical/measurements/` | Measured piano dimensions | Feeds `software/tools/gen_map.py` |
| `electrical/` | Wiring diagram (PNG + SVG) | Level shifter, 1000 µF bulk cap, 330 Ω series resistor, 3-point power injection |
| `bom.csv` | Parts list with prices, vendors and links | Sponsored parts are marked |

**Editable CAD of the case is not here yet** — only the meshes. The six LED rail segments that
carry the strip along the piano are also still to be added.

The reasoning behind the parts is in [docs/hardware.md](../docs/hardware.md) and
[docs/decisions.md](../docs/decisions.md).
