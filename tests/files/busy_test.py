"""That a click is seen to be heard: buttons that look pressed, and something that says what goes on while it does."""
import os, shutil, sys, tempfile, threading, time, types, unittest
from unittest import mock

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk

sys.path.insert(0, os.path.join(os.environ.get("LUMEN_PREFIX", "/usr/local"), "share/lumen-wm"))
import lumen_files_apps as apps
import lumen_files_archive as arc
import lumen_files_dialogs as dialogs
import lumen_files_install as install
import lumen_files_side as side
import lumen_files_window as window
from lumen_files_model import Prefs
from lumen_theme import theme

APP = None


def wait(what, seconds=5):
    """Until what(), with the main loop running; whether it came."""
    end = time.monotonic() + seconds
    while not what():
        if time.monotonic() > end:
            return False
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(.005)
    return True


def pause(seconds):
    wait(lambda: False, seconds)


def setUpModule():
    global APP
    if not Gtk.init_check()[0]:
        raise unittest.SkipTest("no display")
    css = Gtk.CssProvider()
    css.load_from_data((window.CSS % theme()).encode())
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 900)
    APP = Gtk.Application(application_id="org.lumen.FilesBusyTest", flags=Gio.ApplicationFlags.NON_UNIQUE)
    APP.register(None)
    APP.jobs = dialogs.Jobs(APP)


