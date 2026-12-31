#!/usr/bin/python3
"""GTK4 / Libadwaita GUI for mycfg-display (modern dark display manager)."""
import copy
import math
import os
import sys
import time
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Gdk, Adw, GLib, Gio  # noqa: E402
import cairo  # noqa: E402

import backend
import config
import hotplug
import layout
import profiles
import rollback
from config import Problem
from log import make_logger

APP_ID = "io.github.xendr1a.MyConfigDisplay"
APP_VERSION = "1.0.0"
PREVIEW_SECONDS = 20

CSS = """
window, .root-bg { background-color: #101219; }
.sidebar { background-color: #141720; border-right: 1px solid #252b3a; padding: 18px 12px; }
.app-title { font-size: 17px; font-weight: 800; color: #e8ecff; }
.app-subtitle { font-size: 11px; color: #7e8aa8; }
.nav-row { padding: 10px 12px; border-radius: 10px; margin: 2px 0; color: #aeb8d4; }
.nav-row:hover { background-color: #1c2130; }
.nav-row.active { background-color: #25304e; color: #ffffff; }
.topbar { padding: 14px 24px; border-bottom: 1px solid #252b3a; background-color: #101219; }
.page-title { font-size: 20px; font-weight: 800; color: #eef1ff; }
.chip { padding: 4px 10px; border-radius: 999px; font-size: 11px; font-weight: 600; background-color: #1e2434; color: #aeb8d4; }
.chip-ok { background-color: #163a2c; color: #7ee2a8; }
.chip-warn { background-color: #3d3218; color: #ffd27a; }
.chip-accent { background-color: #24345d; color: #9dbcff; }
.card { background-color: #171b26; border: 1px solid #262d3f; border-radius: 16px; padding: 16px; }
.card-tight { padding: 12px; }
.section-title { font-size: 14px; font-weight: 700; color: #e7ebfa; }
.muted { color: #7e8aa8; font-size: 12px; }
.mono { font-family: monospace; font-size: 12px; color: #aeb8d4; }
.canvas-wrap { background-color: #131722; border: 1px solid #262d3f; border-radius: 16px; }
.detail-title { font-size: 18px; font-weight: 800; color: #f0f3ff; }
.field-label { font-size: 12px; color: #8490ad; }
button.apply-btn { background-image: none; background-color: #6f9cff; color: #0b1020; font-weight: 700; border-radius: 10px; padding: 8px 18px; border: none; box-shadow: none; }
button.apply-btn:hover { background-color: #88acff; }
button.apply-btn:disabled { background-color: #2a3247; color: #7e8aa8; }
button.secondary-btn { background-image: none; background-color: #202739; color: #cfd7ee; border: 1px solid #303950; border-radius: 10px; padding: 7px 12px; }
button.secondary-btn:hover { background-color: #28314a; }
.secondary-btn { border-radius: 10px; padding: 7px 12px; }
.primary-pill { background-color: #6f9cff; color: #0a1020; font-weight: 700; }
.toast { font-size: 13px; }
"""


def css_provider():
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS.encode("utf-8"))
    return provider


def rounded_rect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_layout(cr, width, height, layout_spec, monitors, selected=None, drag_ghost=None):
    cr.set_source_rgb(0.075, 0.09, 0.13)
    cr.paint()
    # Subtle dot grid
    cr.set_source_rgba(1, 1, 1, 0.035)
    step = 28
    for gx in range(0, int(width), step):
        for gy in range(0, int(height), step):
            cr.rectangle(gx, gy, 1, 1)
            cr.fill()
    boxes = layout.boxes_for(layout_spec, monitors, include_disabled=True)
    if not boxes:
        cr.set_source_rgb(0.55, 0.6, 0.72)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(14)
        cr.move_to(36, 48)
        cr.show_text("No displays detected")
        return
    minx = min(b["x"] for b in boxes)
    miny = min(b["y"] for b in boxes)
    maxx = max(b["x"] + b["w"] for b in boxes)
    maxy = max(b["y"] + b["h"] for b in boxes)
    pad = 42
    scale = min((width - 2 * pad) / max(1, maxx - minx), (height - 2 * pad) / max(1, maxy - miny))
    scale = max(0.05, min(scale, 1.4))
    ox = (width - (maxx - minx) * scale) / 2 - minx * scale
    oy = (height - (maxy - miny) * scale) / 2 - miny * scale

    def px(v):
        return ox + v * scale

    def py(v):
        return oy + v * scale

    for box in sorted(boxes, key=lambda b: (b["name"] != selected, b["name"] == selected)):
        x, y = px(box["x"]), py(box["y"])
        w, h = box["w"] * scale, box["h"] * scale
        mirror = box.get("mirror")
        is_selected = box["name"] == selected
        enabled = box.get("enabled", True)
        cr.save()
        rounded_rect(cr, x, y, w, h, 10)
        if enabled:
            cr.set_source_rgba(0.13, 0.16, 0.23, 1.0)
        else:
            cr.set_source_rgba(0.09, 0.10, 0.14, 0.85)
        cr.fill_preserve()
        if is_selected:
            cr.set_source_rgb(0.44, 0.61, 0.96)
            cr.set_line_width(2.5)
        elif not enabled:
            cr.set_source_rgba(0.4, 0.45, 0.55, 0.6)
            cr.set_line_width(1.2)
            cr.set_dash([5, 4], 0)
        else:
            cr.set_source_rgba(0.32, 0.38, 0.53, 0.9)
            cr.set_line_width(1.2)
        cr.stroke()
        cr.set_dash([], 0)
        cr.restore()
        cr.save()
        rounded_rect(cr, x, y, w, h, 10)
        cr.clip()
        cr.set_source_rgba(0.34, 0.45, 0.72, 0.25 if enabled else 0.12)
        cr.rectangle(x, y, w, max(4, h * 0.18))
        cr.fill()
        cr.restore()
        cr.set_source_rgb(0.88, 0.91, 1.0 if enabled else 0.55)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        size = max(10, min(17, w / 14))
        cr.set_font_size(size)
        label = box["name"]
        cr.move_to(x + 10, y + 22)
        cr.show_text(label)
        cr.set_font_size(10.5)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_source_rgb(0.67, 0.73, 0.88 if enabled else 0.45)
        spec = layout_spec.get(box["name"], {})
        mode = spec.get("mode", "preferred")
        if mode == "preferred":
            mode_text = f"{box['w']}×{box['h']} logical"
        else:
            mode_text = mode
        cr.move_to(x + 10, y + 40)
        cr.show_text(mode_text)
        cr.move_to(x + 10, y + 56)
        cr.show_text(f"scale {layout.fmt_scale(spec.get('scale', 1))}  ·  ({int(spec.get('x', 0))}, {int(spec.get('y', 0))})")
        badge = None
        if not enabled:
            badge = "disabled"
        elif mirror:
            badge = f"mirror → {mirror}"
        elif int(spec.get("x", 0)) == 0 and int(spec.get("y", 0)) == 0:
            badge = "origin"
        if badge:
            cr.set_source_rgba(0.44, 0.61, 0.96, 0.9 if enabled else 0.5)
            cr.set_font_size(9.5)
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.move_to(x + 10, y + h - 12)
            cr.show_text(badge)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(9)
        cr.set_source_rgba(0.5, 0.56, 0.7, 0.8)
        cr.move_to(x + w - 56, y + h - 12)
        cr.show_text(f"{box['w']}×{box['h']}")
    if drag_ghost:
        cr.set_source_rgba(0.44, 0.61, 0.96, 0.8)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10)
        cr.move_to(14, height - 14)
        cr.show_text(f"drag {drag_ghost}")
    return scale, ox, oy, minx, miny


