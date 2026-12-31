"""Small .xlsx policy tables, with source row addresses and repeated headers."""

from contextlib import closing
from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile


def spreadsheet(raw):
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        with ZipFile(BytesIO(raw)) as z:
            if (
                len(z.infolist()) > 1000
                or sum(p.file_size for p in z.infolist()) > 25_000_000
            ):
                raise ValueError("Excel 解压后过大")
            if any(
                b"<!DOCTYPE" in z.read(p).replace(b"\0", b"")
                for p in z.infolist()
                if p.filename.endswith((".xml", ".rels"))
            ):
                raise ValueError("不支持带 DTD 的 Excel")
        with closing(
            load_workbook(
                BytesIO(raw), read_only=True, keep_links=False, data_only=False
            )
        ) as book:
            if len(book.worksheets) > 30:
                raise ValueError("最多支持 30 张工作表")
            for page, sheet in enumerate(book.worksheets, 1):
                if sheet.sheet_state != "visible":
                    continue
                # Consume actual rows, including sparse cells, without trusting inflated worksheet dimensions.
                sheet.reset_dimensions()
                header = None
                for n, row in enumerate(sheet.iter_rows(), 1):
                    if n > 5000 or len(row) > 100:
                        raise ValueError("单表最多 5000 行、100 列")
                    if any(c.data_type in ("f", "e") for c in row):
                        raise ValueError("请先将公式或错误单元格转为核对后的值")
                    values = [
                        str(c.value).strip().replace("\n", " ")
                        if c.value is not None
                        else ""
                        for c in row
                    ]
                    if not any(values):
                        continue
                    if header is None:
                        header = values
                        if not all(header) or len(set(header)) != len(header):
                            raise ValueError("首个非空行应为不重复的完整列名")
                        continue
                    if len(values) > len(header) and any(values[len(header) :]):
                        raise ValueError("表格行存在无标题数据")
                    text = (
                        sheet.title
                        + " | "
                        + " | ".join(f"{h}={v}" for h, v in zip(header, values) if v)
                    )
                    if len(text) > 900:
                        raise ValueError("表格行超过 900 字，请按业务字段拆表")
                    yield {
                        "section": f"{sheet.title} · 第{n}行",
                        "text": text,
                        "page": page,
                        "start": 0,
                        "end": len(text),
                    }
    except (
        BadZipFile,
        KeyError,
        InvalidFileException,
        ParseError,
        IndexError,
        TypeError,
        OSError,
        RuntimeError,
    ) as exc:
        raise ValueError("Excel 内容无效，请另存标准 .xlsx 后重试") from exc
