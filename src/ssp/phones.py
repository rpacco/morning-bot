"""
Stolen phones in São Paulo, from the SSP-SP spreadsheet of police reports
("Celulares Subtraídos", one file per year, updated about once a month).

The files are large (about 100 MB, 700 MB unzipped), so they are read as a
stream and reduced to small monthly totals, the only thing the bot stores.

Counting follows the SSP's methodology sheet: a report spans several rows
(people, crimes, objects), so it is counted once per NOME_DELEGACIA + ANO_BO +
NUM_BO; and places are where the crime happened (the *_CIRC columns), because
about 60% of the reports are filed somewhere else.
"""
import html
import re
import tempfile
import zipfile
from dataclasses import dataclass
from typing import IO, Iterator, Optional

import requests

BASE_URL = (
    "https://www.ssp.sp.gov.br/assets/estatistica/transparencia/baseDados/"
    "celularesSub/CelularesSubtraidos_{year}.xlsx"
)
HEADERS = {"User-Agent": "Mozilla/5.0"}

COLUMNS = (
    "NOME_DELEGACIA", "ANO_BO", "NUM_BO", "RUBRICA", "NOME_MUNICIPIO_CIRC", "NOME_DELEGACIA_CIRC",
    "DATA_OCORRENCIA_BO", "HORA_OCORRENCIA", "MES_REGISTRO_BO",
)
CRIMES = {"Roubo (art. 157": "Roubo", "Furto (art. 155": "Furto"}
CAPITAL = "S.PAULO"

_SHEET = re.compile(r"xl/worksheets/sheet\d+\.xml$")
_CELL = re.compile(rb'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', re.S)
_VALUE = re.compile(rb"<(?:v|t)(?: [^>]*)?>(.*?)</(?:v|t)>", re.S)
_DISTRICT = re.compile(r"\s*0*(\d+)º\s*D\.?P")


@dataclass(frozen=True)
class Spreadsheet:
    year: int
    version: str  # changes whenever the SSP updates the file


def find_spreadsheet(year: int) -> Optional[Spreadsheet]:
    """The file of a year, without downloading it; None if it does not exist yet."""
    response = requests.head(BASE_URL.format(year=year), headers=HEADERS, timeout=30, allow_redirects=True)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    if "spreadsheet" not in response.headers.get("content-type", ""):
        return None  # the site answers some unknown addresses with its home page
    version = response.headers.get("last-modified") or response.headers.get("content-length")
    if not version:
        raise ValueError("SSP spreadsheet without last-modified or content-length")
    return Spreadsheet(year, version)


def download_totals(year: int) -> dict:
    """Download the file of a year and reduce it to monthly totals (see count_reports)."""
    with tempfile.TemporaryFile() as file:
        with requests.get(BASE_URL.format(year=year), headers=HEADERS, timeout=60, stream=True) as response:
            response.raise_for_status()
            for chunk in response.iter_content(1 << 20):
                file.write(chunk)
        file.seek(0)
        return count_reports(read_rows(file))


def read_rows(file: IO[bytes]) -> Iterator[dict]:
    """The rows of the data sheet as {column: text}, reading only COLUMNS."""
    with zipfile.ZipFile(file) as book:
        shared = [
            html.unescape("".join(re.findall(r"<t[^>]*>([^<]*)</t>", item)))
            for item in re.findall(r"<si>(.*?)</si>", book.read("xl/sharedStrings.xml").decode("utf-8"), re.S)
        ]
        # The other sheets hold only the methodology and the data dictionary.
        sheet = max((i for i in book.infolist() if _SHEET.match(i.filename)), key=lambda i: i.file_size)

        names: Optional[dict[bytes, str]] = None
        with book.open(sheet) as stream:
            for row in _xml_rows(stream):
                cells = {}
                for column, attributes, body in _CELL.findall(row):
                    if names is not None and column not in names:
                        continue
                    match = _VALUE.search(body) if body else None
                    if match:
                        text = match.group(1).decode("utf-8")
                        cells[column] = shared[int(text)] if b't="s"' in attributes else html.unescape(text)
                if names is None:
                    names = {column: name for column, name in cells.items() if name in COLUMNS}
                    missing = set(COLUMNS) - set(names.values())
                    if missing:
                        raise ValueError(f"SSP spreadsheet without the columns {sorted(missing)}")
                elif cells:
                    yield {names[column]: value for column, value in cells.items()}


def _xml_rows(stream: IO[bytes]) -> Iterator[bytes]:
    pending = b""
    while chunk := stream.read(1 << 22):
        *rows, pending = (pending + chunk).split(b"</row>")
        yield from rows


def count_reports(rows: Iterator[dict]) -> dict:
    """
    Totals by month of registration ("1" to "12"):

        state / capital   {"Roubo": n, "Furto": n}
        districts         robberies in the capital by police district {"4": n}
        hours             robberies in the capital by weekday and hour, 168
                          numbers from Monday 0h, only for reports with an hour

    There is no such table for thefts: two thirds of them have no hour.
    """
    months: dict[str, dict] = {}
    seen = set()
    for row in rows:
        crime = CRIMES.get(row.get("RUBRICA", "")[:15])
        if crime is None:
            continue
        report = (row.get("NOME_DELEGACIA"), row.get("ANO_BO"), row.get("NUM_BO"), crime)
        if report in seen:
            continue
        seen.add(report)

        month = months.setdefault(str(int(float(row["MES_REGISTRO_BO"]))), {
            "state": {"Roubo": 0, "Furto": 0}, "capital": {"Roubo": 0, "Furto": 0}, "districts": {}, "hours": [0] * 168,
        })
        month["state"][crime] += 1
        if row.get("NOME_MUNICIPIO_CIRC") != CAPITAL:
            continue
        month["capital"][crime] += 1
        if crime != "Roubo":
            continue
        district = _DISTRICT.match(row.get("NOME_DELEGACIA_CIRC", ""))
        if district:
            month["districts"][district.group(1)] = month["districts"].get(district.group(1), 0) + 1
        slot = _week_hour(row.get("DATA_OCORRENCIA_BO"), row.get("HORA_OCORRENCIA"))
        if slot is not None:
            month["hours"][slot] += 1
    return months


def _week_hour(date: Optional[str], time: Optional[str]) -> Optional[int]:
    """0 (Monday 0h) to 167 from Excel's day number and fraction of the day."""
    try:
        day, hour = int(float(date)), int(float(time) % 1 * 24 + 1e-6)
    except (TypeError, ValueError):  # empty or "NULL"
        return None
    return (day - 2) % 7 * 24 + hour  # day 2 is Monday, 1 January 1900
