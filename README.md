# QCT Watershed Delineation

<p align="center">
  <img src="https://raw.githubusercontent.com/QCivilTools/QCivilTools-Watershed-delineation/main/qct_watershed/qct_watershed_icon_128.png" width="96" alt="QCT Watershed Delineation icon"/>
</p>

<p align="center">
  <b>Part of the <a href="https://github.com/QCivilTools">QCivilTools</a> QGIS plugin suite</b><br/>
  Automated two-phase watershed delineation with WhiteboxTools, TauDEM or GRASS GIS — no command line required.
</p>

---

## Overview

**QCT Watershed Delineation** is a QGIS plugin that automates the full watershed delineation workflow from a raw DEM through to subbasin polygons and flow path analysis. It runs your chosen engine behind the scenes so you work entirely within the QGIS interface.

The workflow is split into two phases so you can inspect intermediate results before committing to a full delineation.

> 📦 **Latest release: 1.3.0** ([download ZIP](https://github.com/QCivilTools/QCivilTools-Watershed-delineation/raw/main/QCT-Watershed-Delineation-1_3_0.zip)). Version 1.3.1 in this repository is a test version — see [Changelog](#changelog).

> ✅ All output files share the **same CRS as the input DEM** — no manual reprojection needed.
> ✅ Works in **any CRS** (metres, feet, US survey feet, geographic). Areas and lengths are measured through the CRS and match the QGIS Identify tool — see [Coordinate reference systems](#coordinate-reference-systems).

---

## Processing Engines

Select the engine with the **WBT | TauDEM | GRASS** buttons in the plugin.

| Engine | Status | Notes |
|---|---|---|
| **WhiteboxTools (WBT)** | ✅ Recommended | Fastest, full output |
| **TauDEM** | ✅ Recommended | Full output. Needs TauDEM and MS-MPI (`mpiexec`); set the TauDEM folder and the `mpiexec` path in the plugin |
| **GRASS GIS** | ⚠️ Limited | Set the GRASS folder in the plugin. Stream vectorisation can show gaps on diagonal reaches, and the longest flow path may not be the true longest on flat terrain. Use WBT or TauDEM for production work |

Output file names keep the `WBT_` prefix whichever engine is used.

---

## QGIS Version Compatibility

| QGIS Version | Status |
|---|---|
| 3.16 LTR | ✅ Supported (minimum) |
| 3.22, 3.28, 3.34 LTR | ✅ Supported |
| 3.36, 3.40, 3.44 | ✅ Supported |
| **4.x (Qt6)** | ✅ Supported from v1.1.0 |
| Windows / Linux / macOS | ✅ Supported |
| QGIS 2.x | ❌ Not supported |

---

## Installing WhiteboxTools

WhiteboxTools (WBT) is a separate free binary that must be installed before running the plugin with the WBT engine. TauDEM and GRASS users can skip this section.

### Option A — Bundled ZIP (recommended)

Download WBT pre-built from this repository — no extra setup required:

📦 **[Download WhiteboxTools.zip](https://github.com/QCivilTools/QCivilTools-Watershed-delineation/blob/main/WhiteboxTools.zip)**

1. Download and extract `WhiteboxTools.zip` to a folder (e.g. `C:\WBT\` on Windows or `~/WBT/` on Linux/macOS).
2. In the plugin, click **Browse Folder…** and select that folder. The plugin will find the executable automatically.

### Option B — Official release

Download from the official repository: [github.com/jblindsay/whitebox-tools/releases](https://github.com/jblindsay/whitebox-tools/releases)

1. Download the archive for your OS and extract it to a folder.
2. In the plugin, click **Browse Folder…** and select the extracted folder.

### Option C — QGIS Processing provider

1. In QGIS: **Plugins → Manage and Install Plugins** → search for **"WhiteboxTools for Processing"**.
2. Install and configure the provider — the plugin will detect the WBT path automatically.

### Setting the WBT path

Click **Browse Folder…** and select the folder containing the WhiteboxTools binary. The plugin will automatically find `whitebox_tools.exe` (Windows) or `whitebox_tools` (Linux/macOS) inside.

Leave the field blank to auto-detect from:
- System `PATH`
- `C:\WBT\`
- `C:\whitebox_tools\`
- `C:\WhiteboxTools_win_amd64\WBT\`
- `~/WBT/` (Linux/macOS)
- QGIS Processing provider setting

---

## Plugin Installation

### From ZIP (manual)
1. Download the latest released ZIP: **[QCT-Watershed-Delineation-1_3_0.zip](https://github.com/QCivilTools/QCivilTools-Watershed-delineation/raw/main/QCT-Watershed-Delineation-1_3_0.zip)**.
2. In QGIS: **Plugins → Manage and Install Plugins → Install from ZIP**.
3. Browse to the downloaded ZIP and click **Install Plugin**.
4. The plugin appears under **QCivilTools → Watershed Delineation** in the menu bar.

### From QGIS Plugin Repository
Search for **QCT Watershed Delineation** in **Plugins → Manage and Install Plugins**.

---

## Quick Start

1. Load a DEM raster into your QGIS project (any CRS, e.g. NZTM2000 EPSG:2193). The DEM can also be picked from a file, including a `.zip` (extracted automatically).
2. Open **QCivilTools → Watershed Delineation**.
3. **Phase 1 tab**: Select your DEM and engine, configure the stream threshold, choose whether to *Create All-DEM subbasins* (on by default), and click **▶ Run Phase 1**. The output directory is optional: if left blank, a temporary folder is created automatically.
4. Tick the outputs you want, then click **🗺 Load Phase 1 Layers**. Inspect the stream network (and the All-DEM subbasins) before continuing.
5. **Phase 2 tab**: Click **📍 Pick Outlets on Map** and click directly on the stream network in the QGIS canvas.
   - **Yes — Save & Finish**: saves the point and stops picking.
   - **Add — Save & Continue**: saves the point and lets you pick another.
   - **No — Discard & Continue**: discards the click and lets you try again.
6. Click **▶ Run Phase 2**. Subbasin polygons and flow paths are written to disk.
7. Tick the outputs you want, then click **🗺 Load Phase 2 Layers**.

> **Note:** Closing the plugin will ask whether to delete the temporary files; if you agree, the loaded layers are removed from the project first. Re-running either phase automatically unloads layers from that phase before the new run starts.

---

## Features

### Phase 1 — DEM Preprocessing, Stream Network & All-DEM Subbasins

| Step | Operation |
|------|-----------|
| 1 | Fill depressions |
| 2 | D8 flow direction |
| 3 | Flow accumulation |
| 4 | Extract stream network (threshold-based) |
| 5 | Vectorise stream network to polylines |
| 6 | All-DEM subbasins shapefile — area, longest flow path and slopes for every subbasin (option, on by default) |

No layers are loaded automatically after Phase 1. Tick the outputs you want and click **🗺 Load Phase 1 Layers**.

### Phase 2 — Watershed & Subbasin Analysis

| Step | Operation |
|------|-----------|
| 6 | Snap pour points to nearest stream |
| 7 | Delineate watershed polygon |
| 8 | Vectorise watershed boundary |
| 9 | Unnest basins (multi-outlet support) |
| 10 | Longest flow path per subbasin |
| 11 | Subbasins masked to watershed (reuses the Phase 1 subbasins when available) |
| 12 | Subbasin info shapefile (area, longest flow path, slope) |

Phase 2 always needs at least one outlet. Subbasins for the whole DEM without an outlet come from Phase 1.

### Outlet Point Picking

Outlet points can be added in two ways:

- **Click on Map** — click **📍 Pick Outlets on Map** to enter pick mode. Each click on the canvas opens a confirmation dialog with three options: save and finish, save and pick another, or discard and try again. Click **✅ Done Picking** at any time to finish.
- **Existing layer** — select any point layer from the map or browse to a `.shp` file.

### Layer Management

- **One load button per phase**: **🗺 Load Phase 1 Layers** and **🗺 Load Phase 2 Layers** each load only that phase's ticked outputs.
- **No duplicate layers**: if a file is already shown in the map — loaded by the plugin or by you — it is refreshed instead of being added again.
- **Re-running a phase** automatically unloads layers from the previous run of that phase before starting.
- **Closing the plugin** asks whether to delete the temporary files (loaded layers are removed first).
- All output defaults are unchecked — you choose exactly what gets loaded.

---

## Output Layers

All outputs share the CRS of the input DEM.

| Layer | Format | Description |
|-------|--------|-------------|
| Filled DEM | Raster | Depression-filled DEM |
| Flow Direction | Raster | D8 direction grid |
| Flow Accumulation | Raster | Upstream cell count |
| Streams (raster) | Raster | Binary stream mask |
| Streams (vector) | Polyline | Stream network |
| Watershed | Polygon | Delineated watershed boundary |
| Subbasins | Polygon | Individual subbasins masked to watershed |
| Subbasin Info ★ | Polygon | Subbasins with area, flow path and slope attributes |
| Longest Flow Path | Polyline | Longest hydraulic flow path (`BASIN`, `UP_ELEV`, `DN_ELEV`, `LENGTH` in m, `AVG_SLOPE` in %) |
| All-DEM Subbasins ★ | Polygon | Every subbasin across the full DEM with area, flow path and slope attributes (Phase 1 option) |

### Subbasin and watershed attributes

The watershed boundary uses the prefix `WS_AR_*` for area and the same `LFP_*` fields as below.

| Field | Description |
|-------|-------------|
| `SB_ID` | Subbasin ID |
| `AREA_M2` / `AREA_HA` | Area in m² and hectares |
| `LFP_LEN` | Longest flow path length (m) |
| `LFP_UP` / `LFP_DN` | Elevation at the upstream end / at the outlet end of the flow path |
| `LFP_SLP` | Average slope (%) |
| `SLP_EA` | Equal-area slope %: the straight line through the outlet with the same area under it as the long-section, S = 2A / L² |

A value of `-9999` means nothing could be derived (for example, a subbasin too small to hold a flow path).

---

## Coordinate reference systems

Measurements never assume that map units are metres. They are derived from the data CRS:

- **Area and length** are ellipsoidal, using the QGIS distance/area engine (the same one the Identify tool uses), so attribute values agree with Identify.
- If that engine is unavailable, GDAL/OSR is used with the CRS linear unit (metre, foot, US survey foot, …). For geographic CRS a local equal-area / equidistant projection is used.
- **Cell size** is converted to metres per axis, including the latitude effect for geographic CRS. It drives flow-path tracing, outlet search distances and the minimum-area-to-threshold conversion.
- WhiteboxTools writes flow-path `LENGTH` and `AVG_SLOPE` in raw map units; the plugin rewrites them in metres and percent.

> **Vertical units:** elevations are read in the DEM's own vertical unit and assumed to be metres. If the DEM stores elevations in feet, `LFP_UP`, `LFP_DN` and the slopes need converting.

---

## About tab

The last tab, **About**, introduces the QCivilTools suite and lists every QCivilTools tool with the version you have and the newest one available.

- **Install / Update / Update all:** you are always asked first. The tool is downloaded over HTTPS from its QCivilTools page on GitHub, checked, and swapped in. The copy it replaces is kept in the `qct_plugin_backups` folder next to your QGIS plugins folder, and is put back if the new version fails to start.
- **Include test versions:** also shows newer versions that are still being checked (marked "(test)"). Your choice is remembered for all QCivilTools tools.
- Updating this tool or the Plugin Manager takes effect after restarting QGIS. The tab never installs Python packages.

## Requirements

| Dependency | Version |
|------------|---------|
| QGIS | ≥ 3.16 |
| Python | ≥ 3.9 |
| WhiteboxTools | ≥ 2.3 (WBT engine) |
| TauDEM + MS-MPI | Optional (TauDEM engine) |
| GRASS GIS | Optional (GRASS engine) |
| GDAL/OGR | Bundled with QGIS |

---

## Changelog

**1.3.1** (test version)
- **WhiteboxTools – watershed boundaries:** now built with GDAL. WhiteboxTools stored a basin part that touches the rest only at a corner as a "hole" outside the polygon, giving a wrong area (negative in 1.0.0). Each outlet's watershed is now one valid, possibly multi-part, polygon with the correct area.
- **CRS files:** output shapefiles without a `.prj` (WhiteboxTools never writes one for the stream vector) get the DEM's CRS, so QGIS and other programs know where they are.
- **Field width:** the longest flow path `LENGTH` and `AVG_SLOPE` fields are widened before values in metres and percent are written, so GDAL no longer warns that values do not fit.
- **New icon:** the standard QCivilTools logo with **WSD**.
- **About tab:** see, install and update all QCivilTools tools from inside this plugin (details below).

**1.3.0**
- Release that includes all changes in 1.2.1 to 1.2.3 below.

**1.2.3** (test version)
- **GRASS – no more freeze/crash on dense networks:** with a small stream threshold (e.g. 100 cells) GRASS printed hundreds of thousands of messages, each sent to the Log tab, which froze and then crashed QGIS. GRASS messages are now limited to the first few dozen (repeats collapsed, progress counters dropped, with a count of the rest), and **Cancel** now stops a running GRASS tool.
- **GRASS – one GRASS run in Phase 1:** `r.stream.extract` is no longer used; the stream vector is traced from the GRASS stream raster along the drainage directions (100% of stream cells), so GRASS only runs `r.watershed`.
- The Log window keeps the last 3,000 lines.

**1.2.2** (test version)
- **All-DEM subbasins in Phase 1:** a new Phase 1 option, *Create All-DEM subbasins* (on by default), builds `WBT_AllDEM_Subbasins.shp` for the whole DEM straight after the streams, so you can see subbasins before choosing outlets. Phase 2 reuses these subbasins instead of rebuilding them. Untick it for a faster streams-only run.
- **Phase 2:** the *No outlet* mode is removed — Phase 2 is always outlet-based.
- **Loading layers:** buttons are now *Load Phase 1 Layers* and *Load Phase 2 Layers*. A file already shown in the map (loaded by the plugin or by you) is refreshed instead of being added again.

**1.2.1** (test version)
- **TauDEM – longest flow path:** now computed from D8 flow distance, the same method as WBT and GRASS — the farthest cell from the outlet, traced down to it — for each watershed (nested outlets included) and every subbasin. Previously it searched for a stream cell near the outlet and followed the highest-accumulation neighbour, which gave paths that were too short.
- **TauDEM – IDs:** watershed and subbasin numbers that start at 0 (TauDEM `gagewatershed` / `streamnet`) are renumbered from 1 so no basin is lost.
- The dialog and help now read the version from `metadata.txt`.

**1.2.0**
- **Window:** opens maximised with a two-column layout, so every control is visible at once (down to 1280×720) with no scroll bars. Larger buttons, and a show/hide toggle for the help panel.
- **Help:** the Phase 1 help explains how to install WhiteboxTools, TauDEM (with MS-MPI) and GRASS GIS, and jumps to the right section when you pick an engine.
- **Speed:** Phase 2 is much faster on large DEMs. Stream-based subbasins are vectorised (seconds instead of minutes) and the per-subbasin longest flow path works on each basin's own extent (about 30× faster).
- **Progress:** the Phase 2 progress bar now updates live, including the final subbasin steps.
- **GRASS – streams:** the Phase 1 stream vector is validated against the stream raster. If `r.stream.extract` returns nothing or only part of the network, the plugin traces the streams itself (GRASS drainage directions, then flow accumulation). The correct line layer is taken from the GRASS GeoPackage. *(From 1.2.3 the trace is always used.)*
- **GRASS – longest flow path:** computed from D8 flow distance (the farthest cell from the outlet, traced down to it) for each watershed and every subbasin. Previously it could start from a tributary near the outlet and follow the main stem, giving paths that were too short.
- **GRASS – fixes:** crashes for streams and subbasins reaching the DEM edge are fixed.
- **All engines – flow-path attributes:** `LFP_UP`, `LFP_DN`, `LFP_SLP` and `SLP_EA` come from the full DEM long-section along the path. `SLP_EA` is now a true equal-area slope, S = 2A / L² (previously a percentile-based approximation). `LFP_UP`/`LFP_DN` are the path end elevations.
- **All engines – small basins:** subbasins so small that every cell drains straight out now get a one-cell flow path instead of `-9999`.
- **Multiple outlets:** each watershed gets its own longest flow path in the watershed boundary table.

**1.1.0**
- QGIS 4.x (Qt6) support.
- Area, longest-flow-path length, slope and cell size are measured through the data CRS (any linear unit, any geographic CRS). Previously a feet-based CRS gave lengths 3.28× and areas 10.76× too large.
- Flow-path `LENGTH` and `AVG_SLOPE` rewritten in metres and percent.

**1.0.0**
- Initial public release: WBT, TauDEM and GRASS engines, automatic temporary folder, multi-outlet nested watersheds, per-subbasin longest flow path.

---

## Related Plugins

📦 **[Plugin repository & addons](https://github.com/QCivilTools/QCivilTools-Watershed-delineation)**

| Plugin | Description |
|--------|-------------|
| [QCT HEC-RAS Manager](https://github.com/QCivilTools/QCivilTools-HEC-RAS-manager) | HEC-RAS 2D workflow — project browser, plan editor, batch runner, result viewer |
| **QCT Watershed Delineation** | Two-phase watershed delineation using WhiteboxTools |
| QCT 3D Civil Tool | Surfaces, alignments, and earthworks |
| QCT Coordinate Converter | NZGD49 → NZTM2000/NZVD2016 using NZGeoid2016 |
| QCT PENZD Exporter | Point layer → PENZD CSV for total stations and CAD |

---

## License

MIT — see [LICENSE](LICENSE) for details.

---

## Author

**Dat Vu**  
[datmast@gmail.com](mailto:datmast@gmail.com)  
[github.com/QCivilTools](https://github.com/QCivilTools)  
Issues and feature requests: [GitHub Issues](../../issues)
