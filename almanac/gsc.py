"""Parse the European GNSS Service Centre constellation status page (no network here)."""

import re
from html.parser import HTMLParser
from urllib.parse import urljoin

from evidence import news
from almanac import settings

_BASE = "https://www.gsc-europa.eu/"
_NAME = re.compile(r"^GSAT\d{4}$")
_SV = re.compile(r"^E\d{2}$")
_NAGU = re.compile(r"^\d{7}$")


def _header_label(parts):
    """Column title with footnote digits stripped from the cell text."""
    return re.sub(r"\s*\d+\s*$", "", _cell_text(parts)).strip()


def _cell_text(parts):
    return " ".join(piece.strip() for piece in parts if piece.strip())


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self._table = self._row = self._cell = None
        self._capture = self._href = False
        self._text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = {"text": [], "href": None}
            self._capture = True
        elif tag == "a" and self._cell is not None and "href" in attrs:
            self._href = attrs["href"]

    def handle_endtag(self, tag):
        if tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            self._table.append(self._row)
            self._row = None
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(self._cell)
            self._cell = None
            self._capture = False
            self._href = None
        elif tag == "a":
            self._href = None

    def handle_data(self, data):
        if self._capture and self._cell is not None:
            self._cell["text"].append(data)
            if self._href and self._cell["href"] is None:
                self._cell["href"] = self._href


def _rows(page_bytes):
    parser = _Table()
    parser.feed(page_bytes.decode(errors="replace"))
    for table in parser.tables:
        if not table:
            continue
        header = [_header_label(cell["text"]) for cell in table[0]]
        if header == list(settings.GSC_COLUMNS):
            body = []
            for row in table[1:]:
                if len(row) != 7:
                    raise ValueError("row without 7 cells")
                body.append([{"text": _cell_text(cell["text"]), "href": cell["href"]} for cell in row])
            if not body:
                raise ValueError("no data rows")
            return body
    raise ValueError("no matching table")


def _nagu_page(href, number):
    if href:
        return urljoin(_BASE, href)
    if number:
        return settings.GSC_NAGU_PAGE_URL.format(number=number)
    return None


def parse_table(page_bytes):
    """Rows from the GSC constellation status table."""
    seen = set()
    out = []
    for cells in _rows(page_bytes):
        name = cells[0]["text"].replace(" ", "")
        sv_id = cells[1]["text"].replace(" ", "")
        status = cells[3]["text"].strip().upper()
        nagu = cells[4]["text"].strip()
        if not _NAME.match(name):
            raise ValueError(f"invalid satellite name {name!r}")
        if not _SV.match(sv_id):
            raise ValueError(f"invalid SV ID {sv_id!r}")
        if status not in settings.GSC_STATUS_WORDS:
            raise ValueError(f"unknown status word {status!r}")
        if nagu and not _NAGU.match(nagu):
            raise ValueError(f"invalid NAGU {nagu!r}")
        if name in seen:
            raise ValueError(f"duplicate name {name}")
        seen.add(name)
        out.append({
            "name": name, "sv_id": sv_id, "status": status,
            "value": settings.GSC_STATUS_WORDS[status], "nagu": nagu,
            "nagu_type": cells[5]["text"].strip(), "nagu_subject": cells[6]["text"].strip(),
            "nagu_page": _nagu_page(cells[4]["href"], nagu),
        })
    return out


def notice_start(text_bytes, number, name):
    """UTC start time of a NAGU text file for the named satellite, or None when the notice does not date it (it names
    no satellite, or not this one, or gives no start time as YYYY-MM-DD HH:MM): the table's status still stands, dated
    from the time it was read. A file that is not that NAGU is refused."""
    text = text_bytes.decode(errors="replace")
    got = re.search(r"NAGU NUMBER:\s*(\d{7})\b", text.upper())
    if not got or got.group(1) != str(number):
        raise ValueError(f"the file read for NAGU {number} is not that notice")
    fields = news.notice_fields(text)
    start = (fields or {}).get("start", "")
    if fields is None or name not in fields["satellites"] or not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", start):
        return None
    day, clock = start.split()
    return f"{day}T{clock}:00Z"
