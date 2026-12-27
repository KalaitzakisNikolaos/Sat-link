"""3D Earth view with satellite orbits, ground stations and TLE import."""

import numpy as np
import urllib.request
import ssl
import json

try:
    import sip
except ImportError:
    sip = None

try:
    import pyvista as pv
    from gui.earth_3d import Earth3DVisualization, _geodetic_to_cartesian_wgs84
    from models.constants import EARTH_RADIUS
    HAS_3D = True
except ImportError:
    HAS_3D = False

_SAT_COLORS = ["red", "#FF4081", "#E040FB", "#7C4DFF", "#536DFE", "#448AFF"]
_GS_COLORS = ["green", "#00E676", "#76FF03", "#64FFDA", "#18FFFF", "#40C4FF"]
_TLE_COLORS = ["#22d3ee", "#a78bfa", "#f472b6", "#facc15", "#34d399", "#fb923c"]

_BUILTIN_TLE_PRESETS = {
    "25544": (
        "ISS (ZARYA)\n"
        "1 25544U 98067A   24001.50000000  .00016717  00000-0  10270-3 0  9002\n"
        "2 25544  51.6400 208.9163 0006703  41.4475  83.1189 15.49560440434827"
    ),
    "20580": (
        "HST (HUBBLE)\n"
        "1 20580U 90037B   24001.50000000  .00001824  00000-0  98123-4 0  9995\n"
        "2 20580  28.4698 118.4210 0002850 312.1450  47.8920 15.09842110645123"
    ),
    "44713": (
        "STARLINK-1007\n"
        "1 44713U 19074A   24001.50000000  .00002140  00000-0  15210-3 0  9991\n"
        "2 44713  53.0538 164.2180 0001420  89.4120 270.7010 15.06391240228410"
    ),
    "24876": (
        "GPS BIIR-2 (PRN 13)\n"
        "1 24876U 97035A   24001.50000000 -.00000045  00000-0  00000+0 0  9998\n"
        "2 24876  55.4412 295.1840 0068120 231.4910 127.8920  2.00562890194125"
    ),
}


def _widget_alive(widget):
    if widget is None:
        return False
    if sip is not None:
        try:
            return not sip.isdeleted(widget)
        except Exception:
            pass
    try:
        widget.isVisible()
        return True
    except RuntimeError:
        return False


def _place_sat(plotter, pos, radius_frac, color, name, label=None, label_name=None):
    sphere = pv.Sphere(radius=EARTH_RADIUS * radius_frac, center=pos)
    plotter.add_mesh(sphere, color=color, opacity=1.0, name=name)
    if label and label_name:
        plotter.add_point_labels(
            [pos],
            [label],
            font_size=20,
            text_color="yellow",
            name=label_name,
        )


