"""Fetch Form 4 ownership.xml via SEC filing index pages (no filing.obj())."""

from __future__ import annotations

import re
import threading
import time
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from httpx import HTTPStatusError

SEC_BASE = "https://www.sec.gov"

_ALT_DOC_XML = re.compile(r"(?:-|_)doc\d*\.xml$", re.I)

_SEC_PACE_LOCK = threading.Lock()
_SEC_NEXT_DEADLINE_MONO = time.monotonic()


def cik_url_fragment(cik: int) -> str:
    return str(int(cik))


def build_index_url(cik: int, accession_no: str) -> str:
    nodash = accession_no.replace("-", "")
    frag = cik_url_fragment(cik)
    return f"{SEC_BASE}/Archives/edgar/data/{frag}/{nodash}/{accession_no}-index.htm"


def _pace_before_sec_request(*, gap_seconds: float = 0.12) -> None:
    """Space out SEC Archive HTTP requests (~8–10 r/s globally across threads)."""
    global _SEC_NEXT_DEADLINE_MONO
    with _SEC_PACE_LOCK:
        now = time.monotonic()
        if now < _SEC_NEXT_DEADLINE_MONO:
            time.sleep(_SEC_NEXT_DEADLINE_MONO - now)
        _SEC_NEXT_DEADLINE_MONO = time.monotonic() + gap_seconds


def _sec_get(
    client: httpx.Client,
    url: str,
    headers: dict[str, str],
    *,
    timeout: float,
    max_429_retries: int = 10,
) -> httpx.Response:
    """GET with pacing; on HTTP 429, honor Retry-After or exponential backoff."""
    last_resp: httpx.Response | None = None
    for attempt in range(max_429_retries):
        _pace_before_sec_request()
        last_resp = client.get(url, headers=headers, follow_redirects=True, timeout=timeout)
        if last_resp.status_code == 429:
            ra = last_resp.headers.get("Retry-After")
            wait: float
            if ra is not None:
                try:
                    wait = float(ra.strip())
                except ValueError:
                    wait = min(120.0, 1.0 * (2**min(attempt, 8)))
            else:
                wait = min(120.0, 1.0 * (2**min(attempt, 8)))
            time.sleep(max(1.0, wait))
            continue
        last_resp.raise_for_status()
        return last_resp
    assert last_resp is not None
    raise HTTPStatusError(
        "SEC rate-limit (429): retries exhausted — lower --workers",
        request=last_resp.request,
        response=last_resp,
    )


def pick_ownership_xml_href(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    ranked: list[tuple[int, int, str]] = []

    def push(score: int, href: str) -> None:
        ranked.append((score, len(href), href))

    for a in soup.find_all("a", href=True):
        href_raw = str(a["href"]).strip()
        if not href_raw:
            continue
        path = href_raw.split("#", 1)[0].split("?", 1)[0]
        hl = path.lower()

        if not hl.endswith(".xml"):
            continue
        if hl.endswith(".xsl") or "/xslform" in hl or "stylesheet" in hl:
            continue

        label = (a.get_text(strip=True) or "").lower()
        uses_xslt = "xslf345" in hl
        is_ownership_suffix = hl.endswith("ownership.xml")

        if is_ownership_suffix:
            if not uses_xslt:
                push(0 if label == "ownership.xml" else 1, href_raw)
            else:
                push(10, href_raw)
        elif hl.endswith("doc4.xml"):
            push(20, href_raw)
        elif _ALT_DOC_XML.search(hl):
            push(30, href_raw)

    if not ranked:
        return None
    ranked.sort()
    return ranked[0][2]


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
    resp = _sec_get(client, idx_url, headers, timeout=90.0)
    href = pick_ownership_xml_href(resp.text)
    if not href:
        raise RuntimeError("no_ownership_xml_link")
    xml_url = urljoin(SEC_BASE, href)
    xresp = _sec_get(client, xml_url, headers, timeout=120.0)
    return xresp.text
