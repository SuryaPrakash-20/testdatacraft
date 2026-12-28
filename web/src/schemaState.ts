import type { Column, ColumnType, FieldError, Meta, Mode, Relationship, RelationshipFix, Schema, Settings, Table } from "./types";

// Pure helpers: every edit returns a new schema, so the screen can always be derived from it.

export const totalRows = (s: Schema): number => s.tables.reduce((n, t) => n + t.rows, 0);

export function setTableRows(s: Schema, table: string, rows: number): Schema {
  const safe = Number.isFinite(rows) ? Math.max(1, Math.floor(rows)) : 1;
  return { ...s, tables: s.tables.map((t) => (t.name === table ? { ...t, rows: safe } : t)) };
}

export function updateColumn(s: Schema, table: string, index: number, patch: Partial<Column>): Schema {
  const old = s.tables.find((t) => t.name === table)?.columns[index];
  const renamed = old && patch.name !== undefined && patch.name !== old.name;
  const tables = s.tables.map((t) =>
    t.name !== table ? t : { ...t, columns: t.columns.map((c, i) => (i === index ? { ...c, ...patch } : c)) },
  );
  // keep relationships pointing at the renamed column
  const relationships = !renamed
    ? s.relationships
    : s.relationships.map((r) => ({
        ...r,
        parent_column: r.parent_table === table && r.parent_column === old.name ? patch.name! : r.parent_column,
        child_column: r.child_table === table && r.child_column === old.name ? patch.name! : r.child_column,
      }));
  return { ...s, tables, relationships };
}

function uniqueName(existing: string[], base: string): string {
  let name = base;
  for (let i = 2; existing.includes(name); i++) name = `${base}_${i}`;
  return name;
}

export function addColumn(s: Schema, table: string, type: ColumnType = "string"): Schema {
  return {
    ...s,
    tables: s.tables.map((t) =>
      t.name !== table
        ? t
        : {
            ...t,
            columns: [
              ...t.columns,
              { name: uniqueName(t.columns.map((c) => c.name), "new_column"), type, generator: null, params: {} },
            ],
          },
    ),
  };
}

export function removeColumn(s: Schema, table: string, index: number): Schema {
  return {
    ...s,
    tables: s.tables.map((t) =>
      t.name !== table ? t : { ...t, columns: t.columns.filter((_, i) => i !== index) },
    ),
  };
}

export function updateRelationship(
  s: Schema,
  index: number,
  patch: { min_children?: number; max_children?: number },
): Schema {
  return { ...s, relationships: s.relationships.map((r, i) => (i === index ? { ...r, ...patch } : r)) };
}

export const emptySchema = (): Schema => addTable({ name: "my_schema", description: "", tables: [], relationships: [] });

export function addTable(s: Schema): Schema {
  const name = uniqueName(s.tables.map((t) => t.name), "new_table");
  const key: Column = { name: `${name}_id`, type: "uuid", generator: null, params: {}, primary_key: true };
  return { ...s, tables: [...s.tables, { name, rows: 100, columns: [key] }] };
}

/** Removes the table and every relationship that mentions it. */
export function removeTable(s: Schema, name: string): Schema {
  return {
    ...s,
    tables: s.tables.filter((t) => t.name !== name),
    relationships: s.relationships.filter((r) => r.parent_table !== name && r.child_table !== name),
  };
}

export function canRenameTable(s: Schema, oldName: string, newName: string): boolean {
  const clean = newName.trim();
  return clean !== "" && (clean === oldName || !s.tables.some((t) => t.name === clean));
}

export function renameTable(s: Schema, oldName: string, newName: string): Schema {
  const clean = newName.trim();
  if (clean === oldName || !canRenameTable(s, oldName, newName)) return s;
  return {
    ...s,
    tables: s.tables.map((t) => (t.name === oldName ? { ...t, name: clean } : t)),
    relationships: s.relationships.map((r) => ({
      ...r,
      parent_table: r.parent_table === oldName ? clean : r.parent_table,
      child_table: r.child_table === oldName ? clean : r.child_table,
    })),
  };
}

/** Removing a relationship turns its child column into an ordinary column. */
export function removeRelationship(s: Schema, index: number): Schema {
  return { ...s, relationships: s.relationships.filter((_, i) => i !== index) };
}

export function addRelationship(s: Schema, rel: Relationship): Schema {
  return { ...s, relationships: [...s.relationships, { min_children: 0, max_children: 10, ...rel }] };
}

/** Columns a child can point at: primary keys and unique columns. */
export const parentKeyColumns = (t: Table | undefined): Column[] =>
  (t?.columns ?? []).filter((c) => c.primary_key || c.unique);

/** Columns of the child table that can become a foreign key to a parent column of this type. */
export function childColumnOptions(s: Schema, childTable: string, type: ColumnType): Column[] {
  const used = new Set(s.relationships.filter((r) => r.child_table === childTable).map((r) => r.child_column));
  const table = s.tables.find((t) => t.name === childTable);
  return (table?.columns ?? []).filter((c) => c.type === type && !c.primary_key && !used.has(c.name));
}

export function applyFix(s: Schema, index: number, fix: RelationshipFix): Schema {
  return updateRelationship(s, index, fix);
}

/** Apply the server's suggested fix for every relationship that has one. */
export function applyAllFixes(s: Schema, errors: FieldError[]): Schema {
  return errors.reduce(
    (acc, e) => (e.relationship != null && e.fix ? applyFix(acc, e.relationship, e.fix) : acc),
    s,
  );
}

export function parseParams(text: string): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } {
  if (!text.trim()) return { ok: true, value: {} };
  try {
    const value: unknown = JSON.parse(text);
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      return { ok: false, error: "params must be a JSON object" };
    }
    return { ok: true, value: value as Record<string, unknown> };
  } catch {
    return { ok: false, error: "not valid JSON" };
  }
}

export function settingsForProfile(meta: Meta, profile: string | null, seed = 42): Settings {
  const p = meta.profiles.find((x) => x.name === profile);
  const format = p && meta.formats.includes(p.fmt) ? p.fmt : "csv";
  return {
    profile: p ? p.name : null,
    mode: (p?.mode ?? "clean") as Mode,
    format,
    scale: p?.scale ?? 1,
    manifest: p?.manifest ?? true,
    seed,
  };
}
