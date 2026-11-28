#!/usr/bin/python3
"""snip: grab a screenshot with GNOME's own picker, scribble on it, paste it.

    snip              capture via the screenshot portal, then annotate
    snip FILE.png     annotate an existing image

Keys: 1 red pen, 2 yellow marker, Shift+drag straight line, Ctrl+Z undo,
Ctrl+C copy, Ctrl+S save, Esc close. Every mark (and undo) copies the
result to the clipboard. Closing quits; GNOME's compositor keeps the copied
image available after we exit.
"""
import os
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

APP_ID = "io.github.jldc.snip"  # install.sh names the .desktop file after this

TOOLS = {
    # name: (rgba, on-screen width in px, blend mode)
    "pen": ((0.90, 0.10, 0.10, 1.0), 3.0, None),
    "marker": ((1.00, 0.92, 0.23, 1.0), 18.0, Gsk.BlendMode.MULTIPLY),
}


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def rgba(r, g, b, a=1.0):
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = r, g, b, a
    return c


# Tool icons as SVG path data in a frame where the tool points straight
# down, centred on the origin; drawn rotated 45° so the tip faces down-left.
# Each part is (path, colour); None means the theme's text colour.
ICONS = {
    "pen": [
        ("M -1.8 2.5 L -1.8 -7.2 Q -1.8 -8.5 0 -8.5 Q 1.8 -8.5 1.8 -7.2 L 1.8 2.5 Z", None),
        ("M -1.8 3.6 L 1.8 3.6 L 0 8.5 Z", TOOLS["pen"][0]),
    ],
    "marker": [
        ("M -3 0.5 L -3 -7 Q -3 -8 -2 -8 L 2 -8 Q 3 -8 3 -7 L 3 0.5 Z", None),
        ("M -2.2 1.5 L 2.2 1.5 L 2.2 3.4 L -2.2 3.4 Z", None),
        ("M -2.2 4.4 L 2.2 4.4 L 2.2 5.8 L -2.2 8 Z", TOOLS["marker"][0]),
    ],
}


def draw_icon(snap, kind, fg, size):
    """Draw a tool icon into a size x size box."""
    snap.save()
    snap.translate(Graphene.Point().init(size / 2, size / 2))
    snap.scale(size / 18, size / 18)
    snap.rotate(45)
    for data, color in ICONS[kind]:
        path = Gsk.Path.parse(data)
        snap.append_fill(path, Gsk.FillRule.WINDING, fg if color is None else rgba(*color))
        if color is not None:  # outline the coloured tip so yellow reads on white
            snap.append_stroke(path, Gsk.Stroke.new(0.8), fg)
    snap.restore()


class ToolIcon(Gtk.Widget):
    def __init__(self, kind, size=18):
        super().__init__()
        self.kind, self.size = kind, size
        self.set_size_request(size, size)

    def do_snapshot(self, snap):
        draw_icon(snap, self.kind, self.get_color(), self.size)


def stroke_node(base, stroke):
    """Return `base` with one stroke drawn on top (all in image pixels)."""
    tool, width, pts = stroke
    rgba, _, blend = TOOLS[tool]
    builder = Gsk.PathBuilder.new()
    builder.move_to(*pts[0])
    for p in pts[1:] if len(pts) > 1 else [(pts[0][0] + 0.01, pts[0][1])]:
        builder.line_to(*p)
    st = Gsk.Stroke.new(width)
    st.set_line_cap(Gsk.LineCap.ROUND)
    st.set_line_join(Gsk.LineJoin.ROUND)
    color = Gdk.RGBA()
    color.red, color.green, color.blue, color.alpha = rgba

    snap = Gtk.Snapshot()
    if blend is not None:
        snap.push_blend(blend)
        snap.append_node(base)
        snap.pop()
        snap.append_stroke(builder.to_path(), st, color)
        snap.pop()
    else:
        snap.append_node(base)
        snap.append_stroke(builder.to_path(), st, color)
    return snap.to_node()


