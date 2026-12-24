import type { Meta, Schema } from "./types";

export const meta: Meta = {
  version: "0.1.0",
  templates: [
    { name: "hospital", description: "Hospital with patients and appointments.", tables: 2 },
    { name: "hr", description: "HR system.", tables: 2 },
  ],
  profiles: [
    { name: "demo", description: "Clean demo data.", mode: "clean", scale: 1, fmt: "csv", manifest: false },
    { name: "pipeline_testing", description: "Mixed data with a manifest.", mode: "mixed", scale: 1, fmt: "csv", manifest: true },
    { name: "load_testing", description: "Volume.", mode: "clean", scale: 100, fmt: "parquet", manifest: false },
  ],
  formats: ["csv", "json", "jsonl"],
  quality_modes: ["clean", "realistic", "mixed"],
  column_types: ["int", "decimal", "string", "bool", "date", "datetime", "uuid", "enum"],
  generators: [
    { name: "person_name", help: "Indian full name" },
    { name: "phone_in", help: "Indian mobile number" },
  ],
  drift_ops: ["add_column", "drop_column", "rename_column", "change_type", "reorder_columns"],
  llm: { available: false, model: "claude-sonnet-5-6" },
  limits: { max_total_rows: 1_000_000, max_upload_bytes: 20_000_000 },
};

export const hospital = (): Schema => ({
  name: "hospital",
  description: "Hospital with patients and appointments.",
  tables: [
    {
      name: "patients",
      rows: 300,
      columns: [
        { name: "patient_id", type: "uuid", generator: null, params: {}, primary_key: true },
        { name: "full_name", type: "string", generator: "person_name", params: {} },
        { name: "age", type: "int", generator: null, params: { min: 1, max: 95 } },
      ],
    },
    {
      name: "appointments",
      rows: 900,
      columns: [
        { name: "appointment_id", type: "uuid", generator: null, params: {}, primary_key: true },
        { name: "patient_id", type: "uuid", generator: null, params: {} },
      ],
    },
  ],
  relationships: [
    { parent_table: "patients", parent_column: "patient_id", child_table: "appointments", child_column: "patient_id", min_children: 0, max_children: 8 },
  ],
});
