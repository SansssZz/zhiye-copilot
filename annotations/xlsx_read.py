"""只读标注表。保留输入值的类型，绝不执行公式或将公式缓存当成标注。"""

from __future__ import annotations

import math
import posixpath
import re
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

_MAX_FILE = 24 * 1024 * 1024
_MAX_XML = 12 * 1024 * 1024
_MAX_CHARS = 32767


class Formula(str):
    """带 = 前缀的公式。共享公式从属格可能只有 =，也不能当作空白。"""


def _xml(book, part, root):
    info = book.getinfo(part)
    if info.file_size > _MAX_XML:
        raise ValueError(f"Excel 内部文件过大，请使用原始标注模板（{part}）")
    raw = book.read(info)
    if b"<!DOCTYPE" in raw.replace(b"\0", b""):
        raise ValueError("标注表不支持带 DTD 声明的 XML")
    try:
        node = ET.fromstring(raw)
    except (ValueError, ET.ParseError, LookupError) as exc:
        raise ValueError(f"Excel 内部文件损坏（{part}）") from exc
    if node.tag.rsplit("}", 1)[-1] != root:
        raise ValueError(f"Excel 内部文件格式错误（{part}）")
    return node


def _sheet_path(book, name):
    doc = _xml(book, "xl/workbook.xml", "workbook")
    sheets = [s for s in doc.findall("{*}sheets/{*}sheet") if s.get("name") == name]
    if len(sheets) != 1:
        raise ValueError(f"找不到唯一的工作表「{name}」，请检查表名")
    rel_id = next((v for k, v in sheets[0].items() if k.endswith("}id")), None)
    rels = _xml(book, "xl/_rels/workbook.xml.rels", "Relationships")
    matches = [
        r for r in rels.findall("{*}Relationship") if rel_id and r.get("Id") == rel_id
    ]
    if len(matches) != 1 or matches[0].get("TargetMode", "Internal") != "Internal":
        raise ValueError(f"工作表「{name}」的内部引用无效")
    target = matches[0].get("Target", "")
    path = posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
    if not path.startswith("xl/worksheets/") or not path.endswith(".xml"):
        raise ValueError(f"工作表「{name}」的内部路径无效")
    return path


def _text(node):
    # 只合并正文及富文本段，跳过 <rPh> 中的拼音。
    parts = node.findall("{*}t") + node.findall("{*}r/{*}t")
    text = "".join(part.text or "" for part in parts)
    if len(text) > _MAX_CHARS:
        raise ValueError("Excel 单元格内容过长，请控制在 32767 个字符内")
    return text


def _value(cell, strings):
    formula = cell.find("{*}f")
    if formula is not None:
        return Formula("=" + (formula.text or ""))
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        inline = cell.find("{*}is")
        return _text(inline) if inline is not None else ""
    raw = cell.findtext("{*}v")
    if raw is None or raw == "":
        return None
    if kind in ("str", "d"):
        return raw
    if kind == "s" and re.fullmatch("[0-9]{1,9}", raw):
        index = int(raw)
        if index < len(strings):
            return strings[index]
    if kind == "b" and raw in ("1", "0", "true", "false"):
        return raw in ("1", "true")
    if kind == "n" and len(raw) <= 128:
        number = int(raw) if re.fullmatch(r"[+-]?[0-9]+", raw) else float(raw)
        if math.isfinite(number):
            return number
    raise ValueError("无效的单元格值")


def _rows(sheet, strings, max_cols, max_rows):
    data = sheet.find("{*}sheetData")
    if data is None:
        raise ValueError("工作表缺少数据区")
    result = {}
    row_number = 0
    for row in data.findall("{*}row"):
        key = row.get("r", str(row_number + 1))
        if not re.fullmatch("[1-9][0-9]{0,6}", key) or int(key) > 1048576:
            raise ValueError("工作表行号无效")
        row_number = int(key)
        col = 0
        for cell in row.findall("{*}c"):
            ref = cell.get("r")
            if ref is None:
                col += 1
            else:
                match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", ref)
                if not match or int(match[2]) != row_number:
                    raise ValueError("工作表的单元格地址无效")
                col = 0
                for letter in match[1]:
                    col = col * 26 + ord(letter) - 64
            where = ref or f"第 {row_number} 行第 {col} 列"
            try:
                value = _value(cell, strings)
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"单元格 {where} 的值无效，请检查原表") from exc
            if value is None or value == "":
                continue
            if row_number > max_rows or col > max_cols:
                raise ValueError(
                    f"单元格 {where} 超出范围（{max_rows} 行、{max_cols} 列）"
                )
            if isinstance(value, str) and len(value) > _MAX_CHARS:
                raise ValueError(f"单元格 {where} 内容过长")
            values = result.setdefault(row_number, {})
            if col in values:
                raise ValueError(f"单元格 {where} 重复，请检查原表")
            values[col] = value
    return result


def read_rows(
    path, sheet_name, *, max_cols=40, max_rows=500
) -> dict[int, dict[int, object]]:
    """返回行列从 1 开始的稀疏字典。保留 0、False 和空格，跳过空字符串。"""
    try:
        if Path(path).stat().st_size > _MAX_FILE:
            raise ValueError("标注文件超过 24 MB，请使用原始标注模板")
        with ZipFile(path, "r") as book:
            names = book.namelist()
            if len(names) > 1024 or len(set(names)) != len(names):
                raise ValueError("Excel 内部文件过多或重名")
            sheet_path = _sheet_path(book, sheet_name)
            strings = []
            if "xl/sharedStrings.xml" in names:
                table = _xml(book, "xl/sharedStrings.xml", "sst")
                strings = [_text(item) for item in table.findall("{*}si")]
            sheet = _xml(book, sheet_path, "worksheet")
            return _rows(sheet, strings, max_cols, max_rows)
    except (
        BadZipFile,
        OSError,
        KeyError,
        RuntimeError,
        zlib.error,
        UnicodeError,
        EOFError,
    ) as exc:
        raise ValueError(
            f"无法读取标注表「{sheet_name}」，请检查文件是否为完整、未加密的 .xlsx"
        ) from exc
