import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { GenerateResult } from "../types";
import { DataView } from "./Results";

const row = (i: number) => ({ id: `r${i}`, value: i });

function result(total: number, id = "res1", previewSize = 20): GenerateResult {
  return {
    result_id: id,
    settings: { profile: null, mode: "clean", format: "csv", scale: 1, manifest: false, seed: 1 },
    tables: [
      { name: "items", rows: total, columns: ["id", "value"], preview: Array.from({ length: Math.min(previewSize, total) }, (_, i) => row(i)) },
      { name: "other", rows: 7, columns: ["id", "value"], preview: Array.from({ length: 7 }, (_, i) => ({ id: `o${i}`, value: i })) },
    ],
    injected: { cell_changes: 0, duplicate_rows: 0 },
    manifest_summary: {},
    events: [],
    events_truncated: false,
  };
}

function mockRows(total: number, status = 200) {
  const urls: string[] = [];
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input);
    urls.push(path);
    if (status !== 200) return new Response(JSON.stringify({ detail: "gone" }), { status });
    const q = new URL(path, "http://x").searchParams;
    const offset = Number(q.get("offset")), limit = Number(q.get("limit"));
    const rows = Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, i) => row(offset + i));
    return new Response(JSON.stringify({ table: q.get("table"), offset, limit, total, columns: ["id", "value"], rows }));
  }) as typeof fetch;
  return urls;
}

describe("DataView pagination", () => {
  it("shows the first page without a request", () => {
    const urls = mockRows(95);
    render(<DataView result={result(95)} />);
    expect(screen.getByText("Rows 0–19 of 95")).toBeInTheDocument();
    expect(screen.getByText("r19")).toBeInTheDocument();
    expect(urls).toEqual([]);
    expect(screen.getByRole("button", { name: "First page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getByText(/of 5$/)).toBeInTheDocument();
  });

  it("goes to the next, previous, last and first page", async () => {
    const urls = mockRows(95);
    const user = userEvent.setup();
    render(<DataView result={result(95)} />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Rows 20–39 of 95");
    expect(screen.getByText("r20")).toBeInTheDocument();
    expect(screen.queryByText("r0")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Last page" }));
    await screen.findByText("Rows 80–94 of 95");
    expect(screen.getByText("r94")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Previous page" }));
    await screen.findByText("Rows 60–79 of 95");
    await user.click(screen.getByRole("button", { name: "First page" }));
    expect(await screen.findByText("Rows 0–19 of 95")).toBeInTheDocument();
    expect(urls.some((u) => u.includes("offset=80") && u.includes("table=items") && u.includes("result_id=res1"))).toBe(true);
  });

  it("changes the page size and starts again from the first page", async () => {
    mockRows(95);
    const user = userEvent.setup();
    render(<DataView result={result(95)} />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Rows 20–39 of 95");
    await user.selectOptions(screen.getByLabelText("rows per page"), "50");
    await screen.findByText("Rows 0–49 of 95");
    expect(screen.getByText(/of 2$/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("rows per page"), "200");
    await screen.findByText("Rows 0–94 of 95");
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
  });

  it("jumps to a typed page number", async () => {
    const urls = mockRows(95);
    const user = userEvent.setup();
    render(<DataView result={result(95)} />);
    const page = screen.getByLabelText("page number");
    await user.clear(page);
    await user.type(page, "3");
    await screen.findByText("Rows 40–59 of 95");
    expect(urls[urls.length - 1]).toContain("offset=40");
    await user.clear(page);
    await user.type(page, "9"); // beyond the last page: ignored
    expect(screen.getByText("Rows 40–59 of 95")).toBeInTheDocument();
  });

  it("needs no request for a table that fits on the first page", () => {
    const urls = mockRows(95);
    render(<DataView result={result(95)} />);
    userEvent.click(screen.getByRole("button", { name: "other" }));
    return waitFor(() => {
      expect(screen.getByText("Rows 0–6 of 7")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
      expect(urls).toEqual([]);
    });
  });

  it("goes back to the first page when another table is chosen", async () => {
    mockRows(95);
    const user = userEvent.setup();
    render(<DataView result={result(95)} />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Rows 20–39 of 95");
    await user.click(screen.getByRole("button", { name: "other" }));
    expect(screen.getByText("Rows 0–6 of 7")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "items" }));
    expect(screen.getByText("Rows 0–19 of 95")).toBeInTheDocument();
  });

  it("starts over when a new result arrives", async () => {
    mockRows(95);
    const user = userEvent.setup();
    const { rerender } = render(<DataView result={result(95, "one")} />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Rows 20–39 of 95");
    rerender(<DataView result={result(95, "two")} />);
    expect(await screen.findByText("Rows 0–19 of 95")).toBeInTheDocument();
  });

  it("tells you when the rows are no longer available", async () => {
    mockRows(95, 404);
    const user = userEvent.setup();
    render(<DataView result={result(95)} />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no longer available");
  });

  it("numbers rows from 0 like the manifest", async () => {
    mockRows(95);
    const user = userEvent.setup();
    render(<DataView result={result(95)} />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Rows 20–39 of 95");
    const first = screen.getAllByRole("row")[1];
    expect(first).toHaveTextContent(/^20r20/);
  });
});
