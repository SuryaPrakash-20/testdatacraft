import { settingsForProfile } from "../schemaState";
import type { Meta, Mode, Settings } from "../types";
import { NumberField } from "./NumberField";

interface Props {
  meta: Meta;
  settings: Settings;
  onChange: (s: Settings) => void;
  scaledRows: number;
}

export function SettingsPanel({ meta, settings, onChange, scaledRows }: Props) {
  const profile = meta.profiles.find((p) => p.name === settings.profile);
  const tooBig = scaledRows > meta.limits.max_total_rows;
  return (
    <section className="panel" aria-label="settings">
      <h2>2. Purpose and quality</h2>
      <div className="stack">
        <label>Purpose profile
          <select value={settings.profile ?? ""} onChange={(e) => onChange(settingsForProfile(meta, e.target.value || null, settings.seed))}>
            <option value="">(none)</option>
            {meta.profiles.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
          </select>
        </label>
        {profile && <p className="hint">{profile.description}</p>}
        <label>Quality mode
          <select value={settings.mode} onChange={(e) => onChange({ ...settings, mode: e.target.value as Mode })}>
            {meta.quality_modes.map((m) => <option key={m}>{m}</option>)}
          </select>
        </label>
        <label>Row scale (x)
          <NumberField label="row scale" value={settings.scale} min={0.1} max={100} step={0.5} onCommit={(n) => onChange({ ...settings, scale: n })} />
        </label>
        <label>File format
          <select value={settings.format} onChange={(e) => onChange({ ...settings, format: e.target.value })}>
            {meta.formats.map((f) => <option key={f}>{f}</option>)}
          </select>
        </label>
        <label className="inline">
          <input type="checkbox" checked={settings.manifest} onChange={(e) => onChange({ ...settings, manifest: e.target.checked })} />
          Write manifest.json
        </label>
        <label>Seed
          <NumberField label="seed" value={settings.seed} onCommit={(n) => onChange({ ...settings, seed: Math.floor(n) })} />
        </label>
        <p className={tooBig ? "error" : "hint"}>
          {scaledRows.toLocaleString("en-US")} rows in total{tooBig ? `, more than the ${meta.limits.max_total_rows.toLocaleString("en-US")} the web app allows (use the tdc command)` : ""}
        </p>
      </div>
    </section>
  );
}