def draw_thumbnail(cr, width, height, layout_spec, monitors):
    cr.set_source_rgb(0.075, 0.09, 0.13)
    cr.paint()
    all_boxes = layout.boxes_for(layout_spec, monitors, include_disabled=True)
    mirrors = [b for b in all_boxes if b.get("enabled") and b.get("mirror")]
    mirror_targets = {b.get("mirror") for b in mirrors}
    boxes = [b for b in all_boxes if b.get("enabled") and not b.get("mirror")]
    if not boxes and mirrors:
        boxes = mirrors
    if not boxes:
        return
    minx = min(b["x"] for b in boxes)
    miny = min(b["y"] for b in boxes)
    maxx = max(b["x"] + b["w"] for b in boxes)
    maxy = max(b["y"] + b["h"] for b in boxes)
    pad = 10
    scale = min((width - 2 * pad) / max(1, maxx - minx), (height - 2 * pad) / max(1, maxy - miny))
    scale = max(0.02, min(scale, 1.1))
    ox = (width - (maxx - minx) * scale) / 2 - minx * scale
    oy = (height - (maxy - miny) * scale) / 2 - miny * scale
    for box in sorted(boxes, key=lambda b: b["name"]):
        x, y = ox + box["x"] * scale, oy + box["y"] * scale
        w, h = box["w"] * scale, box["h"] * scale
        enabled = box.get("enabled", True)
        mirror = box.get("mirror")
        is_target = box["name"] in mirror_targets
        cr.save()
        rounded_rect(cr, x, y, w, h, 5)
        cr.set_source_rgba(0.15, 0.19, 0.28, 0.95 if enabled else 0.55)
        cr.fill_preserve()
        if mirror:
            cr.set_source_rgba(0.44, 0.61, 0.96, 0.9)
            cr.set_dash([3, 2], 0)
        else:
            cr.set_source_rgba(0.4, 0.48, 0.68, 0.9)
        cr.set_line_width(1.2)
        cr.stroke_preserve()
        cr.restore()
        cr.set_source_rgb(0.86, 0.89, 1.0 if enabled else 0.5)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        size = max(7.0, min(11.0, w / 11, h / 4.5))
        cr.set_font_size(size)
        label = box["name"] + (" + mirror" if is_target else "")
        extents = cr.text_extents(label)
        if extents.width < w - 6:
            cr.move_to(x + (w - extents.width) / 2, y + h / 2 - extents.height / 2)
        else:
            cr.move_to(x + 4, y + h / 2 - extents.height / 2)
        cr.show_text(label)


class LayoutCanvas(Gtk.DrawingArea):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_content_height(360)
        self.set_draw_func(self._draw)
        self._mapping = None
        drag = Gtk.GestureDrag.new()
        drag.set_button(1)
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)
        self._drag_name = None
        self._drag_start = None
        self._drag_orig = None
        self._drag_scale = 1.0

    def _draw(self, area, cr, width, height):
        selected = self.window.selected
        result = draw_layout(cr, width, height, self.window.draft, self.window.monitors, selected)
        if isinstance(result, tuple):
            scale, ox, oy, minx, miny = result
            self._mapping = {"scale": scale, "ox": ox, "oy": oy, "minx": minx, "miny": miny}

    def _logical_at(self, x, y):
        m = self._mapping
        if not m:
            return None
        return (x - m["ox"]) / m["scale"] + m["minx"], (y - m["oy"]) / m["scale"] + m["miny"]

    def _drag_begin(self, gesture, x, y):
        point = self._logical_at(x, y)
        if point is None:
            return
        px, py = point
        chosen = None
        for box in reversed(layout.boxes_for(self.window.draft, self.window.monitors, include_disabled=True)):
            if box["x"] <= px <= box["x"] + box["w"] and box["y"] <= py <= box["y"] + box["h"]:
                chosen = box
                break
        if chosen is None:
            return
        name = chosen["name"]
        self.window.select_monitor(name)
        spec = self.window.draft.get(name)
        if spec is None or not spec.get("mirror"):
            self._drag_name = name
            self._drag_start = (x, y)
            self._drag_orig = (int(spec.get("x", 0)), int(spec.get("y", 0)))
            self._drag_scale = self._mapping["scale"] if self._mapping else 1.0

    def _drag_update(self, gesture, offset_x, offset_y):
        if not self._drag_name or not self._drag_orig:
            return
        dx = offset_x / max(self._drag_scale, 0.01)
        dy = offset_y / max(self._drag_scale, 0.01)
        name = self._drag_name
        spec = self.window.draft.get(name)
        if spec is None:
            return
        nx = self._drag_orig[0] + int(round(dx))
        ny = self._drag_orig[1] + int(round(dy))
        threshold = max(6, int(14 / max(self._drag_scale, 0.01)))
        sx, sy = layout.snap_position(name, nx, ny, self.window.draft, self.window.monitors, threshold=threshold)
        if spec.get("x") != sx or spec.get("y") != sy:
            spec["x"], spec["y"] = sx, sy
            self.window.mark_dirty()
            self.window.refresh_detail_spins()
            self.queue_draw()

    def _drag_end(self, gesture, offset_x, offset_y):
        if self._drag_name:
            self.window.refresh_warning()
            self.window.update_header()
        self._drag_name = None
        self._drag_orig = None
        self.queue_draw()


class ThumbCanvas(Gtk.DrawingArea):
    def __init__(self, layout_spec, monitors):
        super().__init__()
        self.layout_spec = layout_spec
        self.monitors = monitors
        self.set_content_height(112)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def _draw(self, area, cr, width, height):
        draw_thumbnail(cr, width, height, self.layout_spec, self.monitors)


