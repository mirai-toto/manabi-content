"""The schema as a Mermaid ER diagram, read from schema/content.drift."""

import re

from office.state import ROOT, USER_TABLES

# Joins the schema does not declare as REFERENCES, but the code relies on.
LOGICAL: list[tuple[str, str, str]] = [
    ("coverage_groups", "vocabulary_entries", "vocabulary_level + group_index"),
    ("grammar_lessons", "grammar_exercises", "path = lesson_path"),
]


def tables() -> dict[str, list[tuple[str, str, str]]]:
    """Table name to its columns: (name, type, marker), marker PK, FK or ""."""
    found: dict[str, list[tuple[str, str, str]]] = {}
    current: str | None = None
    for line in (ROOT / "schema" / "content.drift").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        created = re.match(r"CREATE TABLE (\w+)", stripped)
        if created:
            current = created.group(1)
            found[current] = []
        elif current and stripped.startswith(")"):
            current = None
        elif current:
            column = re.match(r'"?(\w+)"?\s+([A-Z]+)', stripped)
            if column and column.group(1).upper() not in ("PRIMARY", "UNIQUE", "FOREIGN"):
                marker = "PK" if "PRIMARY KEY" in stripped else "FK" if "REFERENCES" in stripped else ""
                found[current].append((column.group(1), column.group(2), marker))
            for key in re.findall(r"PRIMARY KEY \(([^)]*)\)", stripped):
                names = {k.strip() for k in key.split(",")}
                found[current] = [
                    (n, t, ("PK, FK" if m == "FK" else "PK") if n in names else m) for n, t, m in found[current]
                ]
    return found


def references() -> list[tuple[str, str, str]]:
    """(child table, parent table, column) for every REFERENCES clause."""
    found: list[tuple[str, str, str]] = []
    current: str | None = None
    for line in (ROOT / "schema" / "content.drift").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        created = re.match(r"CREATE TABLE (\w+)", stripped)
        if created:
            current = created.group(1)
        ref = re.match(r'"?(\w+)"?\s+\w+.*REFERENCES (\w+)', stripped)
        if current and ref:
            found.append((current, ref.group(2), ref.group(1)))
    return found


def mermaid(include_user: bool) -> str:
    keep = {t for t in tables() if include_user or t not in USER_TABLES}
    lines = ["erDiagram"]
    for child, parent, column in references():
        if child in keep and parent in keep:
            lines.append(f'  {parent} ||--o{{ {child} : "{column}"')
    for one, many, label in LOGICAL:
        if one in keep and many in keep:
            lines.append(f'  {one} ||..o{{ {many} : "{label}"')
    for name, columns in tables().items():
        if name not in keep:
            continue
        lines.append(f"  {name} {{")
        lines += [f"    {kind} {column} {marker}".rstrip() for column, kind, marker in columns]
        lines.append("  }")
    return "\n".join(lines)
