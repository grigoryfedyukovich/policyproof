"""Keep rule table coordinates intact and reject ambiguous geometry."""

from xml.etree import ElementTree

import pytest

from bench.answer_specific_cfr_table import render_table

TABLE = """<GPOTABLE COLS="2">
<TTITLE>Required formats</TTITLE>
<BOXHD><CHED H="1">Format</CHED><CHED H="1">Compression</CHED></BOXHD>
<ROW><ENT I="01">Alpha</ENT><ENT><E>None</E></ENT></ROW>
<ROW><ENT I="01">Beta</ENT><ENT>Lossless only</ENT></ROW>
</GPOTABLE>"""


def test_each_table_row_preserves_its_column_headers_and_content():
    assert render_table(ElementTree.fromstring(TABLE)) == (
        "Table title: Required formats",
        "Table row: Format: Alpha | Compression: None",
        "Table row: Format: Beta | Compression: Lossless only",
    )


@pytest.mark.parametrize(("old", "new"), [
    ('I="01"', 'COLSPAN="2"'),
    ('H="1"', 'H="2"'),
    ('<ENT>Lossless only</ENT>', ''),
    ('Lossless only', ''),
    ('<E>None</E>', '<NOTE>None</NOTE>'),
    ('Compression</CHED>', 'Format</CHED>'),
    ('Required formats</TTITLE>', '</TTITLE>'),
    ('<ROW>', '<ROW>Unbound qualification'),
    ('<BOXHD>', '<BOXHD>Unbound header'),
])
def test_unsupported_table_cannot_partially_enter_the_policy(old, new):
    assert render_table(ElementTree.fromstring(TABLE.replace(old, new))) is None
