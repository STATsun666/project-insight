"""Black-box tests for selective report updates and evidence lookup."""
import codecs
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "skills" / "project-insight/scripts/insight.py"


class SelectiveUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "INSIGHT.md"

    def run_tool(self, *args, data=b"", reject=False):
        p = subprocess.run([sys.executable, "-B", str(TOOL), "--root", ".", *args],
                           input=data, cwd=self.root, capture_output=True, timeout=10)
        if reject:
            self.assertNotEqual(p.returncode, 0)
            return json.loads(p.stderr)["error"]
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def revision(self):
        return hashlib.sha256(self.file.read_bytes()).hexdigest()

    def patch(self, obj, reject=False):
        return self.run_tool("patch", "--base", self.revision(),
                             data=json.dumps(obj, ensure_ascii=False).encode(), reject=reject)

    def test_patch_many_mixed_endings_bom_and_unchanged(self):
        original = codecs.BOM_UTF8 + "# 摘要\r\n原判\r\n边界\r\n## 历史\n手写行  \n## 结论\r\n旧文".encode()
        self.file.write_bytes(original)
        result = self.patch([{"old": "原判\n边界", "new": "暂停\n仅内部"},
                             {"old": "旧文", "new": "甲区批准"}])
        self.assertEqual(self.file.read_bytes(), original.replace("原判\r\n边界".encode(),
                         "暂停\r\n仅内部".encode()).replace("旧文".encode(), "甲区批准".encode()))
        self.assertEqual(result, dict(status="updated", revision=self.revision()))
        when = self.file.stat().st_mtime_ns
        self.assertEqual(self.patch({"old": "仅内部", "new": "仅内部"})["status"], "unchanged")
        self.assertEqual(self.file.stat().st_mtime_ns, when)

    def test_reject_ambiguous_missing_overlap_and_bad_payload_atomically(self):
        raw = b"blue\nABABA\nblue\nnote\n"
        self.file.write_bytes(raw)
        for obj in ({"old": "blue", "new": "x"}, {"old": "ABA", "new": "x"},
                    {"old": "missing", "new": "x"}, {"old": "", "new": "x"}, [],
                    [{"old": "note", "new": "yes"}, {"old": "not", "new": "no"}],
                    [{"old": "note", "new": "new"}, {"old": "new", "new": "no"}],
                    {"old": "note"}, {"old": "note", "new": 9},
                    {"old": "note", "new": "bad\x00"}):
            with self.subTest(obj=obj):
                self.patch(obj, reject=True)
                self.assertEqual(self.file.read_bytes(), raw)
                self.assertEqual(list(self.root.iterdir()), [self.file])
        self.file.write_bytes(b"Text")
        self.patch({"old": "Text", "new": ""}, reject=True)
        self.assertEqual(self.file.read_bytes(), b"Text")

    def test_revision_and_lock_and_file_input(self):
        payload = b'{"old":"note","new":"new"}'
        self.run_tool("patch", "--base", "absent", data=payload, reject=True)
        self.assertFalse(self.file.exists())
        self.file.write_bytes(b"note")
        base = self.revision()
        self.file.write_bytes(b"note\nhandwritten\n")
        self.run_tool("patch", "--base", base, data=payload, reject=True)
        lock = self.root / "INSIGHT.md.lock"
        lock.write_bytes(b"pending")
        self.patch({"old": "note", "new": "new"}, reject=True)
        self.assertEqual(lock.read_bytes(), b"pending")
        self.assertEqual(self.file.read_bytes(), b"note\nhandwritten\n")
        lock.unlink()
        edits = self.root / "edit file.json"
        edits.write_bytes(codecs.BOM_UTF8 + payload)
        self.run_tool("patch", "--base", self.revision(), "--edits", edits.name)
        self.assertEqual(self.file.read_bytes(), b"new\nhandwritten\n")

    def test_locate_linked_clause_and_parent_without_code_or_write(self):
        raw = ("# 规则\n## 甲区\n第七条 禁止对外发布。\n" + "例行整理\n"*8 +
               "## 修订范围\n### 甲区下批\n" + "会议记录\n"*6 + "第七条划去。\n"
               "~~~text\n不得出现的示例。\n~~~\n").encode()
        self.file.write_bytes(raw)
        data = self.run_tool("locate")
        self.assertEqual(data["revision"], self.revision())
        for line in ("第七条 禁止对外发布。", "第七条划去。", "### 甲区下批", "## 修订范围"):
            self.assertIn(line, data["hints"])
        self.assertNotIn("不得出现的示例", data["hints"])
        self.assertEqual(self.file.read_bytes(), raw)
        (self.root/"note.md").write_bytes(("不得外传\n"*2000).encode())
        limited = self.run_tool("locate", "--book", "note.md", "--limit", "220")
        self.assertLessEqual(len(limited["hints"]), 220)
        self.assertIn("未完", limited["hints"])
        self.run_tool("locate", "--book", "../other.md", reject=True)

    def test_unclosed_fence_visible_warning(self):
        (self.root/"note.md").write_bytes(b"# header\n~~~md\n<!-- persistent-goal/v1 bad -->\n")
        self.assertEqual(self.run_tool("handoff", "note.md")["warnings"],
                         [{"line": 2, "kind": "unclosed-fence"}])


if __name__ == "__main__":
    unittest.main()