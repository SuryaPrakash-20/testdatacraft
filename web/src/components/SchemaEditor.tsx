import { useEffect, useState } from "react";
import {
  addColumn,
  parseParams,
  removeColumn,
  setTableRows,
  updateColumn,
  updateRelationship,
} from "../schemaState";
import type { Column, ColumnType, FieldError, Meta, Schema, Table } from "../types";
import { NumberField } from "./NumberField";

interface Props {
  schema: Schema;
  onChange: (schema: Schema) => void;
  errors: FieldError[];
  meta: Pick<Meta, "column_types" | "generators">;
}

function ParamsInput({ label, params, onChange }: { label: string; params: Column["params"]; onChange: (p: Record<string, unknown>) => void }) {
  const show = (p: Column["params"]) => (p && Object.keys(p).length ? JSON.stringify(p) : "");
  const [text, setText] = useState(show(params));
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const parsed = parseParams(text);
    if (!parsed.ok || JSON.stringify(parsed.value) !== JSON.stringify(params ?? {})) {
      setText(show(params));
      setError(null);
    }
    // only when the schema changes from outside; typing is handled below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  return (
    <input
      aria-label={label}
      className={error ? "bad" : ""}
      title={error ?? 'JSON object, e.g. {"min": 1, "max": 100}'}
      value={text}
      placeholder="{}"
      onChange={(e) => {
        setText(e.target.value);
        const parsed = parseParams(e.target.value);
        if (parsed.ok) {
          setError(null);
          onChange(parsed.value);
        } else {
          setError(parsed.error);
        }
      }}
    />
  );
}

function ColumnRow({ table, index, column, schema, onChange, errors, meta }: {
  table: Table;
  index: number;
  column: Column;
  schema: Schema;
  onChange: (s: Schema) => void;
  errors: FieldError[];
  meta: Props["meta"];
}) {
  const label = (what: string) => `${table.name} column ${index + 1} ${what}`;
  const set = (patch: Partial<Column>) => onChange(updateColumn(schema, table.name, index, patch));
  return (
    <>
      <tr className={errors.length ? "has-error" : ""}>
        <td><input aria-label={label("name")} value={column.name} onChange={(e) => set({ name: e.target.value })} /></td>
        <td>
          <select aria-label={label("type")} value={column.type} onChange={(e) => set({ type: e.target.value as ColumnType })}>
            {meta.column_types.map((t) => <option key={t}>{t}</option>)}
          </select>
        </td>
        <td>
          <input aria-label={label("generator")} list="generator-options" value={column.generator ?? ""} placeholder="default" onChange={(e) => set({ generator: e.target.value || null })} />
        </td>
        <td><ParamsInput label={label("params")} params={column.params} onChange={(p) => set({ params: p })} /></td>
        <td><input type="checkbox" aria-label={label("primary key")} checked={!!column.primary_key} onChange={(e) => set({ primary_key: e.target.checked })} /></td>
        <td><input type="checkbox" aria-label={label("unique")} checked={!!column.unique} onChange={(e) => set({ unique: e.target.checked })} /></td>
        <td><input type="checkbox" aria-label={label("nullable")} checked={!!column.nullable} onChange={(e) => set({ nullable: e.target.checked })} /></td>
        <td><NumberField label={label("null %")} value={column.null_pct ?? 0} max={100} step={0.5} onCommit={(n) => set({ null_pct: n })} /></td>
        <td><NumberField label={label("dirty %")} value={column.dirty_pct ?? 0} max={100} step={0.5} onCommit={(n) => set({ dirty_pct: n })} /></td>
        <td><button type="button" className="icon" aria-label={label("remove")} onClick={() => onChange(removeColumn(schema, table.name, index))}>Remove</button></td>
      </tr>
      {errors.map((e, i) => (
        <tr key={i} className="error-row"><td colSpan={10}>{e.field ? `${e.field}: ` : ""}{e.message}</td></tr>
      ))}
    </>
  );
}

function TableCard({ table, schema, onChange, errors, meta }: { table: Table; schema: Schema; onChange: (s: Schema) => void; errors: FieldError[]; meta: Props["meta"] }) {
  const [open, setOpen] = useState(true);
  const mine = errors.filter((e) => e.table === table.name);
  // Derived straight from the table, so it can never disagree with the editor below.
  const counts = `(${table.rows.toLocaleString("en-US")} rows, ${table.columns.length} columns)`;
  return (
    <section className="card" aria-label={`table ${table.name}`}>
      <header className="card-head">
        <button type="button" className="toggle" aria-expanded={open} aria-label={`${open ? "Collapse" : "Expand"} ${table.name}`} onClick={() => setOpen(!open)}>
          {open ? "▾" : "▸"}
        </button>
        <h3>{table.name}</h3>
        <span className="counts">{counts}</span>
        {mine.some((e) => !e.column) && <span className="badge bad">needs attention</span>}
      </header>
      {open && (
        <div className="card-body">
          <label className="inline">
            Rows <NumberField label={`${table.name} rows`} value={table.rows} min={1} onCommit={(n) => onChange(setTableRows(schema, table.name, n))} />
          </label>
          {mine.filter((e) => !e.column).map((e, i) => <p key={i} className="error">{e.message}</p>)}
          <div className="scroll">
            <table className="grid">
              <thead>
                <tr><th>name</th><th>type</th><th>generator</th><th>params (JSON)</th><th>pk</th><th>unique</th><th>nullable</th><th>null %</th><th>dirty %</th><th /></tr>
              </thead>
              <tbody>
                {table.columns.map((c, i) => (
                  <ColumnRow key={i} table={table} index={i} column={c} schema={schema} onChange={onChange} meta={meta}
                    errors={mine.filter((e) => e.column !== null && e.column === c.name)} />
                ))}
              </tbody>
            </table>
          </div>
          <button type="button" onClick={() => onChange(addColumn(schema, table.name))}>Add column</button>
        </div>
      )}
    </section>
  );
}

export function SchemaEditor({ schema, onChange, errors, meta }: Props) {
  return (
    <div>
      <datalist id="generator-options">
        {meta.generators.map((g) => <option key={g.name} value={g.name}>{g.help}</option>)}
      </datalist>
      {schema.tables.map((t) => (
        <TableCard key={t.name} table={t} schema={schema} onChange={onChange} errors={errors} meta={meta} />
      ))}
      {schema.relationships.length > 0 && (
        <section className="card" aria-label="relationships">
          <header className="card-head"><h3>Relationships</h3><span className="counts">({schema.relationships.length})</span></header>
          <div className="card-body">
            {schema.relationships.map((r, i) => (
              <div key={i} className="rel">
                <span>{r.parent_table}.{r.parent_column} → {r.child_table}.{r.child_column}</span>
                <label className="inline">min children
                  <NumberField label={`${r.child_table} min children`} value={r.min_children ?? 0} onCommit={(n) => onChange(updateRelationship(schema, i, { min_children: n }))} />
                </label>
                <label className="inline">max children
                  <NumberField label={`${r.child_table} max children`} value={r.max_children ?? 10} onCommit={(n) => onChange(updateRelationship(schema, i, { max_children: n }))} />
                </label>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
