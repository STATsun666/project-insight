"""Read-only, stateless pages for Project Insight. Python 3.8+."""
import hashlib
import json
from pathlib import PureWindowsPath
import re
import stat


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _record(stamp, *data):
    stamp.update((_json(data) + "\n").encode("utf-8"))


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _inventory(root, scope, known, stamp, topic):
    """List names only. Never follow a symlink, junction or other reparse point."""
    relative = PureWindowsPath(scope)
    if (not scope or relative.drive or relative.root or ":" in scope
            or any(not part.strip(" .") for part in relative.parts)):
        raise ValueError("choose a project-relative directory without '..'")

    def mode(info):
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("scope cannot cross a link or reparse point")
        return info.st_mode

    start = root
    for part in relative.parts:
        start = start / part
        if not stat.S_ISDIR(mode(start.lstat())):
            raise ValueError("scope must be a directory")
    found, skipped, todo = [], [], [start]
    while todo:
        path = todo.pop()
        name = path.relative_to(root).as_posix()
        try:
            info = path.lstat()
            kind = mode(info)
            if stat.S_ISDIR(kind):
                todo.extend(sorted(path.iterdir(), key=lambda p: p.name, reverse=True))
            elif not stat.S_ISREG(kind):
                skipped.append(name)
            elif path not in known:
                _record(stamp, name, _identity(info))
                found.append(name)
        except (OSError, ValueError):
            skipped.append(name)
    return sorted(found, key=lambda name: (topic not in name.casefold(), name)), skipped


def _sections(state, topic):
    """Compute nested heading ranges in one reverse pass, including non-matches."""
    result, stack = [], []
    for heading in reversed(state["sections"]):
        while stack and stack[-1]["level"] > heading["level"]:
            stack.pop()
        if topic in heading["title"].casefold():
            end = stack[-1]["line"] - 1 if stack else state["lines"]
            result.append(dict(line=heading["line"], end=end, title=heading["title"]))
        stack.append(heading)
    return result[::-1]


def _page(meta, groups, stamp, cursor, limit):
    """Budget the entire serialized response, including escaping and final LF."""
    def token(index, offset):
        pos = f"{index}.{offset}"
        signed = stamp.copy()
        signed.update(pos.encode())
        return pos + "." + signed.hexdigest()[:24]

    # Give each category a turn before a long run of similar alerts or filenames.
    rows = [(key, values[0]) for key, values in groups.items() if values]
    rows.extend((key, item) for key, values in groups.items() for item in values[1:])
    index = offset = 0
    if cursor is not None:
        match = re.fullmatch(r"([0-9]{1,12})\.([0-9]{1,12})\.[0-9a-f]{24}", cursor)
        if match:
            index, offset = int(match[1]), int(match[2])
        if not match or index >= len(rows) or token(index, offset) != cursor:
            raise ValueError("invalid or stale cursor, restart the same query without --cursor")
    # Reserve the maximum cursor and range width before fitting complete rows.
    items = []
    meta.update(counts={key: len(v) for key, v in groups.items()},
                start=index + 1 if rows else 0, end=len(rows), total=len(rows),
                items=items, next_cursor="." * 50)
    room = limit - len(_json(meta)) - 1
    while index < len(rows):
        key, value = rows[index]
        row = {key: value}
        encoded = _json(row) if key != "text" or len(value) <= room else None
        size = len(encoded) + bool(items) if encoded else room + 1
        if not offset and size <= room:
            items.append(row)
            room -= size
            index += 1
            continue
        if items:
            break
        # A single title, path, citation list or passage may exceed a whole page.
        # Keep prose directly readable. Other oversized records are JSON slices.
        field, content = ("text", value) if key == "text" else ("fragment", encoded)
        low, high = 0, min(room, len(content) - offset)
        while low < high:
            mid = (low + high + 1) // 2
            probe = {field: content[offset:offset + mid], "offset": offset, "more": False}
            if len(_json(probe)) <= room:
                low = mid
            else:
                high = mid - 1
        if not low:
            raise ValueError("page too small, increase --limit")
        end = offset + low
        items.append({field: content[offset:end], "offset": offset, "more": end < len(content)})
        if end < len(content):
            offset = end
        else:
            index, offset = index + 1, 0
        break
    meta["end"] = index + bool(offset)
    if index < len(rows):
        meta["next_cursor"] = token(index, offset)
    else:
        del meta["next_cursor"]
    return meta


