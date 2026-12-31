#!/usr/bin/env python3
"""Optional local checks and conditional writes for one Markdown report. Python 3.8+."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
from urllib.parse import quote, unquote

if __name__ == "__main__":
    sys.dont_write_bytecode = True

MARK = r"<!--\s*insight:sha256=([a-fA-F0-9]{64})\s*-->"
# Common single-line links, including <paths with spaces> and one pair of parentheses.
LINK = re.compile(
    r'(?<!\\)\[[^\]\n]*\]\(\s*(?:<([^>]+)>|((?:[^()\s]|\([^()]*\))+))'
    r'''(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)(?:[ \t]*''' + MARK + r")?"
)
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
BOM = b"\xef\xbb\xbf"


def sibling(name):
    # Always load the helper shipped next to this file, even when imported by path.
    location = Path(__file__).resolve().with_name(name + ".py")
    spec = importlib.util.spec_from_file_location(name, location)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


md_view = sibling("md_view")
scan, hints = md_view.scan, md_view.hints


def local_path(root, parent, name):
    # Reject absolute, drive-relative and UNC paths before any filesystem lookup.
    win = PureWindowsPath(name)
    if not name or win.drive or win.root or ":" in name or "\x00" in name:
        raise ValueError("expected a project-relative path")
    path = (parent / name.replace("\\", "/")).resolve()
    path.relative_to(root)
    return path


def report_path(root, name):
    resolved = local_path(root, root, name)
    if resolved.suffix.lower() != ".md" or not resolved.parent.is_dir():
        raise ValueError("the report must be a .md file in an existing folder")
    if (root / name.replace("\\", "/")).is_symlink():
        raise ValueError("use the report's original path, not a symlink")
    return resolved


def snapshot(report):
    try:
        raw = report.read_bytes()
    except FileNotFoundError:
        return "absent", b""
    raw.decode("utf-8-sig")  # refuse to overwrite a file we cannot read
    return hashlib.sha256(raw).hexdigest(), raw


def digest(path):
    if not path.is_file():
        raise OSError("expected a regular file")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def inspect(root, report, section, *, citations=None, hashes=None, plain=None, opening_limit=1200):
    version, raw = snapshot(report)
    lines = raw.decode("utf-8-sig").splitlines()
    sections, issues = [], []
    if hashes is None:
        hashes = {}
    checked = tracked = 0
    for number, line in scan(lines):
        heading = HEADING.match(lines[number - 1])
        if heading:
            title = re.sub(r"\s+#+$", "", heading[2])
            sections.append(dict(line=number, level=len(heading[1]), title=title))
        for match in LINK.finditer(line):
            link, expected = match[1] or match[2], match[3]
            if re.match(r"^(?:https?:|mailto:|tel:|data:|#|\?)", link, re.I):
                continue
            name = unquote(re.split(r"[?#]", link, maxsplit=1)[0])
            checked += 1
            try:
                path = local_path(root, report.parent, name)
                if citations is not None:
                    refs = citations.setdefault(path, [])
                    if not refs or refs[-1] != number:
                        refs.append(number)
                if not expected and plain is not None:
                    refs = plain.setdefault(path, [])
                    if not refs or refs[-1] != number:
                        refs.append(number)
                if not path.exists():
                    issue = "missing"
                elif expected:
                    tracked += 1
                    if path not in hashes:
                        hashes[path] = digest(path)
                    if hashes[path] == expected.lower():
                        continue
                    issue = "changed"
                else:
                    continue
            except ValueError:
                issue = "outside"
            except (OSError, RuntimeError):
                issue = "unreadable"
            issues.append(dict(line=number, kind=issue, path=name))
    result = dict(revision=version, lines=len(lines), sections=sections, issues=issues,
                  local_links=checked, tracked=tracked)
    if section is not None:
        if section == 0:
            headings = [s["line"] - 1 for s in sections]
            if headings and not any(line.strip() for line in lines[:headings[0]]):
                headings.pop(0)
            end = headings[0] if headings else len(lines)
            opening = "\n".join(lines[:end])
            result["text"] = opening[:opening_limit]
            result["truncated"] = opening_limit is not None and len(opening) > opening_limit
        else:
            item = next((s for s in sections if s["line"] == section), None)
            if not item:
                raise ValueError("choose a heading line from sections, or 0 for the opening")
            end = next((s["line"] - 1 for s in sections
                        if s["line"] > section and s["level"] <= item["level"]), len(lines))
            result["text"] = "\n".join(lines[section - 1:end])
    return result


def latest_checks(book, *, raw=None):
    """Read notebook.py v1 comments as data. Preserve distinct checks on a shared input."""
    lines = (book.read_bytes() if raw is None else raw).decode("utf-8-sig").splitlines()
    latest, warnings = {}, []
    for number, _ in scan(lines):
        line = lines[number - 1].strip()
        if not line.startswith("<!-- persistent-goal/"):
            continue
        match = re.fullmatch(r"<!-- persistent-goal/v1 (.*) -->", line)
        if not match:
            warnings.append(dict(line=number, kind="unknown-or-incomplete"))
            continue
        try:
            record = json.loads(match[1])
            key = record["key"]
            if not isinstance(key, str) or not key.strip() or len(key.splitlines()) != 1:
                raise ValueError
            key = key.strip()
            # A damaged replacement must not make a previous check look current.
            latest.pop(key, None)
            files = record["files"]
            if not isinstance(files, dict) or not files:
                raise ValueError
            for name, sha in files.items():
                if not name or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha):
                    raise ValueError
            latest[key] = (number, files)
        except (KeyError, TypeError, ValueError, RecursionError):
            warnings.append(dict(line=number, kind="invalid"))
    try:
        md_view.assert_appendable("\n".join(lines))
    except md_view.OpenFence as exc:
        warnings.append(dict(line=exc.line, kind="unclosed-fence"))
    return latest, warnings


def evidence(root, report, book, name, expected, citations, hashes):
    item = dict(path=name, report_lines=[])
    try:
        if ".." in PureWindowsPath(name).parts:
            raise ValueError("not a notebook-relative source")
        path = local_path(root, root, name)
        item["href"] = quote(Path(os.path.relpath(path, report.parent)).as_posix())
        item["report_lines"] = citations.get(path, [])
        if path in (report, book):
            kind = "derived"
        elif not path.exists():
            kind = "missing"
        elif path.samefile(book) or (report.exists() and path.samefile(report)):
            kind = "derived"
        else:
            if path not in hashes:
                hashes[path] = digest(path)
            kind = "same" if hashes[path] == expected else "changed"
    except ValueError:
        kind = "outside"
    except (OSError, RuntimeError):
        kind = "unreadable"
    return dict(item, kind=kind)


def book_path(root, report, name):
    book = local_path(root, root, name)
    if not book.is_file() or book.suffix.lower() != ".md":
        raise ValueError("choose an existing project notebook (.md)")
    if book == report or (report.exists() and book.samefile(report)):
        raise ValueError("the notebook and report must be different files")
    return book


def handoff(root, report, name):
    """Join the latest checks to direct evidence links without changing either document."""
    book = book_path(root, report, name)
    latest, warnings = latest_checks(book)
    citations, hashes = {}, {}
    state = inspect(root, report, None, citations=citations, hashes=hashes)
    checks = []
    for key, (line, files) in latest.items():
        sources = [evidence(root, report, book, raw, sha, citations, hashes)
                   for raw, sha in files.items()]
        checks.append(dict(key=key, line=line, sources=sources))
    return dict(revision=state["revision"], report_issues=state["issues"],
                checks=checks, warnings=warnings)


def apply(report, base, draft, *, exact=False):
    text = draft.decode("utf-8-sig")
    if not exact:
        text = text.replace("\r\n", "\n")
    if not text.strip() or "\x00" in text:
        raise ValueError("empty or invalid draft")
    lock = report.with_name(report.name + ".lock")
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError("busy: another writer or leftover .lock, inspect before retrying")
    owns_lock = True
    try:
        with os.fdopen(fd, "wb") as stream:
            version, raw = snapshot(report)
            if version != base:
                raise ValueError("conflict: re-read the report and merge the draft")
            unchanged = (draft == raw if exact else
                         text.rstrip("\n") == raw.decode("utf-8-sig").replace("\r\n", "\n").rstrip("\n"))
            if unchanged:
                return dict(status="unchanged", revision=version)
            if not exact and b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""):
                text = text.replace("\n", "\r\n")
            updated = draft if exact else (BOM if raw.startswith(BOM) else b"") + text.encode("utf-8")
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        if snapshot(report)[0] != base:
            raise ValueError("conflict: report changed during write")
        if base == "absent":
            # Atomic create-if-absent, even if a different editor created it first.
            os.link(str(lock), str(report))
        else:
            mode = stat.S_IMODE(report.stat().st_mode)
            if not mode & 0o222:
                raise ValueError("report is read-only")
            os.chmod(str(lock), mode & 0o777)
            os.replace(str(lock), str(report))
            owns_lock = False
        return dict(status="created" if base == "absent" else "updated",
                    revision=hashlib.sha256(updated).hexdigest())
    finally:
        if owns_lock:
            lock.unlink(missing_ok=True)


def patch(report, base, payload):
    """Apply unique, disjoint literal substitutions against ONE revision."""
    version, raw = snapshot(report)
    if version == "absent" or version != base:
        raise ValueError("conflict: inspect the existing report and match its revision")
    text = raw.decode("utf-8-sig")
    edits = json.loads(payload.decode("utf-8-sig"))
    if isinstance(edits, dict):
        edits = [edits]
    if not isinstance(edits, list) or not edits:
        raise ValueError("provide an old/new object or a non-empty array of them")
    changes = []
    for i, edit in enumerate(edits, 1):
        if (not isinstance(edit, dict) or set(edit) != {"old", "new"}
                or not all(isinstance(v, str) for v in edit.values())
                or not edit["old"].strip() or any("\x00" in v for v in edit.values())):
            raise ValueError(f"edit {i}: need a non-empty old string and a new string")
        old, new = (edit[k].replace("\r\n", "\n") for k in ("old", "new"))
        if "\r" in old or "\r" in new:
            raise ValueError("use LF or CRLF line breaks")
        # The second search starts one character later to catch overlapping matches.
        pattern = re.compile(r"\r?\n".join(re.escape(part) for part in old.split("\n")))
        match = pattern.search(text)
        if not match or pattern.search(text, match.start() + 1):
            raise ValueError(f"edit {i}: old must match exactly once, include more context")
        if new == old:
            value = match[0]
        else:
            eol = re.search(r"\r?\n", match[0]) or re.search(r"\r?\n", text)
            value = new.replace("\n", eol[0] if eol else "\n")
        changes.append((match.start(), match.end(), value))
    cursor, parts = 0, []
    for a, b, value in sorted(changes):
        if a < cursor:
            raise ValueError("overlapping edits, submit disjoint original passages")
        parts.extend((text[cursor:a], value))
        cursor = b
    updated = (BOM if raw.startswith(BOM) else b"") + ("".join(parts) + text[cursor:]).encode()
    return apply(report, base, updated, exact=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="project directory")
    parser.add_argument("--report", default="INSIGHT.md", help="Markdown path within the project")
    commands = parser.add_subparsers(dest="action", required=True)
    check = commands.add_parser("inspect", help="list headings and local citation issues")
    check.add_argument("--section", type=int, help="include a heading's text by line, 0 for summary")
    join = commands.add_parser("handoff", help="compare project notes and cited sources, read-only")
    join.add_argument("book", help="project-relative path to a Markdown notebook")
    for sub in (check, join):
        sub.add_argument("--brief", action="store_true", help="bounded view with a continuation cursor")
        sub.add_argument("--topic", help="match heading or review item text")
        sub.add_argument("--limit", type=int, help="brief page size in characters, default 2400")
        sub.add_argument("--cursor", help="continue the same query")
    join.add_argument("--scope", help="inventory an explicit project-relative directory")
    locate = commands.add_parser("locate", help="find likely constraints, with parent headings and clause numbers")
    locate.add_argument("--book", help="search this notebook instead of the report")
    locate.add_argument("--limit", type=int, default=1200)
    fp = commands.add_parser("fingerprint", help="compute the marker for one reviewed source")
    fp.add_argument("path", help="literal local path relative to the report")
    write = commands.add_parser("apply", help="read one complete UTF-8 draft from stdin")
    write.add_argument("--base", required=True, help="revision from inspect, or absent")
    write.add_argument("--draft", type=Path, help="read a complete UTF-8 draft file instead of stdin")
    change = commands.add_parser("patch", help="replace unique old/new passages from UTF-8 JSON")
    change.add_argument("--base", required=True, help="exact revision from inspect")
    change.add_argument("--edits", type=Path, help="read JSON from this file instead of stdin")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    report = report_path(root, args.report)
    if args.action in ("inspect", "handoff"):
        args.book = getattr(args, "book", None)
        args.scope = getattr(args, "scope", None)
        args.section = getattr(args, "section", None)
        if args.brief:
            args.limit = args.limit if args.limit is not None else 2400
            if not 1200 <= args.limit <= 12000:
                raise ValueError("--limit must be between 1200 and 12000")
            return sibling("compact").preview(sys.modules[__name__], root, report, args)
        if any(v is not None for v in (args.limit, args.cursor, args.scope, args.topic)):
            raise ValueError("use --brief with --limit, --cursor, --topic or --scope")
    if args.action == "locate":
        if not 200 <= args.limit <= 12000:
            raise ValueError("--limit must be between 200 and 12000")
        target = report if args.book is None else report_path(root, args.book)
        if not target.is_file():
            raise ValueError("choose an existing Markdown file")
        version, data = snapshot(target)
        return dict(revision=version, hints=hints(data.decode("utf-8-sig"), args.limit))
    if args.action == "patch":
        edits = args.edits.read_bytes() if args.edits else sys.stdin.buffer.read()
        return patch(report, args.base, edits)
    if args.action == "inspect":
        return inspect(root, report, args.section)
    if args.action == "handoff":
        return handoff(root, report, args.book)
    if args.action == "fingerprint":
        path = local_path(root, report.parent, args.path)
        if path == report:
            raise ValueError("a report cannot fingerprint itself")
        return dict(marker="<!-- insight:sha256=" + digest(path) + " -->")
    draft = args.draft.read_bytes() if args.draft else sys.stdin.buffer.read()
    return apply(report, args.base, draft)


if __name__ == "__main__":
    try:
        output = main()
    except (OSError, ValueError, RuntimeError) as error:
        sys.stderr.buffer.write((json.dumps(dict(error=str(error)), ensure_ascii=False) + "\n").encode("utf-8"))
        sys.exit(1)
    sys.stdout.buffer.write((json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