def compose(texture, strokes):
    snap = Gtk.Snapshot()
    snap.append_texture(texture, rect(0, 0, texture.get_width(), texture.get_height()))
    node = snap.to_node()
    for s in strokes:
        node = stroke_node(node, s)
    return node


class Canvas(Gtk.Widget):
    def __init__(self, texture):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.tex = texture
        self.iw, self.ih = texture.get_width(), texture.get_height()
        self.strokes = []
        self.current = None
        self.base = compose(texture, [])
        self.tool = "pen"
        self.on_change = None  # called after each finished stroke or undo
        self.max_scale = 1.0  # image px -> widget px cap, set from monitor scale
        self.set_cursor(Gdk.Cursor.new_from_name("crosshair"))

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.on_begin)
        drag.connect("drag-update", self.on_update)
        drag.connect("drag-end", self.on_end)
        self.add_controller(drag)

    # image <-> widget mapping
    def fit(self):
        w, h = self.get_width(), self.get_height()
        s = min(w / self.iw, h / self.ih, self.max_scale)
        return s, (w - self.iw * s) / 2, (h - self.ih * s) / 2

    def to_image(self, x, y):
        s, ox, oy = self.fit()
        return ((x - ox) / s, (y - oy) / s)

    def do_snapshot(self, snap):
        s, ox, oy = self.fit()
        snap.save()
        snap.translate(Graphene.Point().init(ox, oy))
        snap.scale(s, s)
        node = self.base if self.current is None else stroke_node(self.base, self.current)
        snap.append_node(node)
        snap.restore()

    # drawing
    def on_begin(self, g, x, y):
        self.grab_focus()
        s, _, _ = self.fit()
        self.start = (x, y)
        self.current = (self.tool, TOOLS[self.tool][1] / s, [self.to_image(x, y)])
        self.queue_draw()

    def on_update(self, g, dx, dy):
        if self.current is None:
            return
        p = self.to_image(self.start[0] + dx, self.start[1] + dy)
        pts = self.current[2]
        if g.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK:
            del pts[1:]
        pts.append(p)
        self.queue_draw()

    def on_end(self, g, dx, dy):
        if self.current is None:
            return
        self.strokes.append(self.current)
        self.base = stroke_node(self.base, self.current)
        self.current = None
        self.queue_draw()
        self.changed()

    def undo(self):
        if self.strokes:
            self.strokes.pop()
            self.base = compose(self.tex, self.strokes)
            self.queue_draw()
            self.changed()

    def changed(self):
        if self.on_change:
            self.on_change()

    def export(self):
        renderer = self.get_native().get_renderer()
        gpu = renderer.render_texture(self.base, rect(0, 0, self.iw, self.ih))
        # Download to a plain memory texture so the clipboard copy doesn't
        # depend on the GPU renderer staying alive.
        dl = Gdk.TextureDownloader.new(gpu)
        dl.set_format(Gdk.MemoryFormat.R8G8B8A8)
        data, stride = dl.download_bytes()
        return Gdk.MemoryTexture.new(self.iw, self.ih, Gdk.MemoryFormat.R8G8B8A8, data, stride)


