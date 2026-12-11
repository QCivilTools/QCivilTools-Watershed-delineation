# -*- coding: utf-8 -*-
"""
QCT Watershed Delineation Dialog — Two-phase UI (version: see metadata.txt)
Author : Dat Vu | https://github.com/datmast-cmd
"""
import os
from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGridLayout,
    QGroupBox, QPushButton, QLabel, QLineEdit, QFileDialog,
    QProgressBar, QTextEdit, QTabWidget, QWidget, QDoubleSpinBox,
    QCheckBox, QMessageBox, QTextBrowser, QSplitter,
    QRadioButton, QTableWidget, QTableWidgetItem,
)
from qgis.PyQt.QtCore import Qt, QThread, pyqtSignal, QTimer
from qgis.PyQt.QtGui import QTextCursor

from qgis.core import (
    QgsProject, QgsRasterLayer, QgsVectorLayer,
    QgsMapLayerProxyModel, QgsLineSymbol, QgsGeometry, QgsFeature, QgsField,
    QgsVectorFileWriter, QgsCoordinateTransformContext,
)
from qgis.gui import QgsMapLayerComboBox, QgsMapToolEmitPoint
from qgis.core import Qgis

if Qgis.QGIS_VERSION_INT >= 40000:
    from qgis.PyQt.QtCore import QMetaType
    _FIELD_INT = QMetaType.Type.Int
else:
    from qgis.PyQt.QtCore import QVariant
    _FIELD_INT = QVariant.Int

try:
    from .qct_style import DIALOG_STYLE, make_header, PRIMARY
except ImportError:
    DIALOG_STYLE = ""
    make_header = None
    PRIMARY = "#2c5f8a"

from .processor import WatershedProcessor


def _plugin_version():
    """Version string read from metadata.txt (the single source of truth)."""
    try:
        import configparser
        cp = configparser.ConfigParser()
        cp.read(os.path.join(os.path.dirname(__file__), "metadata.txt"),
                encoding="utf-8")
        return cp.get("general", "version", fallback="?")
    except (OSError, configparser.Error):
        return "?"


# ────────────────────────────────────────────────── worker thread ──
class WorkerThread(QThread):
    log_signal = pyqtSignal(str, str)
    progress_signal = pyqtSignal(int)
    finished_signal = pyqtSignal(bool, str, object)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            result = self.fn(*self.args, **self.kwargs)
            if len(result) == 3:
                ok, msg, extra = result
            else:
                ok, msg = result
                extra = None
            self.finished_signal.emit(ok, msg, extra)
        except Exception:  # noqa: BLE001  # nosec - worker must catch all
            import traceback
            self.finished_signal.emit(False, traceback.format_exc(), None)


