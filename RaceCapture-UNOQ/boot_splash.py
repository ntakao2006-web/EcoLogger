#!/usr/bin/python3
"""EcoCapture boot splash: one full-screen picture on the HDMI screen (Xorg :2) from the moment the X server is
up until the EcoCapture DASH is on screen (2026-12-03, the user's idea: like a car's emblem at start-up).

What it hides: the black screen after Linux hands over to X, and the EcoCapture admin window
(ecocapture-native), which starts a few seconds before the DASH and was seen for about 5 s at every
power-on. The admin window is paused (SIGSTOP, as the DASH itself does once it is up) and the splash keeps
itself on top; once the DASH window is there the splash stops raising itself, the DASH comes over it
(ecocapture_dash.py raises itself every second) and the splash exits. The DASH keeps the admin window
paused. If the DASH never comes (TIMEOUT_S), the admin window is let go again and the splash exits.

Runs as ecocapture-splash.service, only while the DASH is the power-on screen (ExecCondition).
Linux's own boot messages are kept off the screen by `quiet` in the boot entry (install-splash.sh).
Acquisition, recording and RCP are not touched.

The picture: boot_logo.png beside this file when there is one (fitted to the screen on black); otherwise
the words EcoLogger V2 in Oswald (the DASH's number font).

  boot_splash.py                                    the splash
  boot_splash.py --snapshot out.png [--size WxH]    paint it into a PNG and exit (no window)
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

LOGO_PATH = HERE / 'boot_logo.png'
DASH_TITLE = b'EcoCapture DASH'  # ecocapture_dash.py's window title
COVERED = 'ecocapture-native'  # the admin window that starts before the DASH
TEXT = 'EcoLogger V2'  # the user's pick (2026-12-03)
TEXT_COLOUR = (0xf2 / 255, 0xf2 / 255, 0xf2 / 255)  # the DASH's white
TEXT_HEIGHT = 0.14  # the word's font size over the screen height
FADE_IN_S = 0.8
TICK_MS = 100  # raise and pause this often until the DASH is up (the admin window shows for at most one tick)
AFTER_DASH_S = 1.5  # the DASH raises itself every second: it is on top by then
TIMEOUT_S = 120.0
X_WAIT_S = 20.0


def paint(ctx, w, h, alpha, Pango=None, PangoCairo=None, logo=None):
    """Black, and the logo (or the word) at alpha (0..1, the fade-in)."""
    ctx.set_source_rgb(0, 0, 0)
    ctx.paint()
    if logo is not None:
        lw, lh = logo.get_width(), logo.get_height()
        k = min(w / lw, h / lh)
        ctx.save()
        ctx.translate((w - lw * k) / 2, (h - lh * k) / 2)
        ctx.scale(k, k)
        ctx.set_source_surface(logo, 0, 0)
        ctx.paint_with_alpha(alpha)
        ctx.restore()
        return
    if Pango is None:
        return
    layout = PangoCairo.create_layout(ctx)
    font = Pango.FontDescription.from_string('Oswald, DejaVu Sans')
    font.set_weight(500)
    font.set_absolute_size(h * TEXT_HEIGHT * Pango.SCALE)
    try:
        font.set_variations('wght=500')
    except AttributeError:
        pass
    layout.set_font_description(font)
    layout.set_text(TEXT, -1)
    _ink, logical = layout.get_pixel_extents()
    ctx.set_source_rgba(*TEXT_COLOUR, alpha)
    ctx.move_to((w - logical.width) / 2 - logical.x, (h - logical.height) / 2 - logical.y)
    PangoCairo.show_layout(ctx, layout)


def load_logo(cairo):
    if LOGO_PATH.is_file():
        try:
            return cairo.ImageSurface.create_from_png(str(LOGO_PATH))
        except Exception:  # a broken file: the word instead
            return None
    return None


class X11:
    """The few Xlib calls needed to find the DASH's window by its title (libX11 is always there under GTK)."""

    def __init__(self, name: bytes | None = None):
        self.lib = ctypes.CDLL('libX11.so.6')
        lib = self.lib
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                   ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
                                   ctypes.POINTER(ctypes.c_uint)]
        lib.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
        lib.XFree.argtypes = [ctypes.c_void_p]
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.display = lib.XOpenDisplay(name)
        self._handler = None

    def ignore_errors(self):
        """A window can go away between XQueryTree and XFetchName (BadWindow). Xlib's default handler, and
        GDK's, would end the process over it; a splash just carries on. Process-wide, so called after GTK
        has set its own."""
        handler_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        self._handler = handler_type(lambda _display, _event: 0)
        self.lib.XSetErrorHandler.argtypes = [handler_type]
        self.lib.XSetErrorHandler.restype = ctypes.c_void_p
        self.lib.XSetErrorHandler(self._handler)

    def has_window(self, title: bytes) -> bool:
        lib, d = self.lib, self.display
        root, parent = ctypes.c_ulong(), ctypes.c_ulong()
        children = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_uint()
        if not lib.XQueryTree(d, lib.XDefaultRootWindow(d), ctypes.byref(root), ctypes.byref(parent),
                              ctypes.byref(children), ctypes.byref(count)):
            return False
        found = False
        try:
            for i in range(count.value):
                name = ctypes.c_char_p()
                if lib.XFetchName(d, children[i], ctypes.byref(name)) and name.value:
                    found = name.value == title
                    lib.XFree(name)
                    if found:
                        break
        finally:
            if children:
                lib.XFree(children)
        return found


