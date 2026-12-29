import type {
  DriftBatch,
  FieldError,
  GenerateResult,
  Meta,
  RowsPage,
  Schema,
  Settings,
  Suggestion,
  Validation,
} from "./types";

export class ApiError extends Error {
  status: number;
  errors: FieldError[];
  constructor(status: number, message: string, errors: FieldError[] = []) {
    super(message);
    this.status = status;
    this.errors = errors;
  }
}

async function fail(res: Response): Promise<never> {
  let message = `request failed (${res.status})`;
  let errors: FieldError[] = [];
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") message = detail;
    else if (Array.isArray(detail)) message = detail.map((d: { msg?: string }) => d.msg).join("; ");
    else if (detail?.errors) {
      errors = detail.errors as FieldError[];
      message = errors.map((e) => [e.table, e.column, e.message].filter(Boolean).join(": ")).join("; ");
    }
  } catch {
    /* keep the generic message */
  }
  throw new ApiError(res.status, message, errors);
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) return fail(res);
  return (await res.json()) as T;
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) return fail(res);
  return (await res.json()) as T;
}

async function postForFile(path: string, body: unknown): Promise<{ blob: Blob; filename: string; warnings: string }> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) return fail(res);
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? "testdatacraft.zip";
  return { blob: await res.blob(), filename, warnings: res.headers.get("X-Warnings") ?? "" };
}

export function generateBody(schema: Schema, s: Settings, previewRows = 20) {
  return {
    schema,
    profile: s.profile,
    mode: s.mode,
    format: s.format,
    scale: s.scale,
    manifest: s.manifest,
    seed: s.seed,
    preview_rows: previewRows,
  };
}

export interface DriftOptions {
  batches: number;
  ops_per_batch: number;
  ops: string[];
}

export const api = {
  meta: () => get<Meta>("/api/meta"),
  template: (name: string) => get<Schema>(`/api/templates/${encodeURIComponent(name)}`),
  check: (schema: Schema) => post<Validation>("/api/schema/check", { schema }),
  toYaml: (schema: Schema) => post<{ yaml: string }>("/api/schema/yaml", { schema }),
  fromYaml: (yaml: string) => post<Schema>("/api/schema/from-yaml", { yaml }),
  llmCheck: () => post<{ ok: boolean; message: string }>("/api/llm/check", {}),
  suggest: (description: string, useLlm: boolean) =>
    post<Suggestion>("/api/schema/suggest", { description, use_llm: useLlm }),
  async infer(files: File[]): Promise<{ schema: Schema; summary: string[] }> {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    const res = await fetch("/api/schema/infer", { method: "POST", body: form });
    if (!res.ok) return fail(res);
    return (await res.json()) as { schema: Schema; summary: string[] };
  },
  rows: (resultId: string, table: string, offset: number, limit: number) =>
    get<RowsPage>(
      `/api/rows?${new URLSearchParams({ result_id: resultId, table, offset: String(offset), limit: String(limit) })}`,
    ),
  generate: (schema: Schema, settings: Settings) =>
    post<GenerateResult>("/api/generate", generateBody(schema, settings)),
  download: (schema: Schema, settings: Settings) =>
    postForFile("/api/download", generateBody(schema, settings)),
  driftPreview: (schema: Schema, seed: number, o: DriftOptions) =>
    post<{ batches: DriftBatch[] }>("/api/drift/preview", { schema, seed, ...o }),
  driftDownload: (schema: Schema, seed: number, format: string, o: DriftOptions) =>
    postForFile("/api/drift/download", { schema, seed, format, ...o }),
};

export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
