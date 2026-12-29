import { useState } from "react";
import { api } from "../api";
import { emptySchema } from "../schemaState";
import type { Meta, Schema, TemplateChoice } from "../types";

type Tab = "template" | "describe" | "yaml" | "csv";

interface Props {
  meta: Meta;
  onSchema: (schema: Schema, label: string, notes?: string[]) => void;
}

export function SchemaSource({ meta, onSchema }: Props) {
  const [tab, setTab] = useState<Tab>("template");
  const [template, setTemplate] = useState(meta.templates[0]?.name ?? "");
  const [description, setDescription] = useState("");
  const [useLlm, setUseLlm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [llmTest, setLlmTest] = useState<{ ok: boolean; message: string } | null>(null);
  const [choices, setChoices] = useState<{ message: string; items: TemplateChoice[]; startEmpty: boolean } | null>(null);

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

  const tabs: [Tab, string][] = [["template", "Template"], ["describe", "Describe"], ["yaml", "YAML"], ["csv", "Sample CSVs"]];

  return (
    <section className="panel" aria-label="schema source">
      <h2>1. Schema</h2>
      <div className="tabs" role="tablist">
        {tabs.map(([id, text]) => (
          <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? "active" : ""} onClick={() => { setTab(id); setError(null); }}>
            {text}
          </button>
        ))}
      </div>

      {tab === "template" && (
        <div className="stack">
          <label>Template
            <select value={template} onChange={(e) => setTemplate(e.target.value)}>
              {meta.templates.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
            </select>
          </label>
          <p className="hint">{meta.templates.find((t) => t.name === template)?.description}</p>
          <button type="button" disabled={busy} onClick={() => run(async () => onSchema(await api.template(template), `template: ${template}`))}>
            Load template
          </button>
        </div>
      )}

      {tab === "describe" && (
        <div className="stack">
          <label>Describe the business
            <textarea rows={4} value={description} placeholder="An online clothing store in Chennai with customers, products and orders" onChange={(e) => setDescription(e.target.value)} />
          </label>
          <label className="inline">
            <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />
            Use the LLM {meta.llm.available ? `(${meta.llm.model})` : "(not configured, closest template is used)"}
          </label>
          {!meta.llm.available && meta.llm.reason && (
            <p className="hint" role="note">
              The LLM is off: {meta.llm.reason}. To turn it on: run <code>python -m pip install anthropic</code>, set
              the <code>ANTHROPIC_API_KEY</code> environment variable, then restart <code>tdc serve</code>.
            </p>
          )}
          <p className="hint">Only this description is sent to the model, never your data.</p>
          <div className="row">
            <button type="button" disabled={busy} onClick={() => run(async () => setLlmTest(await api.llmCheck()))}>
              Test LLM connection
            </button>
          </div>
          {llmTest && (
            <p role="status" className={llmTest.ok ? "hint" : "error"}>{llmTest.message}</p>
          )}
          <button type="button" disabled={busy || !description.trim()} onClick={() => run(async () => {
            setChoices(null);
            const s = await api.suggest(description, useLlm);
            if (s.schema) {
              onSchema(s.schema, s.source === "llm" ? "suggested by the LLM" : `closest template: ${s.template}`, s.notes);
              if (s.alternatives.length) setChoices({ message: "Other close templates:", items: s.alternatives, startEmpty: false });
            } else {
              setChoices({ message: s.notes[0] ?? "No template fits that description.", items: s.alternatives, startEmpty: true });
            }
          })}>
            Suggest schema
          </button>
          {choices && (
            <div className="choices" role="group" aria-label="template choices">
              <p className="hint">{choices.message}</p>
              <div className="row">
                {choices.items.map((c) => (
                  <button key={c.name} type="button" title={c.description} disabled={busy}
                    onClick={() => run(async () => onSchema(await api.template(c.name), `template: ${c.name}`))}>
                    Use {c.name}
                  </button>
                ))}
                {choices.startEmpty && (
                  <button type="button" onClick={() => onSchema(emptySchema(), "empty schema", ["Add your tables, columns and relationships below."])}>
                    Start with an empty schema
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "yaml" && (
        <div className="stack">
          <label>Schema YAML file
            <input type="file" accept=".yaml,.yml" onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void run(async () => onSchema(await api.fromYaml(await file.text()), `file: ${file.name}`));
            }} />
          </label>
        </div>
      )}

      {tab === "csv" && (
        <div className="stack">
          <label>Sample CSV files (one per table)
            <input type="file" accept=".csv" multiple onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length) void run(async () => {
                const r = await api.infer(files);
                onSchema(r.schema, "inferred from sample CSVs", ["Review the guesses before generating.", ...r.summary]);
              });
            }} />
          </label>
          <p className="hint">Files are read by your own server, nothing is uploaded elsewhere. Do not use real company data.</p>
        </div>
      )}

      {busy && <p className="hint">Working...</p>}
      {error && <p role="alert" className="error">{error}</p>}
    </section>
  );
}