def create_3d_tab(mw):
    from PyQt5.QtWidgets import (
        QWidget,
        QVBoxLayout,
        QHBoxLayout,
        QPushButton,
        QLabel,
        QComboBox,
        QCheckBox,
        QFrame,
    )
    from PyQt5.QtCore import Qt, QTimer

    if not HAS_3D:
        fallback = QWidget()
        QVBoxLayout(fallback).addWidget(
            QLabel("3D visualization not available (install pyvista)")
        )
        return fallback

    from models.orbit import create_satellite_from_type

    class _3DContainer(QWidget):
        def resizeEvent(self, e):
            super().resizeEvent(e)
            _reposition_3d_overlay(mw, e)

        def showEvent(self, e):
            super().showEvent(e)
            _reposition_3d_overlay(mw, e)
            QTimer.singleShot(0, lambda: _reposition_3d_overlay(mw, None))

    container = _3DContainer()
    lay = QVBoxLayout(container)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)

    mw.earth_3d = Earth3DVisualization(container)
    lay.addWidget(mw.earth_3d)

    mw._3d_vis_panel = QFrame(container)
    mw._3d_vis_panel.setFrameShape(QFrame.Shape.NoFrame)
    mw._3d_vis_panel.setStyleSheet(
        "\n"
        "        QFrame#visPanel {\n"
        "            background: rgba(20, 20, 30, 0.92);\n"
        "            border-radius: 10px;\n"
        "        }\n"
        "        QCheckBox {\n"
        "            color: rgba(255,255,255,0.9);\n"
        "            font-size: 8pt; font-weight: 600; spacing: 5px;\n"
        "            background: transparent;\n"
        "        }\n"
        "        QCheckBox::indicator {\n"
        "            width: 14px; height: 14px;\n"
        "            border: 2px solid rgba(255,255,255,0.4);\n"
        "            border-radius: 4px;\n"
        "            background: rgba(255,255,255,0.1);\n"
        "        }\n"
        "        QCheckBox::indicator:checked {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:1,y2:1,\n"
        "                stop:0 #6366f1, stop:1 #8b5cf6);\n"
        "            border-color: #6366f1;\n"
        "        }\n"
        "        QCheckBox::indicator:hover { border-color: #818cf8; }\n"
        "        QLabel { color: rgba(255,255,255,0.7); font-size: 7pt; font-weight: 700;\n"
        "                 background: transparent; letter-spacing: 1px; }\n"
        "    "
    )
    mw._3d_vis_panel.setObjectName("visPanel")
    vl = QVBoxLayout(mw._3d_vis_panel)
    vl.setContentsMargins(10, 8, 10, 8)
    vl.setSpacing(3)

    vis_title = QLabel("👁 VISIBILITY")
    vis_title.setStyleSheet(
        "color: rgba(255,255,255,0.9); font-size: 8pt; font-weight: 700; background: transparent;"
    )
    vl.addWidget(vis_title)

    mw._3d_vis_cb_container = QWidget()
    mw._3d_vis_cb_container.setStyleSheet("background: transparent;")
    mw._3d_vis_cb_layout = QVBoxLayout(mw._3d_vis_cb_container)
    mw._3d_vis_cb_layout.setContentsMargins(0, 0, 0, 0)
    mw._3d_vis_cb_layout.setSpacing(2)
    vl.addWidget(mw._3d_vis_cb_container)

    mw._3d_vis_panel.raise_()
    mw._3d_bs_visible = {}
    mw._3d_sat_visible = {}

    overlay = QFrame(container)
    overlay.setFixedHeight(80)
    overlay.setFrameShape(QFrame.Shape.NoFrame)
    overlay.setObjectName("playbackOverlay")
    overlay.setStyleSheet(
        "QFrame#playbackOverlay { background: rgba(20, 20, 30, 0.92); border-radius: 10px; }"
    )
    ol = QVBoxLayout(overlay)
    ol.setContentsMargins(12, 6, 12, 8)
    ol.setSpacing(4)

    btn_css = (
        "\n"
        "        QPushButton {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,\n"
        "                stop:0 rgba(255,255,255,0.85), stop:0.5 rgba(230,230,245,0.75),\n"
        "                stop:1 rgba(200,200,220,0.65));\n"
        "            color: #1e293b; border: 1px solid rgba(255,255,255,0.6);\n"
        "            border-bottom: 2px solid rgba(0,0,0,0.15); border-radius: 8px;\n"
        "            font-size: 13pt; font-weight: 700;\n"
        "            min-width: 38px; min-height: 34px; max-width: 38px; max-height: 34px;\n"
        "            padding: 0px;\n"
        "        }\n"
        "        QPushButton:hover {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,\n"
        "                stop:0 rgba(255,255,255,0.95), stop:1 rgba(220,220,240,0.85));\n"
        "            border: 1px solid rgba(99,102,241,0.5);\n"
        "        }\n"
        "        QPushButton:pressed {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,\n"
        "                stop:0 rgba(180,180,200,0.7), stop:1 rgba(210,210,230,0.8));\n"
        "            border-bottom: 1px solid rgba(0,0,0,0.1); padding-top: 1px;\n"
        "        }\n"
        "    "
    )

    btn_row = QHBoxLayout()
    btn_row.setSpacing(6)

    for icon, tip, cb in (
        ("⏪", "Rewind", lambda: _playback_rewind(mw)),
        ("▶", "Play / Pause", lambda: _playback_play_pause(mw)),
        ("⏩", "Fast-forward", lambda: _playback_fast_forward(mw)),
        ("⏮", "Reset to t = 0", lambda: _playback_reset(mw)),
    ):
        b = QPushButton(icon)
        b.setToolTip(tip)
        b.setStyleSheet(btn_css)
        b.clicked.connect(cb)
        btn_row.addWidget(b)
        if icon == "▶":
            mw.btn_play_pause = b

    btn_row.addSpacing(10)

    speed_lbl = QLabel("Speed")
    speed_lbl.setStyleSheet(
        "color: rgba(255,255,255,0.9); font-weight: 700; font-size: 8pt; background: transparent;"
    )
    btn_row.addWidget(speed_lbl)

    mw.speed_combo = QComboBox()
    mw.speed_combo.addItems(["0.1x", "0.5x", "1x", "2x", "5x", "10x", "50x"])
    mw.speed_combo.setCurrentText("1x")
    mw.speed_combo.setFixedWidth(70)
    mw.speed_combo.setStyleSheet(
        "\n"
        "        QComboBox {\n"
        "            background: rgba(255,255,255,0.8); border: 1px solid rgba(255,255,255,0.5);\n"
        "            border-radius: 6px; padding: 4px 6px; font-size: 8pt; font-weight: 600; color: #1e293b;\n"
        "        }\n"
        "        QComboBox::drop-down { border: none; width: 18px; }\n"
        "        QComboBox QAbstractItemView {\n"
        "            background: white; color: #1e293b; border: 1px solid #e2e8f0; border-radius: 6px;\n"
        "            selection-background-color: #eef2ff;\n"
        "        }\n"
        "    "
    )
    mw.speed_combo.currentTextChanged.connect(lambda t: _on_speed_changed(mw, t))
    btn_row.addWidget(mw.speed_combo)

    btn_row.addSpacing(10)

    tle_css = (
        "\n"
        "        QPushButton {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:1,y2:0,\n"
        "                stop:0 #06b6d4, stop:1 #0891b2);\n"
        "            color: white; border: none; border-radius: 8px;\n"
        "            font-size: 8pt; font-weight: 700; padding: 6px 14px;\n"
        "            min-width: 108px; min-height: 28px;\n"
        "        }\n"
        "        QPushButton:hover {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:1,y2:0,\n"
        "                stop:0 #22d3ee, stop:1 #06b6d4);\n"
        "        }\n"
        "        QPushButton:pressed { background: #0e7490; }\n"
        "    "
    )
    mw.btn_import_tle = QPushButton("🛰 Import TLE")
    mw.btn_import_tle.setToolTip(
        "Import satellite from Two-Line Element (CelesTrak / NORAD / File / Paste)"
    )
    mw.btn_import_tle.setStyleSheet(tle_css)
    mw.btn_import_tle.clicked.connect(lambda: _show_tle_dialog(mw))
    btn_row.addWidget(mw.btn_import_tle)

    btn_row.addStretch()
    ol.addLayout(btn_row)

    mw.time_display_label = QLabel("T = 0 s  (0.0 min)")
    mw.time_display_label.setStyleSheet(
        "font-family: 'Consolas', 'JetBrains Mono', monospace; font-size: 8pt; font-weight: 600; color: rgba(255,255,255,0.9); background: transparent;"
    )
    ol.addWidget(mw.time_display_label)

    overlay.raise_()
    mw._3d_overlay = overlay
    mw._3d_container = container

    if not hasattr(mw, "_tle_satellites"):
        mw._tle_satellites = []
        mw._tle_visible = {}

    mw._3d_needs_full_rebuild = True
    _rebuild_3d_visibility_panel(mw)
    return container


