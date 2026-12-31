"""Black-box tests for the optional Project Insight CLI. Run with Python 3.8+."""
import codecs
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "project-insight/scripts/insight.py"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = self.folder / "读书会 项目"
        self.root.mkdir()
        self.report = self.root / "INSIGHT.md"
        self.lock = self.root / "INSIGHT.md.lock"

    def command(self, *args, draft=b"", report="INSIGHT.md"):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--root", str(self.root),
             "--report", report, *args],
            cwd=self.folder, input=draft, capture_output=True, timeout=15,
        )

    def ok(self, *args, **kwargs):
        p = self.command(*args, **kwargs)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", errors="replace"))
        return json.loads(p.stdout.decode("utf-8"))

    def reject(self, *args, **kwargs):
        p = self.command(*args, **kwargs)
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue(json.loads(p.stderr.decode("utf-8"))["error"])

    def test_absent_read_then_create_only_once(self):
        self.assertEqual(self.ok("inspect")["revision"], "absent")
        self.assertEqual(list(self.root.iterdir()), [])
        draft = "# 手记\n不超卖。\n".encode()
        created = self.ok("apply", "--base", "absent", draft=draft)
        self.assertEqual(created["status"], "created")
        self.assertEqual(created["revision"], sha(draft))
        self.reject("apply", "--base", "absent", draft=b"another draft")
        self.assertEqual(self.report.read_bytes(), draft)
        self.assertEqual(list(self.root.iterdir()), [self.report])

    def test_read_only_outline_and_nested_section(self):
        raw = ("# 田野记录\n摘要\n## 做法\n步骤\n### 检查\n通过\n"
               "## 风险\n尚未验证。\n").encode()
        self.report.write_bytes(raw)
        before = self.report.stat().st_mtime_ns
        result = self.ok("inspect", "--section", "3")
        self.assertEqual(result["revision"], sha(raw))
        self.assertEqual([(s["line"], s["title"]) for s in result["sections"]],
                         [(1, "田野记录"), (3, "做法"), (5, "检查"), (7, "风险")])
        self.assertEqual(result["text"].strip(), "## 做法\n步骤\n### 检查\n通过")
        self.assertEqual(self.ok("inspect", "--section", "0")["text"].strip(),
                         "# 田野记录\n摘要")
        self.reject("inspect", "--section", "4")
        self.assertEqual(self.report.read_bytes(), raw)
        self.assertEqual(self.report.stat().st_mtime_ns, before)
        self.assertEqual(list(self.root.iterdir()), [self.report])

    def test_links_ignore_code_web_and_fragment(self):
        self.report.write_text(
            "# Report\n[外链](https://example.org/x) [锚点](#a)\n"
            "~~~markdown\n## 假标题\n[样例](missing.md)\n~~~\n"
            "````\n```\n[伪链接](ghost.csv)\n````\n"
            "`[示例](abc.md)`\n[数据](原始数据.csv)\n", encoding="utf-8")
        result = self.ok("inspect")
        self.assertEqual([s["title"] for s in result["sections"]], ["Report"])
        self.assertEqual([(i["kind"], i["line"]) for i in result["issues"]],
                         [("missing", 12)])

    def test_changed_evidence_at_same_path_and_time(self):
        (self.root / "手册").mkdir()
        report = "手册/研究总结.md"
        table = self.root / "报名 表.csv"
        table.write_bytes(b"x,y\n1,2\n")
        old = table.stat()
        mark = self.ok("fingerprint", "../报名 表.csv", report=report)["marker"]
        self.assertEqual(mark, "<!-- insight:sha256=" + sha(table.read_bytes()) + " -->")
        draft = ("# 研究\n[记录](../报名%20表.csv#样本)" + mark + "\n").encode()
        self.ok("apply", "--base", "absent", report=report, draft=draft)
        self.assertEqual(self.ok("inspect", report=report)["issues"], [])
        table.write_bytes(b"x,y\n1,3\n")
        os.utime(table, ns=(old.st_atime_ns, old.st_mtime_ns))
        result = self.ok("inspect", report=report)
        self.assertEqual([(i["kind"], i["line"]) for i in result["issues"]],
                         [("changed", 2)])
        self.assertEqual((self.root / report).read_bytes(), draft)
        self.assertFalse(self.report.exists())
        table.unlink()
        self.assertEqual(self.ok("inspect", report=report)["issues"][0]["kind"], "missing")

    def test_reject_escaping_paths_and_invalid_report_names(self):
        outside = self.folder / "邻居.md"
        outside.write_bytes(b"private")
        self.report.write_text("[外部](%2E%2E/邻居.md)\n", encoding="utf-8")
        self.assertEqual(self.ok("inspect")["issues"][0]["kind"], "outside")
        self.reject("fingerprint", "../邻居.md")
        self.reject("fingerprint", "INSIGHT.md")
        for report in ("../邻居.md", str(outside), "old.csv", "missing/a.md"):
            with self.subTest(report=report):
                self.reject("apply", "--base", "absent", report=report, draft=b"# test")
        self.assertEqual(outside.read_bytes(), b"private")
        self.assertEqual(list(self.root.iterdir()), [self.report])

    def test_unchanged_then_edit_preserves_bom_and_crlf(self):
        raw = codecs.BOM_UTF8 + "# 我的笔记\r\n原有批注\r\n".encode()
        self.report.write_bytes(raw)
        old = self.report.stat().st_mtime_ns
        draft = "# 我的笔记\n原有批注\n".encode()
        result = self.ok("apply", "--base", sha(raw), draft=draft)
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(self.report.stat().st_mtime_ns, old)
        self.assertEqual(self.report.read_bytes(), raw)
        update = self.ok("apply", "--base", sha(raw), draft=draft + "限制\n".encode())
        expected = raw + "限制\r\n".encode()
        self.assertEqual(self.report.read_bytes(), expected)
        self.assertEqual(update["revision"], sha(expected))
        self.assertEqual(update["status"], "updated")
        self.assertFalse(self.lock.exists())

    def test_stale_base_and_invalid_input_preserve_handwritten_edit(self):
        self.report.write_bytes(b"# Old")
        base = self.ok("inspect")["revision"]
        handwritten = "# 手写\n先问清楚。".encode()
        self.report.write_bytes(handwritten)
        self.reject("apply", "--base", base, draft=b"# automated")
        for draft in (b"", b"  \t\n", b"\xff", b"# invalid\x00draft"):
            with self.subTest(draft=draft):
                self.reject("apply", "--base", sha(handwritten), draft=draft)
        self.assertEqual(self.report.read_bytes(), handwritten)
        self.assertFalse(self.lock.exists())

    def test_existing_lock_belongs_to_another_writer(self):
        self.report.write_bytes(b"old")
        self.lock.write_bytes(b"someone else's draft")
        self.reject("apply", "--base", sha(b"old"), draft=b"new")
        self.assertEqual(self.report.read_bytes(), b"old")
        self.assertEqual(self.lock.read_bytes(), b"someone else's draft")

    def test_list_evidence_and_quoted_code(self):
        source = self.root / "表.csv"
        source.write_bytes(b"v1")
        marker = self.ok("fingerprint", "表.csv")["marker"]
        self.report.write_bytes((
            "1. 校对\n    - [依据](表.csv)" + marker +
            "\n\n> ```text\n> [样例](not-a-file.csv)\n> ```\n"
        ).encode())
        source.write_bytes(b"v2")
        result = self.ok("inspect")
        self.assertEqual(result["tracked"], 1)
        self.assertEqual(result["issues"], [{"line": 2, "kind": "changed", "path": "表.csv"}])

    def test_nonstandard_summary_and_long_intro(self):
        for level in ("#", "##"):
            self.report.write_bytes((level + " 标题\n开头\n# 下文\n正文").encode())
            self.assertEqual(self.ok("inspect", "--section", "0")["text"], level + " 标题\n开头")
        self.report.write_bytes(("无标题" * 3000).encode())
        result = self.ok("inspect", "--section", "0")
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["text"]), 1200)

    def test_utf8_draft_file(self):
        draft = self.folder / "完整草稿.md"
        data = "这份报告保留中文、箭头 → 和百分数 4%。\n".encode()
        draft.write_bytes(codecs.BOM_UTF8 + data)
        self.ok("apply", "--base", "absent", "--draft", str(draft))
        self.assertEqual(self.report.read_bytes(), data)
        self.assertEqual(draft.read_bytes(), codecs.BOM_UTF8 + data)

    def test_two_processes_one_revision_one_winner(self):
        self.report.write_bytes(b"shared base")
        base = self.ok("inspect")["revision"]
        barrier = threading.Barrier(2, timeout=10)
        drafts = [b"# A\n" + b"a" * 65536, b"# B\n" + b"b" * 65536]

        def submit(draft):
            barrier.wait()
            return self.command("apply", "--base", base, draft=draft)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, drafts))
        winners = [i for i, p in enumerate(results) if p.returncode == 0]
        self.assertEqual(len(winners), 1, [p.stderr for p in results])
        winner = winners[0]
        error = json.loads(results[1 - winner].stderr.decode("utf-8"))["error"]
        self.assertRegex(error, r"busy|conflict")
        self.assertEqual(self.report.read_bytes(), drafts[winner])
        self.assertFalse(self.lock.exists())


if __name__ == "__main__":
    unittest.main()
