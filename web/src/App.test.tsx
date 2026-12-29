import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "./App";
import { hospital, meta } from "./testFixtures";
import type { GenerateResult, Meta, Validation } from "./types";

interface Calls { path: string; body: any }

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

const generated: GenerateResult = {
  result_id: "abc123",
  settings: { profile: null, mode: "mixed", format: "csv", scale: 1, manifest: true, seed: 42 },
  tables: [
    {
      name: "patients", rows: 303, columns: ["patient_id", "full_name"],
      preview: Array.from({ length: 20 }, (_, i) => ({ patient_id: `p${i + 1}`, full_name: i === 0 ? "Asha" : i === 1 ? null : `Name ${i}` })),
    },
    { name: "appointments", rows: 909, columns: ["appointment_id"], preview: Array.from({ length: 20 }, (_, i) => ({ appointment_id: `a${i + 1}` })) },
  ],
  injected: { cell_changes: 12, duplicate_rows: 3 },
  manifest_summary: { patients: { rows_clean: 300, rows_final: 303 } },
  events: [{ table: "patients", row: 2, column: "full_name", layer: "null", kind: "null", original: "Ravi", value: "None" }],
  events_truncated: false,
};

function setup(options: { meta?: Meta; validation?: (body: any) => Validation; failMeta?: boolean } = {}) {
  const calls: Calls[] = [];
  const validation = options.validation ?? ((b) => ({ valid: true, errors: [], total_rows: b.schema.tables.reduce((n: number, t: any) => n + t.rows, 0) }));
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    calls.push({ path, body });
    if (path === "/api/meta") return options.failMeta ? json({ detail: "boom" }, 500) : json(options.meta ?? meta);
    if (path === "/api/templates/hospital") return json(hospital());
    if (path === "/api/schema/check") return json(validation(body));
    if (path === "/api/generate") return json(generated);
    if (path === "/api/llm/check") return json({ ok: false, message: "The API key was rejected (401): it is invalid, revoked or copied wrongly." });
    if (path === "/api/schema/yaml") return json({ yaml: "name: hospital\n" });
    if (path === "/api/schema/suggest") {
      if (body.description === "xyzzy plugh") {
        return json({ schema: null, source: "none", template: null, notes: ["no template matches that description."], alternatives: [{ name: "hospital", description: "Hospital with patients and appointments." }, { name: "hr", description: "HR system." }] });
      }
      return json({ schema: { ...hospital(), name: "cafe" }, source: "template", template: "hospital", notes: ["Closest template: hospital."], alternatives: [{ name: "hr", description: "HR system." }] });
    }
    if (path.startsWith("/api/rows")) {
      const q = new URL(path, "http://x").searchParams;
      const offset = Number(q.get("offset")), limit = Number(q.get("limit"));
      const rows = Array.from({ length: Math.max(0, Math.min(limit, 303 - offset)) }, (_, i) => ({ patient_id: `p${offset + i}`, full_name: `Name ${offset + i}` }));
      return json({ table: q.get("table"), offset, limit, total: 303, columns: ["patient_id", "full_name"], rows });
    }
    if (path === "/api/download") {
      return new Response("zip", { headers: { "Content-Disposition": 'attachment; filename="hospital_mixed.zip"', "X-Warnings": "" } });
    }
    return json({ detail: `unexpected ${path}` }, 404);
  }) as typeof fetch;
  return calls;
}

async function loadHospital(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByText(/Pick a template/);
  await user.click(screen.getByRole("button", { name: "Load template" }));
  await screen.findByText("Schema: hospital");
}

const card = (name: string) => within(screen.getByRole("region", { name: `table ${name}` }));