def _reposition_3d_overlay(mw, e=None):
    if hasattr(mw, "_3d_overlay") and hasattr(mw, "_3d_container"):
        if not _widget_alive(mw._3d_container):
            return
        w = max(mw._3d_container.width(), 520)
        h = max(mw._3d_container.height(), 200)
        ov = mw._3d_overlay
        if not _widget_alive(ov):
            return
        ov.setFixedWidth(min(520, max(450, w - 16)))
        ov.move(8, h - ov.height() - 8)
        ov.raise_()
    if hasattr(mw, "_3d_vis_panel") and hasattr(mw, "_3d_container"):
        if not (_widget_alive(mw._3d_container) and _widget_alive(mw._3d_vis_panel)):
            return
        w = max(mw._3d_container.width(), 520)
        vp = mw._3d_vis_panel
        vp.adjustSize()
        vp_w = max(vp.sizeHint().width(), 165)
        vp.setFixedWidth(vp_w)
        vp.move(w - vp_w - 10, 10)
        vp.raise_()


def _rebuild_3d_visibility_panel(mw):
    from PyQt5.QtWidgets import QCheckBox, QLabel
    from PyQt5.QtCore import Qt

    if not hasattr(mw, "_3d_vis_cb_layout"):
        return
    if not _widget_alive(mw._3d_vis_cb_container):
        return
    try:
        while mw._3d_vis_cb_layout.count():
            item = mw._3d_vis_cb_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
    except RuntimeError:
        return

    old_bs = dict(mw._3d_bs_visible) if hasattr(mw, "_3d_bs_visible") else {}
    old_sat = dict(mw._3d_sat_visible) if hasattr(mw, "_3d_sat_visible") else {}
    mw._3d_bs_visible = {}
    mw._3d_sat_visible = {}
    mw._3d_vis_checkboxes_bs = {}
    mw._3d_vis_checkboxes_sat = {}

    def _section(label, color):
        h = QLabel(label)
        h.setStyleSheet(
            f"color: {color}; font-size: 7pt; font-weight: 700; background: transparent; letter-spacing: 1px; margin-top: 2px;"
        )
        mw._3d_vis_cb_layout.addWidget(h)

    _section("BASE STATIONS", "#10b981")
    for i, bs in enumerate(mw.base_stations):
        cb = QCheckBox(f"📍 {bs.name}")
        vis = old_bs.get(i, True)
        cb.setChecked(vis)
        mw._3d_bs_visible[i] = vis
        cb.stateChanged.connect(lambda state, idx=i: _on_vis_changed(mw, "bs", idx, state))
        mw._3d_vis_cb_layout.addWidget(cb)
        mw._3d_vis_checkboxes_bs[i] = cb

    _section("SATELLITES", "#f59e0b")
    for j, sc in enumerate(mw.satellite_configs):
        if getattr(sc, "_tle_idx", None) is not None:
            mw._3d_sat_visible[j] = old_sat.get(j, True)
            continue
        cb = QCheckBox(f"🛰 {sc.name}")
        vis = old_sat.get(j, True)
        cb.setChecked(vis)
        mw._3d_sat_visible[j] = vis
        cb.stateChanged.connect(lambda state, idx=j: _on_vis_changed(mw, "sat", idx, state))
        mw._3d_vis_cb_layout.addWidget(cb)
        mw._3d_vis_checkboxes_sat[j] = cb

    tle_sats = getattr(mw, "_tle_satellites", [])
    if tle_sats:
        _section("TLE IMPORTS", "#22d3ee")
        old_tle = dict(getattr(mw, "_tle_visible", {}))
        mw._tle_visible = {}
        mw._3d_vis_checkboxes_tle = {}
        for k, td in enumerate(tle_sats):
            cb = QCheckBox(f"🛰 {td['name']}")
            vis = old_tle.get(k, True)
            cb.setChecked(vis)
            mw._tle_visible[k] = vis
            for j, sc in enumerate(mw.satellite_configs):
                if getattr(sc, "_tle_idx", None) == k:
                    mw._3d_sat_visible[j] = vis
            cb.stateChanged.connect(lambda state, idx=k: _on_vis_changed(mw, "tle", idx, state))
            mw._3d_vis_cb_layout.addWidget(cb)
            mw._3d_vis_checkboxes_tle[k] = cb

    mw._3d_vis_panel.adjustSize()
    if hasattr(mw, "_3d_container") and _widget_alive(mw._3d_container):
        _reposition_3d_overlay(mw, None)


def _on_vis_changed(mw, kind, index, state):
    from PyQt5.QtCore import Qt

    checked = (
        state == Qt.CheckState.Checked.value
        if hasattr(Qt.CheckState.Checked, "value")
        else state == 2
    )
    if kind == "bs":
        mw._3d_bs_visible[index] = checked
    elif kind == "tle":
        mw._tle_visible[index] = checked
        for j, sc in enumerate(mw.satellite_configs):
            if getattr(sc, "_tle_idx", None) == index:
                mw._3d_sat_visible[j] = checked
    else:
        mw._3d_sat_visible[index] = checked
    mw._3d_needs_full_rebuild = True
    update_3d_view(mw)


def _playback_play_pause(mw):
    mw.animation_running = not mw.animation_running
    if mw.animation_running:
        mw.animation_direction = 1
    _update_play_btn(mw)


def _playback_rewind(mw):
    mw.animation_direction = -1
    mw.animation_running = True
    _update_play_btn(mw)


def _playback_fast_forward(mw):
    mw.animation_direction = 1
    mw.animation_running = True
    _update_play_btn(mw)


def _playback_reset(mw):
    mw.current_time = 0
    mw.animation_running = False
    _update_play_btn(mw)
    _update_time_label(mw)
    mw._3d_needs_full_rebuild = True
    if HAS_3D:
        update_3d_view(mw)


def _on_speed_changed(mw, text):
    try:
        mw.animation_speed = 10 * float(text.replace("x", ""))
    except ValueError:
        mw.animation_speed = 10


def _update_play_btn(mw):
    if mw.animation_running:
        mw.btn_play_pause.setText("⏸")
        mw.btn_play_pause.setToolTip("Pause")
    else:
        mw.btn_play_pause.setText("▶")
        mw.btn_play_pause.setToolTip("Play")