# ─────────────────────────────────────────────────────────── dialog ──
class WatershedDelineationDialog(QDialog):

    # ── Output layer definitions ──────────────────────────────────────────
    PHASE1_OUTPUTS = [
        ("WBT_Filled_DEM.tif", "Filled DEM", "raster", False),
        ("WBT_D8_Pointer.tif", "D8 Flow Direction", "raster", False),
        ("WBT_D8_FlowAccumu.tif", "D8 Flow Accumulation", "raster", False),
        ("WBT_ExtractStreams.tif", "Stream Network (raster)", "raster", False),
        ("WBT_ExtractStreams_vector.shp", "Stream Network (vector)", "vector", False),
        ("WBT_AllDEM_Subbasins.shp", "★ All-DEM Subbasins", "vector", False),
    ]
    PHASE2_OUTPUTS = [
        ("outlet_snapped.shp", "Outlet Snapped", "vector", False),
        ("WBT_Watershed.tif", "Watershed (raster)", "raster", False),
        ("WBT_Watershed_Boundary.shp", "Watershed Boundary", "vector", False),
        ("WBT_UnnestBasins.tif", "UnnestBasins (numbered)", "raster", False),
        ("WBT_LongestFlowPath.shp", "Longest Flow Path", "vector", False),
        ("WBT_Subbasins.tif", "Subbasins (raster)", "raster", False),
        ("WBT_Subbasins_Info.shp", "★ Subbasins Info", "vector", False),
    ]

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.processor = WatershedProcessor()
        self.worker = None
        self._out_checks = {}   # fname -> QCheckBox
        self._phase1_done = False
        self._output_dir = ""
        self._temp_dir = ""
        self._using_temp = False
        self._streams_path = None
        self._dem_crs = None   # QgsCoordinateReferenceSystem of input DEM
        self._map_tool = None   # QgsMapToolEmitPoint for outlet picking
        self._prev_map_tool = None  # restore after picking
        self._outlet_layer = None   # scratch memory layer for clicked outlets
        self._outlet_points = []    # list of QgsPointXY
        self._loaded_layer_ids = []  # QGIS layer IDs added by this plugin session
        self._phase1_run_time = 0.0  # epoch time when phase1 last ran
        self._phase2_run_time = 0.0  # epoch time when phase2 last ran

        self.setWindowTitle(
            "QCivilTools – Watershed Delineation")
        # Fills the whole screen (maximised) so every control is visible at
        # once – no scroll bars.  Minimise + close stay available; minimise is
        # needed while picking outlet points on the map canvas.
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint)
        self.setStyleSheet(self._CONTROL_STYLE)
        self._build_ui()

    # Larger, easier-to-hit controls (native look is kept for everything else)
    _CONTROL_STYLE = """
        QPushButton {
            min-height: 24px; padding: 3px 12px; font-size: 11px;
            border: 1px solid #a9b2b8; border-radius: 3px; background: #f2f4f5;
        }
        QPushButton:hover:enabled { background: #dcebf7; border-color: #2c5f8a; }
        QPushButton:pressed:enabled { background: #c5dcf0; }
        QPushButton:disabled { color: #9aa3a8; background: #eceeef; border-color: #d5d8dc; }
        QCheckBox, QRadioButton { min-height: 22px; font-size: 11px; spacing: 6px; }
        QLineEdit, QDoubleSpinBox, QComboBox { min-height: 22px; font-size: 11px; }
        QGroupBox { font-size: 11px; }
        QTabBar::tab { min-height: 22px; padding: 5px 14px; font-size: 11px; }
    """

    def show_fitted(self):
        """Show the dialog maximised so it fills the screen it opens on."""
        self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
        self.show()
        self.raise_()
        self.activateWindow()

    def _restore_window(self):
        """Bring the dialog back (maximised) after it was minimised."""
        self.setWindowState(
            (self.windowState() & ~Qt.WindowState.WindowMinimized)
            | Qt.WindowState.WindowMaximized)
        self.show()
        self.raise_()
        self.activateWindow()

    # ══════════════════════════════════════════════════════════ build UI ══
    def _build_ui(self):
        ml = QVBoxLayout(self)
        ml.setContentsMargins(6, 6, 6, 6)
        ml.setSpacing(4)

        # ── Splitter: left = tabs + controls, right = help ────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left panel
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(4)

        self.tabs = QTabWidget()
        # Pre-declare action bar attributes (set inside tab builders below)
        self.p1_btn = self.p2_btn = None
        self.p1_load_btn = self.p2_load_btn = None
        self.p1_progress = self.p2_progress = None
        self.progress_bar = self.load_btn = None
        self.tabs.addTab(self._build_phase1_tab(),
                         "Phase 1 — Stream Delineation")
        self.tabs.addTab(self._build_phase2_tab(),
                         "Phase 2 — Catchment Delineation")
        self.tabs.addTab(self._build_log_tab(), "Log")
        self.about_tab = self._build_about_tab()
        self.tabs.addTab(self.about_tab, "About")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        ll.addWidget(self.tabs)

        # ── Shared cancel + status (below tabs) ──────────────────────────
        bot = QHBoxLayout()
        self.cancel_btn = QPushButton("✕  Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.on_cancel)
        self.status_label = QLabel("Ready.")
        self.help_toggle = QCheckBox("📖 Help panel")
        self.help_toggle.setChecked(True)
        self.help_toggle.setToolTip("Show / hide the guide on the right")
        bot.addWidget(self.cancel_btn)
        bot.addWidget(self.status_label, 1)
        bot.addWidget(self.help_toggle)
        ll.addLayout(bot)

        # Note: p1_btn, p1_progress, p1_load_btn etc. are created inside
        # _build_phase1_tab and _build_phase2_tab (called by addTab above)
        # so they are already set by the time we reach here.
        # Set initial aliases to Phase 1
        self.progress_bar = self.p1_progress
        self.load_btn = self.p1_load_btn

        splitter.addWidget(left)
        self.help_panel = self._build_help_panel()
        splitter.addWidget(self.help_panel)
        self.help_toggle.toggled.connect(self.help_panel.setVisible)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([1060, 330])
        ml.addWidget(splitter)
        # Initialise help for tab 0
        self._on_tab_changed(0)

    def _build_help_panel(self):
        """Right-hand guide panel — content switches with active tab."""
        panel = QWidget()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(4, 0, 0, 0)
        pl.setSpacing(0)
        panel.setMinimumWidth(240)
        self.help_browser = QTextBrowser()
        self.help_browser.setOpenExternalLinks(True)
        pl.addWidget(self.help_browser)
        return panel

    def _on_tab_changed(self, idx):
        if not hasattr(self, "help_browser"):
            return
        if idx == 0:
            self.help_browser.setHtml(self._help_html_phase1())
        elif idx == 1:
            self.help_browser.setHtml(self._help_html_phase2())
        elif getattr(self, "about_tab", None) is not None \
                and self.tabs.widget(idx) is self.about_tab:
            self.help_browser.setHtml(self._help_html_about())
            if not self._suite_checked:
                self._suite_check()
        else:
            self.help_browser.setHtml(self._help_html_log())
        return """
        <style>
          body{font-family:"Segoe UI",Arial,sans-serif;font-size:10px;color:#1c2833;margin:6px;}
          h2{color:#1a5276;font-size:12px;margin:4px 0 2px;}
          h3{color:#1a5276;font-size:10px;margin:8px 0 2px;
             border-bottom:1px solid #d5d8dc;padding-bottom:2px;}
          .step{background:#eaf4fb;border-left:3px solid #1a5276;
                margin:3px 0;padding:5px 8px;border-radius:0 3px 3px 0;}
          .note{background:#fef9e7;border-left:3px solid #d68910;
                margin:3px 0;padding:5px 8px;border-radius:0 3px 3px 0;}
          .ok{background:#eafaf1;border-left:3px solid #1e8449;
              margin:3px 0;padding:5px 8px;border-radius:0 3px 3px 0;}
          code{background:#eaecee;padding:1px 4px;border-radius:2px;font-size:10px;}
          p{margin:3px 0;}
        </style>

        <h2>🌊 Watershed Delineation</h2>
        <p>Two-phase workflow to delineate watersheds and subbasins from a DEM. Supports <b>WhiteboxTools</b>, <b>TauDEM</b>, and <b>GRASS GIS</b> engines.</p>

        <h3>Phase 1 — Stream Delineation</h3>
        <div class="step">
        <b>Step 1</b> — Fill Depressions (<code>FillDepressionsWangAndLiu</code>)<br>
        <b>Step 2</b> — D8 Flow Direction (<code>D8Pointer</code>)<br>
        <b>Step 3</b> — Flow Accumulation (<code>D8FlowAccumulation</code>)<br>
        <b>Step 4</b> — Extract Streams (<code>ExtractStreams</code>) — threshold from area or cell count<br>
        <b>Step 5</b> — Vectorize streams → loaded to map<br>
        <b>Step 6</b> (option, on by default) — <b>WBT_AllDEM_Subbasins.shp</b> —
        subbasins for the whole DEM with area, longest flow path and slopes
        </div>
        <div class="note">After Phase 1, inspect the stream network on the map.<br>
        Place outlet point(s) exactly on a stream cell, then run Phase 2.</div>

        <h3>Phase 2 — With Outlet</h3>
        <div class="step">
        <b>Step 6</b> — Snap Pour Points (<code>JensonSnapPourPoints</code>)<br>
        <b>Step 7</b> — Delineate Watershed (<code>Watershed</code>)<br>
        <b>Step 8</b> — Vectorize Watershed boundary<br>
        <b>Step 9</b> — UnnestBasins (optional)<br>
        <b>Step 10</b> — Longest Flow Path — whole watershed (optional)<br>
        <b>Step 11</b> — Subbasins raster (masked to watershed)<br>
        <b>Step 12</b> — <b>WBT_Subbasins_Info.shp</b> — per-subbasin attributes
        (reuses the Phase 1 subbasins when available)
        </div>

        <h3>Output attributes (Subbasins shapefiles)</h3>
        <div class="ok">
        <code>SB_ID</code> — subbasin ID<br>
        <code>AREA_M2</code>, <code>AREA_HA</code> — area<br>
        <code>LFP_LEN</code> — longest flow path length (m)<br>
        <code>LFP_UP</code>, <code>LFP_DN</code> — upstream / downstream elevation<br>
        <code>LFP_SLP</code> — average slope (%)<br>
        <code>SLP_EA</code> — equal-area slope %: line through the outlet with the same area under it as the profile (2A/L²)
        </div>

        <h3>Tips</h3>
        <div class="note">
        • DEM must be in a <b>projected CRS</b> (e.g. NZTM2000 EPSG:2193).<br>
        • Lower stream threshold = denser network = more subbasins.<br>
        • Snap distance must be &gt; DEM cell size.<br>
        • Processing engine must be installed — see engine settings below.
        </div>
        """

    # ────────────────────────── per-tab help content ──────────────────────
    # Pre-built HTML pages — stored as class constants to avoid
    # runtime string concatenation (suppresses false-positive B608 warning)
    _HELP_HTML_PHASE1 = """
        <h2>🌊 Phase 1 — Stream Delineation</h2>
        <p>Preprocesses your DEM and extracts a stream network using the engine you choose
        (WhiteboxTools, TauDEM or GRASS GIS). Each engine needs its own software installed — see
        <a href="#eng_install">Installing the engines</a> below.</p>

        <h3>Steps</h3>
        <div class="step">
          <b>Step 1</b> — Fill Depressions <code>FillDepressionsWangAndLiu</code><br>
          <b>Step 2</b> — D8 Flow Direction <code>D8Pointer</code><br>
          <b>Step 3</b> — Flow Accumulation <code>D8FlowAccumulation</code><br>
          <b>Step 4</b> — Extract Streams <code>ExtractStreams</code> — threshold from area or cell count<br>
          <b>Step 5</b> — Vectorize streams → <i>outputs saved to disk</i>
        </div>

        <div class="note">
          ⚠️ <b>Stream network is NOT loaded automatically.</b><br>
          After Phase 1, click <b>"🗺 Load Phase 1 Layers" / "🗺 Load Phase 2 Layers"</b> to add layers to the map.<br>
          Then place outlet point(s) on the stream and run Phase 2.
        </div>

        <h3><a name="eng_install"></a>Installing the engines</h3>
        <div class="step">
          Install <b>one</b> engine, then select it in <b>Processing Engine</b>.
          <b>WBT</b> is the easiest (no installer, just unzip). <b>TauDEM</b> needs an installer
          plus MS-MPI. <b>GRASS</b> is only needed if you cannot use the other two.
          Selecting an engine button jumps to its instructions here.
        </div>

        <h3><a name="eng_wbt"></a>WhiteboxTools — Install &amp; Setup</h3>
        <div class="dl">
          <b>Option A — Bundled ZIP (recommended)</b><br>
          Download WBT from the plugin repository:<br>
          <a href="https://github.com/QCivilTools/QCivilTools-Watershed-delineation/blob/main/WhiteboxTools.zip">
          📦 WhiteboxTools.zip (plugin repo)</a><br>
          Extract to a folder and point the plugin to <code>whitebox_tools.exe</code>.
        </div>
        <div class="dl">
          <b>Option B — Official release</b><br>
          <a href="https://github.com/jblindsay/whitebox-tools/releases">
          github.com/jblindsay/whitebox-tools/releases</a><br>
          Download the binary for your OS and extract.
        </div>
        <div class="dl">
          <b>Option C — QGIS Plugin</b><br>
          Install <b>WhiteboxTools for Processing</b> from the QGIS Plugin Repository
          (Plugins → Manage → search "WhiteboxTools").<br>
          This adds WBT as a QGIS Processing provider; the plugin will detect it automatically.
        </div>

        <h3>Setting the WBT path</h3>
        <div class="step">
          Click <b>Browse Folder…</b> and select the folder where you extracted WhiteboxTools.<br>
          The plugin will automatically find <code>whitebox_tools.exe</code> (Windows) or
          <code>whitebox_tools</code> (Linux/macOS) inside that folder.<br><br>
          Leave blank to auto-detect from:<br>
          • System <code>PATH</code><br>
          • <code>C:\\WBT\\</code><br>
          • <code>C:\\whitebox_tools\\</code><br>
          • <code>C:\\WhiteboxTools_win_amd64\\WBT\\</code><br>
          • <code>~/WBT/</code> (Linux/macOS)<br>
          • QGIS Processing provider setting
        </div>

        <h3><a name="eng_taudem"></a>TauDEM — Install &amp; Setup (Windows)</h3>
        <div class="dl">
          <b>Step 1 — Install TauDEM</b><br>
          Download the <b>TauDEM Complete Windows installer</b> from
          <a href="https://hydrology.usu.edu/taudem/taudem5/downloads.html">
          hydrology.usu.edu/taudem/taudem5/downloads.html</a> and run it. Click <b>Yes</b> to the
          licence prompts for the bundled dependencies (GDAL, Visual C++ runtime).<br>
          Executables are installed to <code>C:\\Program Files\\TauDEM\\TauDEM5Exe</code>.
        </div>
        <div class="dl">
          <b>Step 2 — Install MS-MPI</b> (needed to run TauDEM)<br>
          If <code>mpiexec.exe</code> is not already on your PC, download and run
          <code>msmpisetup.exe</code> from the <b>Microsoft MPI</b> page:
          <a href="https://learn.microsoft.com/en-us/message-passing-interface/microsoft-mpi">
          learn.microsoft.com → Microsoft MPI</a>.<br>
          It installs to <code>C:\\Program Files\\Microsoft MPI\\Bin\\mpiexec.exe</code>.
        </div>
        <div class="dl">
          <b>Step 3 — Point the plugin at it</b><br>
          Select <b>TauDEM</b>. Leave both fields blank to auto-detect, or click <b>…</b> next to
          <b>TauDEM exe</b> and choose the <code>TauDEM5Exe</code> folder (it must contain
          <code>pitremove.exe</code>), and next to <b>mpiexec</b> choose <code>mpiexec.exe</code>.<br>
          Auto-detect looks in: the folder field, QGIS Processing settings,
          <code>C:\\Program Files\\TauDEM\\TauDEM5Exe</code>, <code>C:\\TauDEM</code> and your
          <code>PATH</code>. mpiexec is looked for in the field, <code>PATH</code> and
          <code>C:\\Program Files\\Microsoft MPI\\Bin</code>.
        </div>
        <div class="note">
          &#128161; <b>Linux / macOS:</b> install GDAL and MPI (e.g. <code>mpich</code>) with your
          package manager, then build TauDEM from
          <a href="https://github.com/dtarb/TauDEM">github.com/dtarb/TauDEM</a> and put it on your
          <code>PATH</code>.<br>
          If a run fails with <i>"mpiexec not found"</i> or <i>"pitremove not found"</i>, set the two
          paths manually as above. A Windows firewall prompt on the first run is normal — allow it.
        </div>

        <h3><a name="eng_grass"></a>GRASS GIS — Install &amp; Setup</h3>
        <div class="dl">
          <b>Option A — OSGeo4W (recommended on Windows)</b><br>
          Download the <b>OSGeo4W v2 installer</b> from
          <a href="https://grass.osgeo.org/download/windows/">grass.osgeo.org/download/windows</a>,
          choose <b>Advanced Install</b> and tick the <code>grass</code> package.<br>
          GRASS is installed under <code>C:\\OSGeo4W\\apps\\grass\\grass84</code>.
        </div>
        <div class="dl">
          <b>Option B — Standalone installer</b><br>
          Use the standalone installer on the same download page.
        </div>
        <div class="dl">
          <b>Setting the path</b><br>
          Select <b>GRASS GIS</b>. Leave the field blank to auto-detect (the plugin looks for
          <code>grass84</code>/<code>grass82</code> on <code>PATH</code> and in
          <code>C:\\OSGeo4W</code>), or click <b>Browse Folder…</b> and choose the GRASS install
          folder. If you installed a different GRASS version and it is not found, browse to its folder.
        </div>
        <div class="note">
          &#9888;&#65039; GRASS results are limited (see below). Use WBT or TauDEM when you can.
        </div>

        <h3>Processing Engine</h3>
        <div class="step">
          <b>WhiteboxTools (WBT)</b> &#11088; <b>Recommended.</b>
          Fastest engine, full output: watershed, streams, LFP, subbasins, subbasin info.<br><br>
          <b>TauDEM</b> &#11088; <b>Recommended.</b>
          Full output comparable to WBT. Requires MS-MPI (free, from Microsoft).
          Best choice for large DEMs and parallel processing.<br><br>
          <b>GRASS GIS</b> &#9888; <b>Limited — use WBT or TauDEM for production work.</b><br>
          Known limitations: stream vector may have small gaps in diagonal reaches;
          LFP accuracy reduced in flat terrain; stream raster uses Shreve order values
          requiring special vectorization. These are GRASS engine constraints.
        </div>
        <div class="note">
          &#128161; If you have both WBT and TauDEM installed, use <b>WBT</b> for speed
          or <b>TauDEM</b> for large areas. GRASS is provided for users without WBT/TauDEM
          but results may need manual verification.
        </div>

        <h3>DEM Tips</h3>
        <div class="note">
          • DEM must be in a <b>projected CRS</b> (e.g. NZTM2000 EPSG:2193).<br>
          • All output files will share the DEM's CRS automatically.<br>
          • Lower stream threshold = denser network = more subbasins.<br>
          • Typical: 50 ha on a 1 m DEM ≈ 500,000 cells.
        </div>
    """

    _HELP_HTML_PHASE2 = """
        <h2>🎯 Phase 2 — Catchment Delineation</h2>
        <p>Delineates watershed and subbasins from your outlet point(s).</p>

        <h3>Adding Outlet Points</h3>
        <div class="step">
          <b>Method A — Click on Map</b> (recommended)<br>
          Click <b>"📍 Pick Outlets on Map"</b> — then click directly on the stream
          network in the QGIS canvas. Each click adds a point.<br>
          Multi-point: keep clicking to add more outlets. Click
          <b>"✅ Done Picking"</b> when finished.<br><br>
          <b>Method B — Existing layer</b><br>
          Select a point layer from the map or browse to a .shp file.
        </div>

        <div class="note">
          ⚠️ Outlet points <b>must lie on or very near a stream cell</b>.<br>
          Use the snap distance to pull them onto the nearest stream.
        </div>

        <h3>Steps (with outlet)</h3>
        <div class="step">
          <b>Step 6</b> — Snap Pour Points <code>JensonSnapPourPoints</code><br>
          <b>Step 7</b> — Delineate Watershed <code>Watershed</code><br>
          <b>Step 8</b> — Vectorize Watershed boundary<br>
          <b>Step 9</b> — UnnestBasins (optional)<br>
          <b>Step 10</b> — Longest Flow Path (optional)<br>
          <b>Step 11</b> — Subbasins raster (masked to watershed)<br>
          <b>Step 12</b> ★ — <b>WBT_Subbasins_Info.shp</b> — per-subbasin attributes
        </div>

        <div class="note">
          Subbasins for the <b>whole DEM</b> (no outlet needed) are made in
          <b>Phase 1</b> — option <i>Create All-DEM subbasins</i>. Phase 2 reuses them.
        </div>

        <h3>Output Attributes</h3>
        <div class="ok">
          <code>SB_ID</code> — subbasin ID<br>
          <code>AREA_M2</code>, <code>AREA_HA</code> — area<br>
          <code>LFP_LEN</code> — longest flow path (m)<br>
          <code>LFP_UP</code>, <code>LFP_DN</code> — upstream/downstream elevation<br>
          <code>LFP_SLP</code> — average slope (%)<br>
          <code>SLP_EA</code> — equal-area slope % (2A/L², line through the outlet)
        </div>

        <h3>CRS</h3>
        <div class="ok">
          ✅ All output layers are written and loaded with the <b>same CRS as the input DEM</b>.<br>
          Outlet points are automatically reprojected to match the DEM if needed.
        </div>

        <h3>Addons &amp; More Tools</h3>
        <div class="dl">
          <a href="https://github.com/QCivilTools/QCivilTools-Watershed-delineation">
          🔗 QCivilTools Watershed Delineation — Addons &amp; extras</a>
        </div>
    """

    _HELP_HTML_LOG = """
        <h2>📋 Log</h2>
        <p>All WBT commands and processing messages are shown here.</p>
        <div class="step">
          <b>✅ SUCCESS</b> — step completed<br>
          <b>▶ STEP</b> — processing step started<br>
          <b>⚠️ WARNING</b> — non-fatal issue<br>
          <b>❌ ERROR</b> — processing stopped
        </div>
        <div class="note">
          If a step fails, copy the error text and check:<br>
          • WBT executable path is correct<br>
          • DEM is in a projected CRS<br>
          • Output directory is writable<br>
          • WhiteboxTools version ≥ 2.3
        </div>

        <h3>🔗 Plugin Repository</h3>
        <div class="dl">
          <a href="https://github.com/QCivilTools/QCivilTools-Watershed-delineation">
          github.com/QCivilTools/QCivilTools-Watershed-delineation</a><br>
          Source code, releases, addons, and WhiteboxTools bundled ZIP.
        </div>
        <div class="dl">
          📦 <a href="https://github.com/QCivilTools/QCivilTools-Watershed-delineation/blob/main/WhiteboxTools.zip">
          Download WhiteboxTools.zip</a> — bundled WBT binary (Windows/Linux/macOS)
        </div>

        <h3>🐛 Issues &amp; Feedback</h3>
        <div class="step">
          <a href="https://github.com/QCivilTools/QCivilTools-Watershed-delineation/issues">
          Report a bug or request a feature</a>
        </div>

        <h3>👤 Author</h3>
        <div class="ok">
          <b>Dat Vu</b><br>
          📧 <a href="mailto:datmast@gmail.com">datmast@gmail.com</a><br>
          🔗 <a href="https://github.com/QCivilTools">github.com/QCivilTools</a>
        </div>

        <h3>📦 Related Plugins</h3>
        <div class="step">
          <a href="https://github.com/QCivilTools/QCivilTools-HEC-RAS-manager">QCT HEC-RAS Manager</a>
            — HEC-RAS 2D workflow inside QGIS<br>
          <b>QCT Watershed Delineation</b> — this plugin<br>
          QCT 3D Civil Tool — surfaces, alignments, earthworks<br>
          QCT Coordinate Converter — NZGD49 → NZTM2000/NZVD2016<br>
          QCT PENZD Exporter — point layer → PENZD CSV
        </div>

        <h3>ℹ️ Version Info</h3>
        <div class="step">
          Installed version: v{QCT_VERSION} — see the changelog in the plugin
          manager for what changed.<br>
          QGIS 3.16 – 4.x · Python ≥ 3.9 · WhiteboxTools ≥ 2.3
        </div>
    """

    _HELP_CSS = """
        <style>
          body{font-family:"Segoe UI",Arial,sans-serif;font-size:10px;color:#1c2833;margin:6px;}
          h2{color:#1a5276;font-size:12px;margin:4px 0 2px;}
          h3{color:#1a5276;font-size:10px;margin:8px 0 2px;
             border-bottom:1px solid #d5d8dc;padding-bottom:2px;}
          .step{background:#eaf4fb;border-left:3px solid #1a5276;
                margin:3px 0;padding:5px 8px;border-radius:0 3px 3px 0;}
          .note{background:#fef9e7;border-left:3px solid #d68910;
                margin:3px 0;padding:5px 8px;border-radius:0 3px 3px 0;}
          .ok{background:#eafaf1;border-left:3px solid #1e8449;
              margin:3px 0;padding:5px 8px;border-radius:0 3px 3px 0;}
          .dl{background:#f0eafb;border-left:3px solid #7d3c98;
              margin:3px 0;padding:5px 8px;border-radius:0 3px 3px 0;}
          code{background:#eaecee;padding:1px 4px;border-radius:2px;font-size:10px;}
          a{color:#1a5276;}
          p{margin:3px 0;}
          li{margin:2px 0;}
        </style>"""

    def _help_html_phase1(self):
        # nosec B608 - static HTML string, not a SQL query
        css = self._HELP_CSS
        return (css + self._HELP_HTML_PHASE1).replace(
            "{QCT_VERSION}", _plugin_version())

    def _help_html_phase2(self):
        # nosec B608 - static HTML string, not a SQL query
        css = self._HELP_CSS
        return (css + self._HELP_HTML_PHASE2).replace(
            "{QCT_VERSION}", _plugin_version())

    def _help_html_about(self):
        css = self._help_html_log().split("</style>")[0] + "</style>"
        return css + """
        <h2>About QCivilTools</h2>
        <div class="step">
          This tab lists every QCivilTools tool with the version you have and
          the newest one available. Click <b>Install</b> or <b>Update</b> next to
          a tool, or <b>Update all</b>.
        </div>
        <h3>What happens when you install or update</h3>
        <div class="step">
          You are always asked first. The tool is downloaded from its
          QCivilTools page on GitHub, checked, and swapped in. The copy it
          replaces is kept in the <code>qct_plugin_backups</code> folder next to
          your QGIS plugins folder and is put back if the new version fails to
          start.
        </div>
        <div class="note">
          Updating this tool or the Plugin Manager takes effect after you
          restart QGIS.
        </div>
        <h3>Test versions</h3>
        <div class="step">
          Tick <b>Include test versions</b> to also see newer versions that are
          still being checked. They are marked “(test)”. Your choice is
          remembered for all QCivilTools tools.
        </div>
        <h3>No internet?</h3>
        <div class="step">
          If GitHub cannot be reached, the list that came with this tool is
          shown and the newest versions are left blank.
        </div>
        """

    # ------------------------------------------------------------ About tab

    def _build_about_tab(self):
        """About: a short introduction to QCivilTools and the current list
        of QCivilTools tools, each with its installed and newest version and
        an Install / Update button."""
        import html as _html
        from qgis.PyQt.QtWidgets import QAbstractItemView, QHeaderView

        from .core import qct_suite

        self._suite = qct_suite
        self._suite_rows = []
        self._suite_busy = False
        self._suite_checked = False
        own = qct_suite.read_installed(qct_suite.OWN_FOLDER) or {}
        if not own.get("author"):
            # fall back to this plugin's own metadata.txt
            try:
                with open(os.path.join(os.path.dirname(__file__), "metadata.txt"),
                          encoding="utf-8") as fh:
                    own = qct_suite.parse_metadata(fh.read())
            except (OSError, qct_suite.SuiteError):
                pass
        author = _html.escape(own.get("author", ""))
        email = _html.escape(own.get("email", ""))
        tool_name = _html.escape(own.get("name", "QCT Watershed Delineation"))

        w = QWidget()
        v = QVBoxLayout(w)

        intro = QLabel(
            f"<b>QCivilTools (QCT)</b> is a free, open-source suite of QGIS "
            f"plugins for civil and hydraulic engineering design: roads, "
            f"surfaces, drainage and flood modelling, survey data and CAD "
            f"exchange. Each tool adds itself to the <b>QCivilTools</b> menu."
            f"<br>Made by <b>{author}</b>, based on everyday civil design "
            f"work. Contact: <a href='mailto:{email}'>{email}</a> &middot; "
            f"Source code and issues: <a href='https://github.com/"
            f"QCivilTools'>github.com/QCivilTools</a><br>"
            f"This tool: <b>{tool_name}</b> "
            f"{_html.escape(_plugin_version())}. Licence: "
            f"GPL-3.0-or-later."
        )
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        intro.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(intro)

        columns = ["Tool", "What it does", "Installed", "Latest", "Status", ""]
        self.suite_table = QTableWidget(0, len(columns))
        self.suite_table.setHorizontalHeaderLabels(columns)
        self.suite_table.verticalHeader().hide()
        self.suite_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.suite_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.suite_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.suite_table.horizontalHeader()
        for column in range(len(columns)):
            header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.suite_table.itemSelectionChanged.connect(self._suite_show_notes)

        self.suite_notes = QTextBrowser()
        self.suite_notes.setMaximumHeight(110)
        self.suite_notes.setPlaceholderText(
            "Select a tool to see what changed in its newest version.")

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.suite_table)
        splitter.addWidget(self.suite_notes)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        v.addWidget(splitter, 1)

        bar = QHBoxLayout()
        self.btn_suite_check = QPushButton("Check for updates")
        self.btn_suite_check.setAutoDefault(False)
        self.btn_suite_check.clicked.connect(
            lambda _checked=False: self._suite_check())
        bar.addWidget(self.btn_suite_check)
        self.btn_suite_update_all = QPushButton("Update all")
        self.btn_suite_update_all.setAutoDefault(False)
        self.btn_suite_update_all.setEnabled(False)
        self.btn_suite_update_all.clicked.connect(
            lambda _checked=False: self._suite_update_all())
        bar.addWidget(self.btn_suite_update_all)
        self.chk_suite_tests = QCheckBox("Include test versions")
        self.chk_suite_tests.setToolTip(
            "Also offer test versions: newer, but still being checked. "
            "Your choice is remembered for all QCivilTools tools.")
        self.chk_suite_tests.setChecked(qct_suite.include_tests())
        self.chk_suite_tests.toggled.connect(qct_suite.set_include_tests)
        self.chk_suite_tests.toggled.connect(self._suite_compare_all)
        bar.addWidget(self.chk_suite_tests)
        bar.addStretch(1)
        self.lbl_suite_status = QLabel(
            "Click Check for updates to see the newest versions.")
        bar.addWidget(self.lbl_suite_status)
        v.addLayout(bar)

        note = QLabel(
            "Install and Update download the tool from its QCivilTools page "
            "on GitHub, check it, and swap it in; the copy it replaces is "
            "kept in the qct_plugin_backups folder next to your QGIS plugins "
            "folder. Updating this tool (or the Plugin Manager) takes effect "
            "after restarting QGIS.")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        v.addWidget(note)
        return w

    def _suite_set_busy(self, busy, text=""):
        from qgis.PyQt.QtWidgets import QApplication

        self._suite_busy = busy
        self.btn_suite_check.setEnabled(not busy)
        self.btn_suite_update_all.setEnabled(
            not busy and any(r["action"] == "Update"
                             for r in self._suite_rows))
        self.suite_table.setEnabled(not busy)
        if text:
            self.lbl_suite_status.setText(text)
        if busy:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()
        QApplication.processEvents()

    def _suite_check(self):
        if self._suite_busy:
            return
        from qgis.PyQt.QtWidgets import QApplication

        suite = self._suite
        self._suite_checked = True
        self._suite_set_busy(True, "Reading the QCivilTools list...")
        status = ""
        try:
            entries, warning = suite.suite_list()
            if warning:
                self.append_log(
                    f"Could not read the current QCivilTools list from "
                    f"GitHub ({warning}); showing the list that came "
                    f"with this tool.", "WARNING")
            feed = {}
            try:
                feed = suite.load_feed()
            except suite.SuiteError as e:
                self.append_log(
                    f"Could not read the QCivilTools versions list: {e} "
                    f"Versions may be out of date.", "WARNING")
            rows = []
            for k, entry in enumerate(entries, 1):
                self.lbl_suite_status.setText(
                    f"Checking {entry['name']} ({k}/{len(entries)})...")
                QApplication.processEvents()
                rows.append(suite.check_plugin(entry, feed))
            self._suite_rows = rows
            self._suite_compare_all()
            updates = sum(r["action"] == "Update" for r in rows)
            for name, folder, by in suite.find_duplicates(rows):
                what = ("is also installed" if name == by
                        else f"is replaced by {by} but is still installed")
                self.append_log(
                    f"{name} {what} in the folder '{folder}'. "
                    f"Uninstall that copy in Plugins > Manage and "
                    f"Install Plugins.", "WARNING")
            status = (f"{len(rows)} tools, {updates} update(s) available."
                      if rows else "No tools found.")
        finally:
            self._suite_set_busy(False)
        self.lbl_suite_status.setText(status)

    def _suite_compare_all(self, *_args):
        include_tests = self.chk_suite_tests.isChecked()
        for row in self._suite_rows:
            self._suite.compare(row, include_tests=include_tests)
        self._suite_fill_table()

    def _suite_fill_table(self):
        suite = self._suite
        table = self.suite_table
        selected = table.currentRow()
        table.setRowCount(0)
        table.setRowCount(len(self._suite_rows))
        for index, row in enumerate(self._suite_rows):
            latest = suite.version_text(row["latest"])
            if latest and row["build"]["test"]:
                latest += " (test)"
            values = [row["name"], row["entry"].get("purpose", ""),
                      suite.version_text(row["installed"]) or "-",
                      latest or "-", row["status"]]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if row["action"] == "Update":
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                table.setItem(index, column, item)
            if row["action"]:
                button = QPushButton(row["action"])
                button.setAutoDefault(False)
                button.clicked.connect(
                    lambda _checked=False, r=row: self._suite_install([r]))
                table.setCellWidget(index, 5, button)
        table.resizeRowsToContents()
        if 0 <= selected < len(self._suite_rows):
            table.selectRow(selected)
        self.btn_suite_update_all.setEnabled(
            not self._suite_busy
            and any(r["action"] == "Update" for r in self._suite_rows))
        self._suite_show_notes()

    def _suite_show_notes(self):
        index = self.suite_table.currentRow()
        if not 0 <= index < len(self._suite_rows):
            self.suite_notes.clear()
            return
        row = self._suite_rows[index]
        link = (f"https://github.com/{row['entry']['owner']}/"
                f"{row['entry']['repo']}")
        text = row["notes"] or "No change notes."
        self.suite_notes.setPlainText(f"{row['name']} - {link}\n\n{text}")

    def _suite_update_all(self):
        # This tool and the Plugin Manager go last: they need a restart.
        rows = [r for r in self._suite_rows if r["action"] == "Update"]
        self._suite_install(sorted(
            rows, key=lambda r: self._suite.needs_restart(r["folder"])))

    def _suite_install(self, rows):
        if self._suite_busy or not rows:
            return
        suite = self._suite
        lines = []
        for r in rows:
            verb = "Install" if r["installed"] is None else r["action"]
            test = " (test version)" if r["build"]["test"] else ""
            lines.append(f"{verb} {r['name']} "
                         f"{suite.version_text(r['latest'])}{test}")
            if r["installed"] and r["entry"].get("update_note"):
                lines.append(f"    {r['entry']['update_note']}")
            if suite.needs_restart(r["folder"]):
                lines.append("    Takes effect after restarting QGIS.")
        answer = QMessageBox.question(
            self, "QCivilTools", "\n".join(lines) + "\n\nContinue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._suite_set_busy(True)
        try:
            for r in rows:
                self.lbl_suite_status.setText(f"Installing {r['name']}...")
                from qgis.PyQt.QtWidgets import QApplication

                QApplication.processEvents()
                try:
                    message = suite.install(r)
                    self.append_log(f"{r['name']}: {message}", "SUCCESS")
                except suite.SuiteError as e:
                    self.append_log(f"{r['name']}: {e}", "ERROR")
        finally:
            self._suite_set_busy(False)
        self._suite_compare_all()
        self.lbl_suite_status.setText("Done - see the Log tab for details.")

    def _help_html_log(self):
        # nosec B608 - static HTML string, not a SQL query
        css = self._HELP_CSS
        return (css + self._HELP_HTML_LOG).replace(
            "{QCT_VERSION}", _plugin_version())

    def _btn_style(self, colour):
        return ""  # use native Qt style

    # ══════════════════════════════════════════════════ Phase 1 tab ══
    def _build_phase1_tab(self):
        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)
        cols = QHBoxLayout()
        cols.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(6)
        right = QVBoxLayout()
        right.setSpacing(6)
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        root.addLayout(cols, 1)
        lay = left          # left column: input, output, engine

        # Banner
        banner = QLabel(
            "PHASE 1 — Steps 1–6:  Fill DEM → D8 Direction → Flow Accumulation → "
            "Extract Streams → Vectorize → All-DEM subbasins (option).  Load the Phase 1 "
            "layers afterwards so you can place outlet points on the streams, then "
            "continue to Phase 2.")
        banner.setWordWrap(True)
        banner.setStyleSheet(
            "background:#e8f4fd;border:1px solid #2c5f8a;border-radius:4px;"
            "padding:8px;color:#1a3a5c;font-size:10px;")
        lay.addWidget(banner)

        # ── DEM input ──────────────────────────────────────────────────────
        dem_g = QGroupBox("DEM Raster  (must be in a projected CRS)")
        dg = QVBoxLayout(dem_g)

        src_row = QHBoxLayout()
        self.dem_src_map = QCheckBox("From map layers")
        self.dem_src_file = QCheckBox("From file")
        self.dem_src_map.setChecked(True)
        self.dem_src_map.toggled.connect(self._toggle_dem)
        self.dem_src_file.toggled.connect(
            lambda v: self.dem_src_map.setChecked(not v))
        src_row.addWidget(self.dem_src_map)
        src_row.addWidget(self.dem_src_file)
        src_row.addStretch()
        dg.addLayout(src_row)

        self.dem_combo = QgsMapLayerComboBox()
        self.dem_combo.setFilters(QgsMapLayerProxyModel.Filter.RasterLayer)
        self.dem_combo.setShowCrs(True)
        dg.addWidget(self.dem_combo)

        self.dem_file_w = QWidget()
        dfr = QHBoxLayout(self.dem_file_w)
        dfr.setContentsMargins(0, 0, 0, 0)
        self.dem_edit = QLineEdit()
        self.dem_edit.setPlaceholderText("Path to DEM .tif …")
        db = QPushButton("Browse…")
        db.clicked.connect(
            lambda: self._browse_file(
                self.dem_edit,
                "Raster (*.tif *.tiff *.img *.asc)"))
        dfr.addWidget(self.dem_edit)
        dfr.addWidget(db)
        dg.addWidget(self.dem_file_w)
        self.dem_file_w.setVisible(False)
        lay.addWidget(dem_g)

        # ── Output directory ───────────────────────────────────────────────
        dir_g = QGroupBox("Output Directory")
        dr = QHBoxLayout(dir_g)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText(
            "Folder where all output files are saved…")
        dirbtn = QPushButton("Browse…")
        dirbtn.clicked.connect(self._browse_output_dir)
        dr.addWidget(self.output_dir_edit)
        dr.addWidget(dirbtn)
        lay.addWidget(dir_g)

        # ── Processing Engine ──────────────────────────────────────────────
        eng_g = QGroupBox("Processing Engine")
        eg = QVBoxLayout(eng_g)

        # Radio buttons
        engine_row = QHBoxLayout()
        self.rb_wbt    = QRadioButton("WhiteboxTools (WBT)")
        self.rb_taudem = QRadioButton("TauDEM")
        self.rb_grass  = QRadioButton("GRASS GIS")
        self.rb_wbt.setChecked(True)
        for _rb in (self.rb_wbt, self.rb_taudem, self.rb_grass):
            _rb.toggled.connect(self._on_engine_changed)
            engine_row.addWidget(_rb)
        engine_row.addStretch()
        eg.addLayout(engine_row)

        eng_note = QLabel(
            "WBT — recommended. Fastest, full output: watershed, streams, LFP, subbasins.\n"
            "TauDEM — recommended. Full output, comparable accuracy. Requires MS-MPI.\n"
            "GRASS — limited: stream vectorization may have gaps/artifacts. Use WBT or TauDEM for best results.")
        eng_note.setWordWrap(True)
        eng_note.setStyleSheet("font-size:10px;color:#555;")
        eg.addWidget(eng_note)

        # ── WBT path widget (shown when WBT selected) ──────────────────
        self.wbt_widget = QWidget()
        ww = QVBoxLayout(self.wbt_widget)
        ww.setContentsMargins(0, 4, 0, 0)
        wr = QHBoxLayout()
        self.wbt_edit = QLineEdit()
        self.wbt_edit.setPlaceholderText(
            "Leave blank to auto-detect, or browse to WBT folder…")
        wbtn = QPushButton("Browse Folder…")
        wbtn.clicked.connect(self._browse_wbt_folder)
        wr.addWidget(self.wbt_edit)
        wr.addWidget(wbtn)
        ww.addLayout(wr)
        wbt_note = QLabel(
            "ℹ️  Select the folder containing <b>whitebox_tools.exe</b> — "
            "the plugin will find the executable automatically.")
        wbt_note.setWordWrap(True)
        wbt_note.setStyleSheet("font-size:10px;")
        ww.addWidget(wbt_note)
        eg.addWidget(self.wbt_widget)

        # ── GRASS path widget (shown when GRASS selected) ───────────────
        self.grass_widget = QWidget()
        gw = QVBoxLayout(self.grass_widget)
        gw.setContentsMargins(0, 4, 0, 0)
        gr = QHBoxLayout()
        self.grass_edit = QLineEdit()
        self.grass_edit.setPlaceholderText(
            "Leave blank to auto-detect GRASS from QGIS or PATH…")
        grass_btn = QPushButton("Browse Folder…")
        grass_btn.clicked.connect(self._browse_grass_folder)
        gr.addWidget(self.grass_edit)
        gr.addWidget(grass_btn)
        gw.addLayout(gr)
        grass_note = QLabel(
            "ℹ️  Select the GRASS GIS installation folder "
            "(e.g. <code>C:\\OSGeo4W\\apps\\grass\\grass84</code>). "
            "Leave blank to auto-detect.")
        grass_note.setWordWrap(True)
        grass_note.setStyleSheet("font-size:10px;")
        gw.addWidget(grass_note)
        eg.addWidget(self.grass_widget)
        self.grass_widget.setVisible(False)

        # ── TauDEM folder widget ──────────────────────────────────────────
        self.taudem_widget = QWidget()
        tw = QVBoxLayout(self.taudem_widget)
        tw.setContentsMargins(0, 4, 0, 0)

        # TauDEM exe folder row
        tr = QHBoxLayout()
        self.taudem_edit = QLineEdit()
        self.taudem_edit.setPlaceholderText(
            "TauDEM5Exe folder (auto-detected if blank)…")
        taudem_btn = QPushButton("…")
        taudem_btn.setStyleSheet("padding:3px 2px;")
        taudem_btn.setFixedWidth(40)
        taudem_btn.clicked.connect(self._browse_taudem_folder)
        tr.addWidget(QLabel("TauDEM exe:"))
        tr.addWidget(self.taudem_edit, 1)
        tr.addWidget(taudem_btn)
        tw.addLayout(tr)

        # mpiexec path row
        mr = QHBoxLayout()
        self.mpiexec_edit = QLineEdit()
        self.mpiexec_edit.setPlaceholderText(
            "mpiexec.exe path (auto-detected if blank)…")
        mpi_btn = QPushButton("…")
        mpi_btn.setStyleSheet("padding:3px 2px;")
        mpi_btn.setFixedWidth(40)
        mpi_btn.clicked.connect(self._browse_mpiexec)
        mr.addWidget(QLabel("mpiexec:"))
        mr.addWidget(self.mpiexec_edit, 1)
        mr.addWidget(mpi_btn)
        tw.addLayout(mr)

        taudem_note = QLabel(
            "ℹ️  Leave blank to auto-detect. "
            "If mpiexec not found, browse to its location "
            "(e.g. C:\\Program Files\\Microsoft MPI\\Bin\\mpiexec.exe).")
        taudem_note.setWordWrap(True)
        taudem_note.setStyleSheet("font-size:10px;")
        tw.addWidget(taudem_note)
        self.taudem_widget.setLayout(tw)
        eg.addWidget(self.taudem_widget)
        self.taudem_widget.setVisible(False)


        lay.addWidget(eng_g)

        left.addStretch()
        lay = right         # right column: parameters + outputs

        # ── Phase 1 Parameters ─────────────────────────────────────────────
        par_g = QGroupBox("⚙️  Phase 1 Parameters")
        pf = QFormLayout(par_g)

        # Min catchment area
        self.use_area_check = QCheckBox(
            "Use minimum catchment area (ha) instead of cell count")
        self.use_area_check.toggled.connect(self._toggle_area_mode)
        pf.addRow("Stream extraction:", self.use_area_check)

        self.min_area_spin = QDoubleSpinBox()
        self.min_area_spin.setRange(0.01, 999999)
        self.min_area_spin.setValue(50.0)
        self.min_area_spin.setDecimals(2)
        self.min_area_spin.setSuffix(" ha")
        self.min_area_spin.setEnabled(False)
        pf.addRow("Min catchment area:", self.min_area_spin)

        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(1, 99999999)
        self.threshold_spin.setValue(10000)
        self.threshold_spin.setDecimals(0)
        self.threshold_spin.setSingleStep(1000)
        self.threshold_spin.setSuffix(" cells")
        pf.addRow("OR cell threshold:", self.threshold_spin)

        area_note = QLabel(
            "💡 Lower threshold = denser streams (more subbasins).   "
            "Example: 50 ha, 1 m DEM → 500,000 cells.")
        area_note.setWordWrap(True)
        pf.addRow("", area_note)

        # Fill depressions
        self.fix_flat_check = QCheckBox("Fix flat areas?")
        self.fix_flat_check.setChecked(True)
        pf.addRow("Fill depressions:", self.fix_flat_check)

        self.flat_spin = QDoubleSpinBox()
        self.flat_spin.setRange(0, 1)
        self.flat_spin.setValue(0.001)
        self.flat_spin.setDecimals(4)
        self.flat_spin.setSingleStep(0.001)
        pf.addRow("Flat increment (z units):", self.flat_spin)

        # D8 / Accum
        self.esri_check = QCheckBox("Use ESRI pointer scheme")
        pf.addRow("D8 Pointer:", self.esri_check)

        self.log_check = QCheckBox("Log-transform flow accumulation output?")
        pf.addRow("Flow Accumulation:", self.log_check)

        # All-DEM subbasins (moved here from Phase 2: needs no outlet)
        self.alldem_check = QCheckBox(
            "Create All-DEM subbasins (area, longest flow path, slopes)")
        self.alldem_check.setChecked(True)
        self.alldem_check.setToolTip(
            "Builds WBT_AllDEM_Subbasins.shp for the whole DEM at the end of "
            "Phase 1.\nPhase 2 reuses these subbasins. Untick for a faster "
            "streams-only run.")
        self.alldem_check.toggled.connect(self._on_alldem_toggled)
        pf.addRow("Subbasins:", self.alldem_check)

        lay.addWidget(par_g)

        # ── Phase 1 Output Layers ──────────────────────────────────────────
        lay.addWidget(
            self._build_outputs_group(
                "Phase 1 Outputs — Add to map after run",
                self.PHASE1_OUTPUTS,
                key_set=None))

        right.addStretch()
        lay = root

        # ── Phase 1 action bar (inside tab) ───────────────────────────────
        from qgis.PyQt.QtWidgets import QFrame
        sep1 = QFrame(); sep1.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(sep1)
        p1_bar = QHBoxLayout()
        self.p1_btn = QPushButton("▶  Run Stream Delineation")
        self.p1_btn.clicked.connect(self.on_run_phase1)
        self.p1_progress = QProgressBar()
        self.p1_progress.setRange(0, 100)
        self.p1_progress.setTextVisible(True)
        self.p1_progress.setFixedHeight(18)
        self.p1_load_btn = QPushButton("🗺  Load Phase 1 Layers")
        self.p1_load_btn.setEnabled(False)
        self.p1_load_btn.clicked.connect(lambda: self.on_load_layers(phase=1))
        p1_bar.addWidget(self.p1_btn)
        p1_bar.addWidget(self.p1_progress, 1)
        p1_bar.addWidget(self.p1_load_btn)
        lay.addLayout(p1_bar)

        return inner

    def _toggle_dem(self, map_mode):
        self.dem_src_file.setChecked(not map_mode)
        self.dem_combo.setVisible(map_mode)
        self.dem_file_w.setVisible(not map_mode)

    def _toggle_area_mode(self, use_area):
        self.min_area_spin.setEnabled(use_area)
        self.threshold_spin.setEnabled(not use_area)

    # ══════════════════════════════════════════════════ Phase 2 tab ══
    def _build_phase2_tab(self):
        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)
        cols = QHBoxLayout()
        cols.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(6)
        right = QVBoxLayout()
        right.setSpacing(6)
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        root.addLayout(cols, 1)
        lay = left          # left column: mode + outlet picking

        # Banner
        self.p2_banner = QLabel(
            "⏳  Run Phase 1 first. After the stream network appears on the map,\n"
            "    place outlet point(s) on the stream, then come back here to run Phase 2.")
        self.p2_banner.setWordWrap(True)

        lay.addWidget(self.p2_banner)

        # ── Outlet input ───────────────────────────────────────────────────
        self.outlet_section = QWidget()
        ol = QVBoxLayout(self.outlet_section)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(6)

        out_g = QGroupBox(
            "Outlet Point Layer  (place points on the stream network)")
        og = QVBoxLayout(out_g)

        # ── Map-click picking row ──────────────────────────────────────────
        pick_row = QHBoxLayout()
        self.pick_btn = QPushButton("📍 Pick Outlets on Map")
        self.pick_btn.setToolTip(
            "Click on the stream network in the QGIS canvas to add outlet points")
        self.pick_btn.clicked.connect(self._start_outlet_picking)
        self.done_pick_btn = QPushButton("✅ Done Picking")
        self.done_pick_btn.setEnabled(False)
        self.done_pick_btn.clicked.connect(self._stop_outlet_picking)
        self.clear_outlets_btn = QPushButton("🗑 Clear Points")
        self.clear_outlets_btn.clicked.connect(self._clear_outlet_points)
        pick_row.addWidget(self.pick_btn)
        pick_row.addWidget(self.done_pick_btn)
        pick_row.addWidget(self.clear_outlets_btn)
        pick_row.addStretch()
        og.addLayout(pick_row)

        self.outlet_point_label = QLabel("No outlet points picked yet.")
        self.outlet_point_label.setStyleSheet("color:#666;font-size:10px;")
        og.addWidget(self.outlet_point_label)

        pick_note = QLabel(
            "💡 Click <b>Pick Outlets on Map</b>, then click directly on the stream "
            "network. Multiple clicks = multiple outlets. Click <b>Done Picking</b> "
            "when finished — or select an existing point layer below.")
        pick_note.setWordWrap(True)
        pick_note.setStyleSheet(
            "font-size:10px;color:#444;background:#f0f4f8;"
            "border:1px solid #ccd;border-radius:3px;padding:5px;")
        og.addWidget(pick_note)

        osrc_row = QHBoxLayout()
        self.out_src_map = QCheckBox("From map layers")
        self.out_src_file = QCheckBox("From file")
        self.out_src_map.setChecked(True)
        self.out_src_map.toggled.connect(self._toggle_outlet)
        self.out_src_file.toggled.connect(
            lambda v: self.out_src_map.setChecked(not v))
        osrc_row.addWidget(self.out_src_map)
        osrc_row.addWidget(self.out_src_file)
        osrc_row.addStretch()
        og.addLayout(osrc_row)

        self.outlet_combo = QgsMapLayerComboBox()
        self.outlet_combo.setFilters(QgsMapLayerProxyModel.Filter.PointLayer)
        self.outlet_combo.setShowCrs(True)
        og.addWidget(self.outlet_combo)

        self.outlet_file_w = QWidget()
        ofr = QHBoxLayout(self.outlet_file_w)
        ofr.setContentsMargins(0, 0, 0, 0)
        self.outlet_edit = QLineEdit()
        self.outlet_edit.setPlaceholderText("Path to outlet .shp …")
        ob = QPushButton("Browse…")
        ob.clicked.connect(
            lambda: self._browse_file(
                self.outlet_edit,
                "Shapefiles (*.shp)"))
        ofr.addWidget(self.outlet_edit)
        ofr.addWidget(ob)
        og.addWidget(self.outlet_file_w)
        self.outlet_file_w.setVisible(False)
        ol.addWidget(out_g)
        lay.addWidget(self.outlet_section)
        left.addStretch()

        # right column: snapping, options, parameters, outputs
        self.outlet_section_b = QWidget()
        ol = QVBoxLayout(self.outlet_section_b)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(6)

        # ── Snap distance ──────────────────────────────────────────────────
        snap_g = QGroupBox("Outlet Snapping  (Step 6)")
        sf = QFormLayout(snap_g)
        self.snap_spin = QDoubleSpinBox()
        self.snap_spin.setRange(1, 10000)
        self.snap_spin.setValue(50)
        self.snap_spin.setDecimals(1)
        self.snap_spin.setSuffix(" map units")
        sf.addRow("Max snap distance:", self.snap_spin)
        snap_note = QLabel(
            "💡 Must be larger than DEM cell size. Moves outlet onto nearest stream cell.")
        snap_note.setWordWrap(True)
        sf.addRow("", snap_note)
        ol.addWidget(snap_g)

        # ── Optional steps ─────────────────────────────────────────────────
        opt_g = QGroupBox("Optional Steps")
        of = QFormLayout(opt_g)
        self.run_unnest_check = QCheckBox(
            "Run UnnestBasins (complete watershed per outlet)")
        self.run_unnest_check.setChecked(True)
        of.addRow("", self.run_unnest_check)
        self.run_lfp_check = QCheckBox(
            "Run LongestFlowPath for whole watershed")
        self.run_lfp_check.setChecked(True)
        of.addRow("", self.run_lfp_check)
        ol.addWidget(opt_g)

        lay = right
        lay.addWidget(self.outlet_section_b)

        # ── Phase 2 Parameters (ESRI pointer — shared with phase1) ────────
        p2par_g = QGroupBox("⚙️  Phase 2 Parameters")
        p2f = QFormLayout(p2par_g)
        self.p2_esri_note = QLabel(
            "D8 pointer scheme is shared with Phase 1 setting above.\n"
            "Re-run Phase 1 first if you change the scheme.")
        self.p2_esri_note.setWordWrap(True)
        p2f.addRow("", self.p2_esri_note)
        lay.addWidget(p2par_g)

        # ── Phase 2 Output Layers ──────────────────────────────────────────
        KEY = {"WBT_ExtractStreams_vector.shp", "outlet_snapped.shp",
               "WBT_Watershed_Boundary.shp", "WBT_LongestFlowPath.shp",
               "WBT_Subbasins_Info.shp"}
        self.p2_outputs_group = self._build_outputs_group(
            "Phase 2 Outputs — Add to map after run",
            self.PHASE2_OUTPUTS, key_set=KEY)
        lay.addWidget(self.p2_outputs_group)

        # ── Status ─────────────────────────────────────────────────────────
        self.p2_status = QLabel("Phase 1 not yet run.")
        self.p2_status.setWordWrap(True)
        lay.addWidget(self.p2_status)

        right.addStretch()
        lay = root

        # ── Phase 2 action bar (inside tab) ───────────────────────────────
        from qgis.PyQt.QtWidgets import QFrame as _QF2
        sep2 = _QF2(); sep2.setFrameShape(_QF2.Shape.HLine)
        lay.addWidget(sep2)
        p2_bar_lay = QHBoxLayout()
        self.p2_btn = QPushButton("▶  Run Catchment Delineation")
        self.p2_btn.setEnabled(False)
        self.p2_btn.clicked.connect(self.on_run_phase2)
        self.p2_progress = QProgressBar()
        self.p2_progress.setRange(0, 100)
        self.p2_progress.setTextVisible(True)
        self.p2_progress.setFixedHeight(18)
        self.p2_load_btn = QPushButton("🗺  Load Phase 2 Layers")
        self.p2_load_btn.setEnabled(False)
        self.p2_load_btn.clicked.connect(lambda: self.on_load_layers(phase=2))
        p2_bar_lay.addWidget(self.p2_btn)
        p2_bar_lay.addWidget(self.p2_progress, 1)
        p2_bar_lay.addWidget(self.p2_load_btn)
        lay.addLayout(p2_bar_lay)

        return inner

    def _on_alldem_toggled(self, checked):
        """All-DEM output can only be loaded when Phase 1 creates it."""
        chk = self._out_checks.get("WBT_AllDEM_Subbasins.shp")
        if chk is not None:
            chk.setEnabled(checked)
            if not checked:
                chk.setChecked(False)

    def _toggle_outlet(self, map_mode):
        self.out_src_file.setChecked(not map_mode)
        self.outlet_combo.setVisible(map_mode)
        self.outlet_file_w.setVisible(not map_mode)

    # ══════════════════════════════════════════════ Map-click outlet ══
    def _start_outlet_picking(self):
        """Activate QgsMapToolEmitPoint so user can click outlets on canvas."""
        canvas = self.iface.mapCanvas()
        self._prev_map_tool = canvas.mapTool()
        self._map_tool = QgsMapToolEmitPoint(canvas)
        self._map_tool.canvasClicked.connect(self._on_canvas_clicked)
        canvas.setMapTool(self._map_tool)
        self.pick_btn.setEnabled(False)
        self.done_pick_btn.setEnabled(True)

        canvas_crs = canvas.mapSettings().destinationCrs().authid()
        dem_crs = self._dem_crs.authid() if self._dem_crs and self._dem_crs.isValid() \
            else "unknown"
        crs_note = ""
        if canvas_crs != dem_crs and dem_crs != "unknown":
            crs_note = f" ⚠️ Canvas CRS ({canvas_crs}) ≠ DEM CRS ({dem_crs}) — will reproject on save."
        self.outlet_point_label.setText(
            f"🖱️  Click on the stream network to add outlet points…{crs_note}")
        self.outlet_point_label.setStyleSheet(
            "color:#1a5276;font-size:10px;font-weight:bold;")
        # Minimise dialog so canvas is accessible
        self.showMinimized()

    def _on_canvas_clicked(self, point, button):
        """Receive a canvas click, confirm save, and ask to add more or finish."""
        from qgis.PyQt.QtCore import Qt
        if button != Qt.MouseButton.LeftButton:
            return

        # Temporarily disconnect to avoid double-fire during dialog
        self._map_tool.canvasClicked.disconnect(self._on_canvas_clicked)

        n_before = len(self._outlet_points)
        msg = QMessageBox(self)
        msg.setWindowTitle("Outlet Point")
        msg.setText(
            f"Point at:\n  X: {point.x():.3f}\n  Y: {point.y():.3f}\n\n"
            f"Points saved so far: {n_before}")
        msg.setInformativeText(
            "Yes  — save this point and finish picking\n"
            "Add  — save this point and pick another\n"
            "No   — discard this point and pick again")
        btn_yes = msg.addButton("Yes — Save && Finish", QMessageBox.ButtonRole.AcceptRole)
        btn_add = msg.addButton(
            "Add — Save && Continue",
            QMessageBox.ButtonRole.ActionRole)
        msg.addButton("No — Discard && Continue", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_add)
        msg.exec()
        clicked = msg.clickedButton()

        if clicked == btn_yes:
            # Save point and finish
            self._outlet_points.append(point)
            self._update_outlet_scratch_layer()
            self._stop_outlet_picking()

        elif clicked == btn_add:
            # Save point and keep picking
            self._outlet_points.append(point)
            n = len(self._outlet_points)
            self.outlet_point_label.setText(
                f"📍 {n} point{'s' if n != 1 else ''} saved — click map to add more")
            self.outlet_point_label.setStyleSheet(
                "color:#1e8449;font-size:10px;font-weight:bold;")
            self._update_outlet_scratch_layer()
            self._map_tool.canvasClicked.connect(self._on_canvas_clicked)

        else:  # No — discard and keep picking
            n = len(self._outlet_points)
            self.outlet_point_label.setText(
                f"Point discarded — click again to pick ({n} saved so far)")
            self.outlet_point_label.setStyleSheet(
                "color:#b7770d;font-size:10px;font-weight:bold;")
            self._map_tool.canvasClicked.connect(self._on_canvas_clicked)

    def _outlet_layer_is_valid(self):
        """Safely check if the outlet scratch layer still exists in C++ and project."""
        if self._outlet_layer is None:
            return False
        try:
            lid = self._outlet_layer.id()
            return bool(QgsProject.instance().mapLayer(lid))
        except RuntimeError:
            self._outlet_layer = None
            return False

    def _update_outlet_scratch_layer(self):
        """Keep a visible scratch layer on the map showing picked outlets."""
        from qgis.core import QgsVectorLayer, QgsFeature, QgsGeometry
        # Remove old scratch layer safely
        if self._outlet_layer_is_valid():
            try:
                QgsProject.instance().removeMapLayer(self._outlet_layer.id())
            except RuntimeError:
                pass
        self._outlet_layer = None

        # Points from QgsMapToolEmitPoint are in canvas CRS — use canvas CRS for display
        canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        crs_str = canvas_crs.authid()

        lyr = QgsVectorLayer(
            f"Point?crs={crs_str}",
            "Outlet Points (picked)",
            "memory")
        pr = lyr.dataProvider()
        pr.addAttributes([QgsField("id", _FIELD_INT)])
        lyr.updateFields()
        feats = []
        for i, pt in enumerate(self._outlet_points, 1):
            f = QgsFeature()
            f.setGeometry(QgsGeometry.fromPointXY(pt))
            f.setAttributes([i])
            feats.append(f)
        pr.addFeatures(feats)
        lyr.updateExtents()
        QgsProject.instance().addMapLayer(lyr)
        self._outlet_layer = lyr
        # Track it so it gets unloaded with other layers
        if lyr.id() not in self._loaded_layer_ids:
            self._loaded_layer_ids.append(lyr.id())

    def _stop_outlet_picking(self):
        """Deactivate map tool and restore previous tool."""
        # Safely disconnect signal — may already be disconnected if called from
        # Cancel
        try:
            self._map_tool.canvasClicked.disconnect(self._on_canvas_clicked)
        except (RuntimeError, TypeError):
            pass  # signal already disconnected
        canvas = self.iface.mapCanvas()
        if self._prev_map_tool:
            canvas.setMapTool(self._prev_map_tool)
        else:
            canvas.unsetMapTool(self._map_tool)
        self._map_tool = None
        self.pick_btn.setEnabled(True)
        self.done_pick_btn.setEnabled(False)
        n = len(self._outlet_points)
        if n == 0:
            self.outlet_point_label.setText("No outlet points picked.")
            self.outlet_point_label.setStyleSheet("color:#666;font-size:10px;")
        else:
            self.outlet_point_label.setText(
                f"✅ {n} outlet point{'s' if n != 1 else ''} ready for Phase 2.")
            self.outlet_point_label.setStyleSheet(
                "color:#1e8449;font-size:10px;font-weight:bold;")
        self._restore_window()

    def _clear_outlet_points(self):
        self._outlet_points.clear()
        if self._outlet_layer_is_valid():
            try:
                QgsProject.instance().removeMapLayer(self._outlet_layer.id())
            except RuntimeError:
                pass
        self._outlet_layer = None
        self.outlet_point_label.setText("Outlet points cleared.")
        self.outlet_point_label.setStyleSheet("color:#666;font-size:10px;")

    def _save_picked_outlets_to_shp(self, output_dir):
        """
        Write picked outlet points to a shapefile.
        Points from QgsMapToolEmitPoint are in canvas CRS — reproject to DEM CRS.
        Returns path on success, '' on failure.
        """
        if not self._outlet_points:
            return ""

        canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        dem_crs = self._dem_crs if (self._dem_crs and self._dem_crs.isValid()) \
            else canvas_crs

        from qgis.core import (QgsCoordinateTransform)

        # Build reprojection transform (canvas → DEM)
        need_reproject = (canvas_crs.authid() != dem_crs.authid())
        if need_reproject:
            xform = QgsCoordinateTransform(
                canvas_crs, dem_crs, QgsProject.instance())
            self.append_log(
                f"  Reprojecting outlet points: {canvas_crs.authid()} → "
                f"{dem_crs.authid()}", "INFO")
        else:
            xform = None

        lyr = QgsVectorLayer(
            f"Point?crs={dem_crs.authid()}", "outlet_picked", "memory")
        pr = lyr.dataProvider()
        pr.addAttributes([QgsField("id", _FIELD_INT)])
        lyr.updateFields()
        feats = []
        for i, pt in enumerate(self._outlet_points, 1):
            f = QgsFeature()
            if xform:
                try:
                    projected = xform.transform(pt)
                except Exception as e:
                    self.append_log(
                        f"  Point {i} reproject failed: {e} — using original.",
                        "WARNING")
                    projected = pt
            else:
                projected = pt
            f.setGeometry(QgsGeometry.fromPointXY(projected))
            f.setAttributes([i])
            feats.append(f)
        pr.addFeatures(feats)
        out_path = os.path.join(output_dir, "outlet_picked.shp")
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "ESRI Shapefile"
        opts.fileEncoding = "UTF-8"
        try:
            err, _, _, _ = QgsVectorFileWriter.writeAsVectorFormatV3(
                lyr, out_path, QgsCoordinateTransformContext(), opts)
            if err == QgsVectorFileWriter.WriterError.NoError and os.path.exists(out_path):
                return out_path
        except AttributeError:
            pass  # API unavailable in this QGIS version
        # Fallback for older QGIS (< 3.20)
        try:
            err2 = QgsVectorFileWriter.writeAsVectorFormat(
                lyr, out_path, "UTF-8", lyr.crs(), "ESRI Shapefile")
            if err2 == QgsVectorFileWriter.WriterError.NoError and os.path.exists(out_path):
                return out_path
        except (AttributeError, OSError):
            pass  # API unavailable
        return ""

    # ══════════════════════════════════════════════ CRS helper ══
    def _get_dem_crs(self):
        """Return QgsCoordinateReferenceSystem of the currently selected DEM."""
        try:
            if self.dem_src_map.isChecked():
                lyr = self.dem_combo.currentLayer()
                if lyr:
                    return lyr.crs()
            else:
                path = self.dem_edit.text().strip()
                if path and os.path.exists(path):
                    lyr = QgsRasterLayer(path, "tmp_dem_crs_check")
                    if lyr.isValid():
                        return lyr.crs()
        except (AttributeError, RuntimeError):
            pass  # layer may be invalid
        return None

    # ══════════════════════════════════════════════ Outputs group ══
    def _build_outputs_group(self, title, outputs, key_set=None):
        """Build a QGroupBox with output layer checkboxes + quick-select buttons."""
        g = QGroupBox(title)
        vlay = QVBoxLayout(g)

        # Quick-select row
        sel_row = QHBoxLayout()
        sel_row.addWidget(QLabel("Quick select:"))
        for lbl, state in [
                ("✅ All", True), ("☐ None", False), ("⭐ Key", None)]:
            btn = QPushButton(lbl)
            btn.setStyleSheet("font-size:10px;padding:2px 8px;")
            fnames = [f for f, _, _, _ in outputs]
            _state = state
            _key = key_set
            btn.clicked.connect(lambda _, s=_state, fn=fnames, k=_key:
                                self._quick_select_group(s, fn, k))
            sel_row.addWidget(btn)
        sel_row.addStretch()
        vlay.addLayout(sel_row)

        # Checkboxes grid
        grid = QGridLayout()
        grid.setSpacing(4)
        r, c = 0, 0
        for fname, display, ftype, default in outputs:
            icon = "🟦" if ftype == "raster" else "🟩"
            star = " ⭐" if "★" in display else ""
            label = display.replace("★ ", "")
            chk = QCheckBox(f"{icon}  {label}{star}")
            chk.setChecked(default)
            chk.setToolTip(fname)
            chk.setStyleSheet("font-size:10px;")
            self._out_checks[fname] = chk
            grid.addWidget(chk, r, c)
            c += 1
            if c > 1:
                c = 0
                r += 1
        vlay.addLayout(grid)

        legend = QLabel("🟦 Raster    🟩 Vector    ⭐ Recommended key output")
        legend.setStyleSheet("")
        vlay.addWidget(legend)
        return g

    def _quick_select_group(self, state, fnames, key_set):
        for fname in fnames:
            chk = self._out_checks.get(fname)
            if chk and chk.isEnabled():
                if state is None:
                    chk.setChecked(key_set is not None and fname in key_set)
                else:
                    chk.setChecked(bool(state))

    # ══════════════════════════════════════════════════ Steps tab ══
    def _build_steps_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        tb = QTextBrowser()
        tb.setHtml(self._steps_html().replace("{QCT_VERSION}", _plugin_version()))
        tb.setOpenExternalLinks(True)
        lay.addWidget(tb)
        return w

    def _steps_html(self):
        return """
        <style>
          body{font-family:Arial,sans-serif;font-size:11px;}
          h3{color:#2c5f8a;margin:6px 0 2px;}
          .ph{background:#2c5f8a;color:white;padding:4px 10px;
              border-radius:4px;font-weight:bold;margin:8px 0 4px;}
          .s{background:#f0f4f8;border-left:4px solid #2c5f8a;
             margin:3px 0;padding:6px 10px;border-radius:0 4px 4px 0;}
          .n{background:#edfaed;border-left:4px solid #27ae60;
             margin:3px 0;padding:6px 10px;border-radius:0 4px 4px 0;}
          .skip{background:#fef9e7;border-left:4px solid #f0c040;
                margin:3px 0;padding:6px 10px;border-radius:0 4px 4px 0;}
          .num{color:#2c5f8a;font-weight:bold;}
          .nnum{color:#27ae60;font-weight:bold;}
          .snum{color:#b8860b;font-weight:bold;}
          .t{color:#c0392b;font-weight:bold;font-family:monospace;}
          .io{color:#666;font-size:10px;}
          .f{color:#27ae60;font-family:monospace;font-size:10px;line-height:1.7;}
          .auth{color:#999;font-size:10px;}
        </style>
        <h3>QCivilTools – Watershed Delineation (WhiteboxTools) — Two-Phase Workflow</h3>
        <p class="auth">Author: Dat Vu | https://github.com/datmast-cmd | v{QCT_VERSION}</p>

        <div class="ph">⚡ PHASE 1 — DEM Preprocessing, Stream Network &amp; All-DEM Subbasins (Steps 1–6)</div>
        <div class="s"><span class="num">Step 1</span> — Fill Depressions<br>
          <span class="t">FillDepressionsWangAndLiu</span> → WBT_Filled_DEM.tif</div>
        <div class="s"><span class="num">Step 2</span> — D8 Flow Direction<br>
          <span class="t">D8Pointer</span> → WBT_D8_Pointer.tif</div>
        <div class="s"><span class="num">Step 3</span> — D8 Flow Accumulation<br>
          <span class="t">D8FlowAccumulation</span> → WBT_D8_FlowAccumu.tif</div>
        <div class="s"><span class="num">Step 4 ★</span> — Extract Streams<br>
          <span class="t">ExtractStreams</span> → WBT_ExtractStreams.tif<br>
          <span class="io">Threshold from min catchment area (ha) or cell count</span></div>
        <div class="s"><span class="num">Step 5</span> — Vectorize Stream Network<br>
          <span class="t">RasterStreamsToVector</span> → WBT_ExtractStreams_vector.shp<br>
          <span class="io">→ Stream network loaded to map. <b>Place outlet points on the stream then run Phase 2.</b></span></div>
        <div class="n"><span class="nnum">Step 6 ★</span> — All-DEM Subbasins (option, on by default)<br>
          → <b>WBT_AllDEM_Subbasins.shp</b><br>
          <span class="io">All subbasins across the full DEM with AREA, LFP_LEN and slope attributes.</span></div>

        <div class="ph">🎯 PHASE 2 — WITH OUTLET (Steps 6–12)</div>
        <div class="s"><span class="num">Step 6</span> — Snap Pour Points<br>
          <span class="t">JensonSnapPourPoints</span> → outlet_snapped.shp</div>
        <div class="s"><span class="num">Step 7</span> — Delineate Watershed<br>
          <span class="t">Watershed</span> → WBT_Watershed.tif</div>
        <div class="s"><span class="num">Step 8</span> — Vectorize Watershed<br>
          <span class="t">RasterToVectorPolygons</span> → WBT_Watershed_Boundary.shp</div>
        <div class="s"><span class="num">Step 9</span> — Unnested Basins (optional)<br>
          <span class="t">UnnestBasins</span> → WBT_UnnestBasins_1.tif…</div>
        <div class="s"><span class="num">Step 10</span> — Longest Flow Path — whole watershed (optional)<br>
          <span class="t">LongestFlowpath</span> → WBT_LongestFlowPath.shp</div>
        <div class="n"><span class="nnum">Step 11 ★</span> — Subbasins inside Watershed<br>
          <span class="t">Subbasins + mask</span> → WBT_Subbasins.tif</div>
        <div class="n"><span class="nnum">Step 12 ★</span> — Subbasin Info Shapefile (watershed-masked)<br>
          → <b>WBT_Subbasins_Info.shp</b></div>
        """

    # ════════════════════════════════════════════════════ Log tab ══
    def _build_log_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.log_text = QTextEdit()
        # Keep the log bounded so a very chatty run can never exhaust memory
        self.log_text.document().setMaximumBlockCount(3000)
        self.log_text.setReadOnly(True)
        self.log_text.setStyleSheet(
            "QTextEdit{background:#1e1e1e;color:#d4d4d4;"
            "font-family:monospace;font-size:10px;}")
        lay.addWidget(self.log_text)
        clr = QPushButton("Clear Log")
        clr.clicked.connect(self.log_text.clear)
        lay.addWidget(clr)
        return w

    # ════════════════════════════════════════════════════ Helpers ══
    def _browse_file(self, edit, filt):
        p, _ = QFileDialog.getOpenFileName(self, "Select File", "", filt)
        if p:
            edit.setText(p)

    def _on_engine_changed(self, _checked=None):
        self.wbt_widget.setVisible(self.rb_wbt.isChecked())
        self.taudem_widget.setVisible(self.rb_taudem.isChecked())
        self.grass_widget.setVisible(self.rb_grass.isChecked())
        # Scroll the Phase 1 help to the selected engine's install instructions
        if _checked and getattr(self, "help_browser", None) is not None \
                and self.tabs.currentIndex() == 0:
            anchor = ("eng_taudem" if self.rb_taudem.isChecked()
                      else "eng_grass" if self.rb_grass.isChecked()
                      else "eng_wbt")
            self.help_browser.scrollToAnchor(anchor)

    def _browse_wbt_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Select WhiteboxTools Folder")
        if folder:
            self.wbt_edit.setText(folder)

    def _browse_taudem_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Select TauDEM Folder")
        if folder:
            self.taudem_edit.setText(folder)

    def _browse_mpiexec(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select mpiexec executable", "",
            "Executables (mpiexec.exe mpiexec);;All files (*)")
        if path:
            self.mpiexec_edit.setText(path)

    def _browse_grass_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Select GRASS GIS Installation Folder")
        if folder:
            self.grass_edit.setText(folder)

    def _get_engine(self):
        """Return 'wbt' or 'grass'."""
        if self.rb_taudem.isChecked():
            return "taudem"
        if self.rb_grass.isChecked():
            return "grass"
        return "wbt"

    def _browse_output_dir(self):
        p = QFileDialog.getExistingDirectory(self, "Select Output Directory")
        if p:
            self.output_dir_edit.setText(p)

    def _clean_source_path(self, source: str) -> str:
        if not source:
            return ""
        for sep in ("|", "?"):
            if sep in source:
                source = source.split(sep)[0]
        return source.strip()

    def _get_dem_path(self):
        if self.dem_src_map.isChecked():
            lyr = self.dem_combo.currentLayer()
            if not lyr:
                return ""
            src = self._clean_source_path(lyr.source())
            if src and not os.path.exists(src):
                # Try stripping URI params
                for sep in ("?", " "):
                    part = src.split(sep)[0].strip()
                    if part and os.path.exists(part):
                        return part
            return src
        return self.dem_edit.text().strip()

    def _dem_path_is_valid(self, path):
        """Return True if path is a real file OR a GDAL virtual path."""
        if not path:
            return False
        # GDAL virtual filesystem paths — valid even without os.path.exists
        if path.startswith(("/vsizip/", "/vsicurl/", "/vsimem/",
                            "/vsis3/", "/vsigs/", "/vsiaz/", "/vsitar/")):
            return True
        return os.path.exists(path)

    def _get_outlet_path(self):
        if self.out_src_map.isChecked():
            lyr = self.outlet_combo.currentLayer()
            if not lyr:
                return ""
            src = self._clean_source_path(lyr.source())
            if not src or not os.path.exists(src):
                return self._save_layer_to_temp(lyr)
            return src
        return self.outlet_edit.text().strip()

    def _save_layer_to_temp(self, lyr):
        out_dir = self._get_output_dir() or self._output_dir
        if not out_dir:
            QMessageBox.warning(
                self,
                "Output Dir Required",
                "Please set an output directory before selecting a memory layer as outlet.")
            return ""
        tmp_path = os.path.join(out_dir, "_tmp_outlet_input.shp")
        try:
            from qgis.core import QgsVectorFileWriter, QgsCoordinateTransformContext
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = "ESRI Shapefile"
            opts.fileEncoding = "UTF-8"
            err, msg, _, _ = QgsVectorFileWriter.writeAsVectorFormatV3(
                lyr, tmp_path, QgsCoordinateTransformContext(), opts)
            if err == QgsVectorFileWriter.WriterError.NoError and os.path.exists(tmp_path):
                return tmp_path
            err2 = QgsVectorFileWriter.writeAsVectorFormat(
                lyr, tmp_path, "UTF-8", lyr.crs(), "ESRI Shapefile")
            if err2 == QgsVectorFileWriter.WriterError.NoError and os.path.exists(
                    tmp_path):
                return tmp_path
        except Exception as e:
            self._log(f"Could not save scratch layer: {e}", "WARNING")
        QMessageBox.warning(
            self,
            "Layer Save Failed",
            "Could not save the scratch/memory outlet layer to disk.\n"
            "Please save your outlet layer as a shapefile first.")
        return ""

    def _get_output_dir(self):
        """Return output dir. Creates a temp dir if field is blank."""
        val = self.output_dir_edit.text().strip()
        if val:
            self._using_temp = False
            return val
        # Auto temp folder
        if not self._temp_dir or not os.path.exists(self._temp_dir):
            import tempfile, time
            ts = int(time.time())
            self._temp_dir = os.path.join(
                tempfile.gettempdir(),
                f"qct_watershed_{ts}")
            os.makedirs(self._temp_dir, exist_ok=True)
        self._using_temp = True
        return self._temp_dir

    def _get_wbt_path(self):
        """Return path to whitebox_tools exe. If user gave a folder, find exe inside it."""
        import platform
        val = self.wbt_edit.text().strip()
        if not val:
            return None
        # If it's already pointing to the exe file, return as-is
        if os.path.isfile(val):
            return val
        # Treat as folder — look for the exe inside
        if os.path.isdir(val):
            exe_name = "whitebox_tools.exe" if platform.system() == "Windows" else "whitebox_tools"
            # Check folder itself, then one level deep (e.g.
            # WBT/WBT/whitebox_tools.exe)
            for candidate in [
                os.path.join(val, exe_name),
                os.path.join(val, "WBT", exe_name),
            ]:
                if os.path.isfile(candidate):
                    return candidate
            self.append_log(
                f"WBT folder selected but '{exe_name}' not found inside '{val}'. "
                "Check the folder contains the WhiteboxTools binary.", "WARNING")
        return val  # pass through and let processor handle / error

    def _set_busy(self, busy, phase=None):
        """Disable/enable buttons. phase=1 or 2 indicates which phase is running."""
        if self.p1_btn:
            self.p1_btn.setEnabled(not busy)
        if self.p2_btn:
            self.p2_btn.setEnabled(not busy and self._phase1_done)
        self.cancel_btn.setEnabled(busy)
        if self.p1_load_btn:
            self.p1_load_btn.setEnabled(not busy)
        if self.p2_load_btn:
            self.p2_load_btn.setEnabled(not busy)
        # Point shared aliases to the active phase
        if phase == 1 and self.p1_progress:
            self.progress_bar = self.p1_progress
            self.load_btn = self.p1_load_btn
        elif phase == 2 and self.p2_progress:
            self.progress_bar = self.p2_progress
            self.load_btn = self.p2_load_btn

    # ═══════════════════════════════════════════════════ Actions ══
    def on_run_phase1(self):
        dem_path = self._get_dem_path()
        output_dir = self._get_output_dir()

        if not self._dem_path_is_valid(dem_path):
            QMessageBox.warning(
                self,
                "Input Error",
                "Please select a valid DEM raster. "
                "If using From map layers, ensure the layer is a file-based "
                "raster (GeoTIFF etc), not a virtual or WMS layer. "
                "Use From file to browse directly to the .tif file."
            )
            return

        # If DEM is a GDAL virtual path (e.g. /vsizip/) extract to real file
        if dem_path and dem_path.startswith(("/vsizip/", "/vsicurl/",
                                             "/vsimem/", "/vsitar/")):
            self.status_label.setText("Extracting DEM from archive…")
            try:
                from osgeo import gdal as _gdal_ex
                extracted = os.path.join(output_dir, "_dem_extracted.tif")
                _ds_in = _gdal_ex.Open(dem_path)
                _gdal_ex.GetDriverByName("GTiff").CreateCopy(
                    extracted, _ds_in, options=["COMPRESS=LZW"])
                _ds_in = None
                dem_path = extracted
                self.status_label.setText(
                    f"DEM extracted → {os.path.basename(extracted)}")
            except Exception as _ex:
                QMessageBox.warning(
                    self, "Extraction Error",
                    f"Could not extract DEM from archive:\n{_ex}\n\n"
                    "Export the layer to a GeoTIFF file first.")
                return

        # Unload all layers from previous run before re-running
        self._unload_tracked_layers()

        import time as _time
        self._phase1_run_time = _time.time()

        os.makedirs(output_dir, exist_ok=True)
        self._output_dir = output_dir
        self._dem_crs = self._get_dem_crs()   # capture CRS for all output loading

        params = {
            "dem_path": dem_path,
            "output_dir": output_dir,
            "engine": self._get_engine(),
            "wbt_path": self._get_wbt_path(),
            "taudem_path":   self.taudem_edit.text().strip(),
            "mpiexec_path":  self.mpiexec_edit.text().strip(),
            "grass_path": self.grass_edit.text().strip(),
            "fix_flat": self.fix_flat_check.isChecked(),
            "flat_increment": self.flat_spin.value(),
            "esri_pointer": self.esri_check.isChecked(),
            "log_transform": self.log_check.isChecked(),
            "channel_threshold": self.threshold_spin.value(),
            "min_catchment_area_ha": self.min_area_spin.value()
            if self.use_area_check.isChecked() else 0,
            "alldem_subbasins": self.alldem_check.isChecked(),
        }

        self.log_text.clear()
        self._set_busy(True, phase=1)
        if self.progress_bar:
            self.progress_bar.setValue(0)
        _out_hint = ("(temp)" if self._using_temp
                     else os.path.basename(output_dir))
        self.status_label.setText(f"Phase 1 running… → {_out_hint}")

        proc = self.processor
        proc.log_callback = None
        proc.progress_callback = None
        proc._active_phase = 1

        self.worker = WorkerThread(proc.run_phase1, params)
        self.worker.log_signal.connect(self.append_log)
        if self.progress_bar:
            self.worker.progress_signal.connect(self.progress_bar.setValue)
        self.worker.finished_signal.connect(self.on_phase1_finished)
        proc.log_callback = lambda msg, lvl="INFO": self.worker.log_signal.emit(
            msg, lvl)
        proc.progress_callback = lambda pct: self.worker.progress_signal.emit(
            pct)
        self.worker.start()

    def on_phase1_finished(self, success, message, extra):
        self._set_busy(False)
        if success:
            self._phase1_done = True
            self._streams_path = extra
            self.p2_btn.setEnabled(True)
            self.p1_load_btn.setEnabled(True)
            self.p1_progress.setValue(100)
            self.status_label.setText(
                "✅ Phase 1 done — click 'Load Phase 1 Layers' to view streams, then run Phase 2.")
            self.p2_banner.setText(
                "✅  Phase 1 complete! Outputs saved to disk.\n"
                "    Click '🗺 Load Phase 1 Layers' to add the stream network to the map.\n"
                "    Then:\n"
                "    • Use '📍 Pick Outlets on Map' to click outlet points on the stream, OR\n"
                "    • Select an existing outlet layer.")
            self.p2_status.setText("Phase 1 ✅ complete.")
            QMessageBox.information(
                self, "Phase 1 Complete", "Phase 1 outputs saved.\n\n"
                "Next steps:\n"
                "  1. Tick outputs to load, click '🗺 Load Phase 1 Layers'\n"
                "  2. Inspect the stream network on the map\n"
                "  3. In Phase 2 tab: pick outlet points or select existing layer\n"
                "  4. Click Run Phase 2")
        else:
            self.status_label.setText("❌ Phase 1 error.")
            QMessageBox.critical(self, "Phase 1 Error", message)

    def on_run_phase2(self):
        if not self._phase1_done:
            QMessageBox.warning(
                self,
                "Phase 1 Required",
                "Please run Phase 1 first to generate the stream network.")
            return

        # Unload Phase 2 layers only — keep Phase 1 stream network visible
        self._unload_tracked_layers(phase2_only=True)

        import time as _time
        self._phase2_run_time = _time.time()

        output_dir = self._get_output_dir() or self._output_dir

        # Priority: picked map points > layer/file selection
        if self._outlet_points:
            outlet_path = self._save_picked_outlets_to_shp(output_dir)
            if not outlet_path:
                QMessageBox.warning(
                    self,
                    "Outlet Save Failed",
                    "Could not save picked outlet points to shapefile.\n"
                    "Please check the output directory is writable.")
                return
        else:
            outlet_path = self._get_outlet_path()
            if not outlet_path or not os.path.exists(outlet_path):
                QMessageBox.warning(
                    self, "Input Error", "No outlet points found.\n\n"
                    "Either:\n"
                    "  • Use '📍 Pick Outlets on Map' to click on the stream, OR\n"
                    "  • Select an existing outlet point layer.\n\n"
                    "All-DEM subbasins (no outlet) are created in Phase 1.")
                return
            if os.path.basename(outlet_path).lower(
            ).startswith("outlet_snapped"):
                reply = QMessageBox.question(
                    self, "Check Outlet Layer",
                    "The selected outlet layer appears to be 'outlet_snapped' — "
                    "the output from a previous run.\n\n"
                    "WBT needs your ORIGINAL outlet points (before snapping).\n\n"
                    "Continue anyway?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if reply == QMessageBox.StandardButton.No:
                    return

        params = {
            "outlet_path": outlet_path,
            "output_dir": output_dir,
            "engine": self._get_engine(),
            "wbt_path": self._get_wbt_path(),
            "taudem_path":   self.taudem_edit.text().strip(),
            "mpiexec_path":  self.mpiexec_edit.text().strip(),
            "grass_path": self.grass_edit.text().strip(),
            "esri_pointer": self.esri_check.isChecked(),
            "snap_distance": self.snap_spin.value(),
            "run_unnest": self.run_unnest_check.isChecked(),
            "run_longest_flow": self.run_lfp_check.isChecked(),
        }

        mode_lbl = "outlet → watershed → subbasins"
        self._set_busy(True, phase=2)
        if self.p2_progress:
            self.p2_progress.setValue(0)
        self.status_label.setText(f"Phase 2 running — {mode_lbl}…")

        proc = self.processor
        proc.log_callback = None
        proc.progress_callback = None
        proc._active_phase = 2

        self.worker = WorkerThread(proc.run_phase2_wbt, params)
        self.worker.log_signal.connect(self.append_log)
        if self.progress_bar:
            self.worker.progress_signal.connect(self.progress_bar.setValue)
        self.worker.finished_signal.connect(self._on_phase2_wbt_done)
        proc.log_callback = lambda msg, lvl="INFO": self.worker.log_signal.emit(
            msg, lvl)
        proc.progress_callback = lambda pct: self.worker.progress_signal.emit(
            pct)
        self.worker.start()

    def _on_phase2_wbt_done(self, success, message, ctx):
        if not success:
            self._set_busy(False)
            self.status_label.setText("❌ Phase 2 WBT error.")
            QMessageBox.critical(self, "Phase 2 Error", message)
            return
        self.status_label.setText(
            "Phase 2: building subbasin shapefiles (steps 12–13)…")
        if self.p2_progress:
            self.p2_progress.setValue(max(self.p2_progress.value(), 85))
        self._phase2_ctx = ctx
        QTimer.singleShot(0, self._run_phase2_qgis_deferred)

    def _run_phase2_qgis_deferred(self):
        ctx = getattr(self, "_phase2_ctx", None)
        proc = self.processor
        # Steps 12-13 run on the GUI thread: repaint after every update so the
        # progress bar and log keep moving (user input stays blocked meanwhile).
        from qgis.PyQt.QtCore import QCoreApplication, QEventLoop
        _flags = QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents

        def _gui_log(msg, lvl="INFO"):
            self.append_log(msg, lvl)
            QCoreApplication.processEvents(_flags)

        def _gui_progress(val):
            self.p2_progress.setValue(max(self.p2_progress.value(), int(val)))
            QCoreApplication.processEvents(_flags)

        proc.log_callback = _gui_log
        proc.progress_callback = _gui_progress
        try:
            ok, msg = proc.run_phase2_qgis(ctx)
        except Exception:  # noqa: BLE001  # nosec - phase2 must catch all
            import traceback
            ok = False
            msg = traceback.format_exc()
            self.append_log(msg, "ERROR")
        self._set_busy(False)
        if ok:
            self.p2_progress.setValue(100)
            self.status_label.setText("✅ Catchment delineation complete!")
            self.p2_load_btn.setEnabled(True)
            # Clear outlet points now that run is done — user must re-pick for next run
            self._outlet_points.clear()
            if self._outlet_layer_is_valid():
                try:
                    QgsProject.instance().removeMapLayer(self._outlet_layer.id())
                except RuntimeError:
                    pass
            self._outlet_layer = None
            self.outlet_point_label.setText(
                "✅ Run complete. Pick new outlet points for next run.")
            self.outlet_point_label.setStyleSheet("color:#666;font-size:10px;")
            QMessageBox.information(self, "Complete", msg)
        else:
            self.status_label.setText("❌ Phase 2 QGIS error.")
            QMessageBox.critical(self, "Phase 2 Error", msg)

    def on_cancel(self):
        if self.worker and self.worker.isRunning():
            self.processor.cancel_requested = True
            self.worker.wait(3000)
        self._set_busy(False)
        self.status_label.setText("Cancelled.")

    def _apply_layer_style(self, lyr, fname, ftype):
        """Apply default styles to loaded layers by filename."""
        try:
            from qgis.core import QgsFillSymbol
            fname_lower = fname.lower()

            if ftype == "vector":
                # Stream network — blue line
                if "stream" in fname_lower or "extractstream" in fname_lower:
                    sym = QgsLineSymbol.createSimple(
                        {"color": "0,114,189", "width": "0.5"})
                    lyr.renderer().setSymbol(sym)

                # Watershed boundary — red outline, no fill
                elif "watershed_boundary" in fname_lower:
                    sym = QgsFillSymbol.createSimple({
                        "color": "0,0,0,0",          # transparent fill
                        "outline_color": "220,30,30",
                        "outline_width": "0.7",
                        "outline_style": "solid",
                    })
                    lyr.renderer().setSymbol(sym)

                # Subbasin polygons — grey outline, no fill
                elif "subbasin" in fname_lower or "subbasins" in fname_lower:
                    sym = QgsFillSymbol.createSimple({
                        "color": "0,0,0,0",          # transparent fill
                        "outline_color": "100,100,100",
                        "outline_width": "0.4",
                        "outline_style": "solid",
                    })
                    lyr.renderer().setSymbol(sym)

                # LFP — green line
                elif "longestflowpath" in fname_lower or "lfp" in fname_lower:
                    sym = QgsLineSymbol.createSimple(
                        {"color": "0,160,60", "width": "0.8"})
                    lyr.renderer().setSymbol(sym)

                # Outlet snapped — red marker
                elif "outlet" in fname_lower:
                    from qgis.core import QgsMarkerSymbol
                    sym = QgsMarkerSymbol.createSimple({
                        "name": "circle",
                        "color": "220,30,30",
                        "size": "3",
                    })
                    lyr.renderer().setSymbol(sym)

            lyr.triggerRepaint()

        except (OSError, RuntimeError, AttributeError):
            pass

    def _style_stream_layer(self, lyr):
        self._apply_layer_style(lyr, "extractstreams", "vector")

    def closeEvent(self, event):
        """On close: prompt to delete temp folder if one was used."""
        self.on_cancel()
        if self._using_temp and self._temp_dir                 and os.path.exists(self._temp_dir):
            from qgis.PyQt.QtWidgets import QMessageBox as _QMB
            ans = _QMB.question(
                self,
                "Delete Temporary Files?",
                f"Session used a temporary output folder:\n"
                f"  {self._temp_dir}\n\n"
                "Delete all temporary files now?",
                _QMB.StandardButton.Yes | _QMB.StandardButton.No,
                _QMB.StandardButton.No)
            if ans == _QMB.StandardButton.Yes:
                try:
                    import shutil as _sh
                    _sh.rmtree(self._temp_dir, ignore_errors=True)
                    self._temp_dir = ""
                    self._using_temp = False
                except Exception as _e:
                    _QMB.warning(self, "Delete Error",
                                 f"Could not delete temp folder:\n{_e}")
        super().closeEvent(event)


    def _unload_tracked_layers(self, phase2_only=False):
        """Remove plugin-loaded layers from QGIS. If phase2_only, keep Phase 1 layers."""
        if not self._loaded_layer_ids:
            return
        if phase2_only:
            # Build set of Phase 2 display names for exact matching
            p2_display = {display.lower()
                          for _, display, _, _ in self.PHASE2_OUTPUTS}
            p2_display.update({"outlet points (picked)", "outlet_picked",
                               "outlet snapped"})
            keep = []
            for lid in self._loaded_layer_ids:
                lyr = QgsProject.instance().mapLayer(lid)
                if lyr is None:
                    continue
                name = lyr.name().lower()
                # Keep Phase 1 layers; remove Phase 2 layers
                is_p1 = any(name == d.lower()
                            for _, d, _, _ in self.PHASE1_OUTPUTS)
                is_p2 = any(name == d.lower() for d in p2_display)
                if is_p2 or (not is_p1 and not is_p2):
                    # Remove if definitely Phase 2, or if ambiguous
                    QgsProject.instance().removeMapLayer(lid)
                else:
                    keep.append(lid)
            self._loaded_layer_ids = keep
        else:
            for lid in self._loaded_layer_ids:
                if QgsProject.instance().mapLayer(lid):
                    QgsProject.instance().removeMapLayer(lid)
            self._loaded_layer_ids.clear()
        # Also remove outlet scratch layer
        if self._outlet_layer_is_valid():
            try:
                QgsProject.instance().removeMapLayer(self._outlet_layer.id())
            except RuntimeError:
                pass
        self._outlet_layer = None
        self.iface.mapCanvas().refresh()

    def on_load_layers(self, phase=None):
        """Load outputs for the specified phase (1 or 2), or current tab if None."""
        out = self._get_output_dir() or self._output_dir
        if not out:
            return
        if phase is None:
            phase = 1 if self.tabs.currentIndex() == 0 else 2
        if phase == 1:
            self._load_output_list(self.PHASE1_OUTPUTS, out, self._phase1_run_time)
        else:
            self._load_output_list(self.PHASE2_OUTPUTS, out, self._phase2_run_time)

    @staticmethod
    def _same_file(a, b):
        def norm(p):
            return os.path.normcase(os.path.normpath(os.path.abspath(p)))
        try:
            return norm(a) == norm(b)
        except (TypeError, ValueError):
            return False

    def _find_loaded_layer(self, fpath):
        """A layer already in the project that reads fpath, or None."""
        for lyr in QgsProject.instance().mapLayers().values():
            try:
                src = lyr.source().split("|")[0]
            except (AttributeError, RuntimeError):
                continue
            if src and self._same_file(src, fpath):
                return lyr
        return None

    def _refresh_existing(self, lyr):
        """Reload a layer already in the map instead of adding a duplicate."""
        try:
            lyr.reload()
            lyr.triggerRepaint()
        except (AttributeError, RuntimeError):
            pass
        if lyr.id() not in self._loaded_layer_ids:
            self._loaded_layer_ids.append(lyr.id())

    def _load_output_list(self, outputs, out, run_time=0.0):
        """Load output layers, skipping any file older than run_time (epoch seconds).
        A file already shown in the map is refreshed, never loaded twice."""
        loaded = skipped = stale = existing = 0
        dem_crs = self._dem_crs
        for fname, display, ftype, _ in outputs:
            chk = self._out_checks.get(fname)
            if chk and not chk.isChecked():
                skipped += 1
                continue
            if fname == "WBT_UnnestBasins.tif":
                for i in range(1, 30):
                    fp = os.path.join(out, f"WBT_UnnestBasins_{i}.tif")
                    if not os.path.exists(fp):
                        break
                    if run_time > 0 and os.path.getmtime(fp) < run_time - 30:
                        stale += 1
                        continue
                    _ex = self._find_loaded_layer(fp)
                    if _ex is not None:
                        self._refresh_existing(_ex)
                        existing += 1
                        continue
                    lyr = QgsRasterLayer(fp, f"UnnestBasins_{i}")
                    if lyr.isValid():
                        if dem_crs and dem_crs.isValid():
                            lyr.setCrs(dem_crs)
                        QgsProject.instance().addMapLayer(lyr)
                        self._loaded_layer_ids.append(lyr.id())
                        loaded += 1
                continue
            fpath = os.path.join(out, fname)
            if not os.path.exists(fpath):
                continue
            # Skip if file predates this run (= stale from a previous run)
            # Use 30-second grace period to handle filesystem timestamp rounding
            if run_time > 0 and os.path.getmtime(fpath) < (run_time - 30):
                stale += 1
                continue
            _ex = self._find_loaded_layer(fpath)
            if _ex is not None:
                self._refresh_existing(_ex)
                existing += 1
                continue
            if ftype == "raster":
                lyr = QgsRasterLayer(fpath, display)
            else:
                lyr = QgsVectorLayer(fpath, display, "ogr")
            if lyr.isValid() and ftype != "raster" and lyr.featureCount() == 0:
                self.append_log(
                    f"  {display}: file has 0 features - not loaded "
                    f"(see the Log above for why).", "WARNING")
                continue
            if lyr.isValid():
                if dem_crs and dem_crs.isValid():
                    lyr.setCrs(dem_crs)
                self._apply_layer_style(lyr, fname, ftype)
                QgsProject.instance().addMapLayer(lyr)
                self._loaded_layer_ids.append(lyr.id())
                loaded += 1
        if stale:
            self.append_log(
                f"  {stale} file(s) skipped — not produced in this run.", "WARNING")
        self.iface.mapCanvas().refresh()
        _ex_txt = (f", {existing} already in the map (refreshed, not duplicated)"
                   if existing else "")
        self.append_log(
            f"Loaded {loaded} layer(s) ({skipped} unchecked{_ex_txt}).",
            "SUCCESS")
        QMessageBox.information(
            self,
            "Layers Loaded",
            f"{loaded} layer(s) added to QGIS map.\n({skipped} were unchecked"
            + (f"; {existing} already in the map — refreshed, not duplicated"
               if existing else "") + ".)")

    def _log(self, msg, level="INFO"):
        self.append_log(msg, level)

    def append_log(self, message, level="INFO"):
        colors = {"INFO": "#d4d4d4", "SUCCESS": "#4ec94e",
                  "WARNING": "#f0c060", "ERROR": "#f07070", "STEP": "#60b0f0"}
        icons = {"SUCCESS": "✅", "WARNING": "⚠️", "ERROR": "❌", "STEP": "▶"}
        color = colors.get(level, "#d4d4d4")
        icon = icons.get(level, "•")
        self.log_text.append(
            f'<span style="color:{color};">{icon} {message}</span>')
        cur = self.log_text.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        self.log_text.setTextCursor(cur)
