"""受控 Markdown 渲染器：只支持手账用到的语法，全部转义。"""
from __future__ import annotations

import html
import re


def _safe_url(url: str) -> str:
    value = (url or "").strip()
    if not value:
        return ""
    if value.startswith(("http://", "https://")):
        return html.escape(value, quote=True)
    if re.match(r"^[A-Za-z0-9._~/%#\-]+$", value) and ".." not in value:
        return html.escape(value, quote=True)
    return ""


def _inline(text: str) -> str:
    escaped = html.escape(text, quote=False)
    placeholders: list[str] = []

    def stash(fragment: str) -> str:
        placeholders.append(fragment)
        return f"\x00{len(placeholders) - 1}\x00"

    escaped = re.sub(
        r"`([^`]+)`",
        lambda m: stash(f"<code>{m.group(1)}</code>"),
        escaped,
    )
    escaped = re.sub(
        r"!\[([^\]]*)\]\(([^)\s]+)\)",
        lambda m: stash(
            f'<img class="journal-image" src="{_safe_url(html.unescape(m.group(2))) or "#"}" '
            f'alt="{html.escape(m.group(1), quote=True)}" loading="lazy" data-img-fallback="remove">'
        ),
        escaped,
    )
    escaped = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: stash(
            f'<a href="{_safe_url(html.unescape(m.group(2))) or "#"}" target="_blank" rel="noopener">{m.group(1)}</a>'
        ),
        escaped,
    )
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", escaped)
    for index, fragment in enumerate(placeholders):
        escaped = escaped.replace(f"\x00{index}\x00", fragment)
    return escaped


def _split_cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [cell.strip().replace("\\|", "|") for cell in cells]


def _is_table_separator(line: str) -> bool:
    if "|" not in line or "-" not in line:
        return False
    stripped = line.replace("|", "").replace(":", "").replace("-", "").replace(" ", "")
    return stripped == ""


def _table(lines: list[str], start: int) -> tuple[str, int]:
    header = _split_cells(lines[start])
    index = start + 2
    rows: list[list[str]] = []
    while index < len(lines) and lines[index].strip().startswith("|"):
        rows.append(_split_cells(lines[index]))
        index += 1
    head_html = "".join(f"<th>{_inline(cell)}</th>" for cell in header)
    body_html = "".join(
        "<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return (
        '<div class="table-wrap"><table><thead><tr>'
        + head_html
        + "</tr></thead><tbody>"
        + body_html
        + "</tbody></table></div>",
        index,
    )


def render(markdown: str) -> str:
    text = (markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4 :]
    lines = text.split("\n")
    output: list[str] = []
    index = 0
    total = len(lines)

    while index < total:
        line = lines[index]
        stripped = line.strip()

        if not stripped:
            index += 1
            continue

        if stripped.startswith("```"):
            code_lines: list[str] = []
            index += 1
            while index < total and not lines[index].strip().startswith("```"):
                code_lines.append(lines[index])
                index += 1
            index += 1
            output.append(
                "<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>"
            )
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            output.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            index += 1
            continue

        if re.fullmatch(r"---+", stripped):
            output.append("<hr>")
            index += 1
            continue

        if stripped.startswith("|") and index + 1 < total and _is_table_separator(lines[index + 1]):
            table_html, index = _table(lines, index)
            output.append(table_html)
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while index < total and lines[index].strip().startswith(">"):
                content = lines[index].strip()
                content = content[1:]
                if content.startswith(" "):
                    content = content[1:]
                quote_lines.append(content)
                index += 1
            quote_html = "<br>".join(_inline(item) for item in quote_lines)
            output.append(f"<blockquote><p>{quote_html}</p></blockquote>")
            continue

        unordered = re.match(r"^[-*+]\s+(.*)$", stripped)
        ordered = re.match(r"^\d+\.\s+(.*)$", stripped)
        if unordered or ordered:
            tag = "ul" if unordered else "ol"
            pattern = r"^[-*+]\s+(.*)$" if unordered else r"^\d+\.\s+(.*)$"
            items: list[str] = []
            while index < total:
                match = re.match(pattern, lines[index].strip())
                if not match:
                    break
                items.append(f"<li>{_inline(match.group(1))}</li>")
                index += 1
            output.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
            continue

        paragraph: list[str] = []
        while index < total:
            candidate = lines[index].strip()
            if not candidate:
                break
            if (
                candidate.startswith(("#", ">", "```", "|"))
                or re.fullmatch(r"---+", candidate)
                or re.match(r"^[-*+]\s+", candidate)
                or re.match(r"^\d+\.\s+", candidate)
            ):
                break
            paragraph.append(candidate)
            index += 1
        if paragraph:
            output.append("<p>" + "<br>".join(_inline(item) for item in paragraph) + "</p>")
        else:
            # 兜底：孤立的表格符号等无法归类的行，避免原地打转
            output.append("<p>" + _inline(stripped) + "</p>")
            index += 1

    return "\n".join(output)