def _update_time_label(mw):
    t = mw.current_time
    if abs(t) < 3600:
        mw.time_display_label.setText(f"T = {t:.0f} s  ({t / 60:.1f} min)")
    else:
        mw.time_display_label.setText(f"T = {t:.0f} s  ({t / 3600:.2f} h)")


def update_3d_view(mw):
    if not (HAS_3D and hasattr(mw, "earth_3d")):
        return
    if not _widget_alive(mw.earth_3d):
        return
    if not hasattr(mw, "_sat_orbits") or mw._sat_orbits is None:
        mw._3d_needs_full_rebuild = True

    from models.orbit import create_satellite_from_type

    bs1 = mw._get_selected_bs(mw.bs1_combo)
    sat_cfg = mw._get_selected_satellite_config()
    bs2 = mw._get_selected_bs(mw.bs2_combo)
    sat_idx = mw.sat_combo.currentIndex()

    if mw._3d_needs_full_rebuild:
        mw._3d_needs_full_rebuild = False
        if (
            not hasattr(mw, "_3d_bs_visible")
            or len(mw._3d_bs_visible) != len(mw.base_stations)
            or len(mw._3d_sat_visible) != len(mw.satellite_configs)
        ):
            _rebuild_3d_visibility_panel(mw)

        saved_cam = mw.earth_3d.plotter.camera_position
        mw.earth_3d.clear_dynamic_actors()
        mw._sat_orbits = {}
        mw._sat_positions = {}

        for j, sc in enumerate(mw.satellite_configs):
            try:
                orb = getattr(sc, "_tle_orbit", None)
                if orb is None:
                    try:
                        orb = create_satellite_from_type(
                            sc.sat_type,
                            sc.longitude,
                            getattr(sc, "altitude_km", None),
                            getattr(sc, "latitude", 0.0),
                        )
                    except TypeError:
                        orb = create_satellite_from_type(sc.sat_type, sc.longitude)
                mw._sat_orbits[j] = orb
            except Exception:
                mw._sat_orbits[j] = None

        if 0 <= sat_idx < len(mw.satellite_configs) and mw._sat_orbits.get(sat_idx):
            orb_sel = mw._sat_orbits[sat_idx]
            sc_sel = mw.satellite_configs[sat_idx]
            if getattr(sc_sel, "_tle_orbit", None) is None:
                orb_sel._ui_orbit_key = (
                    sc_sel.sat_type,
                    round(float(sc_sel.longitude), 6),
                    round(float(sc_sel.altitude_km), 4),
                    round(float(sc_sel.latitude), 6),
                )
            mw.satellite = orb_sel

        for i, bs in enumerate(mw.base_stations):
            if not mw._3d_bs_visible.get(i, True):
                continue
            c = _GS_COLORS[i % len(_GS_COLORS)]
            mw.earth_3d.add_ground_station(
                bs.latitude,
                bs.longitude,
                getattr(bs, "height_km", 0),
                label=bs.name,
                color=c,
            )

        for j, sc in enumerate(mw.satellite_configs):
            if not mw._3d_sat_visible.get(j, True):
                continue
            orb = mw._sat_orbits.get(j)
            if orb is not None:
                sat_pos = orb._eci_to_ecef(
                    orb.get_satellite_position_eci(mw.current_time), mw.current_time
                )
                try:
                    times = np.linspace(0, orb.orbital_period * 60, 120)
                    positions = [
                        orb._eci_to_ecef(orb.get_satellite_position_eci(t), mw.current_time)
                        for t in times
                    ]
                    trace_color = (
                        _TLE_COLORS[sc._tle_idx % len(_TLE_COLORS)]
                        if getattr(sc, "_tle_idx", None) is not None
                        else "yellow"
                    )
                    pts = np.array(positions, dtype=float)
                    mw.earth_3d.plotter.add_mesh(
                        pv.lines_from_points(pts, close=True),
                        color=trace_color,
                        line_width=2.0,
                        opacity=0.85,
                        name=f"_anim_orb_{j}",
                    )
                except Exception:
                    pass
            else:
                sat_pos = _geodetic_to_cartesian_wgs84(
                    sc.latitude, sc.longitude, sc.altitude_km
                ).tolist()
            mw._sat_positions[j] = sat_pos
            if getattr(sc, "_tle_idx", None) is not None:
                continue
            color = _SAT_COLORS[j % len(_SAT_COLORS)]
            _place_sat(
                mw.earth_3d.plotter,
                sat_pos,
                0.02,
                color,
                f"_anim_sat_{j}",
                sc.name,
                f"_anim_sat_label_{j}",
            )

        _draw_link_lines(mw, sat_cfg, sat_idx, bs1, bs2)
        _draw_tle_satellites(mw)

        if not getattr(mw, "_3d_cam_initialized", False) or getattr(
            mw, "_3d_reframe_camera", False
        ):
            mw._3d_cam_initialized = True
            mw._3d_reframe_camera = False
            mw.earth_3d.plotter.reset_camera()
            try:
                mw.earth_3d.plotter.camera.zoom(1.15)
            except Exception:
                pass
        elif saved_cam is not None:
            mw.earth_3d.plotter.camera_position = saved_cam

        try:
            mw.earth_3d.plotter.render()
            mw.earth_3d.plotter.update()
        except Exception:
            pass
        return

    if not hasattr(mw, "_sat_orbits"):
        return

    for j, sc in enumerate(mw.satellite_configs):
        if not mw._3d_sat_visible.get(j, True):
            for n in (f"_anim_sat_{j}", f"_anim_sat_label_{j}"):
                try:
                    mw.earth_3d.plotter.remove_actor(n)
                except Exception:
                    pass
            continue
        orb = mw._sat_orbits.get(j)
        if orb is not None:
            sat_pos = orb._eci_to_ecef(
                orb.get_satellite_position_eci(mw.current_time), mw.current_time
            )
            if getattr(orb, "inclination", 0.0) > 1e-3:
                try:
                    times = np.linspace(0, orb.orbital_period * 60, 120)
                    positions = [
                        orb._eci_to_ecef(orb.get_satellite_position_eci(t), mw.current_time)
                        for t in times
                    ]
                    trace_color = (
                        _TLE_COLORS[sc._tle_idx % len(_TLE_COLORS)]
                        if getattr(sc, "_tle_idx", None) is not None
                        else "yellow"
                    )
                    pts = np.array(positions, dtype=float)
                    mw.earth_3d.plotter.add_mesh(
                        pv.lines_from_points(pts, close=True),
                        color=trace_color,
                        line_width=2.0,
                        opacity=0.85,
                        name=f"_anim_orb_{j}",
                    )
                except Exception:
                    pass
        else:
            sat_pos = _geodetic_to_cartesian_wgs84(
                sc.latitude, sc.longitude, sc.altitude_km
            ).tolist()
        mw._sat_positions[j] = sat_pos
        if getattr(sc, "_tle_idx", None) is not None:
            continue
        color = _SAT_COLORS[j % len(_SAT_COLORS)]
        _place_sat(
            mw.earth_3d.plotter,
            sat_pos,
            0.02,
            color,
            f"_anim_sat_{j}",
            sc.name,
            f"_anim_sat_label_{j}",
        )

    for n in ("_anim_uplink", "_anim_downlink"):
        try:
            mw.earth_3d.plotter.remove_actor(n)
        except Exception:
            pass

    if (
        sat_cfg
        and 0 <= sat_idx < len(mw.satellite_configs)
        and mw._3d_sat_visible.get(sat_idx, True)
    ):
        sat_pos = mw._sat_positions.get(sat_idx)
        if sat_pos is not None:
            _draw_anim_link_lines(mw, sat_pos, bs1, bs2)

    _update_tle_anim(mw)
    try:
        mw.earth_3d.plotter.render()
        mw.earth_3d.plotter.update()
    except Exception:
        pass


