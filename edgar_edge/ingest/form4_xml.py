"""Direct Form 4 ownership.xml parsing (no edgartools ownership objects)."""

from __future__ import annotations

import re
from dataclasses import asdict
from xml.etree import ElementTree as ET

from edgar_edge.features.trade import classify_10b5_1_text
from edgar_edge.ingest.schema import Form4Transaction


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _find_text(parent: ET.Element | None, *path_tokens: str) -> str | None:
    if parent is None:
        return None
    current: ET.Element | None = parent
    for token in path_tokens:
        if current is None:
            return None
        found: ET.Element | None = None
        for child in list(current):
            if _local_tag(child.tag) == token:
                found = child
                break
        current = found
    if current is None:
        return None
    text = (current.text or "").strip()
    return text or None


def _find_optional_float(elem: ET.Element | None, path: tuple[str, ...]) -> float | None:
    t = _find_text(elem, *path)
    if t is None:
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _parse_bool(raw: str | None) -> bool:
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "y"}


_FOOTNOTE_ID_RE = re.compile(r"id=\"([^\"]+)\"")


def _collect_footnote_map(root: ET.Element) -> dict[str, str]:
    mapping: dict[str, str] = {}
    stack = [root]
    while stack:
        el = stack.pop()
        ln = _local_tag(el.tag)
        if ln == "footnote":
            attrs = el.attrib
            fid = attrs.get("id")
            if not fid:
                m = _FOOTNOTE_ID_RE.match(ET.tostring(el, encoding="unicode").split(">", 1)[0])
                fid = m.group(1) if m else None
            if fid:
                text = "".join(el.itertext()).strip()
                mapping[str(fid)] = text
        for ch in list(el):
            stack.append(ch)
    return mapping


def _footnotes_blob(root: ET.Element) -> str:
    parts: list[str] = []
    for el in root.iter():
        if _local_tag(el.tag) != "footnotes":
            continue
        parts.extend("".join(n.itertext()).strip() for n in el.iter() if _local_tag(n.tag) == "footnote")
    if parts:
        return " ".join(p for p in parts if p)
    return " ".join(_collect_footnote_map(root).values())


def _footnote_ids_on_element(elem: ET.Element | None) -> list[str]:
    if elem is None:
        return []
    out: list[str] = []
    raw = ET.tostring(elem, encoding="unicode")
    for m in re.finditer(r"<footnoteId[^>]*\bid=\"([^\"]+)\"", raw):
        out.append(m.group(1))
    return out


def _price_from_transaction(
    tx_el: ET.Element,
    footnote_map: dict[str, str],
) -> float | None:
    amounts = None
    for ch in list(tx_el):
        if _local_tag(ch.tag) == "transactionAmounts":
            amounts = ch
            break
    if amounts is None:
        return None
    pps = None
    for ch in list(amounts):
        if _local_tag(ch.tag) == "transactionPricePerShare":
            pps = ch
            break
    if pps is None:
        return None
    direct = _find_text(pps, "value")
    if direct is not None:
        try:
            return float(direct)
        except ValueError:
            return None
    for fid in _footnote_ids_on_element(pps):
        blob = footnote_map.get(fid, "")
        m = re.search(r"([\d]+\.?[\d]*)", blob.replace(",", ""))
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                continue
    return None


def _iter_children_by_tag(parent: ET.Element, tag: str):
    for ch in list(parent):
        if _local_tag(ch.tag) == tag:
            yield ch


def extract_transactions_from_xml(
    xml_content: str,
    *,
    accession_no: str,
    filed_at: str,
) -> tuple[list[dict], str | None]:
    """
    Returns (rows as Form4Transaction dicts, skip_reason or None).

    Rows include only non-derivative transactions (matches prior market_trades scope).
    """
    try:
        parsed = ET.fromstring(xml_content)
    except ET.ParseError:
        return [], "malformed_xml"

    root = parsed
    if _local_tag(root.tag) != "ownershipDocument":
        inner = None
        for el in parsed.iter():
            if _local_tag(el.tag) == "ownershipDocument":
                inner = el
                break
        root = inner or parsed
    if _local_tag(root.tag) != "ownershipDocument":
        return [], "not_ownership_document"

    issuer_cik = _find_text(root, "issuer", "issuerCik")
    ticker = _find_text(root, "issuer", "issuerTradingSymbol")

    reporter_cik = None
    reporter_name = None
    is_director = False
    is_officer = False
    is_ten_percent_owner = False
    officer_title = None

    for ro in root.iter():
        if _local_tag(ro.tag) != "reportingOwner":
            continue
        reporter_cik = _find_text(ro, "reportingOwnerId", "rptOwnerCik")
        reporter_name = _find_text(ro, "reportingOwnerId", "rptOwnerName")
        is_director = _parse_bool(_find_text(ro, "reportingOwnerRelationship", "isDirector"))
        is_officer = _parse_bool(_find_text(ro, "reportingOwnerRelationship", "isOfficer"))
        is_ten_percent_owner = _parse_bool(_find_text(ro, "reportingOwnerRelationship", "isTenPercentOwner"))
        officer_title = _find_text(ro, "reportingOwnerRelationship", "officerTitle") or officer_title

    planned_xml = _parse_bool(_find_text(root, "aff10b5One"))
    foot_blob = _footnotes_blob(root)
    planned_flag = planned_xml or classify_10b5_1_text(foot_blob)

    fn_map = _collect_footnote_map(root)

    non_deriv_table = None
    for ch in root.iter():
        if _local_tag(ch.tag) == "nonDerivativeTable":
            non_deriv_table = ch
            break

    rows: list[dict] = []
    if non_deriv_table is None:
        return [], None

    for tx_el in _iter_children_by_tag(non_deriv_table, "nonDerivativeTransaction"):
        code = _find_text(tx_el, "transactionCoding", "transactionCode")
        tx_date = _find_text(tx_el, "transactionDate", "value")
        amounts_parent = None
        for ch in list(tx_el):
            if _local_tag(ch.tag) == "transactionAmounts":
                amounts_parent = ch
                break
        shares = None
        acquired = None
        if amounts_parent is not None:
            shares = _find_optional_float(amounts_parent, ("transactionShares", "value"))
            acquired = _find_text(amounts_parent, "transactionAcquiredDisposedCode", "value")

        price = _price_from_transaction(tx_el, fn_map)
        post_shares = _find_optional_float(
            tx_el, ("postTransactionAmounts", "sharesOwnedFollowingTransaction", "value")
        )

        rows.append(
            asdict(
                Form4Transaction(
                    accession_no=accession_no,
                    filed_at=filed_at,
                    transaction_date=tx_date or "",
                    cik_issuer=str(issuer_cik) if issuer_cik else None,
                    ticker=ticker or None,
                    cik_reporter=str(reporter_cik).lstrip("0") if reporter_cik else None,
                    reporter_name=reporter_name,
                    is_director=is_director,
                    is_officer=is_officer,
                    officer_title=officer_title,
                    is_ten_percent_owner=is_ten_percent_owner,
                    transaction_code=code,
                    shares=shares,
                    price_per_share=price,
                    transaction_value=(shares * price) if shares is not None and price is not None else None,
                    acquired_disposed=acquired,
                    post_transaction_shares=post_shares,
                    is_10b5_1=planned_flag,
                )
            )
        )

    return rows, None


def footnotes_text_safe(form4_xml_root_content: str) -> str:
    """For tests / diagnostics."""
    try:
        root = ET.fromstring(form4_xml_root_content)
    except ET.ParseError:
        return ""
    return _footnotes_blob(root)
