import fetch_fulltext


def test_the_copy_turns_escaped_characters_back_into_text():
    xml = "<article><p>p &lt; 0.05 and &gt;= 0.9 in R&amp;D by O&apos;Brien</p></article>"
    assert fetch_fulltext.strip_xml_tags(xml) == "p < 0.05 and >= 0.9 in R&D by O'Brien"