def _draw_link_lines(mw, sat_cfg, sat_idx, bs1, bs2):
    if not (
        sat_cfg
        and 0 <= sat_idx < len(mw.satellite_configs)
        and mw._3d_sat_visible.get(sat_idx, True)
    ):
        return
    sat_pos = mw._sat_positions.get(sat_idx)
    if sat_pos is None:
        return
    bi1 = mw.bs1_combo.currentIndex()
    bi2 = mw.bs2_combo.currentIndex()
    if bs1 is not None and mw._3d_bs_visible.get(bi1, True):
        _add_link_mesh(mw, sat_pos, bs1, "#2196F3", "_anim_uplink", 1)
    if bs2 is not None and mw._3d_bs_visible.get(bi2, True):
        _add_link_mesh(mw, sat_pos, bs2, "#FF9800", "_anim_downlink", -1)


def _draw_anim_link_lines(mw, sat_pos, bs1, bs2):
    bi1 = mw.bs1_combo.currentIndex()
    bi2 = mw.bs2_combo.currentIndex()
    if bs1 is not None and mw._3d_bs_visible.get(bi1, True):
        _add_link_mesh(mw, sat_pos, bs1, "#2196F3", "_anim_uplink", 1)
    if bs2 is not None and mw._3d_bs_visible.get(bi2, True):
        _add_link_mesh(mw, sat_pos, bs2, "#FF9800", "_anim_downlink", -1)


def _add_link_mesh(mw, sat_pos, bs, color, name, offset_sign):
    gs_pos = _geodetic_to_cartesian_wgs84(
        bs.latitude, bs.longitude, getattr(bs, "height_km", 0)
    )
    sat_arr = np.array(sat_pos, dtype=float)
    gs_arr = np.array(gs_pos, dtype=float)
    ld = sat_arr - gs_arr
    ld_n = ld / (np.linalg.norm(ld) + 1e-12)
    perp = (
        np.cross(ld_n, [0, 0, 1])
        if abs(ld_n[2]) < 0.9
        else np.cross(ld_n, [1, 0, 0])
    )
    perp = perp / (np.linalg.norm(perp) + 1e-12)
    off = perp * EARTH_RADIUS * 0.004 * offset_sign
    line = pv.Line((gs_arr + off).tolist(), (sat_arr + off).tolist())
    mw.earth_3d.plotter.add_mesh(
        line, color=color, line_width=3, opacity=0.7, name=name
    )


def _get_ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    try:
        return ssl._create_unverified_context()
    except Exception:
        return None


