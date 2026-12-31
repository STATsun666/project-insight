"""Small, dependency-free Markdown reader shared by the two standalone skills.

Scope: ATX headings, common lists, quotations, inline code and fenced examples.
A leading HTML comment can be a real notebook marker: let the caller parse it.
"""
import re

_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)$")
_QUOTE = re.compile(r"^(?: {0,3}>[ \t]?)+")
_LIST = re.compile(r"^ {0,3}(?:[-+*]|\d+[.)])[ \t]+")
_INLINE = re.compile(r"(\x60+).*?\1")
_TITLE = re.compile(r"^ {0,3}(#{1,6})[ \t]+")
_TERMS = re.compile(
    r"目标|交付|验收|范围|仅限|只限|限于|适用|例外|前提|必须|务必|须经|"
    r"不得|禁止|严禁|不准|不许|不能|不可|切勿|无权|未经|保密|内部使用|"
    r"授权|批准|批复|许可|允许|同意|签发|审批|外发|外传|对外|公开|发布|"
    r"预算|额度|剩余|余量|上限|用量|计费|计入|免计|不计|扣减|耗尽|用完|"
    r"撤销|撤回|解除|废止|失效|作废|取消|更正|修订|改为|取代|暂停|恢复|不再|"
    r"\b(?:goal|scope|budget|limit|spent|remaining|approval|approved|permission|"
    r"must|never|only|do not|stop|cancelled|canceled|revoke[d]?|supersede[ds]?|pause[d]?)\b", re.I)
_CLAUSE = re.compile(r"第\s*[零〇一二三四五六七八九十百千两0-9]+\s*[条例款项]|"
                     r"(?:条款|规则|编号|article|rule|section|§)\s*[A-Za-z]*[-.]?\d+(?:[-.]\d+)*", re.I)


class OpenFence(ValueError):
    def __init__(self, line):
        self.line = line
        super().__init__(f"第 {line} 行代码围栏未闭合，请先核对原文")


def scan(lines, *, require_closed=False):
    """Yield (one-based line number, visible text). Skip the whole of each fence."""
    closing = None
    quoted = False
    in_list = False
    for number, raw in enumerate(lines, 1):
        quote = _QUOTE.match(raw)
        # A quoted example can end with its blockquote. An outer fence, however,
        # can contain any number of quoted examples without ending.
        if closing and quoted and not quote:
            closing = None
        if closing:
            content = raw[quote.end():] if quoted else raw
            if closing.fullmatch(content):
                closing = None
            continue
        if bool(quote) != quoted:
            in_list = False
        quoted = bool(quote)
        text = raw[quote.end():] if quote else raw
        bullet = _LIST.match(text)
        if bullet:
            in_list = True
        elif text and not text[0].isspace():
            in_list = False
        body = text[bullet.end():] if bullet else text.lstrip() if in_list else text
        opening = _FENCE.match(body)
        if opening and not (opening[1][0] == "\x60" and "\x60" in opening[2]):
            token = opening[1]
            indent = r"[ \t]*" if in_list else r" {0,3}"
            closing = re.compile(indent + re.escape(token[0]) + "{%d,}" % len(token) + r"[ \t]*")
            opened = number
            continue
        if in_list or not text.startswith(("    ", "\t")):
            yield number, _INLINE.sub("", text)
    if require_closed and closing:
        raise OpenFence(opened)


def assert_appendable(text):
    for _ in scan(text.splitlines(), require_closed=True):
        pass


def hints(text, limit=1200):
    """Find likely constraints and their heading paths. Never infer permission."""
    lines = text.splitlines()
    parents, ids, stack, hits = {}, {}, [], []
    first = None
    for n, visible in scan(lines):
        body = visible.strip()
        if not body or body.startswith("<!--") or re.fullmatch(r"_\d{4}-\d\d-\d\dT[^_]+_", body):
            continue
        header = _TITLE.match(lines[n-1])
        if header:
            level = len(header[1])
            while stack and stack[-1][0] >= level:
                stack.pop()
        elif first is None:
            first = n
        parents[n] = [idx for _, idx in stack]
        if header:
            stack.append((level, n))
        if _TERMS.search(body):
            hits.append(n)
        ids[n] = {re.sub(r"\s+", "", s).casefold() for s in _CLAUSE.findall(body)}
    neighbors = [n+d for n in hits for d in (-1, 1) if n+d in parents]
    seeds = hits + neighbors + [p for n in hits for p in parents[n]]
    refs = {ref for n in seeds for ref in ids[n]}
    linked = [n for n in ids if ids[n] & refs]
    # Keep both ends of long histories. Include heading + hit as a unit.
    ordered = []
    for i in range((len(hits)+1)//2):
        ordered.extend((hits[-1-i], hits[i]))
    queue = ([first] if first else []) + ordered[:2] + linked + ordered + neighbors
    notice = "仅列线索，未命中也要核实适用范围、后续更正和实际用量。"
    warning = "未完，超限处请回查全文。"
    left = limit - len(notice) - len(warning)
    chosen, omitted = {}, False
    for n in dict.fromkeys(queue):
        add = {i: f"\n{i} {lines[i-1]}" for i in parents[n]+[n] if i not in chosen}
        size = sum(len(v) for v in add.values())
        if size > left:
            omitted = True
            continue
        chosen.update(add)
        left -= size
    return ((warning if omitted else "") + notice + "".join(chosen[i] for i in sorted(chosen)))[:max(0, limit)]
