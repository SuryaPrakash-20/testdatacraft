"""Schema models. Everything is multi-table from day one: a single table is
just a schema with one table and no relationships."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ColumnType(str, Enum):
    INT = "int"
    DECIMAL = "decimal"
    STRING = "string"
    BOOL = "bool"
    DATE = "date"
    DATETIME = "datetime"
    UUID = "uuid"
    ENUM = "enum"


class ColumnSpec(BaseModel):
    name: str = Field(min_length=1)
    type: ColumnType
    generator: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    primary_key: bool = False
    unique: bool = False
    nullable: bool = False
    null_pct: float = Field(default=0.0, ge=0, le=100)
    dirty_pct: float = Field(default=0.0, ge=0, le=100)

    @model_validator(mode="after")
    def _check_nulls(self) -> ColumnSpec:
        if self.primary_key and self.nullable:
            raise ValueError(f"primary key column '{self.name}' cannot be nullable")
        if self.null_pct > 0 and not self.nullable:
            raise ValueError(f"column '{self.name}' has null_pct > 0 but nullable is false")
        return self


class TableSpec(BaseModel):
    name: str = Field(min_length=1)
    rows: int = Field(gt=0)
    columns: list[ColumnSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_columns(self) -> TableSpec:
        names = [c.name for c in self.columns]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"table '{self.name}' has duplicate columns: {sorted(dupes)}")
        return self

    def column(self, name: str) -> ColumnSpec:
        for col in self.columns:
            if col.name == name:
                return col
        raise KeyError(f"table '{self.name}' has no column '{name}'")

    def has_column(self, name: str) -> bool:
        return any(c.name == name for c in self.columns)


class Relationship(BaseModel):
    """parent.parent_column <- child.child_column (one parent, many children)."""

    parent_table: str
    parent_column: str
    child_table: str
    child_column: str
    min_children: int = Field(default=0, ge=0)
    max_children: int = Field(default=10, ge=0)

    @model_validator(mode="after")
    def _check_range(self) -> Relationship:
        if self.max_children < self.min_children:
            raise ValueError("max_children must be >= min_children")
        return self


class SchemaSpec(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    tables: list[TableSpec] = Field(min_length=1)
    relationships: list[Relationship] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_references(self) -> SchemaSpec:
        names = [t.name for t in self.tables]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"duplicate table names: {sorted(dupes)}")
        for rel in self.relationships:
            for table_name, col_name in (
                (rel.parent_table, rel.parent_column),
                (rel.child_table, rel.child_column),
            ):
                where = f"relationship {rel.parent_table} -> {rel.child_table}"
                if table_name not in names:
                    raise ValueError(f"{where} references unknown table '{table_name}'")
                if not self.table(table_name).has_column(col_name):
                    raise ValueError(
                        f"{where} references unknown column '{table_name}.{col_name}'"
                    )
            if rel.parent_table == rel.child_table:
                raise ValueError(f"self-reference on '{rel.parent_table}' is not supported yet")
        return self

    def table(self, name: str) -> TableSpec:
        for t in self.tables:
            if t.name == name:
                return t
        raise KeyError(f"unknown table '{name}'")
