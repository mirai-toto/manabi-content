"""What each table and column means, read from the two places that say it:
the comments in schema/content.drift (the app's view) and the tables in
docs/02_data_model.md (where each value comes from and the rule behind it)."""

import re
from dataclasses import dataclass, field
from functools import cache

from office.state import ROOT


@dataclass
class TableDoc:
    schema: str = ""
    """The comment above `CREATE TABLE` in schema/content.drift."""
    model: str = ""
    """The paragraph under the table's heading in docs/02_data_model.md."""
    columns: dict[str, "ColumnDoc"] = field(default_factory=dict)


@dataclass
class ColumnDoc:
    schema: str = ""
    source: str = ""
    rule: str = ""


def _comment(lines: list[str]) -> str:
    return " ".join(line.strip()[2:].strip() for line in lines).strip()


def _from_schema(docs: dict[str, TableDoc]) -> None:
    pending: list[str] = []
    table: str | None = None
    for line in (ROOT / "schema" / "content.drift").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            pending.append(stripped)
            continue
        created = re.match(r"CREATE TABLE (\w+)", stripped)
        if created:
            table = created.group(1)
            docs.setdefault(table, TableDoc()).schema = _comment(pending)
        elif table and stripped.startswith(")"):
            table = None
        elif table and pending:
            column = re.match(r'"?(\w+)"?\s', stripped)
            if column:
                docs[table].columns.setdefault(column.group(1), ColumnDoc()).schema = _comment(pending)
        pending = []


def _from_model(docs: dict[str, TableDoc]) -> None:
    table: str | None = None
    paragraph: list[str] = []
    header: list[str] = []
    for line in (ROOT / "docs" / "02_data_model.md").read_text(encoding="utf-8").splitlines():
        heading = re.match(r"^### `(\w+)`", line)
        if heading:
            table = heading.group(1)
            docs.setdefault(table, TableDoc())
            paragraph, header = [], []
            continue
        if line.startswith("#"):
            table = None
            continue
        if table is None:
            continue
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if not header:
                header = [cell.lower() for cell in cells]
                continue
            if set(cells[0]) <= set("-: "):
                continue
            row = dict(zip(header, cells))
            for column in re.findall(r"`(\w+)`", cells[0]):
                doc = docs[table].columns.setdefault(column, ColumnDoc())
                doc.source = row.get("source", "") if row.get("source", "") != "—" else ""
                doc.rule = row.get("rule", row.get("meaning", ""))
        elif line.strip() and not header:
            paragraph.append(line.strip())
        elif not line.strip() and paragraph and not docs[table].model:
            docs[table].model = " ".join(paragraph)
            paragraph = []


@cache
def table_docs() -> dict[str, TableDoc]:
    docs: dict[str, TableDoc] = {}
    _from_schema(docs)
    _from_model(docs)
    return docs
