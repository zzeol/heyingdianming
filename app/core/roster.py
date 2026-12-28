"""名单导入：XLSX / CSV / 纯文本粘贴，一行一姓名。

规则（对应已落定决策）：
- 姓名原样显示，不做昵称/职务映射
- 同名用编号区分，如「张伟(2)」
- 不接通讯录、微信、组织架构
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Person:
    id: str
    name: str
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Person":
        return cls(data["id"], data["name"], data.get("note", ""))


def _read_xlsx(path: Path) -> list[str]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook.worksheets[0]
    names = []
    for row in sheet.iter_rows(values_only=True):
        first = next((cell for cell in row if cell is not None and str(cell).strip()), None)
        names.append("" if first is None else str(first))
    workbook.close()
    return names


def _read_csv(path: Path) -> list[str]:
    names = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.reader(handle):
            names.append(row[0] if row else "")
    return names


def _unique_name(name: str, used: set[str]) -> str:
    if name not in used:
        used.add(name)
        return name
    index = 2
    while f"{name}({index})" in used:
        index += 1
    result = f"{name}({index})"
    used.add(result)
    return result


def _normalize(names: list[str]) -> list[Person]:
    used: set[str] = set()
    people: list[Person] = []
    for raw in names:
        name = " ".join(str(raw).strip().split())
        if not name:
            continue
        name = _unique_name(name, used)
        people.append(Person(id=f"n{len(people) + 1}", name=name))
    return people


def parse_roster(source: str | Path) -> list[Person]:
    """解析名单。source 可以是 .xlsx/.csv/.txt 文件路径，或直接粘贴的纯文本。"""
    path = Path(source)
    if path.is_file():
        suffix = path.suffix.lower()
        if suffix == ".xlsx":
            names = _read_xlsx(path)
        elif suffix == ".csv":
            names = _read_csv(path)
        else:
            names = path.read_text(encoding="utf-8-sig").splitlines()
    else:
        names = str(source).splitlines()
    return _normalize(names)
