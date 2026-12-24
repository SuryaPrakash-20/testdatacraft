import { useState } from "react";
import { api, saveBlob, type DriftOptions } from "../api";
import type { DriftBatch, Schema } from "../types";
import { NumberField } from "./NumberField";

interface Props {
  schema: Schema;
  seed: number;
  format: string;
  allOps: string[];
  disabled: boolean;
}

export function DriftPanel({ schema, seed, format, allOps, disabled }: Props) {
  const [batches, setBatches] = useState(4);
  const [perBatch, setPerBatch] = useState(2);
  const [ops, setOps] = useState<string[]>(allOps);
  const [preview, setPreview] = useState<DriftBatch[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const options: DriftOptions = { batches, ops_per_batch: perBatch, ops };

  async function run(job: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await job();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <p className="hint">Several batches of the same dataset where the schema changes from batch to batch. Keys are never touched.</p>
      <label className="inline">Batches <NumberField label="batches" value={batches} min={1} max={12} onCommit={setBatches} /></label>
      <label className="inline">Changes per batch <NumberField label="changes per batch" value={perBatch} min={0} max={6} onCommit={setPerBatch} /></label>
      <fieldset>
        <legend>Allowed changes</legend>
        {allOps.map((op) => (
          <label key={op} className="inline">
            <input type="checkbox" checked={ops.includes(op)} onChange={(e) => setOps(e.target.checked ? [...ops, op] : ops.filter((o) => o !== op))} />
            {op}
          </label>
        ))}
      </fieldset>
      <div className="row">
        <button type="button" disabled={disabled || busy || !ops.length} onClick={() => run(async () => setPreview((await api.driftPreview(schema, seed, options)).batches))}>Preview changes</button>
        <button type="button" disabled={disabled || busy || !ops.length} onClick={() => run(async () => {
          const f = await api.driftDownload(schema, seed, format, options);
          saveBlob(f.blob, f.filename);
        })}>Download drift batches (zip)</button>
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      {preview && (
        <ol className="drift">
          {preview.map((b) => (
            <li key={b.batch}>
              <strong>{b.name}</strong> {b.changes.length === 0 ? "baseline schema" : `${b.changes.length} changes`}
              <ul>{b.changes.map((c, i) => (
                <li key={i}>{String(c.op)} {String(c.table)}{c.column ? `.${String(c.column)}` : ""}{c.new_name ? ` → ${String(c.new_name)}` : ""}{c.from_type ? ` (${String(c.from_type)} → ${String(c.to_type)})` : ""}</li>
              ))}</ul>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
