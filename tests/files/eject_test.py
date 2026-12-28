"""Drives that can be taken out have a button for it: what it asks for, what is shown meanwhile and what is said after."""
import os, sys, unittest

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

sys.path.insert(0, os.path.join(os.environ.get("LUMEN_PREFIX", "/usr/local"), "share/lumen-wm"))
import lumen_files_side as side

ROOT = "file:///media/x/stick"


class Drive:
    def __init__(self, removable, volumes=()):
        self.removable, self.volumes = removable, volumes

    def is_removable(self):
        return self.removable

    is_media_removable = is_removable

    def get_volumes(self):
        return list(self.volumes)


class Thing:
    """A volume or a mount."""

    def __init__(self, drive=None, eject=False, unmount=False, mount=None):
        self.drive, self.eject, self.unmount, self.mount = drive, eject, unmount, mount
        self.asked, self.error = [], None

    def get_drive(self):
        return self.drive

    def can_eject(self):
        return self.eject

    def can_unmount(self):
        return self.unmount

    def get_mount(self):
        return self.mount

    def eject_with_operation(self, flags, op, cancel, done):
        self.asked.append(("eject", done))

    def unmount_with_operation(self, flags, op, cancel, done):
        self.asked.append(("unmount", done))

    def finish(self, _result):
        if self.error:
            raise self.error

    eject_with_operation_finish = unmount_with_operation_finish = finish


def place(removable, **can):
    drive = Drive(removable)
    mount = Thing(drive, **can)
    volume = Thing(drive, mount=mount)
    drive.volumes = [volume]
    return side.Place(ROOT, "Stick", None, "drive", volume, mount)


class Which(unittest.TestCase):
    def test_what_can_be_taken_out(self):
        self.assertTrue(place(True, eject=True).ejectable())
        self.assertTrue(place(True, unmount=True).ejectable(), "a USB disk can only be unmounted")
        self.assertFalse(place(False, unmount=True).ejectable(), "a disk inside the computer")
        self.assertFalse(side.Place("file:///", "Computer", None, "drive").ejectable())
        self.assertTrue(side.Place("sftp://a/", "a", None, "drive", mount=Thing(unmount=True)).ejectable(), "a server")
        self.assertFalse(side.Place(None, "Stick", None, "drive", Thing(Drive(True))).ejectable(), "not in use")


@unittest.skipUnless(Gtk.init_check()[0], "no display")
class TakingOut(unittest.TestCase):
    def setUp(self):
        self.opened, self.said = [], []
        self.bar = side.Sidebar(lambda uri, new: self.opened.append(uri), self.said.append)

    def go(self, p, at=ROOT):
        self.bar.current = at
        self.bar._gather = lambda: ([], [p])
        self.bar.rebuild()
        self.assertIsInstance(p.eject, Gtk.Button)
        p.eject.clicked()
        while Gtk.events_pending():
            Gtk.main_iteration()
        self.assertIsInstance(p.eject, Gtk.Spinner, "it is seen that it works on it")

    def test_a_usb_disk_is_unmounted(self):
        p = place(True, unmount=True)
        self.go(p, ROOT + "/folder")
        self.assertEqual(self.opened, [Gio.File.new_for_path(GLib.get_home_dir()).get_uri()], "the window leaves it")
        (how, done), = p.mount.asked
        self.assertEqual(how, "unmount")
        p.mount.mount = None
        p.volume.mount = None
        done(p.mount, None)
        self.assertIn("unplugged now", self.said[0])
        self.assertIsInstance(p.eject, Gtk.Button)

    def test_a_stick_is_ejected_and_a_failure_is_said(self):
        p = place(True, eject=True, unmount=True)
        self.go(p, "file:///other")
        self.assertEqual(self.opened, [])
        (how, done), = p.mount.asked
        self.assertEqual(how, "eject")
        p.mount.error = GLib.Error("busy", "g-io-error-quark", Gio.IOErrorEnum.BUSY)
        done(p.mount, None)
        self.assertIn("busy", self.said[0])
        self.assertIsInstance(p.eject, Gtk.Button, "it can be tried again")

    def test_the_other_parts_of_the_drive_are_told_of(self):
        p = place(True, unmount=True)
        p.volume.drive.volumes.append(Thing(p.volume.drive, mount=Thing()))
        self.go(p)
        p.mount.asked[0][1](p.mount, None)
        self.assertIn("others in use", self.said[0])


if __name__ == "__main__":
    unittest.main()
