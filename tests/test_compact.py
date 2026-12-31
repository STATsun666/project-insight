"""Page-level and CLI regressions for Project Insight. All projects are temporary."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "project-insight/scripts/insight.py"
SPEC = importlib.util.spec_from_file_location("insight", SCRIPT)
API = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(API)
COMPACT = API.sibling("compact")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def marker(key, files):
    return "<!-- persistent-goal/v1 " + json.dumps(dict(key=key, files=files)) + " -->"


class BriefTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "手记"
        self.root.mkdir()
        self.report = self.root / "INSIGHT.md"
        self.book = self.root / "计划.md"
        self.data = self.root / "资料"
        self.data.mkdir()

    def page(self, *, cursor=None, limit=1200, section=None, topic=None, book=None, scope=None):
        args = argparse.Namespace(action="handoff" if book else "inspect", section=section,
                                  topic=topic, book=book, scope=scope, limit=limit, cursor=cursor)
        page = COMPACT.preview(API, self.root, self.report, args)
        self.assertLessEqual(len(json.dumps(page, ensure_ascii=False, separators=(",", ":"))) + 1, limit)
        self.assertEqual(sum(page["counts"].values()), page["total"])
        return page

    def collect(self, **options):
        """Reassemble every row as a consumer would, including oversized fields."""
        rows, fragments, cursors = [], "", set()
        cursor = None
        while True:
            page = self.page(cursor=cursor, **options)
            self.assertEqual(page["start"], len(rows) + 1 if page["total"] else 0)
            for row in page["items"]:
                if "offset" not in row:
                    rows.append(row)
                    continue
                self.assertEqual(row["offset"], len(fragments))
                fragments += row.get("text", row.get("fragment"))
                if not row["more"]:
                    rows.append(dict(text=fragments) if "text" in row else json.loads(fragments))
                    fragments = ""
            self.assertEqual(page["end"], len(rows) + bool(fragments))
            cursor = page.get("next_cursor")
            if not cursor:
                self.assertEqual(len(rows), page["total"])
                return {kind: [r[kind] for r in rows if kind in r] for kind in page["counts"]}
            self.assertNotIn(cursor, cursors)
            cursors.add(cursor)

    def test_cli_page_size_and_bad_options(self):
        self.report.write_bytes(("# 首屏\n" + "“引号”\t\\\"\n" * 500).encode())
        cmd = [sys.executable, "-B", str(SCRIPT), "--root", str(self.root), "inspect"]
        base = cmd + ["--brief", "--section", "0", "--limit", "1200"]
        first = subprocess.check_output(base).decode("utf-8")
        self.assertLessEqual(len(first), 1200)
        second = subprocess.check_output(base + ["--cursor", json.loads(first)["next_cursor"]])
        self.assertTrue(json.loads(second)["items"][0]["offset"])
        for flags in (["--topic", "首屏"], ["--brief", "--limit", "1199"],
                      ["--brief", "--limit", "12001"], ["--brief", "--cursor", "junk"]):
            result = subprocess.run(cmd + flags, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("error", json.loads(result.stderr))

    def test_nested_ranges_and_long_passages(self):
        opening = "# 项目\n" + ("纸张\t\\\"\x01" * 400)
        text = "## Alpha\n" + ("内容\n" * 800) + "### Alpha 子节\n保留\n"
        raw = (opening + "\n" + text + "## Beta\n不应带回\n").encode()
        self.report.write_bytes(raw)
        self.assertIn("--section 0", self.page()["notice"])
        self.assertEqual(self.collect(section=0)["text"], [opening])
        rows = self.collect(section=3, topic="aLPHa")
        self.assertEqual(rows["text"], [text.rstrip()])
        self.assertEqual(rows["section"], [
            dict(line=3, end=805, title="Alpha"), dict(line=804, end=805, title="Alpha 子节")])
        self.assertEqual(self.collect(topic="无命中")["section"], [])
        self.assertEqual(self.report.read_bytes(), raw)

    def test_extreme_titles_and_issue_roundtrip(self):
        title = '标题"' + "很长\\a\"\t" * 350 + "尾"
        path = "/" + "超长路径" * 500
        self.report.write_bytes(("# " + title + "\n[表](" + path + ")\n").encode())
        rows = self.collect(topic="标题")
        self.assertEqual(rows["section"], [dict(line=1, end=2, title=title)])
        self.assertEqual(rows["report_issue"], [dict(line=2, kind="outside", path=path)])

    def test_shared_input_revisions_and_plain_links_remain_independent(self):
        source = "资料/a.csv"
        (self.root / source).write_bytes(b"new")
        before, now = sha(b"old"), sha(b"new")
        rows = ["[原件](资料/a.csv)<!-- insight:sha256=" + (before if i == 0 else now) + " -->"
                for i in range(147)]
        rows.extend(["[原件](资料/a.csv#说明) [再次](资料/a.csv)", "[缺档](资料/missing.txt)"])
        self.report.write_bytes("\n".join(rows).encode())
        checks = [marker("复核%d" % i, {source: before if i < 3 else now}) for i in range(147)]
        checks.extend(["<!-- persistent-goal/v1 {} -->", "~~~", marker("复核0", {source: now}), "~~~"])
        self.book.write_bytes("\n".join(checks).encode())
        first = self.page(book=self.book.name)
        self.assertEqual((first["checks"], first["same"]), (147, 144))
        self.assertNotIn("topic_match", first["counts"])
        result = self.collect(book=self.book.name, topic="复核93")
        self.assertEqual([e["key"] for e in result["exception"]], ["复核0", "复核1", "复核2"])
        self.assertEqual(result["topic_match"], [dict(key="复核93", line=94, path=source, kind="same")])
        self.assertEqual(result["warning"], [dict(line=148, kind="invalid")])
        self.assertEqual(result["citation"], [dict(path=source, lines=list(range(1, 148)))])
        self.assertEqual(result["plain_link"], [dict(path=source, lines=[148]),
                                              dict(path="资料/missing.txt", lines=[149])])
        self.assertEqual([e["kind"] for e in result["report_issue"]], ["changed", "missing"])

    def test_inventory_is_opt_in_paged_and_read_only(self):
        self.book.write_bytes(b"ordinary notes")
        self.report.write_bytes("[表](资料/常用%20表)\n".encode())
        (self.data / "常用 表").write_bytes(b"\xff")
        names = ["资料/散件%03d.md" % i for i in range(130)] + ["资料/补充批复.md"]
        for name in names:
            (self.root / name).write_bytes(b"\xff\x00")
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        args = dict(book=self.book.name, topic="批复")
        default = self.page(**args)
        self.assertNotIn("unregistered", default["counts"])
        self.assertIn("无有效登记", default["notice"])
        self.assertIn("未查目录", default["notice"])
        result = self.collect(scope=".", **args)
        self.assertEqual(result["unregistered"], names[-1:] + names[:-1])
        self.assertEqual(result["plain_link"], [dict(path="资料/常用 表", lines=[1])])
        self.assertEqual(result["skipped"], [])
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.root.rglob("*")})

    def test_scope_stops_at_redirections(self):
        self.book.write_bytes(b"notes")
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "hidden").write_bytes(b"private")
        link = self.data / "shortcut"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(outside, target_is_directory=True)
        for scope in ("../outside", str(outside), "C:escape", r"\\share\folder", "资料/shortcut"):
            with self.assertRaises(ValueError):
                self.page(book=self.book.name, scope=scope)
        result = self.collect(book=self.book.name, scope="资料")
        self.assertEqual(result["skipped"], ["资料/shortcut"])
        self.assertEqual(result["unregistered"], [])

    def test_many_report_issues_do_not_hide_other_categories(self):
        self.report.write_bytes(("## 批复\n" + "[表](missing.csv)\n" * 70).encode())
        self.book.write_bytes((marker("复核", {"missing.csv": sha(b"a")}) +
                               "\n<!-- persistent-goal/v1 {} -->").encode())
        (self.data / "批复.md").write_bytes(b"see terms")
        args = dict(book=self.book.name, topic="批复", scope="资料")
        first = self.page(**args)
        self.assertEqual(first["counts"]["report_issue"], 70)
        kinds = {next(iter(row)) for row in first["items"]}
        self.assertTrue({"report_issue", "exception", "warning", "section", "unregistered"} <= kinds)
        rows = self.collect(**args)
        self.assertEqual([i["line"] for i in rows["report_issue"]], list(range(2, 72)))
        self.assertEqual(rows["plain_link"], [dict(path="missing.csv", lines=list(range(2, 72)))])

    def test_cursor_rejects_query_report_book_inventory_and_changed_to_changed(self):
        notes = [marker("复核%d" % i, {"资料/表": sha(b"0")}) for i in range(20)]
        self.book.write_bytes("\n".join(notes).encode())
        self.report.write_bytes(b"# Initial")
        source = self.data / "表"
        source.write_bytes(b"1")
        options = dict(book=self.book.name, scope="资料")
        token = self.page(**options)["next_cursor"]
        self.assertGreater(self.page(**options, cursor=token, limit=2400)["start"], 1)
        with self.assertRaisesRegex(ValueError, "cursor"):
            self.page(**options, cursor=token, topic="other")
        for path, data in [(source, b"2"), (self.book, self.book.read_bytes() + b"\nAppendix"),
                           (self.report, b"# Revised"), (self.data / "decision", b"new")]:
            token = self.page(**options)["next_cursor"]
            old = path.stat() if path.exists() else None
            path.write_bytes(data)
            if old:
                os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
            with self.assertRaisesRegex(ValueError, "stale cursor"):
                self.page(**options, cursor=token)


if __name__ == "__main__":
    unittest.main()