def _parse_tle_blocks(raw_text):
    """Parse one or more 2-line or 3-line TLE entries, with fallback for whitespace-collapsed lines."""
    from models.orbit import parse_tle, SatelliteOrbit
    from models.constants import EARTH_MU

    lines = [ln.strip() for ln in raw_text.strip().splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ValueError("TLE data must contain at least 2 lines (Line 1 and Line 2).")

    blocks = []
    idx = 0
    while idx < len(lines):
        if (
            idx + 2 < len(lines)
            and not lines[idx].startswith(("1 ", "2 "))
            and lines[idx + 1].startswith("1")
            and lines[idx + 2].startswith("2")
        ):
            blocks.append("\n".join(lines[idx : idx + 3]))
            idx += 3
        elif (
            idx + 1 < len(lines)
            and lines[idx].startswith("1")
            and lines[idx + 1].startswith("2")
        ):
            blocks.append("\n".join(lines[idx : idx + 2]))
            idx += 2
        else:
            idx += 1

    if not blocks:
        blocks = ["\n".join(lines[:3])]

    results = []
    for blk in blocks:
        try:
            results.append(parse_tle(blk))
        except Exception:
            blines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
            if len(blines) >= 3 and blines[1].startswith("1 ") and blines[2].startswith("2 "):
                name, l1, l2 = blines[0], blines[1], blines[2]
            elif len(blines) >= 2:
                l1, l2 = blines[0], blines[1]
                t1 = l1.split()
                name = f"SAT-{t1[1].rstrip('U')}" if len(t1) > 1 else "TLE-SAT"
            else:
                raise
            t1 = l1.split()
            t2 = l2.split()
            if len(t2) < 8:
                raise ValueError("Invalid TLE Line 2 format.")
            cat_num = t1[1].rstrip("U") if len(t1) > 1 else "00000"
            inc_deg = float(t2[2])
            raan_deg = float(t2[3])
            ecc = float(f"0.{t2[4]}") if "." not in t2[4] else float(t2[4])
            ecc = min(max(ecc, 0.0), 1.0 - 1e-12)
            argp_deg = float(t2[5])
            ma_deg = float(t2[6])
            mm_raw = t2[7]
            mm_revday = float(mm_raw[:11]) if len(mm_raw) > 11 else float(mm_raw)
            n_rad_s = mm_revday * 2.0 * np.pi / 86400.0
            sma_km = (EARTH_MU / (n_rad_s ** 2)) ** (1.0 / 3.0)
            alt_km = sma_km - EARTH_RADIUS
            orb_params = {
                "semi_major_axis": sma_km,
                "eccentricity": ecc,
                "inclination": inc_deg,
                "raan": raan_deg,
                "arg_perigee": argp_deg,
                "mean_anomaly": ma_deg,
            }
            if alt_km < 2000:
                orb_params.update({"drag_coeff": 2.2, "drag_area_m2": 10.0, "mass_kg": 500.0})
            orb = SatelliteOrbit(orb_params)
            results.append(
                {
                    "name": name,
                    "orbit": orb,
                    "catalog_number": cat_num,
                    "epoch_year": 2024,
                    "epoch_day": 1.0,
                    "mean_motion_revday": mm_revday,
                    "bstar": 0.0,
                    "altitude_km": alt_km,
                    "inclination_deg": inc_deg,
                    "period_min": orb.orbital_period,
                }
            )
    return results


def _show_tle_dialog(mw):
    from PyQt5.QtWidgets import (
        QDialog,
        QVBoxLayout,
        QHBoxLayout,
        QTextEdit,
        QPushButton,
        QLabel,
        QLineEdit,
        QMessageBox,
        QGroupBox,
        QGridLayout,
        QFileDialog,
        QCheckBox,
    )
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QFont

    dlg = QDialog(mw)
    dlg.setWindowTitle("Import TLE — Two-Line Element Data")
    dlg.setMinimumSize(620, 520)
    dlg.setStyleSheet(
        "\n"
        "        QDialog { background: #f8fafc; color: #1e293b; }\n"
        "        QGroupBox {\n"
        "            font-weight: 700; font-size: 10pt; color: #1e293b;\n"
        "            border: 1px solid #e2e8f0; border-radius: 10px;\n"
        "            padding-top: 18px; margin-top: 6px; background: white;\n"
        "        }\n"
        "        QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; }\n"
        "        QLabel { color: #475569; font-size: 9pt; }\n"
        "        QCheckBox { color: #1e293b; font-size: 9pt; font-weight: 600; }\n"
        "        QLineEdit {\n"
        "            border: 1px solid #cbd5e1; border-radius: 6px;\n"
        "            padding: 6px 10px; font-size: 9pt; background: white; color: #1e293b;\n"
        "        }\n"
        "        QLineEdit:focus { border-color: #6366f1; }\n"
        "        QTextEdit {\n"
        "            border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px;\n"
        "            font-family: 'Consolas', 'JetBrains Mono', monospace;\n"
        "            font-size: 9pt; background: white; color: #1e293b;\n"
        "        }\n"
        "        QTextEdit:focus { border-color: #6366f1; }\n"
        "        QPushButton {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:1,y2:0,\n"
        "                stop:0 #6366f1, stop:1 #8b5cf6);\n"
        "            color: white; border: none; border-radius: 8px;\n"
        "            font-weight: 700; font-size: 9pt; padding: 8px 20px;\n"
        "        }\n"
        "        QPushButton:hover { background: #4f46e5; }\n"
        "        QPushButton:pressed { background: #4338ca; }\n"
        "    "
    )

    lay = QVBoxLayout(dlg)
    lay.setSpacing(12)

    pg = QGroupBox("Paste or Load TLE Data")
    pl = QVBoxLayout(pg)

    top_row = QHBoxLayout()
    top_row.addWidget(
        QLabel("Paste 2-line or 3-line TLE data (or load from a .tle / .txt file):")
    )
    top_row.addStretch()

    secondary_btn_css = (
        "\n"
        "        QPushButton {\n"
        "            background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1;\n"
        "            border-radius: 6px; font-size: 8pt; font-weight: 600; padding: 5px 12px;\n"
        "        }\n"
        "        QPushButton:hover { background: #e0e7ff; border-color: #6366f1; color: #4f46e5; }\n"
        "    "
    )
    file_btn = QPushButton("📂 Load File...")
    file_btn.setStyleSheet(secondary_btn_css)
    top_row.addWidget(file_btn)

    clear_btn = QPushButton("Clear")
    clear_btn.setStyleSheet(secondary_btn_css)
    top_row.addWidget(clear_btn)
    pl.addLayout(top_row)

    tle_edit = QTextEdit()
    tle_edit.setPlaceholderText(_BUILTIN_TLE_PRESETS["25544"])
    tle_edit.setPlainText(_BUILTIN_TLE_PRESETS["25544"])
    tle_edit.setFixedHeight(110)
    pl.addWidget(tle_edit)

    def _load_file():
        path, _ = QFileDialog.getOpenFileName(
            dlg,
            "Open TLE File",
            "",
            "TLE / Text Files (*.tle *.txt *.dat);;All Files (*)",
        )
        if path:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    tle_edit.setPlainText(f.read().strip())
            except Exception as exc:
                QMessageBox.warning(dlg, "File Error", f"Could not read file:\n{exc}")

    file_btn.clicked.connect(_load_file)
    clear_btn.clicked.connect(tle_edit.clear)
    lay.addWidget(pg)

    fg = QGroupBox("Fetch from CelesTrak")
    fl = QGridLayout(fg)
    fl.addWidget(QLabel("NORAD Catalog ID:"), 0, 0)

    norad_input = QLineEdit()
    norad_input.setPlaceholderText("e.g. 25544 (ISS)")
    fl.addWidget(norad_input, 0, 1)

    fetch_btn = QPushButton("Fetch TLE")
    fetch_btn.setStyleSheet(
        "\n"
        "        QPushButton {\n"
        "            background: qlineargradient(x1:0,y1:0,x2:1,y2:0,\n"
        "                stop:0 #06b6d4, stop:1 #0891b2);\n"
        "            color: white; border: none; border-radius: 8px;\n"
        "            font-weight: 700; font-size: 9pt; padding: 8px 20px;\n"
        "        }\n"
        "        QPushButton:hover { background: #0891b2; }\n"
        "    "
    )

    def _fetch_tle():
        nid = norad_input.text().strip()
        if not nid:
            QMessageBox.warning(dlg, "Error", "Please enter a NORAD Catalog ID.")
            return False
        urls = [
            f"https://celestrak.org/NORAD/elements/gp.php?CATNR={nid}&FORMAT=TLE",
            f"https://celestrak.com/NORAD/elements/gp.php?CATNR={nid}&FORMAT=TLE",
        ]
        ssl_ctx = _get_ssl_context()
        last_err = None
        for url in urls:
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "SatLinkBudget/1.0"}
                )
                with urllib.request.urlopen(req, timeout=3, context=ssl_ctx) as resp:
                    data = resp.read().decode("utf-8", errors="replace").strip()
                if data and "No GP data found" not in data and len(data.splitlines()) >= 2:
                    tle_edit.setPlainText(data)
                    return True
                if "No GP data found" in data:
                    QMessageBox.warning(
                        dlg, "Not Found", f"No TLE data found for NORAD ID {nid}"
                    )
                    return False
            except Exception as e:
                last_err = e
                try:
                    unverified_ctx = ssl._create_unverified_context()
                    req = urllib.request.Request(
                        url, headers={"User-Agent": "SatLinkBudget/1.0"}
                    )
                    with urllib.request.urlopen(
                        req, timeout=3, context=unverified_ctx
                    ) as resp:
                        data = resp.read().decode("utf-8", errors="replace").strip()
                    if data and "No GP data found" not in data and len(data.splitlines()) >= 2:
                        tle_edit.setPlainText(data)
                        return True
                except Exception as e2:
                    last_err = e2

        if nid in _BUILTIN_TLE_PRESETS:
            tle_edit.setPlainText(_BUILTIN_TLE_PRESETS[nid])
            return True

        QMessageBox.warning(dlg, "Fetch Error", f"Could not fetch TLE:\n{last_err}")
        return False

    fetch_btn.clicked.connect(lambda: _fetch_tle())
    fl.addWidget(fetch_btn, 0, 2)

    fl.addWidget(QLabel("Quick:"), 1, 0)
    presets = QHBoxLayout()
    for pname, pid in (
        ("ISS", "25544"),
        ("Hubble", "20580"),
        ("Starlink-1007", "44713"),
        ("GPS BIIR-2", "24876"),
    ):
        pb = QPushButton(pname)
        pb.setFixedWidth(95)
        pb.setStyleSheet(
            "\n"
            "            QPushButton {\n"
            "                background: #f1f5f9; color: #334155; border: 1px solid #e2e8f0;\n"
            "                border-radius: 6px; font-size: 8pt; font-weight: 600; padding: 4px 8px;\n"
            "            }\n"
            "            QPushButton:hover { background: #e0e7ff; border-color: #6366f1; color: #4f46e5; }\n"
            "        "
        )
        pb.clicked.connect(
            lambda _, nid=pid: (
                norad_input.setText(nid),
                tle_edit.setPlainText(_BUILTIN_TLE_PRESETS.get(nid, "")),
            )
        )
        presets.addWidget(pb)
    presets.addStretch()
    fl.addLayout(presets, 1, 1, 1, 2)
    lay.addWidget(fg)

    sync_cb = QCheckBox(
        "Also add to Simulator Satellites list (for Link Budget & Ground Track)"
    )
    sync_cb.setChecked(True)
    lay.addWidget(sync_cb)

    br = QHBoxLayout()
    if getattr(mw, "_tle_satellites", None):
        clear_all_btn = QPushButton("Remove Imported TLEs")
        clear_all_btn.setStyleSheet(secondary_btn_css)

        def _clear_imported_tles():
            mw._tle_satellites.clear()
            mw._tle_visible.clear()
            mw.satellite_configs = [
                sc
                for sc in mw.satellite_configs
                if getattr(sc, "_tle_idx", None) is None
            ]
            if not mw.satellite_configs:
                from models.satellite import Satellite
                mw.satellite_configs.append(Satellite())
            try:
                mw._refresh_combos()
                mw._refresh_hub_lists()
            except Exception:
                pass
            mw._3d_needs_full_rebuild = True
            mw._3d_reframe_camera = True
            _rebuild_3d_visibility_panel(mw)
            update_3d_view(mw)
            dlg.accept()

        clear_all_btn.clicked.connect(_clear_imported_tles)
        br.addWidget(clear_all_btn)

    br.addStretch()

    import_btn = QPushButton("Import Satellite")
    import_btn.setFixedWidth(180)

    def _do_import():
        txt = tle_edit.toPlainText().strip()
        if not txt and norad_input.text().strip():
            if _fetch_tle():
                txt = tle_edit.toPlainText().strip()
        if not txt:
            QMessageBox.warning(dlg, "Error", "Please paste or fetch TLE data first.")
            return
        try:
            results = _parse_tle_blocks(txt)
            from models.satellite import Satellite

            last_sat_idx = None
            for result in results:
                k = len(mw._tle_satellites)
                mw._tle_satellites.append(result)
                mw._tle_visible[k] = True

                if sync_cb.isChecked():
                    alt = float(result["altitude_km"])
                    if alt < 3000:
                        stype = "LEO"
                    elif alt < 30000:
                        stype = "MEO"
                    else:
                        stype = "GEO"
                    orb = result["orbit"]
                    try:
                        t_now = getattr(mw, "current_time", 0)
                        ecef0 = orb._eci_to_ecef(orb.get_satellite_position_eci(t_now), t_now)
                        r0 = float(np.linalg.norm(ecef0))
                        lat0 = float(np.degrees(np.arcsin(np.clip(ecef0[2] / r0, -1.0, 1.0))))
                        lon0 = float(np.degrees(np.arctan2(ecef0[1], ecef0[0])))
                    except Exception:
                        lat0, lon0 = 0.0, 0.0
                    sat_obj = Satellite(
                        name=result["name"],
                        sat_type=stype,
                        altitude_km=round(alt, 1),
                        latitude=round(float(lat0), 2),
                        longitude=round(float(lon0), 2),
                    )
                    sat_obj._tle_orbit = orb
                    sat_obj._tle_idx = k
                    mw.satellite_configs.append(sat_obj)
                    last_sat_idx = len(mw.satellite_configs) - 1
                    mw._3d_sat_visible[last_sat_idx] = True

            if last_sat_idx is not None:
                try:
                    mw._refresh_combos()
                    mw.sat_combo.setCurrentIndex(last_sat_idx)
                    mw._refresh_hub_lists()
                except Exception:
                    pass

            mw._3d_needs_full_rebuild = True
            mw._3d_reframe_camera = True
            _rebuild_3d_visibility_panel(mw)
            update_3d_view(mw)

            first = results[0]
            summary = (
                f"Imported: {first['name']}\n"
                f"Altitude: {first['altitude_km']:.1f} km\n"
                f"Inclination: {first['inclination_deg']:.1f}°\n"
                f"Period: {first['period_min']:.1f} min"
            )
            if len(results) > 1:
                summary += f"\n\n(+ {len(results) - 1} additional TLE satellites)"
            QMessageBox.information(dlg, "Success", summary)
            dlg.accept()
        except Exception as e:
            QMessageBox.critical(dlg, "Parse Error", f"Failed to parse TLE:\n{e}")

    import_btn.clicked.connect(_do_import)
    br.addWidget(import_btn)

    cancel_btn = QPushButton("Cancel")
    cancel_btn.setFixedWidth(100)
    cancel_btn.setStyleSheet(
        "\n"
        "        QPushButton {\n"
        "            background: #f1f5f9; color: #64748b; border: 1px solid #e2e8f0;\n"
        "            border-radius: 8px; font-weight: 600; font-size: 9pt; padding: 8px 20px;\n"
        "        }\n"
        "        QPushButton:hover { background: #e2e8f0; }\n"
        "    "
    )
    cancel_btn.clicked.connect(dlg.reject)
    br.addWidget(cancel_btn)
    lay.addLayout(br)

    dlg.exec_()


