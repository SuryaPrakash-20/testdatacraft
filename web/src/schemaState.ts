import type { Column, ColumnType, Mode, Meta, Schema, Settings } from "./types";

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
