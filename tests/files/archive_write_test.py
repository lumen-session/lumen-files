import bz2, gzip, io, lzma, os, shutil, subprocess, tarfile, tempfile, time, unittest
from unittest import mock

from gi.repository import Gio, GLib

import lumen_files_archive as arc
from archive_fixtures import SEVEN, ZSTD, make, tree

FORMATS = ["t.zip", "t.7z", "t.tar", "t.tar.gz", "t.tar.xz", "t.tar.bz2"] + (["t.tar.zst"] if ZSTD else [])


@unittest.skipUnless(SEVEN, "no 7z")
class Changing(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(arc.passwords.clear)
        patch = mock.patch.object(GLib, "get_user_cache_dir", return_value=os.path.join(self.dir, "cache"))
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, name, data):
        path = os.path.join(self.dir, "src", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def each(self):
        """(name, URI) of one fresh archive of each format; each test runs on each in a subTest."""
        out = []
        for name in FORMATS:
            folder = tempfile.mkdtemp(dir=self.dir)
            out.append((name, make(os.path.join(folder, name), {"a/b/c.txt": b"c", "top.txt": b"t"})))
        return out

    def content(self, uri, inner):
        out = tempfile.mkdtemp(dir=self.dir)
        got = arc.extract_members(uri, [inner], out)
        with open(got[0], "rb") as f:
            return f.read()

    def test_add_into_a_folder(self):
        p = self.file("new.txt", b"new")
        for name, uri in self.each():
            with self.subTest(name):
                self.assertEqual(arc.add(uri, [p], "a/b"), ["a/b/new.txt"])
                got = arc.listing(uri)
                self.assertIn("a/b/new.txt", got.members)
                self.assertIn("a/b/c.txt", got.members)
                self.assertIn("top.txt", got.members)
                self.assertEqual(self.content(uri, "a/b/new.txt"), b"new")

    def test_add_a_folder(self):
        self.file("dir/x/y.txt", b"y")
        for name, uri in self.each():
            with self.subTest(name):
                self.assertEqual(arc.add(uri, [os.path.join(self.dir, "src", "dir")], ""), ["dir"])
                self.assertIn("dir/x/y.txt", arc.listing(uri).members)

    def test_add_a_clashing_name_gets_another(self):
        p = self.file("c.txt", b"other")
        for name, uri in self.each():
            with self.subTest(name):
                self.assertEqual(arc.add(uri, [p], "a/b"), ["a/b/c (2).txt"])
                self.assertEqual(self.content(uri, "a/b/c.txt"), b"c")
                self.assertEqual(self.content(uri, "a/b/c (2).txt"), b"other")

    def test_delete_rename_move_mkdir(self):
        for name, uri in self.each():
            with self.subTest(name):
                arc.delete(uri, ["top.txt"])
                self.assertNotIn("top.txt", arc.listing(uri).members)
                self.assertEqual(arc.rename(uri, "a", "z"), "z")
                got = arc.listing(uri)
                self.assertIn("z/b/c.txt", got.members)
                self.assertNotIn("a/b/c.txt", got.members)
                self.assertEqual(arc.mkdir(uri, "z", "new"), "z/new")
                self.assertTrue(arc.listing(uri).members["z/new"].is_dir)
                self.assertEqual(arc.move(uri, ["z/b/c.txt"], "z/new"), ["z/new/c.txt"])
                got = arc.listing(uri)
                self.assertIn("z/new/c.txt", got.members)
                self.assertNotIn("z/b/c.txt", got.members)
                arc.delete(uri, ["z"])
                self.assertEqual(arc.listing(uri).children(""), [])

    def test_folders_without_entries_of_their_own(self):
        import zipfile
        path = os.path.join(self.dir, "implied.zip")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("a/b/c.txt", b"c")
            z.writestr("a/d.txt", b"d")
        uri = Gio.File.new_for_path(path).get_uri()
        self.assertEqual(arc.rename(uri, "a", "z"), "z")
        self.assertEqual(sorted(arc.listing(uri).members), ["z", "z/b", "z/b/c.txt", "z/d.txt"])
        arc.delete(uri, ["z/b"])
        self.assertEqual(sorted(arc.listing(uri).members), ["z", "z/d.txt"])

    def test_update_replaces_one_member(self):
        p = self.file("edited", b"edited")
        for name, uri in self.each():
            with self.subTest(name):
                arc.update(uri, "a/b/c.txt", p)
                self.assertEqual(self.content(uri, "a/b/c.txt"), b"edited")
                self.assertEqual(self.content(uri, "top.txt"), b"t")

    def test_a_failed_change_leaves_the_archive(self):
        uri = make(os.path.join(self.dir, "t.zip"), {"a.txt": b"a"})
        path = Gio.File.new_for_uri(uri).get_path()
        with open(path, "rb") as f:
            before = f.read()
        with mock.patch.object(arc, "run_7z", return_value=(2, "ERROR: disk full")):
            with self.assertRaises(arc.Unreadable):
                arc.delete(uri, ["a.txt"])
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(sorted(os.listdir(self.dir)), ["src", "t.zip"] if os.path.exists(
            os.path.join(self.dir, "src")) else ["t.zip"])

    def test_encrypted_stays_encrypted(self):
        p = self.file("n.txt", b"n")
        uri = make(os.path.join(self.dir, "e.7z"), {"x.txt": b"x"}, password="S", hide_names=True)
        with self.assertRaises(arc.NeedPassword):
            arc.add(uri, [p], "")
        arc.passwords[uri] = "S"
        arc.add(uri, [p], "")
        got = arc.listing(uri)
        self.assertTrue(got.members["n.txt"].encrypted)
        arc.passwords.clear()
        arc.forget(uri)
        with self.assertRaises(arc.NeedPassword):
            arc.listing(uri)
        zuri = make(os.path.join(self.dir, "e.zip"), {"x.txt": b"x"}, password="S")
        with self.assertRaises(arc.NeedPassword):
            arc.add(zuri, [p], "")
        arc.passwords[zuri] = "wrong"
        with self.assertRaises(arc.WrongPassword):
            arc.add(zuri, [p], "")
        self.assertNotIn("n.txt", arc.listing(zuri).members)
        arc.passwords[zuri] = "S"
        arc.add(zuri, [p], "")
        self.assertTrue(arc.listing(zuri).members["n.txt"].encrypted)

    def test_read_only_refuses(self):
        p = self.file("n.txt", b"n")
        with gzip.open(os.path.join(self.dir, "one.txt.gz"), "wb") as f:
            f.write(b"one")
        single = Gio.File.new_for_path(os.path.join(self.dir, "one.txt.gz")).get_uri()
        inner = os.path.join(self.dir, "in.zip")
        make(inner, {"z.txt": b"z"})
        with open(inner, "rb") as f:
            outer = make(os.path.join(self.dir, "out.zip"), {"in.zip": f.read()})
        nested = arc.make_uri(outer, "in.zip")
        for uri in (single, nested):
            self.assertFalse(arc.writable(uri))
            with self.assertRaises(arc.ReadOnly):
                arc.add(uri, [p], "")
            with self.assertRaises(arc.ReadOnly):
                arc.delete(uri, ["z.txt"])
        rar = arc.parse_listing("Path = x\nFolder = -\nSize = 1\n", "rar")
        self.assertFalse(rar.writable)

    def test_a_read_only_folder_makes_it_read_only(self):
        uri = make(os.path.join(self.dir, "t.zip"), {"a.txt": b"a"})
        os.chmod(self.dir, 0o555)
        self.addCleanup(os.chmod, self.dir, 0o755)
        if os.access(self.dir, os.W_OK):
            self.skipTest("root writes anywhere")
        arc.forget(uri)
        self.assertFalse(arc.writable(uri))

    def test_changes_at_once_to_one_archive_all_stay(self):
        import threading
        for name, uri in self.each():
            with self.subTest(name):
                big = self.file("big-" + name, os.urandom(20 * 1024 * 1024))
                errors = []

                def run(f):
                    try:
                        f()
                    except Exception as e:      # noqa: BLE001 (any is a failure here)
                        errors.append(e)
                one = threading.Thread(target=run, args=(lambda: arc.add(uri, [big], ""),))
                two = threading.Thread(target=run, args=(lambda: arc.delete(uri, ["top.txt"]),))
                one.start()
                two.start()
                one.join()
                two.join()
                self.assertEqual(errors, [])
                arc.forget(uri)
                names = {m.path for m in arc.listing(uri).members.values()}
                self.assertIn(os.path.basename(big), names)
                self.assertNotIn("top.txt", names)

    def test_windows_names_are_deleted_and_renamed(self):
        path = os.path.join(self.dir, "w.zip")
        import zipfile
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("dir\\back.txt", b"back")
            z.writestr("dir\\keep.txt", b"keep")
            z.writestr("cafX.txt", b"cafe")
        with open(path, "rb") as f:
            data = f.read().replace(b"cafX", b"caf\x82")
        with open(path, "wb") as f:
            f.write(data)
        uri = Gio.File.new_for_path(path).get_uri()
        odd = os.fsdecode(b"caf\x82.txt")
        arc.delete(uri, ["dir/back.txt"])
        arc.rename(uri, odd, "cafe.txt")
        arc.forget(uri)
        self.assertEqual(sorted(m.path for m in arc.listing(uri).members.values()),
                         ["cafe.txt", "dir", "dir/keep.txt"])

    def test_odd_names_go_in(self):
        p = self.file("-a*?.txt", b"odd")
        uri = make(os.path.join(self.dir, "t.7z"), {"x": b"x"})
        self.assertEqual(arc.add(uri, [p], ""), ["-a*?.txt"])
        self.assertEqual(self.content(uri, "-a*?.txt"), b"odd")

    SECRET = b"the private key " * 100

    def linked(self):
        """A folder with links out of it and inside it, and a link on its own: [folder, link]."""
        top = tempfile.mkdtemp(dir=self.dir)
        secret = self.file("secret/id_rsa", self.SECRET)
        folder = os.path.join(top, "@dir")
        tree(folder, {"f.txt": b"f", "sub/out": ("link", secret), "sub/in": ("link", "../f.txt"),
                      "sub/outdir": ("link", os.path.dirname(secret)), "@only/l": ("link", secret)})
        os.symlink(secret, os.path.join(top, "@alone"))
        return [folder, os.path.join(top, "@alone")]

    def archives(self):
        """Every format, and the encrypted zip and 7z too."""
        out = self.each()
        for name, hide in (("e.zip", False), ("e.7z", True)):
            folder = tempfile.mkdtemp(dir=self.dir)
            uri = make(os.path.join(folder, name), {"top.txt": b"t"}, password="S", hide_names=hide)
            arc.passwords[uri] = "S"
            out.append((name, uri))
        return out

    def test_links_go_in_as_links(self):
        paths = self.linked()
        for name, uri in self.archives():
            for inner_dir in ("", "new/er"):
                with self.subTest(name, into=inner_dir):
                    arc.add(uri, paths, inner_dir)
                    got = arc.listing(uri).members
                    at = inner_dir + "/" if inner_dir else ""
                    for link in ("@alone", "@dir/sub/out", "@dir/sub/in", "@dir/sub/outdir", "@dir/@only/l"):
                        self.assertIsNotNone(got[at + link].link, link)
                    self.assertFalse(got[at + "@dir/f.txt"].link)
                    self.assertNotIn(at + "@dir/sub/outdir/id_rsa", got)
                    self.assertNotIn(len(self.SECRET), [m.size for m in got.values()])
                    if name.startswith("e."):
                        self.assertTrue(got[at + "@dir/f.txt"].encrypted)

    def test_move_in_takes_the_originals_and_not_what_links_point_to(self):
        for name, uri in self.archives():
            with self.subTest(name):
                paths = self.linked()
                self.assertEqual(arc.move_in(uri, paths, ""), (["@dir", "@alone"], []))
                self.assertFalse(any(os.path.lexists(p) for p in paths))
                self.assertEqual(os.listdir(os.path.join(self.dir, "src", "secret")), ["id_rsa"])
                self.assertEqual(self.content(uri, "@dir/f.txt"), b"f")

    def test_move_in_keeps_what_is_not_in_the_archive(self):
        real = arc.add

        def add_then_change(*args):
            placed = real(*args)
            self.file("m/late.txt", b"came after")
            self.file("m/edited.txt", b"edited since")
            return placed
        for name, uri in self.each():
            with self.subTest(name):
                folder = os.path.dirname(self.file("m/kept.txt", b"k"))
                self.file("m/edited.txt", b"e")
                os.mkfifo(os.path.join(folder, "pipe"))
                if name.startswith("t.tar"):
                    os.unlink(os.path.join(folder, "pipe"))     # a tar keeps pipes
                with mock.patch.object(arc, "add", add_then_change):
                    _placed, left = arc.move_in(uri, [folder], "")
                self.assertEqual(left, [folder])
                self.assertEqual(sorted(os.listdir(folder)),
                                 sorted(["edited.txt", "late.txt"] + ([] if name.startswith("t.tar") else ["pipe"])))
                shutil.rmtree(folder)


@unittest.skipUnless(SEVEN, "no 7z")
class Copies(unittest.TestCase):
    """The copies taken out to be opened, over restarts of the program and with encrypted archives."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(arc.passwords.clear)
        self.cache, self.runtime = os.path.join(self.dir, "cache"), os.path.join(self.dir, "run")
        for name, where in (("get_user_cache_dir", self.cache), ("get_user_runtime_dir", self.runtime)):
            patch = mock.patch.object(GLib, name, return_value=where)
            patch.start()
            self.addCleanup(patch.stop)

    def restart(self):
        for kept in (arc._opened, arc._copies, arc._cache):
            kept.clear()

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def rewrite(self, uri, data):
        path = Gio.File.new_for_uri(uri).get_path()
        os.unlink(path)
        make(path, {"x.txt": data})
        arc.forget(uri)

    def test_after_a_restart_an_old_copy_is_taken_out_again(self):
        uri = make(os.path.join(self.dir, "a.zip"), {"x.txt": b"one"})
        self.assertEqual(self.read(arc.open_copy(uri, "x.txt")), b"one")
        self.rewrite(uri, b"two, longer")
        self.restart()
        self.assertEqual(self.read(arc.open_copy(uri, "x.txt")), b"two, longer")

    def test_after_a_restart_an_edited_copy_is_kept(self):
        uri = make(os.path.join(self.dir, "a.zip"), {"x.txt": b"one"})
        copy = arc.open_copy(uri, "x.txt")
        with open(copy, "wb") as f:
            f.write(b"my edit")
        os.utime(copy, ns=(1, 1))
        self.restart()
        self.assertEqual(self.read(arc.open_copy(uri, "x.txt")), b"my edit")

    def test_what_was_encrypted_is_not_left_in_the_cache(self):
        for name, hide in (("e.7z", True), ("e.zip", False)):
            with self.subTest(name):
                uri = make(os.path.join(self.dir, name), {"d/x.txt": b"secret"}, password="S", hide_names=hide)
                arc.passwords[uri] = "S"
                copy = arc.open_copy(uri, "d/x.txt")
                self.assertEqual(self.read(copy), b"secret")
                self.assertTrue(copy.startswith(self.runtime + os.sep), copy)

    def test_an_archive_inside_an_encrypted_one_stays_out_of_the_cache(self):
        inner = os.path.join(self.dir, "in.zip")
        make(inner, {"x.txt": b"secret"})
        uri = make(os.path.join(self.dir, "out.7z"), {"in.zip": self.read(inner)}, password="S")
        arc.passwords[uri] = "S"
        nested = arc.make_uri(uri, "in.zip")
        copy = arc.open_copy(nested, "x.txt")
        self.assertEqual(self.read(copy), b"secret")
        self.assertTrue(copy.startswith(self.runtime + os.sep), copy)
        for folder, _dirs, names in os.walk(self.cache):
            self.assertEqual([n for n in names if n in ("x.txt", "in.zip")], [], folder)

    def test_old_copies_are_cleaned_from_both_places(self):
        uri = make(os.path.join(self.dir, "e.zip"), {"x.txt": b"s"}, password="S")
        arc.passwords[uri] = "S"
        copy = arc.open_copy(uri, "x.txt")
        arc.clean_cache(now=time.time() + 2 * 86400)
        self.assertFalse(os.path.exists(copy))


class HardLinks(unittest.TestCase):
    """A tar's hard links keep their content whatever happens to the member they point to."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        patch = mock.patch.object(GLib, "get_user_cache_dir", return_value=os.path.join(self.dir, "cache"))
        patch.start()
        self.addCleanup(patch.stop)

    def each(self, first="d/first"):
        """One archive of each tar kind: first, and two hard links to it, d/second and third."""
        for suffix in ["", ".gz", ".xz", ".bz2"] + ([".zst"] if ZSTD else []):
            folder = tempfile.mkdtemp(dir=self.dir)
            plain = os.path.join(folder, "t.tar")
            with tarfile.open(plain, "w", format=tarfile.PAX_FORMAT) as t:
                info = tarfile.TarInfo(first)
                info.size = 4
                t.addfile(info, io.BytesIO(b"data"))
                for name in ("d/second", "third"):
                    link = tarfile.TarInfo(name)
                    link.type, link.linkname = tarfile.LNKTYPE, first
                    t.addfile(link)
            path = plain + suffix
            if suffix == ".zst":
                subprocess.run(["zstd", "-q", "--rm", plain, "-o", path], check=True)
            elif suffix:
                opener = {".gz": gzip.open, ".xz": lzma.open, ".bz2": bz2.open}[suffix]
                with open(plain, "rb") as f, opener(path, "wb") as out:
                    out.write(f.read())
                os.unlink(plain)
            yield path, Gio.File.new_for_path(path).get_uri()

    def read(self, path):
        """{name: content} of the archive's files and hard links, extracted as tar would."""
        if path.endswith(".zst"):
            raw = subprocess.run(["zstd", "-q", "-d", "-c", path], check=True, capture_output=True).stdout
            path = os.path.join(self.dir, "plain.tar")
            with open(path, "wb") as f:
                f.write(raw)
        out = tempfile.mkdtemp(dir=self.dir)
        with tarfile.open(path) as t:
            t.extractall(out)
        got = {}
        for folder, _dirs, files in os.walk(out):
            for name in files:
                with open(os.path.join(folder, name), "rb") as f:
                    got[os.path.relpath(os.path.join(folder, name), out)] = f.read()
        return got

    def test_deleting_the_target_keeps_what_links_to_it(self):
        for path, uri in self.each():
            arc.delete(uri, ["d/first"])
            self.assertEqual(self.read(path), {"d/second": b"data", "third": b"data"})

    def test_renaming_the_target_moves_the_links_with_it(self):
        for path, uri in self.each():
            arc.rename(uri, "d/first", "other")
            self.assertEqual(self.read(path), {"d/other": b"data", "d/second": b"data", "third": b"data"})

    def test_renaming_the_folder_of_the_target(self):
        for path, uri in self.each():
            arc.rename(uri, "d", "e")
            self.assertEqual(self.read(path), {"e/first": b"data", "e/second": b"data", "third": b"data"})

    def test_deleting_the_folder_of_the_target_and_a_link(self):
        for path, uri in self.each():
            arc.delete(uri, ["d"])
            self.assertEqual(self.read(path), {"third": b"data"})

    def test_names_that_need_a_header_of_their_own(self):
        for path, uri in self.each("d/ni\u00f1o"):
            arc.rename(uri, "d/ni\u00f1o", "a\u00f1o")
            self.assertEqual(self.read(path), {"d/a\u00f1o": b"data", "d/second": b"data", "third": b"data"})


if __name__ == "__main__":
    unittest.main()
