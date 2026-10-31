"""极简 YAML 子集解析器（零依赖，仅覆盖本技能用到的语法）

支持：缩进映射、列表、列表项内映射、块标量（| 与 >）、注释、引号字符串、
布尔/数字/空值推断。不支持锚点、多文档、流式集合。
"""

import re
from pathlib import Path


class YamlError(Exception):
    pass


def read_text_any(path):
    """读文本时按 Windows 的真实情况来，而不是假设它是干净的 UTF-8。

    两种情况都能把人坑死：
    - 记事本存「UTF-8」会带 BOM，`encoding="utf-8"` 不报错，但第一个键会变成
      `\\ufeffworkspace`，于是 `cfg.get("workspace")` 取不到值 —— 静默走默认路径。
    - 老编辑器/系统区域设置下会存成 GBK，`encoding="utf-8"` 直接抛 UnicodeDecodeError。
    """
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or (raw[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def load_yaml_file(path):
    return loads(read_text_any(path))


def loads(text):
    lines = text.splitlines()
    value, _ = _parse(lines, 0, len(lines), 0)
    return value


def _indent(s):
    return len(s) - len(s.lstrip(" "))


def _strip_comment(s):
    out = []
    quote = None
    for i, ch in enumerate(s):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            break
        else:
            out.append(ch)
    return "".join(out).rstrip()


def _scalar(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    low = v.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", ""):
        return None
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d*\.\d+", v):
        return float(v)
    return v


def _next_content(lines, i, end):
    while i < end and not lines[i].strip():
        i += 1
    return i


def _read_block(lines, i, end, indent, folded):
    block = []
    while i < end:
        line = lines[i]
        if not line.strip():
            block.append("")
            i += 1
            continue
        if _indent(line) <= indent:
            break
        block.append(line)
        i += 1
    indents = [_indent(b) for b in block if b.strip()]
    base = min(indents) if indents else 0
    body = [b[base:] if len(b) >= base else b.strip() for b in block]
    while body and body[-1] == "":
        body.pop()
    return ("\n" if not folded else " ").join(body).strip("\n"), i


def _parse(lines, i, end, indent):
    i = _next_content(lines, i, end)
    if i >= end:
        return None, i
    cur = _indent(lines[i])
    if cur < indent:
        return None, i
    if lines[i].strip().startswith("- "):
        return _parse_list(lines, i, end, cur)
    if lines[i].strip() == "-":
        return _parse_list(lines, i, end, cur)
    return _parse_map(lines, i, end, cur)


def _parse_map(lines, i, end, indent):
    result = {}
    while True:
        i = _next_content(lines, i, end)
        if i >= end:
            break
        line = lines[i]
        ind = _indent(line)
        if ind < indent:
            break
        if ind > indent:
            i += 1
            continue
        s = line.strip()
        if s.startswith("-"):
            break
        if ":" not in s:
            i += 1
            continue
        key, _, rest = s.partition(":")
        key = key.strip()
        rest = _strip_comment(rest).strip()
        i += 1
        if rest in ("|", ">", "|-", ">-", "|+", ">+"):
            result[key], i = _read_block(lines, i, end, indent, rest.startswith(">"))
        elif rest == "":
            j = _next_content(lines, i, end)
            if j < end and _indent(lines[j]) > indent:
                result[key], i = _parse(lines, j, end, _indent(lines[j]))
            else:
                result[key] = None
        else:
            result[key] = _scalar(rest)
    return result, i


def _is_map_item(content):
    if ":" not in content:
        return False
    head = content.split(":", 1)[0]
    return bool(head) and not head.startswith((" ", "\"", "'"))


def _parse_list(lines, i, end, indent):
    result = []
    while True:
        i = _next_content(lines, i, end)
        if i >= end:
            break
        line = lines[i]
        ind = _indent(line)
        if ind < indent:
            break
        if ind > indent:
            i += 1
            continue
        s = line.strip()
        if not s.startswith("-"):
            break
        content = s[1:].strip()
        if content == "":
            j = _next_content(lines, i + 1, end)
            if j < end and _indent(lines[j]) > indent:
                value, i = _parse(lines, j, end, _indent(lines[j]))
            else:
                value, i = None, i + 1
            result.append(value)
            continue
        if _is_map_item(content):
            key, _, rest = content.partition(":")
            key = key.strip()
            rest = _strip_comment(rest).strip()
            item = {}
            i += 1
            if rest in ("|", ">", "|-", ">-", "|+", ">+"):
                item[key], i = _read_block(lines, i, end, indent, rest.startswith(">"))
            elif rest == "":
                j = _next_content(lines, i, end)
                if j < end and _indent(lines[j]) > indent:
                    item[key], i = _parse(lines, j, end, _indent(lines[j]))
                else:
                    item[key] = None
            else:
                item[key] = _scalar(rest)
            j = _next_content(lines, i, end)
            if j < end and _indent(lines[j]) > indent and not lines[j].strip().startswith("-"):
                more, i = _parse_map(lines, j, end, _indent(lines[j]))
                item.update(more)
            result.append(item)
            continue
        result.append(_scalar(content))
        i += 1
    return result, i
