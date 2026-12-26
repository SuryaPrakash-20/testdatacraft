import { useEffect, useState } from "react";
import { api, saveBlob } from "./api";
import { DriftPanel } from "./components/DriftPanel";
import { DataView, ManifestView } from "./components/Results";
import { SchemaEditor } from "./components/SchemaEditor";
import { SchemaSource } from "./components/SchemaSource";
import { SettingsPanel } from "./components/SettingsPanel";
import { YamlPanel } from "./components/YamlPanel";
import { settingsForProfile, totalRows } from "./schemaState";
import type { GenerateResult, Meta, Schema, Settings, Validation } from "./types";

type ResultTab = "data" | "manifest" | "drift" | "yaml";

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [schema, setSchema] = useState<Schema | null>(null);
  const [origin, setOrigin] = useState("");
  const [notes, setNotes] = useState<string[]>([]);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [validation, setValidation] = useState<Validation | null>(null);
  const [result, setResult] = useState<{ data: GenerateResult; key: string } | null>(null);
  const [tab, setTab] = useState<ResultTab>("data");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.meta().then(
      (m) => { setMeta(m); setSettings(settingsForProfile(m, null)); },
      (e: Error) => setLoadError(e.message),
    );
  }, []);

  // Check the schema on the server shortly after every edit.
  useEffect(() => {
    if (!schema) return;
    let current = true;
    const timer = setTimeout(() => {
      api.check(schema).then(
        (v) => current && setValidation(v),
        (e: Error) => current && setValidation({ valid: false, total_rows: 0, errors: [{ table: null, column: null, field: null, message: e.message }] }),
      );
    }, 350);
    return () => { current = false; clearTimeout(timer); };
  }, [schema]);

  if (loadError) {
    return <main className="boot"><h1>TestDataCraft</h1><p role="alert" className="error">Could not reach the API: {loadError}. Start it with <code>tdc serve</code>.</p></main>;
  }
  if (!meta || !settings) return <main className="boot"><h1>TestDataCraft</h1><p>Loading...</p></main>;

  const errors = validation?.errors ?? [];
  const scaledRows = schema ? Math.round(totalRows(schema) * settings.scale) : 0;
  const tooBig = scaledRows > meta.limits.max_total_rows;
  const ready = !!schema && !!validation?.valid && !tooBig && !busy;
  const key = JSON.stringify([schema, settings]);
  const stale = !!result && result.key !== key;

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

  function loadSchema(next: Schema, label: string, extra: string[] = []) {
    setSchema(next);
    setOrigin(label);
    setNotes(extra);
    setResult(null);
    setValidation(null);
    setError(null);
  }

  return (
    <div className="app">
      <header className="top">
        <h1>TestDataCraft</h1>
        <span className="hint">purpose-driven test data for ETL and pipeline testing · v{meta.version}</span>
      </header>
      <div className="layout">
        <aside>
          <SchemaSource meta={meta} onSchema={loadSchema} />
          <SettingsPanel meta={meta} settings={settings} onChange={setSettings} scaledRows={scaledRows} />
          <section className="panel">
            <h2>3. Generate</h2>
            <div className="stack">
              <button type="button" className="primary" disabled={!ready} onClick={() => schema && run(async () => {
                setResult({ data: await api.generate(schema, settings), key });
                setTab("data");
              })}>
                Generate data
              </button>
              <button type="button" disabled={!ready} onClick={() => schema && run(async () => {
                const f = await api.download(schema, settings);
                saveBlob(f.blob, f.filename);
              })}>
                Download all files (zip)
              </button>
              {error && <p role="alert" className="error">{error}</p>}
            </div>
          </section>
        </aside>

        <main>
          {!schema ? (
            <p className="empty">Pick a template, describe your business, or upload a schema or sample CSVs to start.</p>
          ) : (
            <>
              <div className="origin">
                <h2>Schema: {schema.name}</h2>
                <span className="badge">{origin}</span>
                <span className="hint"> {validation ? (validation.valid ? "valid" : "needs fixes") : "checking..."}</span>
              </div>
              {notes.length > 0 && <ul className="notes">{notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
              {errors.filter((e) => !e.table && e.relationship == null).map((e, i) => <p key={i} role="alert" className="error">{e.message}</p>)}
              <SchemaEditor schema={schema} onChange={setSchema} errors={errors} meta={meta} />

              <div className="tabs results-tabs" role="tablist">
                {(["data", "manifest", "drift", "yaml"] as ResultTab[]).map((t) => (
                  <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>
                    {t === "drift" ? "schema drift" : t}
                  </button>
                ))}
              </div>
              <section className="panel results">
                {tab === "data" && (result
                  ? <>{stale && <p className="notice">Schema or settings changed since this run. Click Generate data again.</p>}<DataView result={result.data} /></>
                  : <p className="hint">Click Generate data.</p>)}
                {tab === "manifest" && (result ? <ManifestView result={result.data} /> : <p className="hint">Generate data first.</p>)}
                {tab === "drift" && <DriftPanel schema={schema} seed={settings.seed} format={settings.format} allOps={meta.drift_ops} disabled={!ready} />}
                {tab === "yaml" && <YamlPanel schema={schema} />}
              </section>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
