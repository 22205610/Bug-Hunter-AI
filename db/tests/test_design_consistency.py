"""The models match the documented design: data-model.md (ERD, dictionary, indexes) and the
API contract's enums (openapi.yaml). A change to either side fails here until both agree."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import CheckConstraint, Column, Table, UniqueConstraint
from sqlalchemy.dialects import postgresql

from bughunter_db import enums
from bughunter_db.models import Base

ARCH = Path(__file__).resolve().parents[2] / "docs" / "architecture"
DATA_MODEL = (ARCH / "data-model.md").read_text()
OPENAPI = yaml.safe_load((ARCH / "openapi.yaml").read_text())
TABLES: dict[str, Table] = dict(Base.metadata.tables)
DIALECT = postgresql.dialect()  # type: ignore[no-untyped-call]

# ERD type token -> the DDL type PostgreSQL gets.
ERD_TYPES = {
    "uuid": "UUID",
    "citext": "CITEXT",
    "text": "TEXT",
    "bytea": "BYTEA",
    "timestamptz": "TIMESTAMP WITH TIME ZONE",
    "jsonb": "JSONB",
    "int": "INTEGER",
    "bigint": "BIGINT",
    "real": "REAL",
    "char64": "CHAR(64)",
    "char40": "CHAR(40)",
    "varchar": "VARCHAR",
}


def erd() -> dict[str, dict[str, str]]:
    """{table: {column: type token}} from the Mermaid erDiagram."""
    block = re.search(r"```mermaid\s*\nerDiagram\n(.*?)```", DATA_MODEL, re.S)
    assert block, "no erDiagram in data-model.md"
    entities: dict[str, dict[str, str]] = {}
    for name, body in re.findall(r"^\s*(\w+) \{\n(.*?)^\s*\}", block[1], re.S | re.M):
        entities[name] = {m[2]: m[1] for m in re.finditer(r"^\s*(\w+) (\w+)", body, re.M)}
    return entities


def dictionary() -> dict[str, list[tuple[list[str], str, str]]]:
    """{table: [(column names, type, constraints)]} from the data-dictionary tables."""
    out: dict[str, list[tuple[list[str], str, str]]] = {}
    for name, body in re.findall(r"^### (\w+)\n(.*?)(?=^#)", DATA_MODEL, re.S | re.M):
        rows = []
        for line in body.splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 3 or cells[0] in {"Column", ""} or set(cells[0]) <= {"-"}:
                continue
            rows.append(([c.strip() for c in cells[0].split(",")], cells[1], cells[2]))
        out[name] = rows
    return out


def ddl_type(column: Column[Any]) -> str:
    return column.type.compile(dialect=DIALECT)


def test_the_documented_tables_are_the_model_tables() -> None:
    assert set(erd()) == set(TABLES)
    assert set(dictionary()) == set(TABLES)


@pytest.mark.parametrize("table", sorted(TABLES))
def test_columns_and_types_match_the_erd(table: str) -> None:
    documented = erd()[table]
    model = TABLES[table].columns
    assert set(documented) == set(model.keys())
    for col, token in documented.items():
        expected = ERD_TYPES.get(token, token)  # enum tokens are the type names themselves
        actual = ddl_type(model[col])
        if token == "varchar":  # the ERD omits the length; the dictionary test checks it
            actual = actual.split("(")[0]
        assert actual == expected, f"{table}.{col}: documented {token}, model {actual}"


@pytest.mark.parametrize("table", sorted(TABLES))
def test_dictionary_columns_exist_with_their_types_and_nullability(table: str) -> None:
    model = TABLES[table].columns
    for names, typ, constraints in dictionary()[table]:
        for name in names:
            assert name in model, f"{table}.{name} is documented but not in the model"
            col = model[name]
            if typ.startswith("enum "):
                assert ddl_type(col) == typ.removeprefix("enum ")
            elif m := re.fullmatch(r"(varchar|char)\((\d+)\)", typ):
                assert ddl_type(col) == f"{m[1].upper()}({m[2]})"
            if "PK" in constraints or "NOT NULL" in constraints:
                # "NOT NULL (description NULL)": listed columns are required except the one named
                exception = re.search(r"\((\w+) NULL\)", constraints)
                if exception and exception[1] == name:
                    assert col.nullable, f"{table}.{name} should be nullable"
                else:
                    assert not col.nullable, f"{table}.{name} should be NOT NULL"
            elif re.search(r"\bNULL\b", constraints) or constraints == "":
                assert col.nullable, f"{table}.{name} should be nullable"


def foreign_key(table: str, column: str) -> tuple[str, str | None]:
    (fk,) = TABLES[table].columns[column].foreign_keys
    return fk.column.table.name, fk.ondelete


@pytest.mark.parametrize("table", sorted(TABLES))
def test_foreign_keys_and_delete_rules_match_the_dictionary(table: str) -> None:
    for names, _typ, constraints in dictionary()[table]:
        m = re.search(r"FK → (\w+)(?: ON DELETE (CASCADE|SET NULL))?", constraints)
        for name in names:
            col = TABLES[table].columns[name]
            if not m:
                assert not col.foreign_keys, f"{table}.{name} has an undocumented FK"
                continue
            assert foreign_key(table, name) == (m[1], m[2]), f"{table}.{name}"


@pytest.mark.parametrize("table", sorted(TABLES))
def test_unique_constraints_match_the_dictionary(table: str) -> None:
    documented = {
        tuple(c.strip() for c in group.split(","))
        for _n, _t, constraints in dictionary()[table]
        for group in re.findall(r"UNIQUE \(([\w, ]+)\)", constraints)
    }
    documented |= {
        (n,)
        for names, _t, constraints in dictionary()[table]
        for n in names
        if re.search(r"\bUNIQUE\b(?! \()", constraints)
    }
    actual = {
        tuple(c.name for c in uc.columns)
        for uc in TABLES[table].constraints
        if isinstance(uc, UniqueConstraint)
    }
    assert actual == documented


def test_every_documented_index_exists() -> None:
    notes = DATA_MODEL.split("**Indexes:**", 1)[1].split("\n\n", 1)[0]
    documented = re.findall(r"`(\w+)\(([^)]+)\)`", notes)
    assert len(documented) >= 6

    def covered(table: str, cols: list[str]) -> bool:
        t = TABLES[table]
        candidates = [[str(getattr(e, "name", e)) for e in ix.expressions] for ix in t.indexes]
        candidates += [
            [c.name for c in uc.columns] for uc in t.constraints if isinstance(uc, UniqueConstraint)
        ]
        return any([c.split()[0] for c in cand] == cols for cand in candidates)

    for table, spec in documented:
        cols = [c.strip().split()[0] for c in spec.split(",")]
        assert covered(table, cols), f"index {table}({spec}) is missing"


def test_the_history_index_sorts_newest_first() -> None:
    (ix,) = [
        i for i in TABLES["test_runs"].indexes if i.name == "ix_test_runs_project_id_created_at"
    ]
    assert [str(getattr(e, "name", e)) for e in ix.expressions] == ["project_id", "created_at DESC"]


def test_check_constraints_cover_the_documented_rules() -> None:
    checks = {
        str(c.sqltext)
        for t in TABLES.values()
        for c in t.constraints
        if isinstance(c, CheckConstraint)
    }
    assert any("base_url ~ '^https?://'" in c for c in checks)
    assert any("finished_at >= started_at" in c for c in checks)
    assert any("confidence >= 0 AND confidence <= 1" in c for c in checks)
    assert any("occurrences >= 1" in c for c in checks)


@pytest.mark.parametrize(
    ("enum", "pointer"),
    [
        (enums.RunStatus, ["RunStatus"]),
        (enums.Severity, ["Severity"]),
        (enums.BugCategory, ["BugCategory"]),
        (enums.TriageStatus, ["TriageStatus"]),
        (enums.StepOutcome, ["Step", "properties", "outcome"]),
    ],
)
def test_enums_match_the_api_contract(enum: type[Any], pointer: list[str]) -> None:
    node: Any = OPENAPI["components"]["schemas"]
    for key in pointer:
        node = node[key]
    assert [m.value for m in enum] == node["enum"]


def test_finished_statuses_are_every_status_but_queued_and_running() -> None:
    assert (
        set(enums.RunStatus)
        - {
            enums.RunStatus.QUEUED,
            enums.RunStatus.RUNNING,
        }
        == enums.FINISHED_STATUSES
    )