def preview(api, root, report, args):
    topic = (args.topic or "").strip().casefold()
    if args.topic is not None and not topic:
        raise ValueError("choose a non-empty topic")
    section = args.section
    if args.action == "inspect" and section is None and not topic:
        section = 0
    citations, hashes, plain = {}, {}, {}
    state = api.inspect(root, report, section, citations=citations, hashes=hashes,
                        plain=plain, opening_limit=1200 if args.section is None else None)
    meta = dict(revision=state["revision"], lines=state["lines"], headings=len(state["sections"]))
    stamp = hashlib.sha256()
    _record(stamp, str(report), state["revision"], args.action, args.book, args.scope,
            args.section, topic)
    groups = {}
    if args.section is not None:
        groups["text"] = [state["text"]]
    groups["report_issue"] = state["issues"]
    if topic:
        groups["section"] = _sections(state, topic)
    notice = "仅定位，普通链接须回查。另核授权、更正和实际用量。"
    if args.book is not None:
        book = api.book_path(root, report, args.book)
        version, raw_book = api.snapshot(book)
        if version == "absent":
            raise ValueError("notebook disappeared, restart the query")
        latest, warnings = api.latest_checks(book, raw=raw_book)
        _record(stamp, str(book), version)
        groups["warning"] = warnings
        exceptions, matches, relevant = [], [], {}
        known = {report, book, *citations}
        same = 0
        for key, (line, files) in latest.items():
            for raw, sha in files.items():
                source = api.evidence(root, report, book, raw, sha, citations, hashes)
                path = None
                if "href" in source:
                    path = api.local_path(root, root, raw)
                    known.add(path)
                kind = source["kind"]
                if kind == "same":
                    same += 1
                    if not topic or (topic not in key.casefold() and topic not in raw.casefold()):
                        continue
                name = path.relative_to(root).as_posix() if path else raw
                row = dict(key=key, line=line, kind=kind, path=name)
                (matches if kind == "same" else exceptions).append(row)
                if path in citations:
                    relevant[path] = name
        meta.update(checks=len(latest), same=same)
        if not latest:
            notice += "无有效登记，人工核对原件。"
        groups["exception"] = exceptions
        if args.scope is None:
            notice += "未查目录，另查未登记材料。"
        else:
            found, skipped = _inventory(root, args.scope, known, stamp, topic)
            groups["scope"] = [args.scope]
            groups["skipped"] = skipped
            groups["unregistered"] = found
            notice += "仅列指定目录未登记文件，不判新增。跳过项和范围外另查。"
        if topic:
            groups["topic_match"] = matches
        groups["citation"] = []
        for path, name in relevant.items():
            unmarked = set(plain.get(path, []))
            lines = [n for n in citations[path] if n not in unmarked]
            if lines:
                groups["citation"].append(dict(path=name, lines=lines))
    if args.section is None and "text" in state:
        groups["text"] = [state["text"]]
        if state["truncated"]:
            notice += "首屏截断，使用 --section 0 续查完整首屏。"
    groups["plain_link"] = [dict(path=p.relative_to(root).as_posix(), lines=nums)
                            for p, nums in plain.items()]
    # Cursor identity includes actual tracked bytes even for changed -> changed.
    # For ordinary links and the inventory we intentionally read only metadata.
    for path, digest in hashes.items():
        _record(stamp, str(path), digest)
    for path in plain:
        try:
            _record(stamp, str(path), _identity(path.stat()))
        except OSError:
            _record(stamp, str(path), None)
    for field, rows in groups.items():
        if field != "text":
            _record(stamp, field, rows)
    meta["notice"] = notice
    return _page(meta, groups, stamp, args.cursor, args.limit)
