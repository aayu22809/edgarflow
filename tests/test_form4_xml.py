"""Form 4 ownership.xml parsing (lightweight, no edgartools)."""

from edgar_edge.ingest.form4_xml import extract_transactions_from_xml, footnotes_text_safe


MINIMAL_PURCHASE = """<?xml version="1.0"?>
<ownershipDocument>
  <issuer>
    <issuerCik>0000320193</issuerCik>
    <issuerName>Apple Inc.</issuerName>
    <issuerTradingSymbol>AAPL</issuerTradingSymbol>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerCik>0001234567</rptOwnerCik>
      <rptOwnerName>Test Insider</rptOwnerName>
    </reportingOwnerId>
    <reportingOwnerRelationship>
      <isDirector>true</isDirector>
      <isOfficer>false</isOfficer>
      <isTenPercentOwner>false</isTenPercentOwner>
      <officerTitle></officerTitle>
    </reportingOwnerRelationship>
  </reportingOwner>
  <aff10b5One>false</aff10b5One>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-01-15</value></transactionDate>
      <transactionCoding>
        <transactionFormType>4</transactionFormType>
        <transactionCode>P</transactionCode>
      </transactionCoding>
      <transactionAmounts>
        <transactionShares><value>100</value></transactionShares>
        <transactionPricePerShare><value>50.5</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts>
        <sharesOwnedFollowingTransaction><value>200</value></sharesOwnedFollowingTransaction>
      </postTransactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
"""

MULTI_TX = MINIMAL_PURCHASE.replace(
    "</nonDerivativeTransaction>",
    """</nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-01-16</value></transactionDate>
      <transactionCoding><transactionFormType>4</transactionFormType><transactionCode>S</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>10</value></transactionShares>
        <transactionPricePerShare><value>51</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts>
        <sharesOwnedFollowingTransaction><value>190</value></sharesOwnedFollowingTransaction>
      </postTransactionAmounts>
    </nonDerivativeTransaction>""",
    1,
)

FOOTNOTE_PRICE = """<?xml version="1.0"?>
<ownershipDocument>
  <issuer><issuerCik>0001111111</issuerCik><issuerTradingSymbol>FOO</issuerTradingSymbol></issuer>
  <reportingOwner>
    <reportingOwnerId><rptOwnerCik>0002222222</rptOwnerCik><rptOwnerName>Jane</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship>
      <isDirector>false</isDirector><isOfficer>true</isOfficer><isTenPercentOwner>false</isTenPercentOwner>
      <officerTitle>CFO</officerTitle>
    </reportingOwnerRelationship>
  </reportingOwner>
  <aff10b5One>false</aff10b5One>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-02-01</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>2</value></transactionShares>
        <transactionPricePerShare><footnoteId id="F1"/></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts>
        <sharesOwnedFollowingTransaction><value>2</value></sharesOwnedFollowingTransaction>
      </postTransactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
  <footnotes>
    <footnote id="F1">Acquired at $12.25 per share under 10b5-1 plan.</footnote>
  </footnotes>
</ownershipDocument>
"""

MALFORMED_FOOTNOTES = """<?xml version="1.0"?>
<ownershipDocument>
  <issuer><issuerCik>0001</issuerCik><issuerTradingSymbol>X</issuerTradingSymbol></issuer>
  <reportingOwner>
    <reportingOwnerId><rptOwnerCik>0002</rptOwnerCik><rptOwnerName>Bob</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship>
      <isDirector>0</isDirector><isOfficer>0</isOfficer><isTenPercentOwner>0</isTenPercentOwner>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable></nonDerivativeTable>
  <footnotes>
    <footnote>no id attribute should not crash collection</footnote>
  </footnotes>
</ownershipDocument>
"""


def test_parse_normal_purchase():
    rows, skip = extract_transactions_from_xml(
        MINIMAL_PURCHASE, accession_no="0001-2-3", filed_at="2024-01-20"
    )
    assert skip is None
    assert len(rows) == 1
    r = rows[0]
    assert r["transaction_code"] == "P"
    assert r["acquired_disposed"] == "A"
    assert r["shares"] == 100.0
    assert r["price_per_share"] == 50.5
    assert r["ticker"] == "AAPL"
    assert r["is_director"] is True


def test_parse_multiple_transactions():
    rows, skip = extract_transactions_from_xml(MULTI_TX, accession_no="a", filed_at="2024-01-20")
    assert skip is None
    assert len(rows) == 2
    assert rows[0]["transaction_code"] == "P"
    assert rows[1]["transaction_code"] == "S"


def test_footnote_price_and_10b5_1_text():
    rows, skip = extract_transactions_from_xml(FOOTNOTE_PRICE, accession_no="b", filed_at="2024-02-02")
    assert skip is None
    assert rows[0]["price_per_share"] == 12.25
    assert rows[0]["is_10b5_1"] is True


def test_footnotes_blob_safe_malformed_container():
    text = footnotes_text_safe(MALFORMED_FOOTNOTES)
    assert "no id" in text
    rows, skip = extract_transactions_from_xml(MALFORMED_FOOTNOTES, accession_no="c", filed_at="2024-01-01")
    assert skip is None
    assert rows == []


def test_malformed_xml_returns_reason():
    rows, skip = extract_transactions_from_xml("<bad>", accession_no="d", filed_at="2024-01-01")
    assert rows == []
    assert skip == "malformed_xml"
