export type ColumnType =
  | "int"
  | "decimal"
  | "string"
  | "bool"
  | "date"
  | "datetime"
  | "uuid"
  | "enum";

export type Mode = "clean" | "realistic" | "mixed";

export interface Column {
  name: string;
  type: ColumnType;
  generator?: string | null;
  params?: Record<string, unknown>;
  primary_key?: boolean;
  unique?: boolean;
  nullable?: boolean;
  null_pct?: number;
  dirty_pct?: number;
}

export interface Table {
  name: string;
  rows: number;
  columns: Column[];
}

export interface Relationship {
  parent_table: string;
  parent_column: string;
  child_table: string;
  child_column: string;
  min_children?: number;
  max_children?: number;
}

export interface Schema {
  name: string;
  description?: string;
  tables: Table[];
  relationships: Relationship[];
}

export interface RelationshipFix {
  min_children?: number;
  max_children?: number;
}

export interface FieldError {
  table: string | null;
  column: string | null;
  field: string | null;
  message: string;
  relationship?: number | null;
  fix?: RelationshipFix | null;
}

export interface Profile {
  name: string;
  description: string;
  mode: Mode;
  scale: number;
  fmt: string;
  manifest: boolean;
}

export interface Meta {
  version: string;
  templates: { name: string; description: string; tables: number }[];
  profiles: Profile[];
  formats: string[];
  quality_modes: Mode[];
  column_types: ColumnType[];
  generators: { name: string; help: string }[];
  drift_ops: string[];
  llm: { available: boolean; model: string; reason?: string | null };
  limits: { max_total_rows: number; max_upload_bytes: number };
}

export interface Settings {
  profile: string | null;
  mode: Mode;
  format: string;
  scale: number;
  manifest: boolean;
  seed: number;
}

export interface Validation {
  valid: boolean;
  errors: FieldError[];
  total_rows: number;
}

export type Row = Record<string, string | number | boolean | null>;

export interface GenerateResult {
  result_id: string;
  settings: { profile: string | null; mode: Mode; format: string; scale: number; manifest: boolean; seed: number };
  tables: { name: string; rows: number; columns: string[]; preview: Row[] }[];
  injected: { cell_changes: number; duplicate_rows: number };
  manifest_summary: Record<string, unknown>;
  events: { table: string; row: number; column: string; layer: string; kind: string; original: string; value: string }[];
  events_truncated: boolean;
}

export interface DriftBatch {
  batch: number;
  name: string;
  changes: Record<string, unknown>[];
  schema: Record<string, { name: string; type: string }[]>;
}

export interface TemplateChoice {
  name: string;
  description: string;
}

export interface Suggestion {
  schema: Schema | null; // null when nothing fits: pick from `alternatives` or start empty
  source: "llm" | "template" | "none";
  template: string | null;
  notes: string[];
  alternatives: TemplateChoice[];
}

export interface RowsPage {
  table: string;
  offset: number;
  limit: number;
  total: number;
  columns: string[];
  rows: Row[];
}