class PreviewDialog(Gtk.Window):
    def __init__(self, parent, token, deadline, timeout, on_finish):
        super().__init__(title="Confirm display layout")
        self.parent_window = parent
        self.token = token
        self.deadline = deadline
        self.timeout = timeout
        self.on_finish = on_finish
        self.resolved = False
        self.timer_id = None
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(460, 250)
        self.set_resizable(False)
        self.add_css_class("root-bg")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(22)
        box.set_margin_bottom(22)
        box.set_margin_start(24)
        box.set_margin_end(24)
        icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
        icon.set_pixel_size(42)
        icon.add_css_class("apply-btn")
        title = Gtk.Label(label="Keep this display layout?")
        title.add_css_class("detail-title")
        self.countdown_label = Gtk.Label(label=f"Reverting automatically in {timeout}s")
        self.countdown_label.add_css_class("muted")
        self.countdown_label.set_wrap(True)
        body = Gtk.Label(label="Preview is live now. Confirm to keep and save it; otherwise the previous layout is restored automatically — even if this window or the app closes.")
        body.add_css_class("muted")
        body.set_wrap(True)
        body.set_justify(Gtk.Justification.CENTER)
        self.progress = Gtk.ProgressBar()
        self.progress.set_fraction(1.0)
        self.progress.add_css_class("apply-btn")
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        buttons.set_halign(Gtk.Align.CENTER)
        revert = Gtk.Button(label="Revert now")
        revert.add_css_class("secondary-btn")
        revert.connect("clicked", self._revert)
        keep = Gtk.Button(label="Keep layout")
        keep.add_css_class("apply-btn")
        keep.connect("clicked", self._keep)
        buttons.append(revert)
        buttons.append(keep)
        box.append(icon)
        box.append(title)
        box.append(self.countdown_label)
        box.append(body)
        box.append(self.progress)
        box.append(buttons)
        self.set_child(box)
        self.connect("close-request", self._on_close)
        self.timer_id = GLib.timeout_add(200, self._tick)
        self._tick()

    def _remaining(self):
        return max(0.0, self.deadline - time.time())

    def _tick(self):
        if self.resolved:
            return False
        remaining = self._remaining()
        self.countdown_label.set_label(f"Reverting automatically in {int(math.ceil(remaining))}s")
        self.progress.set_fraction(max(0.0, min(1.0, remaining / self.timeout)))
        if remaining <= 0:
            self.resolved = True
            self._finish("timeout")
            return False
        return True

    def _finish(self, outcome, call_finish=True):
        if self.timer_id is not None:
            GLib.source_remove(self.timer_id)
            self.timer_id = None
        self.resolved = True
        if call_finish:
            try:
                self.destroy()
            except Exception:  # noqa: BLE001
                pass
            self.on_finish(outcome)

    def _keep(self, _button):
        try:
            rollback.confirm(self.token, log=make_logger(quiet=True))
        except Problem as error:
            self._finish("error:" + str(error))
            return
        self._finish("confirmed")

    def _revert(self, _button):
        try:
            rollback.cancel(self.token, log=make_logger(quiet=True))
        except Problem:
            pass
        self._finish("reverted")

    def _on_close(self, _window):
        if not self.resolved:
            try:
                rollback.cancel(self.token, log=make_logger(quiet=True))
            except Problem:
                pass
            self._finish("cancelled", call_finish=False)
            GLib.idle_add(lambda: self.on_finish("cancelled"))
        return False


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app, initial_page="displays"):
        super().__init__(application=app)
        self.set_title("Displays — My_config")
        self.set_default_size(1280, 820)
        self.store, self.monitors = profiles.load(create=True)
        self.active = profiles.detect_active(self.store, self.monitors)
        self.live_layout = layout.layout_from_monitors(self.monitors)
        self.draft = copy.deepcopy(self.live_layout)
        self.selected = next((m["name"] for m in self.monitors if not m["disabled"]), None) \
            or (self.monitors[0]["name"] if self.monitors else None)
        self.dirty = False
        self._updating = False
        self.preview_token = None
        self.preview_dialog = None
        initial_page = initial_page if initial_page in ("displays", "layouts", "profiles", "settings", "about") else "displays"
        self.page = initial_page
        self._build_css()
        self._build_ui()
        self.refresh(keep_draft=False)
        if initial_page != "displays":
            listbox = self.nav_rows[initial_page].get_parent()
            listbox.select_row(self.nav_rows[initial_page])
            self._on_nav(listbox, self.nav_rows[initial_page])
        self.connect("close-request", self._on_close)

    # ---------------- UI scaffolding ----------------
    def _build_css(self):
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(display, css_provider(),
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        style = Adw.StyleManager.get_default()
        style.set_color_scheme(Adw.ColorScheme.PREFER_DARK)

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        root.add_css_class("root-bg")
        self.set_content(root)

        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar.add_css_class("sidebar")
        sidebar.set_size_request(214, -1)
        title = Gtk.Label(label="Displays")
        title.add_css_class("app-title")
        title.set_xalign(0)
        subtitle = Gtk.Label(label="mycfg-display · Hyprland")
        subtitle.add_css_class("app-subtitle")
        subtitle.set_xalign(0)
        sidebar.append(title)
        sidebar.append(subtitle)
        sidebar.append(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True))

        nav = Gtk.ListBox()
        nav.set_selection_mode(Gtk.SelectionMode.SINGLE)
        nav.add_css_class("navigation-sidebar")
        self.nav_rows = {}
        for key, label, icon_name in (
            ("displays", "Displays", "video-display-symbolic"),
            ("layouts", "Layouts", "view-grid-symbolic"),
            ("profiles", "Profiles", "emblem-documents-symbolic"),
            ("settings", "Settings", "preferences-system-symbolic"),
            ("about", "About", "help-about-symbolic"),
        ):
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.add_css_class("nav-row")
            try:
                icon = Gtk.Image.new_from_icon_name(icon_name)
                icon.set_pixel_size(18)
                box.append(icon)
            except Exception:  # noqa: BLE001
                pass
            lbl = Gtk.Label(label=label)
            lbl.set_xalign(0)
            lbl.set_hexpand(True)
            box.append(lbl)
            row.set_child(box)
            row.page_key = key
            nav.append(row)
            self.nav_rows[key] = row
        nav.connect("row-selected", self._on_nav)
        sidebar.append(nav)
        sidebar.append(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True))
        footer = Gtk.Label(label="Hyprland 0.57 · GTK4")
        footer.add_css_class("app-subtitle")
        footer.set_xalign(0)
        sidebar.append(footer)
        root.append(sidebar)

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(main)
        root.append(self.toast_overlay)

        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        topbar.add_css_class("topbar")
        self.page_title = Gtk.Label(label="Displays")
        self.page_title.add_css_class("page-title")
        self.page_title.set_xalign(0)
        self.status_chip = Gtk.Label(label="Live")
        self.status_chip.add_css_class("chip")
        self.status_chip.add_css_class("chip-ok")
        self.header_apply = Gtk.Button(label="Apply layout…")
        self.header_apply.add_css_class("apply-btn")
        self.header_apply.connect("clicked", lambda *_: self.apply_draft())
        topbar.append(self.page_title)
        topbar.append(Gtk.Box(hexpand=True))
        topbar.append(self.status_chip)
        topbar.append(self.header_apply)
        main.append(topbar)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(120)
        self.stack.set_hexpand(True)
        self.stack.set_vexpand(True)
        main.append(self.stack)

        self._build_displays_page()
        self.layouts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.stack.add_named(self._scroll(self.layouts_box), "layouts")
        self.profiles_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.stack.add_named(self._scroll(self.profiles_box), "profiles")
        self.settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.stack.add_named(self._scroll(self.settings_box), "settings")
        self.about_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.stack.add_named(self._scroll(self.about_box), "about")
        self._build_about_page()
        self.nav_rows["displays"].get_parent().select_row(self.nav_rows["displays"])

    @staticmethod
    def _scroll(child):
        sw = Gtk.ScrolledWindow()
        sw.set_hexpand(True)
        sw.set_vexpand(True)
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_margin_top(20)
        box.set_margin_bottom(24)
        box.set_margin_start(22)
        box.set_margin_end(22)
        box.append(child)
        sw.set_child(box)
        return sw

    def _build_displays_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        page.set_margin_top(18)
        page.set_margin_bottom(18)
        page.set_margin_start(22)
        page.set_margin_end(22)

        summary = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        summary.add_css_class("card")
        summary.add_css_class("card-tight")
        self.summary_label = Gtk.Label(label="")
        self.summary_label.set_xalign(0)
        self.summary_label.add_css_class("section-title")
        summary.append(self.summary_label)
        summary.append(Gtk.Box(hexpand=True))
        by_kind = {}
        for pname, pspec in self.store.get("profiles", {}).items():
            by_kind.setdefault(pspec.get("kind"), pname)
        for label, tooltip, kind in (
            ("Laptop", "Load built-in-only layout into draft", "internal-only"),
            ("External", "Load external-only layout into draft", "external-only"),
            ("Extend", "Load extended layout into draft", "extend"),
            ("Mirror", "Load mirror layout into draft", "mirror"),
        ):
            profile_name = by_kind.get(kind)
            if not profile_name:
                continue
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(tooltip)
            btn.add_css_class("secondary-btn")
            btn.connect("clicked", lambda _b, name=profile_name: self.load_profile(name))
            summary.append(btn)
        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.add_css_class("secondary-btn")
        refresh_btn.connect("clicked", lambda *_: self.refresh(keep_draft=False))
        summary.append(refresh_btn)
        page.append(summary)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_hexpand(True)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left.set_hexpand(True)
        canvas_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        canvas_wrap.add_css_class("canvas-wrap")
        canvas_wrap.set_hexpand(True)
        canvas_wrap.set_vexpand(True)
        self.canvas = LayoutCanvas(self)
        self.canvas.set_margin_top(4)
        self.canvas.set_margin_bottom(4)
        self.canvas.set_margin_start(4)
        self.canvas.set_margin_end(4)
        canvas_wrap.append(self.canvas)
        left.append(canvas_wrap)
        self.warning_label = Gtk.Label(label="")
        self.warning_label.add_css_class("muted")
        self.warning_label.set_xalign(0)
        self.warning_label.set_wrap(True)
        left.append(self.warning_label)
        hint = Gtk.Label(label="Drag a display to move it; it snaps to edges and the origin. Edit parameters on the right, then Apply to preview with automatic rollback.")
        hint.add_css_class("muted")
        hint.set_xalign(0)
        hint.set_wrap(True)
        left.append(hint)
        paned.set_start_child(left)
        paned.set_resize_start_child(True)
        paned.set_shrink_start_child(False)

        detail_scroll = Gtk.ScrolledWindow()
        detail_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        detail_scroll.set_size_request(360, -1)
        self.detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.detail_box.set_margin_start(4)
        detail_scroll.set_child(self.detail_box)
        paned.set_end_child(detail_scroll)
        paned.set_resize_end_child(False)
        paned.set_shrink_end_child(False)
        paned.set_position(820)
        page.append(paned)
        self.stack.add_named(self._wrap_tab(page), "displays")

    @staticmethod
    def _wrap_tab(page):
        sw = Gtk.ScrolledWindow()
        sw.set_vexpand(True)
        sw.set_hexpand(True)
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_child(page)
        return sw

    def _build_about_page(self):
        for child in list(self.about_box):
            self.about_box.remove(child)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("card")
        heading = Gtk.Label(label="mycfg-display")
        heading.add_css_class("detail-title")
        heading.set_xalign(0)
        card.append(heading)
        version = Gtk.Label(label=f"Version {APP_VERSION} · Hyprland {_safe_version()} · GTK4 / Libadwaita")
        version.add_css_class("muted")
        version.set_xalign(0)
        card.append(version)
        desc = Gtk.Label(label=(
            "A visual multi-display manager for Hyprland on Arch Linux. It reads live monitor state "
            "from hyprctl, edits layouts by dragging displays, manages profiles, previews changes with "
            "a countdown confirmation and automatic rollback independent of the GUI process, and "
            "adapts layouts to monitor hotplug events via Hyprland's socket2 event stream.\n\n"
            "Keyboard: Mod+P cycles profiles (legacy shortcut, preserved).\n"
            "Data: ~/.config/mycfg-display/profiles.json · Logs: ~/.local/state/mycfg-display/display.log\n"
            "Preview rollback is protected by a detached watcher process plus crash recovery on next launch."
        ))
        desc.set_wrap(True)
        desc.set_xalign(0)
        desc.set_max_width_chars(90)
        card.append(desc)
        self.about_box.append(card)
        paths = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        paths.add_css_class("card")
        paths.append(self._label_row("Profiles store", str(config.config_file())))
        paths.append(self._label_row("State directory", str(config.state_dir())))
        paths.append(self._label_row("Log file", str(config.log_path())))
        paths.append(self._label_row("Hyprland config", str(config.config_home() / "hypr/monitors.lua")))
        self.about_box.append(paths)

    def _label_row(self, left, right):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        lbl = Gtk.Label(label=left)
        lbl.add_css_class("field-label")
        lbl.set_xalign(0)
        val = Gtk.Label(label=right)
        val.add_css_class("mono")
        val.set_xalign(0)
        val.set_selectable(True)
        val.set_hexpand(True)
        val.set_wrap(True)
        row.append(lbl)
        row.append(val)
        return row

    # ---------------- state management ----------------
    def _on_nav(self, _listbox, row):
        if row is None:
            return
        key = row.page_key
        self.page = key
        self.stack.set_visible_child_name(key)
        self.page_title.set_label(row.get_child().get_last_child().get_label())
        self.header_apply.set_visible(key in ("displays", "layouts", "profiles"))
        if key == "layouts":
            self._build_layouts_page()
        elif key == "profiles":
            self._build_profiles_page()
        elif key == "settings":
            self._build_settings_page()
        self.update_header()

    def refresh(self, keep_draft=False):
        try:
            if self.preview_token is None:
                rollback.recover_pending(log=make_logger(quiet=True))
            self.store, self.monitors = profiles.load(create=True)
            legacy_active = self.active
            self.active = profiles.detect_active(self.store, self.monitors)
            live = layout.layout_from_monitors(self.monitors)
            self.live_layout = live
            if not keep_draft and not self.dirty:
                self.draft = copy.deepcopy(live)
                self.dirty = False
            else:
                for m in self.monitors:
                    name = m["name"]
                    if name not in self.draft:
                        self.draft[name] = copy.deepcopy(live[name])
                for name in list(self.draft):
                    if name not in live:
                        self.draft.pop(name, None)
            if self.selected not in self.draft:
                self.selected = next((n for n, s in self.draft.items() if s.get("enabled")), None) \
                    or (next(iter(self.draft)) if self.draft else None)
            self.update_header()
            self.refresh_detail()
            self.canvas.queue_draw()
            self.refresh_warning()
            if self.page == "layouts":
                self._build_layouts_page()
            elif self.page == "profiles":
                self._build_profiles_page()
            elif self.page == "settings":
                self._build_settings_page()
        except Problem as error:
            self.toast(f"无法刷新显示器状态：{error}")

    def update_header(self):
        active_name = self.active or self.store.get("active")
        active_label = self.store.get("profiles", {}).get(active_name, {}).get("label") if active_name else None
        if self.dirty:
            text = "Draft · unsaved changes"
            chip_cls = ("chip-warn",)
        elif active_label:
            text = f"Active · {active_label}"
            chip_cls = ("chip-ok",)
        else:
            text = "Live layout"
            chip_cls = ()
        self.status_chip.set_label(text)
        for cls in ("chip-ok", "chip-warn", "chip-accent"):
            self.status_chip.remove_css_class(cls)
        for cls in chip_cls:
            self.status_chip.add_css_class(cls)
        enabled = sum(1 for s in self.draft.values() if s.get("enabled"))
        external = sum(1 for m in self.monitors if not layout.is_internal(m["name"], tuple(self.store.get("internal_prefixes") or ())))
        total = len(self.monitors)
        self.summary_label.set_label(
            f"{active_label or 'Live'}   ·   {enabled}/{total} outputs on   ·   {external} external   ·   {len(self.store.get('profiles', {}))} profiles")

    def mark_dirty(self):
        self.dirty = True
        self.update_header()
        self.refresh_warning()

    def refresh_warning(self):
        overlaps = layout.find_overlaps(self.draft, self.monitors)
        if overlaps:
            text = "⚠ Overlap: " + ", ".join(f"{a} ↔ {b}" for a, b in overlaps) + " — Apply will be rejected until fixed."
        else:
            enabled = sum(1 for s in self.draft.values() if s.get("enabled"))
            if enabled == 0:
                text = "⚠ No output enabled — Apply will be rejected (prevents a black desktop)."
            else:
                text = "Snap: edges & origin · Draft is local until you Apply. Confirm within the countdown or it rolls back automatically."
        self.warning_label.set_label(text)

    def select_monitor(self, name):
        if name == self.selected:
            return
        self.selected = name
        self.refresh_detail()
        self.canvas.queue_draw()

    def toast(self, message):
        toast = Adw.Toast.new(message)
        toast.set_timeout(4)
        self.toast_overlay.add_toast(toast)

    def show_alert(self, heading, body):
        try:
            dialog = Adw.AlertDialog.new(heading, body)
            dialog.add_response("ok", "OK")
            dialog.set_default_response("ok")
            dialog.set_close_response("ok")
            dialog.present(self)
        except Exception:  # noqa: BLE001
            self.toast(f"{heading}: {body}")

    # ---------------- detail panel ----------------
    def monitor_by_name(self, name):
        return next((m for m in self.monitors if m["name"] == name), None)

    def refresh_detail_spins(self):
        if self._updating or not self.selected:
            return
        spec = self.draft.get(self.selected)
        if not spec:
            return
        if getattr(self, "pos_x_spin", None) is not None:
            self._updating = True
            self.pos_x_spin.set_value(int(spec.get("x", 0)))
            self.pos_y_spin.set_value(int(spec.get("y", 0)))
            self._updating = False

    def _clear_detail(self):
        for child in list(self.detail_box):
            self.detail_box.remove(child)

    def refresh_detail(self):
        self.pos_x_spin = None
        self.pos_y_spin = None
        self._clear_detail()
        if not self.selected:
            lbl = Gtk.Label(label="No monitor selected")
            lbl.add_css_class("muted")
            self.detail_box.append(lbl)
            return
        monitor = self.monitor_by_name(self.selected)
        spec = self.draft.get(self.selected)
        if monitor is None or spec is None:
            return
        self._updating = True
        try:
            head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            head.add_css_class("card")
            name_lbl = Gtk.Label(label=monitor["name"])
            name_lbl.add_css_class("detail-title")
            name_lbl.set_xalign(0)
            sub = Gtk.Label(label=monitor.get("label") or monitor.get("description") or "")
            sub.add_css_class("muted")
            sub.set_xalign(0)
            sub.set_wrap(True)
            chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            for text, cls in (
                ("Internal" if monitor.get("is_internal") else "External", "chip-accent"),
                ("Disabled" if not spec.get("enabled", True) else "Enabled", "chip-ok" if spec.get("enabled", True) else "chip-warn"),
                ("Origin" if int(spec.get("x", 0)) == 0 and int(spec.get("y", 0)) == 0 else f"at {int(spec.get('x', 0))},{int(spec.get('y', 0))}", "chip"),
            ):
                chip = Gtk.Label(label=text)
                chip.add_css_class("chip")
                chip.add_css_class(cls)
                chips.append(chip)
            head.append(name_lbl)
            head.append(sub)
            head.append(chips)
            self.detail_box.append(head)

            form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
            form.add_css_class("card")

            def label(text):
                lbl = Gtk.Label(label=text)
                lbl.add_css_class("field-label")
                lbl.set_xalign(0)
                return lbl

            # Enabled
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.append(label("Enabled"))
            row.append(Gtk.Box(hexpand=True))
            sw = Gtk.Switch()
            sw.set_active(bool(spec.get("enabled", True)))
            sw.connect("state-set", lambda _w, state, n=self.selected: self._set_enabled(n, state))
            row.append(sw)
            form.append(row)

            # Resolution
            resolutions = []
            for mode in monitor.get("available_modes", []):
                key = (mode["width"], mode["height"])
                if key not in resolutions:
                    resolutions.append(key)
            if not resolutions and monitor.get("width", 0) > 0:
                resolutions.append((monitor["width"], monitor["height"]))
            parsed_spec = layout.parse_mode(spec.get("mode", "preferred"))
            current_res = (parsed_spec.get("width"), parsed_spec.get("height")) if parsed_spec and "width" in parsed_spec \
                else (monitor.get("width"), monitor.get("height"))
            if current_res not in resolutions and current_res[0]:
                resolutions.insert(0, current_res)
            res_values = [f"{w} × {h}" for w, h in resolutions]
            res_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            res_row.append(label("Resolution"))
            res_row.append(Gtk.Box(hexpand=True))
            res_dd = Gtk.DropDown.new_from_strings(res_values or ["preferred"])
            if current_res in resolutions:
                res_dd.set_selected(resolutions.index(current_res))
            res_dd.connect("notify::selected", lambda dd, n=self.selected, options=resolutions: self._set_resolution(n, dd.get_selected(), options))
            res_row.append(res_dd)
            form.append(res_row)

            # Refresh rate
            rates = sorted({m["refresh"] for m in monitor.get("available_modes", [])
                            if (m["width"], m["height"]) == tuple(current_res)})
            if not rates:
                rates = [float(monitor.get("refresh", 0) or 0)]
            current_rate = parsed_spec.get("refresh") if parsed_spec and "refresh" in parsed_spec else float(monitor.get("refresh", 0) or 0)
            rate_values = [f"{r:g} Hz" for r in rates]
            rate_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            rate_row.append(label("Refresh rate"))
            rate_row.append(Gtk.Box(hexpand=True))
            rate_dd = Gtk.DropDown.new_from_strings(rate_values)
            best_idx = min(range(len(rates)), key=lambda i: abs(rates[i] - current_rate))
            rate_dd.set_selected(best_idx)
            rate_dd.connect("notify::selected", lambda dd, n=self.selected, rates=rates, res=current_res: self._set_refresh(n, dd.get_selected(), rates, res))
            rate_row.append(rate_dd)
            form.append(rate_row)

            # Scale
            scale_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            scale_row.append(label("Scale"))
            scale_row.append(Gtk.Box(hexpand=True))
            scale_spin = Gtk.SpinButton.new_with_range(0.5, 4.0, 0.05)
            scale_spin.set_digits(2)
            scale_spin.set_value(float(spec.get("scale", 1.0)))
            scale_spin.connect("value-changed", lambda w, n=self.selected: self._set_scale(n, w.get_value()))
            scale_row.append(scale_spin)
            form.append(scale_row)

            # Rotation
            transforms = ["Normal", "90°", "180°", "270°", "Flipped", "Flipped 90°", "Flipped 180°", "Flipped 270°"]
            trow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            trow.append(label("Rotation"))
            trow.append(Gtk.Box(hexpand=True))
            t_dd = Gtk.DropDown.new_from_strings(transforms)
            t_dd.set_selected(int(spec.get("transform", 0)))
            t_dd.connect("notify::selected", lambda dd, n=self.selected: self._set_transform(n, dd.get_selected()))
            trow.append(t_dd)
            form.append(trow)

            # Position
            pos_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            pos_row.append(label("Position X / Y"))
            pos_row.append(Gtk.Box(hexpand=True))
            self.pos_x_spin = Gtk.SpinButton.new_with_range(-16384, 16384, 1)
            self.pos_x_spin.set_digits(0)
            self.pos_x_spin.set_value(int(spec.get("x", 0)))
            self.pos_x_spin.set_width_chars(5)
            self.pos_x_spin.connect("value-changed", lambda w, n=self.selected: self._set_position(n, x=w.get_value()))
            self.pos_y_spin = Gtk.SpinButton.new_with_range(-16384, 16384, 1)
            self.pos_y_spin.set_digits(0)
            self.pos_y_spin.set_value(int(spec.get("y", 0)))
            self.pos_y_spin.set_width_chars(5)
            self.pos_y_spin.connect("value-changed", lambda w, n=self.selected: self._set_position(n, y=w.get_value()))
            pos_row.append(self.pos_x_spin)
            pos_row.append(self.pos_y_spin)
            form.append(pos_row)

            # Mirror
            mirror_options = ["None"] + [m["name"] for m in self.monitors if m["name"] != self.selected]
            mrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            mrow.append(label("Mirror to"))
            mrow.append(Gtk.Box(hexpand=True))
            m_dd = Gtk.DropDown.new_from_strings(mirror_options)
            current_mirror = spec.get("mirror")
            m_dd.set_selected(mirror_options.index(current_mirror) if current_mirror in mirror_options else 0)
            m_dd.connect("notify::selected", lambda dd, n=self.selected, opts=mirror_options: self._set_mirror(n, None if dd.get_selected() == 0 else opts[dd.get_selected()]))
            mrow.append(m_dd)
            form.append(mrow)

            # VRR
            vrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            vrow.append(label("Variable refresh rate"))
            vrow.append(Gtk.Box(hexpand=True))
            vsw = Gtk.Switch()
            vsw.set_active(bool(spec.get("vrr", False)))
            vsw.connect("state-set", lambda _w, state, n=self.selected: self._set_vrr(n, state))
            vrow.append(vsw)
            form.append(vrow)
            self.detail_box.append(form)

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            info.add_css_class("card")
            info.append(self._label_row("Live", _monitor_brief(monitor)))
            info.append(self._label_row("Modes", f"{len(monitor.get('available_modes', []))} supported"))
            phys = monitor.get("physical_width", 0), monitor.get("physical_height", 0)
            if phys[0] and phys[1]:
                info.append(self._label_row("Panel", f"{phys[0]} × {phys[1]} mm"))
            info.append(self._label_row("Transform", f"{int(spec.get('transform', 0))} · {transforms[int(spec.get('transform', 0))]}"))
            self.detail_box.append(info)
        finally:
            self._updating = False

    def _set_enabled(self, name, state):
        if self._updating:
            return False
        spec = self.draft.setdefault(name, {})
        if not state:
            others = [n for n, s in self.draft.items() if n != name and s.get("enabled")]
            if not others:
                self.toast("At least one display must stay enabled")
                self._updating = True
                self.refresh_detail()
                self._updating = False
                return True
        spec["enabled"] = bool(state)
        if not state:
            spec["mirror"] = None
        self.mark_dirty()
        self.canvas.queue_draw()
        GLib.idle_add(self.refresh_detail)
        return False

    def _set_resolution(self, name, index, options):
        if self._updating or index < 0 or index >= len(options):
            return
        monitor = self.monitor_by_name(name)
        if not monitor:
            return
        w, h = options[index]
        rates = sorted({m["refresh"] for m in monitor.get("available_modes", []) if (m["width"], m["height"]) == (w, h)}) or [float(monitor.get("refresh", 60) or 60)]
        spec = self.draft[name]
        parsed = layout.parse_mode(spec.get("mode", "preferred"))
        current_rate = parsed.get("refresh", rates[-1]) if parsed and "refresh" in parsed else rates[-1]
        rate = min(rates, key=lambda r: abs(r - current_rate))
        spec["mode"] = layout.format_mode(w, h, rate)
        self.mark_dirty()
        self.canvas.queue_draw()
        GLib.idle_add(self.refresh_detail)

    def _set_refresh(self, name, index, rates, res):
        if self._updating or index < 0 or index >= len(rates):
            return
        spec = self.draft.get(name)
        if not spec:
            return
        w, h = res
        spec["mode"] = layout.format_mode(w, h, rates[index])
        self.mark_dirty()
        self.canvas.queue_draw()
        GLib.idle_add(self.refresh_detail)

    def _set_scale(self, name, value):
        if self._updating:
            return
        spec = self.draft.get(name)
        if spec is not None:
            spec["scale"] = round(float(value), 2)
            self.mark_dirty()
            self.canvas.queue_draw()

    def _set_transform(self, name, index):
        if self._updating:
            return
        spec = self.draft.get(name)
        if spec is not None:
            spec["transform"] = int(index)
            self.mark_dirty()
            self.canvas.queue_draw()
            GLib.idle_add(self.refresh_detail)

    def _set_position(self, name, x=None, y=None):
        if self._updating:
            return
        spec = self.draft.get(name)
        if spec is None:
            return
        if x is not None:
            spec["x"] = int(round(x))
        if y is not None:
            spec["y"] = int(round(y))
        self.mark_dirty()
        self.canvas.queue_draw()

    def _set_mirror(self, name, target):
        if self._updating:
            return
        spec = self.draft.get(name)
        if spec is not None:
            spec["mirror"] = target
            self.mark_dirty()
            self.canvas.queue_draw()
            GLib.idle_add(self.refresh_detail)

    def _set_vrr(self, name, state):
        if self._updating:
            return False
        spec = self.draft.get(name)
        if spec is not None:
            spec["vrr"] = bool(state)
            self.mark_dirty()
        return False

    # ---------------- actions ----------------
    def load_profile(self, name):
        try:
            resolved = profiles.resolve_profile(name, self.store, self.monitors)
        except Problem as error:
            self.toast(str(error))
            return
        self.draft = copy.deepcopy(resolved["layout"])
        self.dirty = True
        self.selected = next((n for n, s in self.draft.items() if s.get("enabled")), self.selected)
        self.refresh_detail()
        self.canvas.queue_draw()
        self.refresh_warning()
        self.update_header()
        self.toast(f"Loaded {resolved['label']} into draft — review and Apply")

    def _draft_commit(self):
        active = self.active or self.store.get("active")
        spec = self.store.get("profiles", {}).get(active) if active else None
        if spec and spec.get("kind") == "fixed":
            return {"action": "update_outputs", "profile": active, "set_active": True}
        custom = self.store.get("profiles", {}).get("custom", {})
        return {"action": "save_current", "profile": "custom",
                "label": custom.get("label", "Custom"),
                "description": custom.get("description", "Saved from live layout"), "set_active": True}

    def apply_draft(self):
        if self.page not in ("displays", "layouts", "profiles"):
            return
        if self.page in ("layouts", "profiles"):
            self.toast("Choose Apply on a layout/profile card, or edit in Displays")
            return
        try:
            normalized, warnings = layout.validate_layout(self.draft, self.monitors)
        except Problem as error:
            self.show_alert("Layout cannot be applied", str(error))
            return
        self._start_preview(normalized, commit=self._draft_commit(),
                            profile_name=(self.active or self.store.get("active")), timeout=PREVIEW_SECONDS)

    def _start_preview(self, layout_spec, *, commit, profile_name=None, timeout=PREVIEW_SECONDS):
        try:
            result = rollback.begin_preview(layout_spec, profile_name=profile_name, timeout=timeout,
                                            monitors=self.monitors, commit=commit,
                                            log=make_logger(quiet=True))
        except Problem as error:
            self.show_alert("Apply failed", str(error))
            self.refresh(keep_draft=False)
            return
        self.preview_token = result["token"]
        self.refresh(keep_draft=True)
        self.preview_dialog = PreviewDialog(self, result["token"], result["deadline"], timeout, self._preview_finished)
        self.preview_dialog.present()

    def _preview_finished(self, outcome):
        self.preview_token = None
        self.preview_dialog = None
        if outcome == "confirmed":
            self.toast("Layout kept and saved")
            self.dirty = False
            self.refresh(keep_draft=False)
        elif outcome == "reverted":
            self.toast("Reverted to previous layout")
            self.dirty = False
            self.refresh(keep_draft=False)
        elif outcome == "timeout":
            self.toast("Preview timed out — previous layout restored")
            self.dirty = False
            GLib.timeout_add(800, lambda: (self.refresh(keep_draft=False), False)[1])
        elif outcome == "cancelled":
            self.toast("Preview closed — reverted")
            self.dirty = False
            GLib.timeout_add(600, lambda: (self.refresh(keep_draft=False), False)[1])
        elif outcome.startswith("error:"):
            self.show_alert("Could not confirm layout", outcome[6:])
            self.refresh(keep_draft=False)

    def _on_close(self, _window):
        if self.preview_token:
            try:
                rollback.cancel(self.preview_token, log=make_logger(quiet=True))
            except Problem:
                pass
        return False

    def apply_profile_with_preview(self, name):
        try:
            resolved = profiles.resolve_profile(name, self.store, self.monitors)
        except Problem as error:
            self.show_alert("Layout unavailable", str(error))
            return
        self._start_preview(resolved["layout"], commit={"action": "set_active", "profile": name},
                            profile_name=name, timeout=PREVIEW_SECONDS)

    def save_current_as_profile(self, name, label, description):
        try:
            result = profiles.save_current(self.store, name, self.monitors, label=label or None,
                                           description=description or None, set_active=True)
        except Problem as error:
            self.show_alert("Could not save profile", str(error))
            return
        self.toast(f"Saved profile {result['label']}")
        self.refresh(keep_draft=False)

    # ---------------- layouts page ----------------
    def _build_layouts_page(self):
        for child in list(self.layouts_box):
            self.layouts_box.remove(child)
        intro = Gtk.Label(label="Built-in layout templates. Load one into the draft to tweak it, or Apply directly with preview.")
        intro.add_css_class("muted")
        intro.set_xalign(0)
        self.layouts_box.append(intro)
        grid = Gtk.FlowBox()
        grid.set_selection_mode(Gtk.SelectionMode.NONE)
        grid.set_max_children_per_line(2)
        grid.set_min_children_per_line(1)
        grid.set_homogeneous(True)
        grid.set_column_spacing(14)
        grid.set_row_spacing(14)
        for name, spec in self.store.get("profiles", {}).items():
            if not spec.get("builtin") and spec.get("kind") not in ("internal-only", "external-only", "extend", "mirror"):
                continue
            if not spec.get("builtin") and name == "custom":
                continue
            summary = profiles.profile_summary(name, self.store, self.monitors)
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("card")
            title = Gtk.Label(label=summary["label"])
            title.add_css_class("section-title")
            title.set_xalign(0)
            desc = Gtk.Label(label=summary.get("description") or "")
            desc.add_css_class("muted")
            desc.set_xalign(0)
            desc.set_wrap(True)
            card.append(title)
            card.append(desc)
            if summary.get("layout"):
                thumb = ThumbCanvas(summary["layout"], self.monitors)
                card.append(thumb)
            status = Gtk.Label(label=(f"{summary['output_count']} outputs · available" if summary["available"]
                                      else f"Unavailable · {summary['reason']}"))
            status.add_css_class("muted")
            status.set_xalign(0)
            card.append(status)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            load_btn = Gtk.Button(label="Edit in draft")
            load_btn.add_css_class("secondary-btn")
            load_btn.set_sensitive(summary["available"])
            load_btn.connect("clicked", lambda _b, n=name: (self._switch_to_displays(), self.load_profile(n)))
            apply_btn = Gtk.Button(label="Apply")
            apply_btn.add_css_class("apply-btn")
            apply_btn.set_sensitive(summary["available"])
            apply_btn.connect("clicked", lambda _b, n=name: self.apply_profile_with_preview(n))
            if summary["active"]:
                active_pill = Gtk.Label(label="Active")
                active_pill.add_css_class("chip")
                active_pill.add_css_class("chip-ok")
                row.append(active_pill)
            row.append(Gtk.Box(hexpand=True))
            row.append(load_btn)
            row.append(apply_btn)
            card.append(row)
            grid.append(card)
        self.layouts_box.append(grid)

    def _switch_to_displays(self):
        parent = self.nav_rows["displays"].get_parent()
        parent.select_row(self.nav_rows["displays"])

    # ---------------- profiles page ----------------
    def _build_profiles_page(self):
        for child in list(self.profiles_box):
            self.profiles_box.remove(child)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.add_css_class("card")
        toolbar.add_css_class("card-tight")
        self.new_name_entry = Gtk.Entry()
        self.new_name_entry.set_placeholder_text("profile-name")
        self.new_name_entry.set_width_chars(18)
        self.new_label_entry = Gtk.Entry()
        self.new_label_entry.set_placeholder_text("Label (optional)")
        self.new_label_entry.set_hexpand(True)
        save_btn = Gtk.Button(label="Save current as profile")
        save_btn.add_css_class("apply-btn")
        save_btn.connect("clicked", self._on_save_profile)
        import_btn = Gtk.Button(label="Import")
        import_btn.add_css_class("secondary-btn")
        import_btn.connect("clicked", lambda *_: self._import_dialog())
        export_btn = Gtk.Button(label="Export")
        export_btn.add_css_class("secondary-btn")
        export_btn.connect("clicked", lambda *_: self._export_dialog())
        toolbar.append(self.new_name_entry)
        toolbar.append(self.new_label_entry)
        toolbar.append(save_btn)
        toolbar.append(import_btn)
        toolbar.append(export_btn)
        self.profiles_box.append(toolbar)
        grid = Gtk.FlowBox()
        grid.set_selection_mode(Gtk.SelectionMode.NONE)
        grid.set_max_children_per_line(2)
        grid.set_min_children_per_line(1)
        grid.set_homogeneous(True)
        grid.set_column_spacing(14)
        grid.set_row_spacing(14)
        for summary in profiles.list_profiles(self.store, self.monitors)["profiles"]:
            name = summary["name"]
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("card")
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            title = Gtk.Label(label=summary["label"])
            title.add_css_class("section-title")
            title.set_xalign(0)
            top.append(title)
            top.append(Gtk.Box(hexpand=True))
            if summary["active"]:
                pill = Gtk.Label(label="Active")
                pill.add_css_class("chip")
                pill.add_css_class("chip-ok")
                top.append(pill)
            kind = Gtk.Label(label=summary.get("kind") or "")
            kind.add_css_class("chip")
            top.append(kind)
            card.append(top)
            desc = Gtk.Label(label=summary.get("description") or "")
            desc.add_css_class("muted")
            desc.set_xalign(0)
            desc.set_wrap(True)
            card.append(desc)
            if summary.get("layout"):
                card.append(ThumbCanvas(summary["layout"], self.monitors))
            meta = Gtk.Label(label=(f"{summary['output_count']} outputs · {name}" if summary["available"]
                                    else f"Unavailable · {summary['reason']}"))
            meta.add_css_class("muted")
            meta.set_xalign(0)
            meta.set_wrap(True)
            card.append(meta)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            apply_btn = Gtk.Button(label="Apply")
            apply_btn.add_css_class("apply-btn")
            apply_btn.set_sensitive(summary["available"])
            apply_btn.connect("clicked", lambda _b, n=name: self.apply_profile_with_preview(n))
            edit_btn = Gtk.Button(label="Edit")
            edit_btn.add_css_class("secondary-btn")
            edit_btn.connect("clicked", lambda _b, n=name: (self._switch_to_displays(), self.load_profile(n)))
            delete_btn = Gtk.Button(label="Delete")
            delete_btn.add_css_class("secondary-btn")
            delete_btn.connect("clicked", lambda _b, n=name: self._delete_profile(n))
            row.append(apply_btn)
            row.append(edit_btn)
            row.append(Gtk.Box(hexpand=True))
            row.append(delete_btn)
            card.append(row)
            grid.append(card)
        self.profiles_box.append(grid)

    def _on_save_profile(self, _button):
        name = self.new_name_entry.get_text().strip()
        if not name:
            self.toast("Enter a profile name first")
            return
        label = self.new_label_entry.get_text().strip() or None
        self.save_current_as_profile(name, label, None)

    def _delete_profile(self, name):
        try:
            dialog = Adw.AlertDialog.new(f"Delete profile {name}?", "The layout definition is removed from profiles.json. This cannot be undone from the GUI.")
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("delete", "Delete")
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_close_response("cancel")
            dialog.connect("response", lambda d, response, n=name: self._confirm_delete(n, response))
            dialog.present(self)
        except Exception:  # noqa: BLE001
            self._confirm_delete(name, "delete")

    def _confirm_delete(self, name, response):
        if response != "delete":
            return
        try:
            profiles.delete_profile(self.store, name)
            self.toast(f"Deleted profile {name}")
        except Problem as error:
            self.show_alert("Could not delete profile", str(error))
        self.refresh(keep_draft=False)

    def _import_dialog(self):
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Import profiles JSON")
        dialog.open(self, None, self._import_done)

    def _import_done(self, dialog, result):
        try:
            gfile = dialog.open_finish(result)
            path = gfile.get_path()
            incoming = config.import_store(path, merge=True)
            self.store = config.save_store(incoming, backup=True)
            self.toast(f"Imported profiles from {Path(path).name}")
            self.refresh(keep_draft=False)
        except Exception as error:  # noqa: BLE001
            self.show_alert("Import failed", str(error))

    def _export_dialog(self):
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Export profiles JSON")
        dialog.set_initial_name("mycfg-display-profiles.json")
        dialog.save(self, None, self._export_done)

    def _export_done(self, dialog, result):
        try:
            gfile = dialog.save_finish(result)
            path = gfile.get_path()
            config.export_store(self.store, path)
            self.toast(f"Exported to {path}")
        except Exception as error:  # noqa: BLE001
            self.show_alert("Export failed", str(error))

    # ---------------- settings page ----------------
    def _build_settings_page(self):
        for child in list(self.settings_box):
            self.settings_box.remove(child)
        hot = self.store.get("hotplug") or {}
        names = list(self.store.get("profiles", {}).keys())
        labels = [f"{self.store['profiles'][n].get('label', n)} ({n})" for n in names]

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("card")
        title = Gtk.Label(label="Hotplug & automation")
        title.add_css_class("section-title")
        title.set_xalign(0)
        card.append(title)
        note = Gtk.Label(label="Hyprland socket2 events (monitoradded / monitorremoved / configreloaded) with debounce; a low-frequency fallback only catches missed events.")
        note.add_css_class("muted")
        note.set_xalign(0)
        note.set_wrap(True)
        card.append(note)

        enabled_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        enabled_row.append(Gtk.Label(label="Hotplug auto-switch"))
        enabled_row.append(Gtk.Box(hexpand=True))
        enabled_sw = Gtk.Switch()
        enabled_sw.set_active(bool(hot.get("enabled", True)))
        enabled_row.append(enabled_sw)
        card.append(enabled_row)

        def profile_dropdown(label, key):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            lbl = Gtk.Label(label=label)
            lbl.add_css_class("field-label")
            row.append(lbl)
            row.append(Gtk.Box(hexpand=True))
            dd = Gtk.DropDown.new_from_strings(labels or ["(no profiles)"])
            selected = hot.get(key)
            if selected in names:
                dd.set_selected(names.index(selected))
            row.append(dd)
            card.append(row)
            return dd

        conn_dd = profile_dropdown("On external connected", "on_external_connected")
        disc_dd = profile_dropdown("On external disconnected", "on_external_disconnected")

        def num_row(label, key, low, high, step, default):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            lbl = Gtk.Label(label=label)
            lbl.add_css_class("field-label")
            row.append(lbl)
            row.append(Gtk.Box(hexpand=True))
            spin = Gtk.SpinButton.new_with_range(low, high, step)
            spin.set_digits(0)
            spin.set_value(float(hot.get(key, default)))
            row.append(spin)
            card.append(row)
            return spin

        debounce_spin = num_row("Debounce (ms)", "debounce_ms", 0, 5000, 100, 800)
        fallback_spin = num_row("Fallback poll (s, 0 = off)", "fallback_poll_seconds", 0, 600, 10, 60)

        save_btn = Gtk.Button(label="Save settings")
        save_btn.add_css_class("apply-btn")
        save_btn.set_halign(Gtk.Align.END)
        def save_settings(_b):
            def picked(dd):
                if names and 0 <= dd.get_selected() < len(names):
                    return names[dd.get_selected()]
                return hot.get("on_external_connected")
            self.store.setdefault("hotplug", {})
            self.store["hotplug"].update({
                "enabled": enabled_sw.get_active(),
                "on_external_connected": picked(conn_dd),
                "on_external_disconnected": picked(disc_dd) if names else hot.get("on_external_disconnected"),
                "debounce_ms": int(debounce_spin.get_value()),
                "fallback_poll_seconds": int(fallback_spin.get_value()),
            })
            try:
                self.store = config.save_store(self.store, backup=True)
                self.toast("Settings saved")
            except Problem as error:
                self.show_alert("Could not save settings", str(error))
        save_btn.connect("clicked", save_settings)
        card.append(save_btn)
        self.settings_box.append(card)

        daemon = hotplug.daemon_status()
        dcard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        dcard.add_css_class("card")
        dtitle = Gtk.Label(label="Background daemon")
        dtitle.add_css_class("section-title")
        dtitle.set_xalign(0)
        dcard.append(dtitle)
        dstatus = Gtk.Label(label=(f"Running · pid {daemon['pid']} · {daemon['socket2']}" if daemon["running"]
                                   else "Not running · started automatically on Hyprland start (mycfg-display daemon --ensure)"))
        dstatus.add_css_class("muted")
        dstatus.set_xalign(0)
        dstatus.set_wrap(True)
        dstatus.set_selectable(True)
        dcard.append(dstatus)
        drow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        start_btn = Gtk.Button(label="Start daemon")
        start_btn.add_css_class("secondary-btn")
        start_btn.connect("clicked", lambda *_: (hotplug.ensure_daemon(log=make_logger(quiet=True)), self._build_settings_page()))
        stop_btn = Gtk.Button(label="Stop daemon")
        stop_btn.add_css_class("secondary-btn")
        stop_btn.connect("clicked", lambda *_: (hotplug.stop_daemon(log=make_logger(quiet=True)), self._build_settings_page()))
        drow.append(start_btn)
        drow.append(stop_btn)
        dcard.append(drow)
        self.settings_box.append(dcard)

        pcard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pcard.add_css_class("card")
        ptitle = Gtk.Label(label="Files")
        ptitle.add_css_class("section-title")
        ptitle.set_xalign(0)
        pcard.append(ptitle)
        for label, value in (
            ("Profiles JSON", str(config.config_file())),
            ("State directory", str(config.state_dir())),
            ("Log", str(config.log_path())),
            ("Hyprland Lua", str(config.config_home() / "hypr/monitors.lua")),
        ):
            pcard.append(self._label_row(label, value))
        self.settings_box.append(pcard)


def _monitor_brief(monitor):
    if monitor.get("disabled"):
        return "disabled"
    return f"{monitor.get('width')}×{monitor.get('height')} @ {float(monitor.get('refresh', 0)):g} Hz · scale {layout.fmt_scale(monitor.get('scale', 1))} · ({monitor.get('x')},{monitor.get('y')})"


def _safe_version():
    try:
        return backend.hypr_version()
    except Problem:
        return "unavailable"


class DisplayApp(Adw.Application):
    def __init__(self, initial_page="displays"):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window = None
        self.initial_page = initial_page

    def do_activate(self):
        if self.window is None:
            self.window = MainWindow(self, self.initial_page)
        self.window.present()


def main(argv=None):
    sys.dont_write_bytecode = True
    args = sys.argv[1:] if argv is None else list(argv)
    page = "displays"
    if "--page" in args:
        idx = args.index("--page")
        if idx + 1 < len(args):
            page = args[idx + 1]
            del args[idx:idx + 2]
    app = DisplayApp(page)
    return app.run([sys.argv[0], *args] if argv is None else args)


if __name__ == "__main__":
    sys.exit(main())
