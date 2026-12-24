import { useState } from "react";
import type { GenerateResult } from "../types";

export function DataView({ result }: { result: GenerateResult }) {
  const [active, setActive] = useState(result.tables[0]?.name);
  const table = result.tables.find((t) => t.name === active) ?? result.tables[0];
  return (
    <div>
      <div className="metrics">
        {result.tables.map((t) => (
          <div key={t.name} className="metric"><strong>{t.rows.toLocaleString("en-US")}</strong><span>{t.name}</span></div>
        ))}
      </div>
      {(result.injected.cell_changes > 0 || result.injected.duplicate_rows > 0) && (
        <p className="hint">Injected {result.injected.cell_changes} cell changes and {result.injected.duplicate_rows} duplicate rows (mode: {result.settings.mode}).</p>
      )}
      <div className="tabs">
        {result.tables.map((t) => (
          <button key={t.name} className={t.name === table.name ? "active" : ""} onClick={() => setActive(t.name)}>{t.name}</button>
        ))}
      </div>
      {table && (
        <div className="scroll">
          <table className="grid" aria-label={`${table.name} preview`}>
            <thead><tr>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {table.preview.map((row, i) => (
                <tr key={i}>{table.columns.map((c) => <td key={c}>{row[c] === null ? <em>null</em> : String(row[c])}</td>)}</tr>
              ))}
            </tbody>
          </table>
          <p className="hint">first {table.preview.length} of {table.rows.toLocaleString("en-US")} rows</p>
        </div>
      )}
    </div>
  );
}

export function ManifestView({ result }: { result: GenerateResult }) {
  if (!result.events.length && !result.injected.duplicate_rows) {
    return <p className="hint">Nothing was injected. Use the realistic or mixed mode (or the pipeline_testing profile) to get nulls, dirty values, outliers and duplicates with a manifest.</p>;
  }
  return (
    <div>
      <pre className="code">{JSON.stringify(result.manifest_summary, null, 2)}</pre>
      <div className="scroll">
        <table className="grid" aria-label="manifest events">
          <thead><tr><th>table</th><th>row</th><th>column</th><th>layer</th><th>kind</th><th>original</th><th>value</th></tr></thead>
          <tbody>
            {result.events.map((e, i) => (
              <tr key={i}><td>{e.table}</td><td>{e.row}</td><td>{e.column}</td><td>{e.layer}</td><td>{e.kind}</td><td>{e.original}</td><td>{e.value}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      {result.events_truncated && <p className="hint">Showing the first events only. The downloaded manifest.json has all of them.</p>}
    </div>
  );
}