class SnipWindow(Gtk.ApplicationWindow):
    def __init__(self, app, path):
        super().__init__(application=app, title="snip")
        self.path = path
        self.copied = False
        self.canvas = Canvas(Gdk.Texture.new_from_filename(path))
        # Copy after the redraw, so the stroke appears before the export runs.
        self.canvas.on_change = lambda: GLib.idle_add(lambda: self.copy() and False)
        self.set_child(self.canvas)

        bar = Gtk.HeaderBar()
        self.set_titlebar(bar)
        pen = Gtk.ToggleButton(child=ToolIcon("pen"), active=True, tooltip_text="Red pen (1)")
        marker = Gtk.ToggleButton(child=ToolIcon("marker"), group=pen, tooltip_text="Yellow marker (2)")
        pen.connect("toggled", lambda b: b.get_active() and self.set_tool("pen"))
        marker.connect("toggled", lambda b: b.get_active() and self.set_tool("marker"))
        self.tool_buttons = {"pen": pen, "marker": marker}
        for b in (pen, marker):
            bar.pack_start(b)
        for icon, tip, fn in [
            ("edit-undo-symbolic", "Undo (Ctrl+Z)", self.canvas.undo),
            ("edit-copy-symbolic", "Copy (Ctrl+C)", self.copy),
            ("document-save-symbolic", "Save (Ctrl+S)", self.save),
        ]:
            b = Gtk.Button(icon_name=icon, tooltip_text=tip)
            b.connect("clicked", lambda _b, fn=fn: fn())
            bar.pack_end(b) if icon != "edit-undo-symbolic" else bar.pack_start(b)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.connect("close-request", self.on_close)

        # Open at the image's native size, within 90% of the monitor.
        mon = Gdk.Display.get_default().get_monitors().get_item(0)
        scale = mon.get_scale() if hasattr(mon, "get_scale") else mon.get_scale_factor()
        geo = mon.get_geometry()
        self.canvas.max_scale = 1.0 / scale
        w = min(max(self.canvas.iw / scale, 320), geo.width * 0.9)
        h = min(max(self.canvas.ih / scale, 200), geo.height * 0.9)
        self.set_default_size(int(w), int(h) + 46)

    def set_tool(self, tool):
        self.canvas.tool = tool
        self.tool_buttons[tool].set_active(True)

    def copy(self):
        # Offer ready-encoded PNG bytes, so the compositor's clipboard manager
        # can read them in one quick transfer before we exit.
        png = self.canvas.export().save_to_png_bytes()
        self.get_clipboard().set_content(Gdk.ContentProvider.new_for_bytes("image/png", png))
        self.copied = True

    def save(self):
        root, _ = os.path.splitext(self.path)
        out = f"{root}-annotated-{time.strftime('%H%M%S')}.png"
        self.canvas.export().save_to_png(out)
        self.set_title(f"snip — saved {os.path.basename(out)}")

    def on_key(self, ctl, keyval, keycode, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        name = Gdk.keyval_name(keyval)
        if ctrl and name in ("z", "Z"):
            self.canvas.undo()
        elif ctrl and name in ("c", "C"):
            self.copy()
        elif ctrl and name in ("s", "S"):
            self.save()
        elif name in ("1", "KP_1", "p"):
            self.set_tool("pen")
        elif name in ("2", "KP_2", "m"):
            self.set_tool("marker")
        elif name == "Escape":
            self.close()
        else:
            return False
        return True

    def on_close(self, *_):
        # Hide at once, but give GNOME's clipboard manager a moment to take
        # its copy of our last image before the process exits.
        if not self.get_visible():
            return True
        if not self.copied:
            self.copy()
        self.set_visible(False)
        GLib.timeout_add(1000, lambda: self.destroy() and False)
        return True


class SnipApp(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_OPEN,
        )

    def do_open(self, files, n, hint):
        for f in files:
            SnipWindow(self, f.get_path()).present()

    def do_activate(self):
        self.hold()
        bus = self.get_dbus_connection()
        token = f"snip{os.getpid()}"
        sender = bus.get_unique_name()[1:].replace(".", "_")
        request = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"

        def on_response(conn, sender_name, path, iface, signal, params):
            code, results = params.unpack()
            if code == 0 and "uri" in results:
                SnipWindow(self, Gio.File.new_for_uri(results["uri"]).get_path()).present()
            self.release()  # cancelled: nothing holds the app, so it exits

        bus.signal_subscribe(
            "org.freedesktop.portal.Desktop", "org.freedesktop.portal.Request",
            "Response", request, None, Gio.DBusSignalFlags.NONE, on_response,
        )
        bus.call_sync(
            "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Screenshot", "Screenshot",
            GLib.Variant("(sa{sv})", ("", {
                "handle_token": GLib.Variant("s", token),
                "interactive": GLib.Variant("b", True),
            })),
            GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, -1, None,
        )


if __name__ == "__main__":
    sys.exit(SnipApp().run(sys.argv))
