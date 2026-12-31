"""Generate a new set of blank workbooks. Never write to existing sheets."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

if __package__ in (None, ""):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from annotations.schema import DEFAULT, SOURCES, dump, package


RULES = {
    "intent": ("无法判断", "验证"),
    "new": ("测试用临时问题", "其他"),
    "retrieval": (
        "D~:H~",
        'AND(D~<>"",LEN(TRIM(H~))>0,IF(D~="能",AND(E~<>"",OR(F~="",F~<>E~),OR(G~="",AND(F~<>"",G~<>F~,G~<>E~))),COUNTA(E~:G~)=0))',
    ),
    "dialogues": (
        "F~:N~",
        'AND(COUNTA(F~:M~)=8,OR(LEN(TRIM(N~))>0,AND(COUNTIF(F~:J~,"0")=0,COUNTIF(K~:M~,"是")=0,COUNTIF(F~:M~,"无法判断")=0)))',
    ),
    "agent_tasks": (
        "F~:L~",
        'AND(COUNTA(F~:K~)=6,OR(AND(K~="成功",COUNTIF(F~:J~,"未通过")=0,COUNTIF(F~:J~,"无法判断")=0,J~="通过"),AND(J~<>"不适用",LEN(TRIM(L~))>0,OR(AND(K~="失败",COUNTIF(F~:J~,"未通过")>0),AND(K~="无法判断",COUNTIF(F~:J~,"未通过")=0,COUNTIF(F~:J~,"无法判断")>0)))))',
    ),
}


def build_book(key, payload, out):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.utils import get_column_letter as col

    wb = Workbook()
    wb.remove(wb.active)
    h = payload["header"]

    def table(title, heading, tip, names, rows, widths, editable=()):
        sh = wb.create_sheet(title)
        sh.freeze_panes = "C8"
        sh.sheet_view.showGridLines = False
        sh.column_dimensions["A"].width = 3
        for n, width in enumerate(widths, 2):
            sh.column_dimensions[col(n)].width = round(width / 7) + 3
        for i, value in [(2, heading), (4, tip)]:
            sh.merge_cells(
                start_row=i, end_row=i, start_column=2, end_column=len(names) + 1
            )
            sh.cell(i, 2, value).font = Font(
                bold=i == 2, size=15 if i == 2 else 11, color="006A70"
            )
            sh.cell(i, 2).alignment = Alignment(wrap_text=True, vertical="center")
            sh.row_dimensions[i].height = 42
        for i, row in enumerate([names, *rows], h):
            height = 30
            for j in range(2, len(names) + 2):
                val = row[j - 2] if j <= len(row) + 1 else None
                cell = sh.cell(i, j, val)
                if isinstance(val, str):
                    cell.data_type = "s"
                    chars = sh.column_dimensions[col(j)].width
                    lines = sum(
                        1 + int(1.85 * len(part) / chars) for part in val.splitlines()
                    )
                    height = max(height, 18 * lines + 8)
                cell.alignment = Alignment(wrap_text=True, vertical="center")
                cell.font = Font(
                    bold=i == h or j == 2, color="FFFFFF" if i == h else "193745"
                )
                cell.fill = PatternFill(
                    "solid",
                    fgColor="196C68"
                    if i == h
                    else "FFF3CB"
                    if j in editable
                    else "F0F6F5"
                    if i % 2
                    else "FFFFFF",
                )
            sh.row_dimensions[i].height = min(height, 400)
        sh.auto_filter.ref = f"B{h}:{col(len(names) + 1)}{h + len(rows)}"
        return sh

    for kind in [key, "new"] if key == "intent" else [key]:
        desc = payload["sheets"][kind]
        names = desc["base"] + [x[0] for x in desc["inputs"]] + ["填写状态"]
        start = len(desc["base"]) + 2
        last = h + len(desc["rows"])
        ws = table(
            desc["name"],
            desc["title"],
            desc["tip"] + "　" + desc["how"],
            names,
            desc["rows"],
            desc["widths"] + [x[2] for x in desc["inputs"]] + [90],
            range(start, len(names) + 1),
        )
        for j, (_, choices, _) in enumerate(desc["inputs"], start):
            if not choices:
                continue
            data = wb["选项"] if "选项" in wb.sheetnames else wb.create_sheet("选项")
            data.sheet_state = "hidden"
            k = data.max_column + 1
            for n, choice in enumerate(choices, 1):
                data.cell(n, k, str(choice))
            ref = "'选项'!$" + col(k) + "$1:$" + col(k) + "$" + str(len(choices))
            rule = DataValidation(
                type="list", formula1=ref, allow_blank=True, showErrorMessage=True
            )
            rule.error = "请从下拉列表选择"
            ws.add_data_validation(rule)
            rule.add(f"{col(j)}{h + 1}:{col(j)}{last}")
        span, complete = RULES[kind]
        for i in range(h + 1, last + 1):
            ws.cell(
                i,
                len(names) + 1,
                (
                    "=IF(COUNTA("
                    + span
                    + ')=0,"未填",IF('
                    + complete
                    + ',"已填","待补"))'
                ).replace("~", str(i)),
            )
    title = {
        "intent": "类别说明",
        "retrieval": "判断说明",
        "dialogues": "评分说明",
        "agent_tasks": "判定说明",
    }[key]
    table(
        title,
        title,
        "每条记录按可核对的证据独立判断。",
        ["项目", "判断标准", "注意事项"],
        payload["guides"][key],
        [160, 440, 410],
    )
    if key == "retrieval":
        table(
            "制度原文",
            "制度原文",
            "仅含模拟办公制度。",
            ["制度名称", "正文"],
            payload["docs"],
            [180, 952],
        )
    wb.save(out)
    wb.close()


def export(folder):
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(
            "目标目录已有文件。为保护初标，请改用 --folder 指定一个新目录。"
        )
    payload, manifest = package()
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        target = Path(tmp) / "ready"
        target.mkdir()
        for key in SOURCES:
            build_book(key, payload, target / f"{key}.xlsx")
        (target / "manifest.json").write_text(
            dump(manifest) + chr(10), encoding="utf-8"
        )
        from annotations.validate import load

        if load(target).errors:
            raise ValueError("生成的空白模板未通过一致性校验")
        if folder.exists():
            folder.rmdir()
        target.rename(folder)
    print("标注表已生成", folder)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="生成知页空白标注表，目标目录须为空")
    p.add_argument("--folder", type=Path, default=DEFAULT)
    try:
        export(p.parse_args().folder.resolve())
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
