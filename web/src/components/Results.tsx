import { useEffect, useState } from "react";
import { ApiError, api } from "../api";
import type { GenerateResult, Row } from "../types";
import { NumberField } from "./NumberField";

const PAGE_SIZES = [20, 50, 100, 200];

function useRows(result: GenerateResult, tableName: string, offset: number, limit: number) {
  const table = result.tables.find((t) => t.name === tableName);
  // the first page comes with the generate response, so it needs no request
  const preview = table && offset === 0 && table.preview.length >= Math.min(limit, table.rows) ? table.preview.slice(0, limit) : null;
  const [fetched, setFetched] = useState<{ key: string; rows: Row[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = `${result.result_id}|${tableName}|${offset}|${limit}`;

  useEffect(() => {
    if (preview) return;
    let current = true;
    setError(null);
    api.rows(result.result_id, tableName, offset, limit).then(
      (page) => current && setFetched({ key, rows: page.rows }),
      (e: Error) => current && setError(e instanceof ApiError && e.status === 404 ? "These rows are no longer available. Click Generate data again." : e.message),
    );
    return () => { current = false; };
  }, [key, preview, result.result_id, tableName, offset, limit]);

  if (preview) return { rows: preview, loading: false, error: null };
  const ready = fetched?.key === key;
  return { rows: ready ? fetched.rows : (fetched?.rows ?? []), loading: !ready && !error, error };
}

export function DataView({ result }: { result: GenerateResult }) {
  const [active, setActive] = useState(result.tables[0]?.name);
  const [pageSize, setPageSize] = useState(PAGE_SIZES[0]);
  const [page, setPage] = useState(0);
  useEffect(() => { setActive(result.tables[0]?.name); setPage(0); }, [result.result_id]);

  const table = result.tables.find((t) => t.name === active) ?? result.tables[0];
  const pages = Math.max(1, Math.ceil(table.rows / pageSize));
  const current = Math.min(page, pages - 1);
  const offset = current * pageSize;
  const { rows, loading, error } = useRows(result, table.name, offset, pageSize);
  const last = Math.min(offset + pageSize, table.rows) - 1;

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
          <button key={t.name} className={t.name === table.name ? "active" : ""} onClick={() => { setActive(t.name); setPage(0); }}>{t.name}</button>
        ))}
      </div>
      <div className="scroll">
        <table className="grid" aria-label={`${table.name} preview`}>
          <thead><tr><th>row</th>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={offset + i}>
                <td className="muted">{offset + i}</td>
                {table.columns.map((c) => <td key={c}>{row[c] === null ? <em>null</em> : String(row[c])}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <div className="pager" role="group" aria-label="pagination">
        <span aria-live="polite">{loading ? "Loading..." : `Rows ${offset.toLocaleString("en-US")}–${Math.max(last, offset).toLocaleString("en-US")} of ${table.rows.toLocaleString("en-US")}`}</span>
        <span className="spacer" />
        <button type="button" aria-label="First page" disabled={current === 0} onClick={() => setPage(0)}>«</button>
        <button type="button" aria-label="Previous page" disabled={current === 0} onClick={() => setPage(current - 1)}>‹ Prev</button>
        <label className="inline">Page
          <NumberField label="page number" value={current + 1} min={1} max={pages} onCommit={(n) => setPage(Math.floor(n) - 1)} />
          of {pages.toLocaleString("en-US")}
        </label>
        <button type="button" aria-label="Next page" disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>Next ›</button>
        <button type="button" aria-label="Last page" disabled={current >= pages - 1} onClick={() => setPage(pages - 1)}>»</button>
        <label className="inline">Rows per page
          <select aria-label="rows per page" value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(0); }}>
            {PAGE_SIZES.map((n) => <option key={n}>{n}</option>)}
          </select>
        </label>
      </div>
      <p className="hint">Row numbers start at 0, the same numbering the manifest uses.</p>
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
