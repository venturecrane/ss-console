"""records_contract.safe_xml: an Office part read with a parser that expands and fetches nothing."""

from __future__ import annotations

import pytest

from records_contract import safe_xml


def test_a_word_part_parses_with_namespaced_tags_and_attributes():
    root = safe_xml.parse(b'<w:p xmlns:w="urn:w"><w:r><w:t>One</w:t></w:r><w:pStyle w:val="Body"/></w:p>')
    assert root.tag == "{urn:w}p"
    els = list(root.iter())
    assert [e.tag.rsplit("}", 1)[-1] for e in els] == ["p", "r", "t", "pStyle"]
    assert els[2].text == "One" and els[3].attrib == {"{urn:w}val": "Body"}


@pytest.mark.parametrize(
    "xml",
    [
        b'<!DOCTYPE d [<!ENTITY e "x">]><d>&e;</d>',
        b'<!DOCTYPE d [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><d>&b;</d>',
        b'<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]><d>&x;</d>',
        b'<!DOCTYPE d SYSTEM "http://example.invalid/d.dtd"><d/>',
    ],
)
def test_a_declaration_or_external_entity_is_refused_never_expanded(xml):
    with pytest.raises(safe_xml.Declares):
        safe_xml.parse(xml)


def test_xml_that_does_not_parse_is_refused_as_such():
    with pytest.raises(safe_xml.Refused) as refused:
        safe_xml.parse(b"<d><e></d>")
    assert not isinstance(refused.value, safe_xml.Declares)