def _draw_tle_satellites(mw):
    if not HAS_3D:
        return
    for k, td in enumerate(getattr(mw, "_tle_satellites", [])):
        if not mw._tle_visible.get(k, True):
            continue
        orb = td["orbit"]
        color = _TLE_COLORS[k % len(_TLE_COLORS)]
        has_synced_sc = any(
            getattr(sc, "_tle_idx", None) == k and mw._3d_sat_visible.get(j, True)
            for j, sc in enumerate(getattr(mw, "satellite_configs", []))
        )
        if not has_synced_sc:
            try:
                times = np.linspace(0, orb.orbital_period * 60, 120)
                pts = np.array(
                    [
                        orb._eci_to_ecef(
                            orb.get_satellite_position_eci(t), mw.current_time
                        )
                        for t in times
                    ],
                    dtype=float,
                )
                mw.earth_3d.plotter.add_mesh(
                    pv.lines_from_points(pts, close=True),
                    color=color,
                    line_width=2.0,
                    opacity=0.85,
                    name=f"_anim_tle_orb_{k}",
                )
            except Exception:
                pass
        pos = orb._eci_to_ecef(
            orb.get_satellite_position_eci(mw.current_time), mw.current_time
        )
        _place_sat(
            mw.earth_3d.plotter,
            pos,
            0.018,
            color,
            f"_anim_tle_{k}",
            td["name"],
            f"_anim_tle_label_{k}",
        )


