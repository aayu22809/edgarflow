from edgar_edge.ingest.form4_xml import footnotes_text_safe


def test_footnotes_safe_covers_xml_content():
    xml = """<?xml version="1.0"?>
<ownershipDocument>
  <footnotes>
    <footnote id="F1">Plan note</footnote>
    <footnote id="F2">Other note</footnote>
  </footnotes>
</ownershipDocument>"""
    text = footnotes_text_safe(xml)
    assert "Plan note" in text
    assert "Other note" in text
