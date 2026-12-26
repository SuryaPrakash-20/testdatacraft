import { useEffect, useState } from "react";
import {
  addColumn,
  addRelationship,
  addTable,
  applyAllFixes,
  applyFix,
  canRenameTable,
  childColumnOptions,
  parentKeyColumns,
  parseParams,
  removeColumn,
  removeRelationship,
  removeTable,
  renameTable,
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

function NameField({ table, schema, onChange }: { table: Table; schema: Schema; onChange: (s: Schema) => void }) {
  const [text, setText] = useState(table.name);
  const ok = canRenameTable(schema, table.name, text);
  useEffect(() => setText((t) => (t.trim() === table.name ? t : table.name)), [table.name]);
  return (
    <input
      aria-label={`name of table ${table.name}`}
      className={ok ? "" : "bad"}
      title={ok ? "" : "a table needs a name that no other table uses"}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        if (canRenameTable(schema, table.name, e.target.value)) onChange(renameTable(schema, table.name, e.target.value));
      }}
    />
  );
}

function TableCard({ table, schema, onChange, errors, meta }: { table: Table; schema: Schema; onChange: (s: Schema) => void; errors: FieldError[]; meta: Props["meta"] }) {
  const [open, setOpen] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const mine = errors.filter((e) => e.table === table.name);
  const links = schema.relationships.filter((r) => r.parent_table === table.name || r.child_table === table.name).length;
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
        <span className="spacer" />
        {confirming ? (
          <span className="confirm">
            Delete {table.name}{links ? ` and its ${links} relationship${links > 1 ? "s" : ""}` : ""}?
            <button type="button" className="danger" aria-label={`confirm delete ${table.name}`} onClick={() => onChange(removeTable(schema, table.name))}>Yes, delete</button>
            <button type="button" onClick={() => setConfirming(false)}>Cancel</button>
          </span>
        ) : (
          <button type="button" className="icon" aria-label={`delete table ${table.name}`} onClick={() => setConfirming(true)}>Delete table</button>
        )}
      </header>
      {open && (
        <div className="card-body">
          <label className="inline">Table name <NameField table={table} schema={schema} onChange={onChange} /></label>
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

function AddRelationship({ schema, onChange }: { schema: Schema; onChange: (s: Schema) => void }) {
  const [open, setOpen] = useState(false);
  const [pt, setPt] = useState("");
  const [pc, setPc] = useState("");
  const [ct, setCt] = useState("");
  const [cc, setCc] = useState("");

  const parentTables = schema.tables.filter((t) => parentKeyColumns(t).length > 0);
  const parent = parentTables.find((t) => t.name === pt) ?? parentTables[0];
  const parentCols = parentKeyColumns(parent);
  const parentCol = parentCols.find((c) => c.name === pc) ?? parentCols[0];
  const childTables = schema.tables.filter((t) => t.name !== parent?.name);
  const child = childTables.find((t) => t.name === ct) ?? childTables[0];
  const childCols = parentCol && child ? childColumnOptions(schema, child.name, parentCol.type) : [];
  const childCol = childCols.find((c) => c.name === cc) ?? childCols[0];

  if (!open) return <button type="button" onClick={() => setOpen(true)}>Add relationship</button>;
  return (
    <div className="add-rel" role="group" aria-label="add relationship">
      <label>parent table
        <select aria-label="parent table" value={parent?.name ?? ""} onChange={(e) => { setPt(e.target.value); setPc(""); }}>
          {parentTables.map((t) => <option key={t.name}>{t.name}</option>)}
        </select>
      </label>
      <label>key column
        <select aria-label="parent column" value={parentCol?.name ?? ""} onChange={(e) => setPc(e.target.value)}>
          {parentCols.map((c) => <option key={c.name}>{c.name}</option>)}
        </select>
      </label>
      <label>child table
        <select aria-label="child table" value={child?.name ?? ""} onChange={(e) => { setCt(e.target.value); setCc(""); }}>
          {childTables.map((t) => <option key={t.name}>{t.name}</option>)}
        </select>
      </label>
      <label>child column
        <select aria-label="child column" value={childCol?.name ?? ""} onChange={(e) => setCc(e.target.value)}>
          {childCols.map((c) => <option key={c.name}>{c.name}</option>)}
        </select>
      </label>
      {!childCol && <p className="hint">The child table needs a free column of type {parentCol?.type ?? "the key's type"} (add one in its table above).</p>}
      <div className="row">
        <button type="button" disabled={!parent || !parentCol || !child || !childCol} onClick={() => {
          if (!parent || !parentCol || !child || !childCol) return;
          onChange(addRelationship(schema, { parent_table: parent.name, parent_column: parentCol.name, child_table: child.name, child_column: childCol.name }));
          setOpen(false);
        }}>Add</button>
        <button type="button" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </div>
  );
}

export function SchemaEditor({ schema, onChange, errors, meta }: Props) {
  const fixable = errors.some((e) => e.relationship != null && e.fix);
  return (
    <div>
      <datalist id="generator-options">
        {meta.generators.map((g) => <option key={g.name} value={g.name}>{g.help}</option>)}
      </datalist>
      {schema.tables.map((t, i) => (
        <TableCard key={i} table={t} schema={schema} onChange={onChange} errors={errors} meta={meta} />
      ))}
      <div className="row add-table">
        <button type="button" onClick={() => onChange(addTable(schema))}>Add table</button>
      </div>
      <section className="card" aria-label="relationships">
        <header className="card-head">
          <h3>Relationships</h3>
          <span className="counts">({schema.relationships.length})</span>
          <span className="spacer" />
          {fixable && (
            <button type="button" className="primary" onClick={() => onChange(applyAllFixes(schema, errors))}>
              Fix row limits automatically
            </button>
          )}
        </header>
        <div className="card-body">
          {schema.relationships.length === 0 && <p className="hint">No relationships. Every table is generated on its own.</p>}
          {schema.relationships.map((r, i) => {
            const mine = errors.filter((e) => e.relationship === i);
            return (
              <div key={i} className={`rel-block${mine.length ? " has-error" : ""}`}>
                <div className="rel">
                  <span>{r.parent_table}.{r.parent_column} → {r.child_table}.{r.child_column}</span>
                  <label className="inline">min children
                    <NumberField label={`${r.child_table} min children`} value={r.min_children ?? 0} onCommit={(n) => onChange(updateRelationship(schema, i, { min_children: n }))} />
                  </label>
                  <label className="inline">max children
                    <NumberField label={`${r.child_table} max children`} value={r.max_children ?? 10} onCommit={(n) => onChange(updateRelationship(schema, i, { max_children: n }))} />
                  </label>
                  <button type="button" className="icon" aria-label={`remove relationship ${r.parent_table} to ${r.child_table}`} onClick={() => onChange(removeRelationship(schema, i))}>
                    Remove relationship
                  </button>
                </div>
                {mine.map((e, j) => (
                  <p key={j} className="error">
                    {e.message}{" "}
                    {e.fix && <button type="button" aria-label={`fix relationship ${r.parent_table} to ${r.child_table}`} onClick={() => onChange(applyFix(schema, i, e.fix!))}>Fix</button>}
                  </p>
                ))}
              </div>
            );
          })}
          <p className="hint">Removing a relationship turns its child column into an ordinary column.</p>
          <AddRelationship schema={schema} onChange={onChange} />
        </div>
      </section>
    </div>
  );
}