describe("App", () => {
  it("explains how to start the API when it is unreachable", async () => {
    setup({ failMeta: true });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("tdc serve");
  });

  it("loads a template and validates it with the server", async () => {
    const calls = setup();
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    expect(card("patients").getByText("(300 rows, 3 columns)")).toBeInTheDocument();
    await screen.findByText("valid");
    expect(calls.some((c) => c.path === "/api/schema/check")).toBe(true);
  });

  it("the table heading and the server check both follow an edited row count", async () => {
    const calls = setup();
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    const rows = screen.getByLabelText("patients rows");
    await user.clear(rows);
    await user.type(rows, "450");
    expect(card("patients").getByText("(450 rows, 3 columns)")).toBeInTheDocument();
    await waitFor(() => {
      const last = [...calls].reverse().find((c) => c.path === "/api/schema/check");
      expect(last?.body.schema.tables[0].rows).toBe(450);
    });
  });

  it("generates with the edited schema and the chosen settings", async () => {
    const calls = setup();
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    await user.selectOptions(screen.getByLabelText("Purpose profile"), "pipeline_testing");
    expect(screen.getByLabelText("Quality mode")).toHaveValue("mixed");
    const rows = screen.getByLabelText("patients rows");
    await user.clear(rows);
    await user.type(rows, "450");
    await screen.findByText("valid");
    const generate = screen.getByRole("button", { name: "Generate data" });
    await waitFor(() => expect(generate).toBeEnabled());
    await user.click(generate);
    const table = await screen.findByRole("table", { name: "patients preview" });
    expect(within(table).getByText("Asha")).toBeInTheDocument();
    expect(within(table).getByText("null")).toBeInTheDocument();
    expect(screen.getByText(/Injected 12 cell changes and 3 duplicate rows/)).toBeInTheDocument();
    const call = calls.find((c) => c.path === "/api/generate")!;
    expect(call.body.schema.tables[0].rows).toBe(450);
    expect(call.body).toMatchObject({ profile: "pipeline_testing", mode: "mixed", manifest: true, seed: 42 });
  });

  it("marks results stale after an edit and shows the manifest", async () => {
    setup();
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    await screen.findByText("valid");
    await waitFor(() => expect(screen.getByRole("button", { name: "Generate data" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Generate data" }));
    await screen.findByRole("table", { name: "patients preview" });
    expect(screen.queryByText(/changed since this run/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "manifest" }));
    expect(await screen.findByRole("table", { name: "manifest events" })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "data" }));
    const rows = screen.getByLabelText("doctors rows".replace("doctors", "patients"));
    await user.clear(rows);
    await user.type(rows, "5");
    expect(await screen.findByText(/changed since this run/)).toBeInTheDocument();
  });

  it("blocks generation and shows where the schema is wrong", async () => {
    setup({
      validation: () => ({
        valid: false,
        total_rows: 0,
        errors: [
          { table: "patients", column: "age", field: "null_pct", message: "Input should be less than or equal to 100" },
          { table: null, column: null, field: null, message: "patients -> appointments: need >= 900 rows" },
        ],
      }),
    });
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    expect(await screen.findByText("null_pct: Input should be less than or equal to 100")).toBeInTheDocument();
    expect(screen.getByText("patients -> appointments: need >= 900 rows")).toBeInTheDocument();
    expect(screen.getByText("needs fixes")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate data" })).toBeDisabled();
  });

  it("refuses sizes the web app cannot handle", async () => {
    setup({ meta: { ...meta, limits: { ...meta.limits, max_total_rows: 1000 } } });
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    expect(await screen.findByText(/more than the 1,000 the web app allows/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate data" })).toBeDisabled();
  });

  it("suggests a schema from a description", async () => {
    const calls = setup();
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/Pick a template/);
    await user.click(screen.getByRole("tab", { name: "Describe" }));
    expect(screen.getByText(/not configured, closest template is used/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Describe the business"), "a small cafe");
    await user.click(screen.getByRole("button", { name: "Suggest schema" }));
    expect(await screen.findByText("Schema: cafe")).toBeInTheDocument();
    expect(screen.getByText("closest template: hospital")).toBeInTheDocument();
    expect(screen.getByText("Closest template: hospital.")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/schema/suggest")!.body).toEqual({ description: "a small cafe", use_llm: true });
  });

  it("downloads the zip with the current settings", async () => {
    const calls = setup();
    URL.createObjectURL = vi.fn(() => "blob:test");
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    await screen.findByText("valid");
    await waitFor(() => expect(screen.getByRole("button", { name: /Download all files/ })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: /Download all files/ }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(calls.find((c) => c.path === "/api/download")!.body.seed).toBe(42);
    click.mockRestore();
  });

  it("shows the schema as YAML", async () => {
    setup();
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    await user.click(screen.getByRole("tab", { name: "yaml" }));
    expect(await screen.findByText(/name: hospital/)).toBeInTheDocument();
  });

  it("fixes a row-limit error from the server with one click and then allows generating", async () => {
    setup({
      validation: (body) =>
        body.schema.relationships[0].max_children < 40
          ? { valid: false, total_rows: 1200, errors: [{ table: null, column: null, field: null, relationship: 0, fix: { max_children: 40 }, message: "patients -> appointments: appointments has 900 rows, but each of the 20 patients rows can have at most 8 appointments rows (max 160)." }] }
          : { valid: true, errors: [], total_rows: 1200 },
    });
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    expect(await screen.findByText(/can have at most 8 appointments rows/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate data" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Fix row limits automatically" }));
    await screen.findByText("valid");
    await waitFor(() => expect(screen.getByRole("button", { name: "Generate data" })).toBeEnabled());
    expect(screen.queryByText(/can have at most/)).not.toBeInTheDocument();
  });

  it("lets you drop a relationship instead of fixing it", async () => {
    const calls = setup({
      validation: (body) =>
        body.schema.relationships.length > 0
          ? { valid: false, total_rows: 1200, errors: [{ table: null, column: null, field: null, relationship: 0, fix: { max_children: 40 }, message: "too many appointments" }] }
          : { valid: true, errors: [], total_rows: 1200 },
    });
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    await screen.findByText("too many appointments");
    await user.click(screen.getByRole("button", { name: "remove relationship patients to appointments" }));
    await screen.findByText("valid");
    await waitFor(() => expect(screen.getByRole("button", { name: "Generate data" })).toBeEnabled());
    const last = [...calls].reverse().find((c) => c.path === "/api/schema/check")!;
    expect(last.body.schema.relationships).toEqual([]);
  });

  it("generates without a deleted table", async () => {
    const calls = setup();
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    await user.click(screen.getByRole("button", { name: "delete table appointments" }));
    await user.click(screen.getByRole("button", { name: "confirm delete appointments" }));
    await screen.findByText("valid");
    await waitFor(() => expect(screen.getByRole("button", { name: "Generate data" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Generate data" }));
    await screen.findByRole("table", { name: "patients preview" });
    const body = calls.find((c) => c.path === "/api/generate")!.body;
    expect(body.schema.tables.map((t: { name: string }) => t.name)).toEqual(["patients"]);
    expect(body.schema.relationships).toEqual([]);
  });

  it("tells you what is missing when the LLM is off", async () => {
    setup({ meta: { ...meta, llm: { available: false, model: "m", reason: "the ANTHROPIC_API_KEY environment variable is not set" } } });
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/Pick a template/);
    await user.click(screen.getByRole("tab", { name: "Describe" }));
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("The LLM is off: the ANTHROPIC_API_KEY environment variable is not set");
    expect(note).toHaveTextContent("restart tdc serve");
  });

  it("pages through the generated rows", async () => {
    const calls = setup();
    const user = userEvent.setup();
    render(<App />);
    await loadHospital(user);
    await screen.findByText("valid");
    await waitFor(() => expect(screen.getByRole("button", { name: "Generate data" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Generate data" }));
    await screen.findByRole("table", { name: "patients preview" });
    expect(screen.getByText("Rows 0–19 of 303")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("rows per page"), "50");
    await screen.findByText("Rows 0–49 of 303");
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Rows 50–99 of 303");
    expect(screen.getByText("p50")).toBeInTheDocument();
    const fetched = calls.filter((c) => c.path.startsWith("/api/rows")).map((c) => c.path);
    expect(fetched[fetched.length - 1]).toContain("result_id=abc123");
    expect(fetched[fetched.length - 1]).toContain("offset=50");
  });

  it("offers the nearest templates when the description matches nothing, and an empty start", async () => {
    setup();
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/Pick a template/);
    await user.click(screen.getByRole("tab", { name: "Describe" }));
    await user.type(screen.getByLabelText("Describe the business"), "xyzzy plugh");
    await user.click(screen.getByRole("button", { name: "Suggest schema" }));
    expect(await screen.findByText("no template matches that description.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument(); // not an error
    expect(screen.getByRole("button", { name: "Use hr" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use hospital" }));
    expect(await screen.findByText("Schema: hospital")).toBeInTheDocument();
  });

  it("can start from an empty schema", async () => {
    setup();
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/Pick a template/);
    await user.click(screen.getByRole("tab", { name: "Describe" }));
    await user.type(screen.getByLabelText("Describe the business"), "xyzzy plugh");
    await user.click(screen.getByRole("button", { name: "Suggest schema" }));
    await user.click(await screen.findByRole("button", { name: "Start with an empty schema" }));
    expect(await screen.findByText("Schema: my_schema")).toBeInTheDocument();
    expect(card("new_table").getByText("(100 rows, 1 columns)")).toBeInTheDocument();
  });

  it("shows other close templates next to a suggestion", async () => {
    setup();
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/Pick a template/);
    await user.click(screen.getByRole("tab", { name: "Describe" }));
    await user.type(screen.getByLabelText("Describe the business"), "a small cafe");
    await user.click(screen.getByRole("button", { name: "Suggest schema" }));
    expect(await screen.findByText("Other close templates:")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use hr" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start with an empty schema" })).not.toBeInTheDocument();
  });

  it("tests the LLM connection and shows what is wrong", async () => {
    setup();
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/Pick a template/);
    await user.click(screen.getByRole("tab", { name: "Describe" }));
    await user.click(screen.getByRole("button", { name: "Test LLM connection" }));
    expect(await screen.findByRole("status")).toHaveTextContent("The API key was rejected (401)");
  });
});
