"""HTML helpers that do not assume a layout we have not seen.

parse_tables returns whatever tables exist, as rows of cell text. It does not
name fields, because naming them would mean guessing what the portal means.
Field-level parsing belongs here only after a captured fixture shows the layout.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

_TOKEN_IN_LINK = r"[?&]{name}=([A-Za-z0-9]+)"


def extract_token(html: str, name: str = "app_token") -> str | None:
    """Find the session token in a page.

    Looks for a hidden input first, then for the token as a link parameter.
    Returns None when neither is present. The caller decides what that means.
    """
    soup = BeautifulSoup(html, "html.parser")
    field = soup.find("input", attrs={"name": name}) or soup.find("input", attrs={"id": name})
    if field and field.get("value"):
        return str(field["value"])
    match = re.search(_TOKEN_IN_LINK.format(name=re.escape(name)), html)
    return match.group(1) if match else None


def parse_tables(html: str) -> list[list[list[str]]]:
    """Return every table as a list of rows, each row a list of cell texts."""
    soup = BeautifulSoup(html or "", "html.parser")
    tables = []
    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [
                " ".join(cell.get_text(" ", strip=True).split())
                for cell in tr.find_all(["th", "td"])
            ]
            if any(cells):
                rows.append(cells)
        if rows:
            tables.append(rows)
    return tables
