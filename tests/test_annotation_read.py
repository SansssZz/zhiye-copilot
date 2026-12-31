"""以独立的 XML 片段模拟 Excel 内部文件，不触碰用户的标注工作簿。"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from annotations.xlsx_read import Formula, read_rows


@pytest.fixture
def parts():
    xml = {
        "xl/workbook.xml": """<workbook xmlns="sheet" xmlns:r="rel"><sheets>
            <sheet name="标注" sheetId="1" r:id="rId9"/>
            </sheets></workbook>""",
        "xl/_rels/workbook.xml.rels": """<Relationships xmlns="pkg">
            <Relationship Id="rId9" Target="/xl/worksheets/sheet2.xml"/>
            </Relationships>""",
        "xl/worksheets/sheet2.xml": """<worksheet xmlns="sheet"><sheetData>
            <row r="5">
              <c r="A5" t="inlineStr"><is><t>提问</t></is></c>
              <c r="C5" t="s"><v>0</v></c>
              <c r="D5"><v>0</v></c><c r="E5" t="n"><v>0.1</v></c>
              <c r="F5" t="b"><v>0</v></c>
              <c r="G5" s="2"/><c r="H5" t="str"><v/></c>
              <c r="I5" t="str"><v>=2</v></c>
              <c r="AA5" t="e"><f>1/0</f><v>#DIV/0!</v></c>
              <c r="AB5"><f t="shared" si="3"/></c>
              <c r="AC5"><f>1+1</f><v>2</v></c>
            </row>
            <row r="1000"><c r="AZ1000" s="3"/></row>
            </sheetData></worksheet>""",
        "xl/sharedStrings.xml": """<sst xmlns="sheet"><si>
            <r><t>已有</t></r><r><t xml:space="preserve"> 证据</t></r>
            <rPh><t>pinyin</t></rPh></si></sst>""",
    }
    with patch("annotations.xlsx_read.ZipFile") as archive:
        book = archive.return_value.__enter__.return_value
        book.namelist.side_effect = lambda: list(xml)
        book.read.side_effect = lambda info: xml[info.filename].encode()
        book.getinfo.side_effect = lambda name: SimpleNamespace(
            filename=name, file_size=len(xml[name].encode())
        )
        yield xml


def test_sparse_types_and_formulas(parts):
    rows = read_rows(Path(__file__), "标注")
    assert rows == {
        5: {
            1: "提问",
            3: "已有 证据",
            4: 0,
            5: 0.1,
            6: False,
            9: "=2",
            27: "=1/0",
            28: "=",
            29: "=1+1",
        }
    }
    assert rows[5][6] is False
    assert type(rows[5][9]) is str
    assert all(isinstance(rows[5][i], Formula) for i in (27, 28, 29))


def test_inline_only_and_relative_target(parts):
    del parts["xl/sharedStrings.xml"]
    rels = "xl/_rels/workbook.xml.rels"
    parts[rels] = parts[rels].replace("/xl/worksheets/", "worksheets/")
    parts["xl/worksheets/sheet2.xml"] = """<worksheet><sheetData>
        <row><c t="inlineStr"><is><r><t>多</t></r><r><t>段</t></r></is></c>
        <c t="inlineStr"><is><t/></is></c></row></sheetData></worksheet>"""
    assert read_rows(__file__, "标注") == {1: {1: "多段"}}


@pytest.mark.parametrize("limits", [{"max_cols": 26}, {"max_rows": 4}])
def test_nonempty_bounds(parts, limits):
    with pytest.raises(ValueError, match="超出范围"):
        read_rows(__file__, "标注", **limits)


@pytest.mark.parametrize(
    "bad",
    [
        '<c t="s"><v>12</v></c>',
        '<c t="s"><v>-1</v></c>',
        '<c t="b"><v>2</v></c>',
        '<c t="e"><v>#REF!</v></c>',
        '<c t="n"><v>nan</v></c>',
        '<c r="A1"><v>1</v></c><c r="A1"><v>2</v></c>',
        '<c r="A2"><v>1</v></c>',
        '<c t="str"><v>' + "x" * 32768 + "</v></c>",
    ],
    ids=[
        "shared-index",
        "negative-index",
        "boolean",
        "error",
        "numeric",
        "duplicate",
        "wrong-row",
        "long-text",
    ],
)
def test_bad_cell(parts, bad):
    parts["xl/worksheets/sheet2.xml"] = (
        f"<worksheet><sheetData><row>{bad}</row></sheetData></worksheet>"
    )
    with pytest.raises(ValueError, match="单元格"):
        read_rows(__file__, "标注")


def test_missing_sheet_or_corrupt_xml(parts):
    with pytest.raises(ValueError, match="找不到"):
        read_rows(__file__, "不存在")
    parts["xl/workbook.xml"] = "<bad"
    with pytest.raises(ValueError, match="损坏"):
        read_rows(__file__, "标注")


def test_not_a_zip_or_missing():
    for path in [__file__, Path(__file__).with_suffix(".missing")]:
        with pytest.raises(ValueError, match="无法读取"):
            read_rows(path, "标注")
