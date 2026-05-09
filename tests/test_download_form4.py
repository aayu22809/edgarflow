"""Unit tests for Form 4 index scraping helpers."""

from edgar_edge.ingest.download_form4 import (
    build_index_url,
    pick_ownership_xml_href,
)


def test_build_index_url() -> None:
    u = build_index_url(1318605, "0001193125-07-068425")
    assert "/edgar/data/1318605/000119312507068425/" in u
    assert u.endswith("/0001193125-07-068425-index.htm")


def test_pick_prefers_plain_ownership_xml() -> None:
    html = """
    <html><body>
    <a href="/cgi-bin/browse-edgar/xslForm345X06/ownership.xml">xsl</a>
    <a href="ownership.xml">ownership.xml</a>
    </body></html>
    """
    href = pick_ownership_xml_href(html)
    assert href == "ownership.xml"


def test_pick_falls_back_to_xsl_when_only_option() -> None:
    html = """
    <html><body>
    <a href="/xslF345/edgar-xml/ownership.xml">ownership.xml</a>
    </body></html>
    """
    assert pick_ownership_xml_href(html) == "/xslF345/edgar-xml/ownership.xml"


def test_pick_alt_doc_suffix() -> None:
    html = """
    <html><body><table>
    <tr><td><a href="/Archives/edgar/data/123/987/edsa-doc.xml">edgar</a></td></tr>
    </table></body></html>
    """
    assert pick_ownership_xml_href(html) == "/Archives/edgar/data/123/987/edsa-doc.xml"


def test_pick_doc4_suffix() -> None:
    html = """<body><a href="./doc4.xml">doc</a></body>"""
    assert pick_ownership_xml_href(html) == "./doc4.xml"