def wait_for_x(timeout: float) -> X11 | None:
    """The splash starts as soon as Xorg's unit has started; the server takes a moment to accept clients."""
    end = time.monotonic() + timeout
    while True:
        x = X11()
        if x.display:
            return x
        if time.monotonic() > end:
            return None
        time.sleep(0.2)


def run_gui():
    x = wait_for_x(X_WAIT_S)
    if x is None:
        return 1
    import warnings
    warnings.filterwarnings('ignore', category=DeprecationWarning)  # Gdk.Screen.get_width / get_height
    import cairo
    import gi
    gi.require_version('Gtk', '3.0')
    gi.require_version('Gdk', '3.0')
    gi.require_version('Pango', '1.0')
    gi.require_version('PangoCairo', '1.0')
    from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo
    from display_load_control import set_paused
    try:
        from ecocapture_dash import add_own_fonts
        add_own_fonts()  # Oswald, for this process only
    except Exception:
        pass

    logo = load_logo(cairo)
    started = time.monotonic()
    state = {'dash_since': None}

    win = Gtk.Window(title='EcoCapture splash')
    win.set_decorated(False)
    screen = win.get_screen()
    win.set_default_size(screen.get_width(), screen.get_height())
    win.move(0, 0)
    area = Gtk.DrawingArea()
    win.add(area)

    def on_draw(_widget, ctx):
        alpha = min(1.0, (time.monotonic() - started) / FADE_IN_S)
        paint(ctx, area.get_allocated_width(), area.get_allocated_height(), alpha, Pango, PangoCairo, logo)
        return False

    def on_realize(_widget):
        window = win.get_window()
        window.set_override_redirect(True)  # no window manager on :2; cover the whole screen
        window.set_cursor(Gdk.Cursor.new_for_display(window.get_display(), Gdk.CursorType.BLANK_CURSOR))

    def on_screen(scr):  # the DASH sets the HDMI mode again (hdmi_display.py) before it starts
        win.resize(scr.get_width(), scr.get_height())

    def tick():
        now = time.monotonic()
        if now - started < FADE_IN_S + 0.2:
            area.queue_draw()
        if state['dash_since'] is None:
            set_paused(COVERED, True)  # no-op until it has started; the DASH takes over the pause later
            window = win.get_window()
            if window:
                window.raise_()
            if x.has_window(DASH_TITLE):
                state['dash_since'] = now
            elif now - started > TIMEOUT_S:  # no DASH: show what there is
                set_paused(COVERED, False)
                Gtk.main_quit()
                return False
        elif now - state['dash_since'] > AFTER_DASH_S:
            Gtk.main_quit()
            return False
        return True

    area.connect('draw', on_draw)
    win.connect('realize', on_realize)
    screen.connect('size-changed', on_screen)
    win.show_all()
    x.ignore_errors()
    GLib.timeout_add(TICK_MS, tick)
    Gtk.main()
    return 0


def snapshot(path: str, size: str | None):
    import cairo
    import gi
    gi.require_version('Pango', '1.0')
    gi.require_version('PangoCairo', '1.0')
    from gi.repository import Pango, PangoCairo
    try:
        from ecocapture_dash import add_own_fonts
        add_own_fonts()
    except Exception:
        pass
    w, h = (int(v) for v in (size or '1920x1080').lower().split('x'))
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    paint(cairo.Context(surface), w, h, 1.0, Pango, PangoCairo, load_logo(cairo))
    surface.write_to_png(path)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='EcoCapture boot splash')
    parser.add_argument('--snapshot', help='paint the splash into this PNG and exit')
    parser.add_argument('--size', help='WxH for --snapshot (default 1920x1080)')
    args = parser.parse_args(argv)
    if args.snapshot:
        return snapshot(args.snapshot, args.size)
    os.environ.setdefault('DISPLAY', ':2')
    return run_gui()


if __name__ == '__main__':
    sys.exit(main())
