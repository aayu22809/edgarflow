"""Fetch Form 4 ownership.xml via SEC filing index pages (no filing.obj())."""

from __future__ import annotations

from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

SEC_BASE = "https://www.sec.gov"


def cik_url_fragment(cik: int) -> str:
    return str(int(cik))


def build_index_url(cik: int, accession_no: str) -> str:
    nodash = accession_no.replace("-", "")
    frag = cik_url_fragment(cik)
    return f"{SEC_BASE}/Archives/edgar/data/{frag}/{nodash}/{accession_no}-index.htm"


def pick_ownership_xml_href(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    prefer: list[str] = []
    fallback: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.endswith("ownership.xml"):
            continue
        label = a.get_text(strip=True)
        if label == "ownership.xml" and "xslF345" not in href:
            return href
        if "xslF345" not in href:
            prefer.append(href)
        else:
            fallback.append(href)
    if prefer:
        return prefer[0]
    if fallback:
        return fallback[0]
    return None


def download_ownership_xml(
    client: httpx.Client,
    *,
    sec_user_agent: str,
    cik: int,
    accession_no: str,
) -> str:
    """
    Locate ownership.xml URL from filing index.htm and download it.
    """
    idx_url = build_index_url(cik, accession_no)
    headers = {
        "User-Agent": sec_user_agent,
        "Accept-Encoding": "gzip, deflate",
    }
    resp = client.get(idx_url, headers=headers, follow_redirects=True, timeout=90.0)
    resp.raise_for_status()
    href = pick_ownership_xml_href(resp.text)
    if not href:
        raise RuntimeError("no_ownership_xml_link")
    xml_url = urljoin(SEC_BASE, href)
    xresp = client.get(xml_url, headers=headers, follow_redirects=True, timeout=120.0)
    xresp.raise_for_status()
    return xresp.text