class Pressed(unittest.TestCase):
    def colour(self, top, inside, name, state):
        """The background of a button of the class name in state, beside its text."""
        w = Gtk.OffscreenWindow()
        w.get_style_context().add_class(top)
        box, b = Gtk.Box(), Gtk.Button(label="Install")
        if inside:
            box.get_style_context().add_class(inside)
        if name:
            b.get_style_context().add_class(name)
        w.add(box)
        box.add(b)
        w.show_all()
        b.set_state_flags(state, True)
        pause(.3)       # themes fade from one to the other
        p, a = w.get_pixbuf(), b.get_allocation()
        at = (a.y + 2) * p.get_rowstride() + (a.x + a.width // 2) * p.get_n_channels()
        got = p.get_pixels()[at:at + 3]
        w.destroy()
        return got

    def test_it_shows_over_any_colour(self):
        over = Gtk.StateFlags.PRELIGHT
        for where in (("files", None, None), ("files", "side", None), ("files", "side", "current"),
                      ("files", "side", "eject"), ("files-dialog", None, None),
                      ("files-dialog", None, "suggested-action"), ("files-dialog", None, "destructive-action"),
                      ("preview", "foot", None)):
            a, b = self.colour(*where, over), self.colour(*where, over | Gtk.StateFlags.ACTIVE)
            self.assertGreater(max(abs(x - y) for x, y in zip(a, b)), 15, (where, tuple(a), tuple(b)))


class InWindow(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for d in ("one", "slow", "none"):
            os.mkdir(os.path.join(self.dir, d))
        for f in ("one/a.txt", "slow/b.txt"):
            open(os.path.join(self.dir, f), "w").close()
        self.w = window.Window(APP, Prefs(), theme())
        self.addCleanup(self.w.destroy)
        self.w.show()
        self.w.open(self.uri("one"))
        self.tab = self.w.tab
        self.assertTrue(wait(lambda: self.tab.view.entries))

    def uri(self, name):
        return Gio.File.new_for_path(os.path.join(self.dir, name)).get_uri()

    def pointer(self):
        return self.w.get_window().get_cursor() is not None

    def said(self):
        return self.tab.message.get_text() if self.tab.bar.get_reveal_child() else ""


class Reading(InWindow):
    def slowly(self, name, seconds=.6):
        load, slow = window.Folder.load, self.uri(name)

        def late(folder):
            if folder.uri != slow:
                return load(folder)
            GLib.timeout_add(int(seconds * 1000), lambda: folder._cancel.is_cancelled() or load(folder))
        p = mock.patch.object(window.Folder, "load", late)
        p.start()
        self.addCleanup(p.stop)

    def test_a_slow_folder_shows_that_it_is_read(self):
        self.slowly("slow")
        self.w.open(self.uri("slow"))
        self.assertFalse(self.tab.wait.get_visible(), "not at once")
        self.assertTrue(self.tab.view.entries, "nor is what was there gone")
        self.assertTrue(wait(self.tab.wait.get_visible, .4))
        self.assertEqual(self.tab.view.entries, [])
        self.assertEqual(self.tab.view.empty_text, "", "it is not known to be empty")
        self.assertTrue(wait(lambda: self.tab.view.entries))
        self.assertFalse(self.tab.wait.get_visible())

    def test_an_empty_one_says_so_only_then(self):
        self.slowly("none", .4)
        self.w.open(self.uri("none"))
        self.assertTrue(wait(self.tab.wait.get_visible, .35))
        self.assertTrue(wait(lambda: not self.tab.loading))
        self.assertIsNone(self.tab.view.empty_text)
        self.assertFalse(self.tab.wait.get_visible())

    def test_a_quick_one_shows_nothing(self):
        seen = []
        self.tab.wait.connect("show", lambda *_: seen.append(1))
        self.w.open(self.uri("slow"))
        pause(.4)
        self.assertEqual(seen, [])
        self.assertTrue(self.tab.view.entries)

    def test_the_same_one_again_keeps_what_it_shows(self):
        self.w.open(self.uri("slow"))
        self.assertTrue(wait(lambda: not self.tab.loading))
        self.slowly("slow")
        self.tab.reload()
        self.assertTrue(wait(self.pointer, .4))
        self.assertTrue(self.tab.view.entries)
        self.assertTrue(wait(lambda: not self.tab.loading))
        self.assertFalse(self.pointer())

    def test_going_elsewhere_or_closing_meanwhile(self):
        self.slowly("slow")
        self.w.open(self.uri("slow"))
        self.assertTrue(wait(self.tab.wait.get_visible, .4))
        self.w.open(self.uri("one"))
        self.assertFalse(self.tab.wait.get_visible())
        self.w.open(self.uri("slow"))
        self.w.destroy()
        pause(.8)


class Opening(InWindow):
    def test_a_file_says_that_it_opens_until_the_window_is_left(self):
        with mock.patch.object(Gio.AppInfo, "launch_default_for_uri_async") as launch:
            self.tab._activated(self.tab.view, self.tab.view.entries[0])
        self.assertIsInstance(launch.call_args[0][1], Gio.AppLaunchContext)
        self.assertTrue(self.pointer())
        self.assertEqual(self.said(), "", "a quick application needs no words")
        self.assertTrue(wait(self.said, 1))
        self.assertIn("a.txt", self.said())
        with mock.patch.object(self.w, "is_active", lambda: False):
            self.w.notify("is-active")
        self.assertEqual(self.said(), "")
        self.assertFalse(self.pointer())

    def test_it_is_not_waited_for_without_end(self):
        with mock.patch.object(window, "_OPENING", 500), mock.patch.object(Gio.AppInfo, "launch_default_for_uri_async"):
            self.tab._activated(self.tab.view, self.tab.view.entries[0])
        self.assertTrue(wait(self.said, 1))
        self.assertTrue(wait(lambda: not self.said() and not self.pointer(), 1))

    def test_what_went_wrong_before_stays_said(self):
        self.tab.say("the disk is full")
        with mock.patch.object(window, "_OPENING", 600), mock.patch.object(Gio.AppInfo, "launch_default_for_uri_async"):
            self.tab._activated(self.tab.view, self.tab.view.entries[0])
        pause(.5)
        self.assertEqual(self.said(), "the disk is full")
        self.assertTrue(wait(lambda: not self.pointer(), 1))
        self.assertEqual(self.said(), "the disk is full", "nor does it go once the other ends")

    def test_a_search_that_stops_says_so_over_what_goes_on(self):
        with mock.patch.object(window, "_OPENING", 700), mock.patch.object(Gio.AppInfo, "launch_default_for_uri_async"):
            self.tab._activated(self.tab.view, self.tab.view.entries[0])
        self.assertTrue(wait(self.said, .6))
        self.tab._search_full()
        self.assertTrue(wait(lambda: not self.pointer(), 1))
        self.assertIn("5000", self.said())

    def test_a_failure_stays_said(self):
        entry = types.SimpleNamespace(uri="nothing-opens-this:x", name="x", is_dir=False, content_type="", title=None)
        self.tab.open_file(entry)
        self.assertTrue(wait(self.said))
        pause(.5)
        self.assertNotIn("…", self.said())
        self.assertFalse(self.pointer())

    def test_what_is_in_an_archive(self):
        go = threading.Event()

        def copy(archive, inner):
            go.wait(5)
            raise arc.Unreadable("damaged")
        with mock.patch.object(arc, "open_copy", copy):
            self.w.open_member(self.tab, arc.make_uri(self.uri("x.zip"), "in/c.txt"))
            self.assertTrue(self.pointer())
            self.assertTrue(wait(lambda: "c.txt" in self.said(), 1))
            go.set()
            self.assertTrue(wait(lambda: "damaged" in self.said()))
        self.assertFalse(self.pointer())

    def test_closed_meanwhile(self):
        go = threading.Event()
        with mock.patch.object(arc, "open_copy", lambda *_a: go.wait(5) and "/x"), \
                mock.patch.object(Gio.AppInfo, "launch_default_for_uri_async") as launch:
            self.w.open_member(self.tab, arc.make_uri(self.uri("x.zip"), "c.txt"))
            self.w.destroy()
            go.set()
            pause(.5)
        launch.assert_not_called()

    def test_updating_an_archive_with_the_window_closed_meanwhile(self):
        go, asked, path = threading.Event(), [], os.path.join(self.dir, "c.txt")
        open(path, "w").close()
        other = window.Window(APP, Prefs(), theme())
        self.addCleanup(other.destroy)
        window.OPENED.watch(path, self.uri("x.zip"), "c.txt", self.w)
        self.addCleanup(window.OPENED.files.clear)
        window.OPENED.pending.append(path)
        window.OPENED._tell(self.w)
        self.assertTrue(other.updatebar.get_reveal_child())
        with mock.patch.object(arc, "update", lambda *_a: (asked.append(1), go.wait(5))):
            self.w._update_archive()
            other._update_archive()
            self.w.destroy()
            go.set()
            self.assertTrue(wait(lambda: not window.OPENED.putting))
        self.assertEqual(len(asked), 1, "once is enough")
        self.assertEqual(window.OPENED.pending, [])
        self.assertFalse(other.updatebar.get_reveal_child(), "nothing is left to put back")

    def test_the_wallpaper(self):
        for code, left in ((0, ""), (1, "wallpaper")):
            program = os.path.join(self.dir, "lumen-wallpaper")
            with open(program, "w") as f:
                f.write("#!/bin/sh\nsleep .6\nexit %d\n" % code)
            os.chmod(program, 0o755)
            self.tab.view.select([self.uri("one/a.txt")])
            with mock.patch.object(window.shutil, "which", lambda _n: program), \
                    mock.patch.object(self.w, "_image", lambda _e: True):
                self.w._wallpaper()
            self.assertTrue(self.pointer())
            self.assertTrue(wait(self.said, .5))
            self.assertTrue(wait(lambda: not self.pointer()))
            self.assertIn(left, self.said())
            self.assertEqual(bool(self.said()), bool(left))


class Drives(unittest.TestCase):
    class Volume:
        def __init__(self):
            self.asked, self.mount_, self.error = [], None, None

        def get_mount(self):
            return self.mount_

        def can_mount(self):
            return True

        def can_eject(self):
            return False

        def mount(self, flags, op, cancel, done):
            self.asked.append(done)

        def mount_finish(self, _r):
            if self.error:
                raise self.error

    def setUp(self):
        self.opened, self.said, self.volume = [], [], self.Volume()
        self.bar = side.Sidebar(lambda uri, new: self.opened.append(uri), self.said.append)
        self.bar._gather = lambda: ([], [side.Place(None, "Stick", None, "drive", self.volume)])
        self.bar.rebuild()

    def mark(self):
        return getattr(self.bar.places[0], "eject", None)

    def test_mounting_shows_until_it_ends(self):
        self.bar.places[0].button.clicked()
        self.bar.places[0].button.clicked()
        self.assertEqual(len(self.volume.asked), 1, "once is enough")
        self.assertIsNone(self.mark())
        self.assertTrue(wait(lambda: isinstance(self.mark(), Gtk.Spinner), 1))
        self.assertFalse(self.bar.places[0].button.get_sensitive())
        self.volume.error = GLib.Error("no", "g-io-error-quark", Gio.IOErrorEnum.FAILED)
        self.volume.asked[0](self.volume, None)
        self.assertIsNone(self.mark())
        self.assertIn("no", self.said[0])
        self.bar.places[0].button.clicked()
        self.assertEqual(len(self.volume.asked), 2, "it can be tried again")

    def test_closed_meanwhile(self):
        self.bar.places[0].button.clicked()
        self.volume.mount_ = types.SimpleNamespace(get_root=lambda: Gio.File.new_for_path("/x"))
        self.bar.destroy()
        self.volume.asked[0](self.volume, None)
        self.assertEqual(self.opened, [])


class Progress(unittest.TestCase):
    def shown(self, seconds):
        """When the row of an operation that takes seconds was shown, and for how long."""
        p, start, seen = dialogs.Progress(APP.jobs), time.monotonic(), []
        APP.jobs.start("Copying", None, lambda ops, job: time.sleep(seconds))
        while time.monotonic() - start < seconds + 1.2:
            pause(.02)
            if p.get_reveal_child():
                seen.append(time.monotonic() - start)
        p.destroy()
        return (seen[0], seen[-1] - seen[0]) if seen else None

    def test_soon_and_not_for_an_instant(self):
        self.assertIsNone(self.shown(.03))
        at, long = self.shown(.25)
        self.assertLess(at, .24)
        self.assertGreater(long, .4)
        self.assertLess(long, .8)


class Installing(unittest.TestCase):
    def test_uninstall_asks_at_once_and_looks_meanwhile(self):
        go, done = threading.Event(), []
        with mock.patch.object(apps, "removed_with", lambda p: [p, "other"]):
            d = install.Uninstall(None, "App", lambda: go.wait(5) and "pack", done.append, done.append)
            d.present()
            self.assertFalse(d.accept.get_sensitive())
            self.assertTrue(d.spinner.get_visible() and d.cancel.get_sensitive())
            go.set()
            self.assertTrue(wait(d.accept.get_sensitive))
        self.assertIn("pack", d.about.get_text())
        self.assertIn("other", d.about.get_text())
        self.assertFalse(d.spinner.get_visible())
        d.destroy()

    def test_what_is_of_no_package(self):
        other = []
        d = install.Uninstall(None, "App", lambda: None, None, lambda: other.append(1))
        self.assertTrue(wait(lambda: other))
        self.assertTrue(d.gone)

    def test_an_error_is_told_and_closing_is_no_trouble(self):
        def fail():
            raise OSError(2, "No dpkg")
        d = install.Uninstall(None, "App", fail, None, None)
        self.assertTrue(wait(lambda: "No dpkg" in d.status.get_text()))
        self.assertFalse(d.accept.get_sensitive())
        d.destroy()
        d = install.Uninstall(None, "App", lambda: time.sleep(.2), None, lambda: self.fail("closed"))
        d.destroy()
        pause(.4)

    def test_an_appimage_is_moved_with_the_window_alive(self):
        for error in (None, OSError(28, "Full")):
            def move(path):
                time.sleep(.5)
                if error:
                    raise error
                return "file:///there"
            done, ticks = [], []
            with mock.patch.object(apps, "check_appimage", lambda p: None), \
                    mock.patch.object(apps, "install_appimage", move):
                d = install.Install(None, "file:///x/A.AppImage", "appimage", done.append)
                d.present()
                timer = GLib.timeout_add(20, lambda: ticks.append(1) or True)
                d.response(Gtk.ResponseType.OK)
                self.assertTrue(wait(lambda: done or "Full" in d.status.get_text()))
                GLib.source_remove(timer)
            self.assertGreater(len(ticks), 10)
            self.assertEqual(done, [] if error else [["file:///there"]])
            if error:
                d.destroy()


if __name__ == "__main__":
    unittest.main()
