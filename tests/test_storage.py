import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

from storage_cleaner.cleaner import clean, preview
from storage_cleaner.scanner import AGES, scan

ARCHIVE = PROJECT.parent / "AUTO-MAS-backup-2026-12-24.zip"
USER = "1d8e08c2-bff3-4695-8bc4-d5ba6c382dad"


class DirectoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.history = self.root / "history"
        self.data = self.root / "data"
        self.roots = self.history, self.data
        self.db = self.data / "history.db"

    def put(self, name, value="test"):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value, encoding="utf8")
        return target

    def trash(self, name):
        source = Path(name)
        target = self.root / "bin" / source.relative_to(self.root)
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)

    def test_data_scope_and_traversal(self):
        for key in ("mfw", "maafw_blobs", "script_update", "maafw_agent_constraints",
                    "fluxdown", f"{USER}/Default", "thirdparty", "custom/MaaBackups"):
            self.put(f"data/{key}/20261010-123456/keep")
        for key in ("data.db", "maa_update/a/manifest.json", "maa_update/a/state.json",
                    "maa_resource_update/stage/state.json", "maa_resource_update/stage/manifest.json"):
            self.put("data/" + key)
        self.put("config/keep")
        scan_result = scan(*self.roots)
        self.assertEqual(len(scan_result.files), 13)
        self.assertTrue(all(not item.selectable for item in scan_result.files))
        files = {f.path: "downloads" for f in scan_result.files}
        for path in ("data/../config/keep", "history/../config/keep", "config/keep",
                     str(self.root / "config/keep"), "data/downloads/../../config/keep"):
            files[path] = "downloads"
        trash = Mock()
        result = clean(*self.roots, files, trash_fn=trash)
        trash.assert_not_called()
        self.assertEqual(len(files), len(result["skipped"]))

    def test_slots_and_change_after_preview(self):
        old = self.put("data/MaaBackups/native/a/20261201-120000-9/gui.json")
        new = self.put("data/MaaBackups/native/a/20261201-120000-10/gui.json")
        self.put("data/MaaBackups/native/a/20261201-120000-10/nested/log")
        self.put("data/MaaBackups/native/b/20261101-120000/gui.json")
        self.put(f"data/{USER}/MaaBackups/native/a/20261101-120000/gui.json")
        self.put("data/MaaBackups/native/a/notes")
        groups = Counter(item.role for item in scan(*self.roots).files)
        self.assertEqual(groups, {"latest": 4, "past": 1, "protected": 1})
        plan = preview(*self.roots, ["past", "latest", "protected"])
        self.assertEqual(plan["files"], {old.relative_to(self.root).as_posix(): "past"})
        self.trash(new.parent)
        result = clean(*self.roots, plan["files"], trash_fn=self.trash)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertTrue(old.exists())

    def test_risk_totals_match_selectable_files(self):
        self.put("data/cache/index", "a")
        self.put("data/MaaBackups/native/a/20261201-100000/gui.json", "ab")
        self.put("data/MaaBackups/native/a/20261202-100000/gui.json", "abc")
        self.put("data/data.db", "abcd")
        snapshot = scan(*self.roots)
        groups = snapshot.report()["groups"]
        selectable = [f for f in snapshot.files if f.selectable]
        cleanable = [g for g in groups if g["risk"] in ("safe", "optional")]
        protected = [g for g in groups if g["risk"] == "protected"]
        self.assertEqual({g["role"] for g in protected}, {"latest", "protected"})
        self.assertEqual(sum(g["size"] for g in cleanable), sum(f.size for f in selectable))
        self.assertEqual(sum(g["count"] for g in cleanable), len(selectable))

    def test_midnight_keeps_selection_but_rechecks_status_role_and_latest(self):
        old = self.put("data/MaaBackups/native/a/20261201-100000/gui.json")
        newest = self.put("data/MaaBackups/native/a/20261202-100000/gui.json")
        for folder in ("stable", "changed_status", "changed_role"):
            self.put(f"history/{folder}/2.log")
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                CREATE TABLE records(id, status, date, timestamp, log_path);
                CREATE TABLE attachments(id, record_id, role, relative_path, available, unavailable_reason);
                INSERT INTO records VALUES (1,'success','2026-12-18',0,NULL),
                                           (2,'success','2026-12-24',0,NULL);
                INSERT INTO attachments VALUES (1,1,'native_log','stable/2.log',1,NULL),
                                               (2,2,'native_log','changed_status/2.log',1,NULL),
                                               (3,1,'native_log','changed_role/2.log',1,NULL);
            """)
            with patch("storage_cleaner.scanner.date", wraps=date) as clock:
                clock.today.return_value = date(2026, 12, 24)
                plan = preview(*self.roots, ["success/3/native_log", "success/0/native_log", "past"])
                self.assertEqual(plan["count"], 4)
                self.assertEqual(len(plan["impacts"]), 2)
                self.trash(newest)
                db.execute("UPDATE records SET status='error' WHERE id=2")
                db.execute("UPDATE attachments SET role='worker_log' WHERE id=3")
                db.commit()
                clock.today.return_value = date(2026, 12, 25)
                result = clean(*self.roots, plan["files"], trash_fn=self.trash)
            self.assertEqual(result["count"], 1)
            self.assertEqual(len(result["skipped"]), 3)
            self.assertTrue((self.root / "bin/history/stable/2.log").exists())
            self.assertTrue(old.exists())
            self.assertEqual(db.execute("SELECT available FROM attachments ORDER BY id").fetchall(),
                             [(0,), (1,), (1,)])

    def test_single_failure_and_orphans(self):
        locked = self.put("data/cache/locked")
        self.put("history/old.log")
        self.put("history/unknown.bin")
        self.put("data/downloads/a.zip")
        plan = preview(*self.roots, [f.group for f in scan(*self.roots).files])
        self.assertEqual(plan["count"], 3)

        def move(path):
            if Path(path) == locked:
                raise PermissionError("occupied")
            self.trash(path)

        result = clean(*self.roots, plan["files"], trash_fn=move)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["size"], 8)
        self.assertEqual(result["skipped"], [{"path": "data/cache/locked", "reason": "occupied"}])
        self.assertTrue(locked.exists())
        self.assertTrue(self.history.is_dir())

    def test_resolved_path_must_remain_inside_root(self):
        cache = self.put("data/cache/a")
        outside = self.put("config/keep")
        plan = preview(*self.roots, ["cache"])
        original = Path.resolve

        def redirected(path, strict=False):
            return outside if path == cache else original(path, strict=strict)

        trash = Mock()
        with patch.object(Path, "resolve", redirected):
            result = clean(*self.roots, plan["files"], trash_fn=trash)
        self.assertEqual(len(result["skipped"]), 1)
        trash.assert_not_called()

    def test_default_trash_function_is_send2trash(self):
        target = self.put("data/cache/a")
        plan = preview(*self.roots, ["cache"])
        module = Mock()
        module.send2trash.side_effect = self.trash
        with patch.dict(sys.modules, {"send2trash": module}):
            result = clean(*self.roots, plan["files"])
        self.assertEqual(result["count"], 1)
        module.send2trash.assert_called_once_with(str(target.resolve()))

    def test_bad_database_does_not_turn_history_into_orphans(self):
        self.put("data/history.db", "bad db")
        self.put("history/0.log")
        result = scan(*self.roots)
        self.assertTrue(result.warnings)
        self.assertFalse(any(item.selectable for item in result.files))

    def test_age_boundaries_cancelled_and_live_wal(self):
        self.data.mkdir()
        today = date(2026, 12, 24)
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE records(id, status, date, timestamp, log_path);
                CREATE TABLE attachments(id, record_id, role, relative_path);
            """)
            expected = {}
            for days, age in [(0, 0), (2, 0), (3, 3), (6, 3), (7, 7), (14, 7),
                              (15, 15), (30, 15), (31, 31)]:
                log = f"{days}/0.log"
                self.put("history/" + log)
                day = today - timedelta(days=days)
                stamp = datetime.combine(day, time(12)).timestamp()
                db.execute("INSERT INTO records VALUES (?, 'cancelled', ?, ?, ?)",
                           (days, day.isoformat() if days else "", stamp, log))
                expected["history/" + log] = ("error", age)
            db.commit()
            history = [i for i in scan(*self.roots, today=today).files if i.status]
            self.assertEqual({f.path: (f.status, f.age) for f in history}, expected)

    @unittest.skipUnless(ARCHIVE.exists(), "本机未提供 AUTO-MAS 备份样本")
    def test_real_archive(self):
        # 仅读取源 ZIP，将两个受测目录解压到临时目录，所有回收动作均为临时目录内重命名。
        with ZipFile(ARCHIVE, "r") as z:
            entries = [i for i in z.infolist() if not i.is_dir()
                       and i.filename.startswith(("history/", "data/"))]
            for entry in entries:
                z.extract(entry, self.root)

        snapshot = scan(*self.roots, today=date(2026, 12, 24))
        self.assertEqual(snapshot.warnings, [])
        report = snapshot.report()
        self.assertEqual(report["size"], sum(i.file_size for i in entries))
        self.assertEqual(report["count"], len(entries))
        self.assertEqual({f.path: f.size for f in snapshot.files},
                         {i.filename: i.file_size for i in entries})
        for field, values in [("root", {"history", "data"}), ("risk", {"safe", "optional", "protected"})]:
            self.assertEqual({g[field] for g in report["groups"]}, values)
            self.assertEqual(sum(g["size"] for g in report["groups"] if g[field] in values), report["size"])
            self.assertEqual(sum(g["count"] for g in report["groups"] if g[field] in values), report["count"])
        for status in ("success", "error"):
            self.assertEqual({f.age for f in snapshot.files if f.status == status}, set(AGES))
        roles = Counter(i.role for i in snapshot.files)
        self.assertEqual([roles[k] for k in ("main_log", "worker_log", "native_log",
                                             "project_log", "failure_screenshot")], [796, 268, 268, 263, 126])
        self.assertEqual([roles[k] for k in ("downloads", "maa_update", "maa_resource_update",
                                             "cache", "market")], [3, 1, 5463, 5, 1])
        self.assertEqual(roles["past"] + roles["latest"], 709)
        project = [i for i in snapshot.files if "maafw_project_state/" in i.path]
        self.assertEqual(Counter(i.role for i in project), {"past": 4, "latest": 2})
        latest = [f for f in snapshot.files if f.role == "latest"]
        self.assertTrue(all(not f.selectable for f in latest))
        plan = preview(*self.roots, ["latest", "past"])
        self.assertEqual(plan["count"], roles["past"])
        plan["files"][latest[0].path] = "past"
        result = clean(*self.roots, plan["files"], trash_fn=self.trash)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(result["count"], roles["past"])
        self.assertTrue(all((self.root / f.path).exists() for f in latest))

        files = scan(*self.roots).files
        main = next(f for f in files if f.role == "main_log")
        one, two = [f for f in files if f.role == "native_log"][:2]
        with closing(sqlite3.connect(self.db)) as db:
            before = db.execute("SELECT count(*) FROM records").fetchone()
        targets = {f.path: f.category for f in (main, one, two)}

        def move(path):
            if Path(path) == self.root / two.path:
                raise PermissionError("locked")
            self.trash(path)

        result = clean(*self.roots, targets, trash_fn=move)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["skipped"][0]["path"], two.path)
        self.assertTrue((self.root / "bin" / main.path).exists())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone(), before)
            sql = "SELECT available,unavailable_reason FROM attachments WHERE id=?"
            self.assertEqual(db.execute(sql, (one.attachment_id,)).fetchone(), (0, "recycled"))
            self.assertEqual(db.execute(sql, (two.attachment_id,)).fetchone(), (1, None))


if __name__ == "__main__":
    unittest.main()
