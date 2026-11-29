"""
A minimal Excel (.xlsx) writer for the admin reports: one sheet, a bold
header row frozen at the top, numbers as numbers and everything else as
text. Enough for Excel, Google Sheets and LibreOffice, without adding a
dependency to the backend.
"""

import io
import math
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from typing import Iterable, Sequence
from xml.sax.saxutils import escape

# Characters XML 1.0 forbids; a stray one would make Excel refuse the file
_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")

# Excel's limit for one cell
_MAX_CELL = 32767

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

_WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

# Style 0 is normal, style 1 is the bold header
_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _column(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    letters = ""
    index += 1

    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters

    return letters


def _text(value) -> str:
    if isinstance(value, datetime):
        value = value.strftime("%Y-%m-%d %H:%M:%S")
    elif isinstance(value, date):
        value = value.isoformat()

    return _ILLEGAL.sub("", str(value))[:_MAX_CELL]


def _cell(reference: str, value, style: int = 0) -> str:
    style_attr = f' s="{style}"' if style else ""

    if value is None or value == "":
        return ""

    if isinstance(value, bool):
        value = "Yes" if value else "No"
    elif isinstance(value, (int, float, Decimal)) and math.isfinite(float(value)):
        return f'<c r="{reference}"{style_attr}><v>{value}</v></c>'

    text = _text(value)
    space = ' xml:space="preserve"' if text != text.strip() else ""

    return f'<c r="{reference}"{style_attr} t="inlineStr"><is><t{space}>{escape(text)}</t></is></c>'


def _sheet_name(name: str) -> str:
    # Excel's rules: 31 characters, none of []:*?/\
    cleaned = re.sub(r"[\[\]:*?/\\]", " ", name).strip() or "Report"
    return cleaned[:31]


def build_xlsx(headers: Sequence[str], rows: Iterable[Sequence], sheet_name: str = "Report") -> bytes:
    lines = []

    header_cells = "".join(
        _cell(f"{_column(index)}1", header, style=1) for index, header in enumerate(headers)
    )
    lines.append(f'<row r="1">{header_cells}</row>')

    row_number = 1

    for row in rows:
        row_number += 1
        cells = "".join(
            _cell(f"{_column(index)}{row_number}", value) for index, value in enumerate(row)
        )
        lines.append(f'<row r="{row_number}">{cells}</row>')

    # Element order matters to Excel: sheetViews, cols, then sheetData
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
    ]

    if headers:
        parts.append(
            '<sheetViews><sheetView workbookViewId="0">'
            '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            '</sheetView></sheetViews>'
        )
        parts.append("<cols>" + "".join(
            f'<col min="{index + 1}" max="{index + 1}" '
            f'width="{min(max(len(str(header)) + 4, 12), 48)}" customWidth="1"/>'
            for index, header in enumerate(headers)
        ) + "</cols>")

    parts.append(f'<sheetData>{"".join(lines)}</sheetData></worksheet>')
    sheet = "".join(parts)

    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(_sheet_name(sheet_name))}" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )

    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _ROOT_RELS)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS)
        archive.writestr("xl/styles.xml", _STYLES)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)

    return buffer.getvalue()