def _update_tle_anim(mw):
    if not HAS_3D:
        return
    for k, td in enumerate(getattr(mw, "_tle_satellites", [])):
        if not mw._tle_visible.get(k, True):
            for n in (f"_anim_tle_{k}", f"_anim_tle_label_{k}"):
                try:
                    mw.earth_3d.plotter.remove_actor(n)
                except Exception:
                    pass
            continue
        color = _TLE_COLORS[k % len(_TLE_COLORS)]
        orb = td["orbit"]
        pos = orb._eci_to_ecef(
            orb.get_satellite_position_eci(mw.current_time), mw.current_time
        )
        has_synced_sc = any(
            getattr(sc, "_tle_idx", None) == k and mw._3d_sat_visible.get(j, True)
            for j, sc in enumerate(getattr(mw, "satellite_configs", []))
        )
        if not has_synced_sc and getattr(orb, "inclination", 0.0) > 1e-3:
            try:
                times = np.linspace(0, orb.orbital_period * 60, 120)
                pts = np.array(
                    [
                        orb._eci_to_ecef(
                            orb.get_satellite_position_eci(t), mw.current_time
                        )
                        for t in times
                    ],
                    dtype=float,
                )
                mw.earth_3d.plotter.add_mesh(
                    pv.lines_from_points(pts, close=True),
                    color=color,
                    line_width=2.0,
                    opacity=0.85,
                    name=f"_anim_tle_orb_{k}",
                )
            except Exception:
                pass
        _place_sat(
            mw.earth_3d.plotter,
            pos,
            0.018,
            color,
            f"_anim_tle_{k}",
            td["name"],
            f"_anim_tle_label_{k}",
        )
