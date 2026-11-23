"""Render a restricted GovInfo rectangular table as labelled text."""

from __future__ import annotations

from xml.etree import ElementTree

TABLE_TITLE_PREFIX = "Table title: "
TABLE_ROW_PREFIX = "Table row: "
_INLINE = {"E", "PRTPAGE"}


def _cell(node: ElementTree.Element) -> str:
    if any(descendant.tag not in _INLINE for descendant in node.iter() if descendant is not node):
        return ""
    value = " ".join("".join(node.itertext()).split())
    return value if "|" not in value else ""


def _has_stray_text(node: ElementTree.Element) -> bool:
    return bool((node.text or "").strip() or any((child.tail or "").strip() for child in node))


def render_table(table: ElementTree.Element) -> tuple[str, ...] | None:
    """Render each row with its column names or decline the whole table.

    Supported tables have one explicit nonempty header per column and no
    merged, empty or nested cells. Each row carries its own column labels so
    a downstream citation keeps the cell-to-column relationship.
    """
    children = tuple(table)
    cols = table.get("COLS", "")
    if (
        table.tag != "GPOTABLE"
        or not cols.isascii()
        or not cols.isdigit()
        or len(cols) != 1
        or int(cols) < 2
        or len(children) < 3
        or tuple(node.tag for node in children[:2]) != ("TTITLE", "BOXHD")
        or set(table.attrib) - {"COLS", "OPTS", "CDEF"}
        or _has_stray_text(table)
    ):
        return None
    width = int(cols)
    title, head, *rows = children
    headers = tuple(_cell(node) for node in head)
    title_text = _cell(title)
    if (
        not title_text
        or title.attrib
        or head.attrib
        or _has_stray_text(head)
        or len(headers) != width
        or not all(headers)
        or len(set(headers)) != width
        or any(node.tag != "CHED" or node.attrib != {"H": "1"} for node in head)
    ):
        return None
    lines = [TABLE_TITLE_PREFIX + title_text]
    for row in rows:
        values = tuple(_cell(node) for node in row)
        if (
            row.tag != "ROW"
            or row.attrib
            or _has_stray_text(row)
            or len(values) != width
            or not all(values)
            or any(node.tag != "ENT" or set(node.attrib) - {"I"} for node in row)
        ):
            return None
        lines.append(TABLE_ROW_PREFIX + " | ".join(
            f"{header}: {value}" for header, value in zip(headers, values, strict=True)
        ))
    return tuple(lines)
