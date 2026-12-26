import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import type { FieldError, Schema } from "../types";
import { hospital, meta } from "../testFixtures";
import { SchemaEditor } from "./SchemaEditor";

function Harness({ errors = [] as FieldError[], initial = hospital() }) {
  const [schema, setSchema] = useState<Schema>(initial);
  return <SchemaEditor schema={schema} onChange={setSchema} errors={errors} meta={meta} />;
}

const card = (name: string) => within(screen.getByRole("region", { name: `table ${name}` }));

describe("SchemaEditor", () => {
  it("shows the row and column counts in the heading", () => {
    render(<Harness />);
    expect(card("patients").getByText("(300 rows, 3 columns)")).toBeInTheDocument();
    expect(card("appointments").getByText("(900 rows, 2 columns)")).toBeInTheDocument();
  });

  it("updates the heading as soon as the row count changes", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const rows = screen.getByLabelText("patients rows");
    await user.clear(rows);
    await user.type(rows, "450");
    expect(card("patients").getByText("(450 rows, 3 columns)")).toBeInTheDocument();
    expect(card("appointments").getByText("(900 rows, 2 columns)")).toBeInTheDocument();
  });

  it("lets the row field be cleared without jumping to 1", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const rows = screen.getByLabelText("patients rows") as HTMLInputElement;
    await user.clear(rows);
    expect(rows.value).toBe("");
    expect(card("patients").getByText("(300 rows, 3 columns)")).toBeInTheDocument();
  });

  it("updates the column count when columns are added and removed", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(within(screen.getByRole("region", { name: "table patients" })).getByRole("button", { name: "Add column" }));
    expect(card("patients").getByText("(300 rows, 4 columns)")).toBeInTheDocument();
    expect(screen.getByLabelText("patients column 4 name")).toHaveValue("new_column");
    await user.click(screen.getByLabelText("patients column 4 remove"));
    await user.click(screen.getByLabelText("patients column 2 remove"));
    expect(card("patients").getByText("(300 rows, 2 columns)")).toBeInTheDocument();
  });

  it("edits a column name, type and generator", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const name = screen.getByLabelText("patients column 2 name");
    await user.clear(name);
    await user.type(name, "patient_name");
    expect(name).toHaveValue("patient_name");
    await user.selectOptions(screen.getByLabelText("patients column 3 type"), "decimal");
    expect(screen.getByLabelText("patients column 3 type")).toHaveValue("decimal");
    const generator = screen.getByLabelText("patients column 2 generator");
    await user.clear(generator);
    await user.type(generator, "email");
    expect(generator).toHaveValue("email");
  });

  it("renaming a key column is reflected in the relationships list", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByText("patients.patient_id → appointments.patient_id")).toBeInTheDocument();
    const name = screen.getByLabelText("patients column 1 name");
    await user.clear(name);
    await user.type(name, "pid");
    expect(screen.getByText("patients.pid → appointments.patient_id")).toBeInTheDocument();
  });

  it("flags invalid params JSON and only commits valid JSON", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const params = screen.getByLabelText("patients column 3 params");
    expect(params).toHaveValue('{"min":1,"max":95}');
    await user.clear(params);
    await user.type(params, "{{bad");
    expect(params).toHaveClass("bad");
    await user.clear(params);
    await user.type(params, '{{"min": 5}');
    expect(params).not.toHaveClass("bad");
  });

  it("edits relationship cardinality", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const max = screen.getByLabelText("appointments max children");
    await user.clear(max);
    await user.type(max, "12");
    expect(max).toHaveValue(12);
  });

  it("shows server errors on the matching table and column", () => {
    const errors: FieldError[] = [
      { table: "patients", column: "age", field: "null_pct", message: "Input should be less than or equal to 100" },
      { table: "appointments", column: null, field: null, message: "needs at least one child per parent" },
    ];
    render(<Harness errors={errors} />);
    expect(card("patients").getByText("null_pct: Input should be less than or equal to 100")).toBeInTheDocument();
    expect(card("appointments").getByText("needs at least one child per parent")).toBeInTheDocument();
    expect(card("appointments").getByText("needs attention")).toBeInTheDocument();
    expect(card("patients").queryByText("needs attention")).not.toBeInTheDocument();
  });

  it("collapses and expands a table", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "Collapse patients" }));
    expect(screen.queryByLabelText("patients rows")).not.toBeInTheDocument();
    expect(card("patients").getByText("(300 rows, 3 columns)")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Expand patients" }));
    expect(screen.getByLabelText("patients rows")).toBeInTheDocument();
  });
});

describe("tables and relationships", () => {
  it("deletes a table after confirming, together with its relationships", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "delete table appointments" }));
    expect(screen.getByText("Delete appointments and its 1 relationship?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "confirm delete appointments" }));
    expect(screen.queryByRole("region", { name: "table appointments" })).not.toBeInTheDocument();
    expect(screen.getByText("No relationships. Every table is generated on its own.")).toBeInTheDocument();
  });

  it("keeps the table when the delete is cancelled", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "delete table patients" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("region", { name: "table patients" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "delete table patients" })).toBeInTheDocument();
  });

  it("adds a table that can be renamed", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "Add table" }));
    expect(card("new_table").getByText("(100 rows, 1 columns)")).toBeInTheDocument();
    const name = screen.getByLabelText("name of table new_table");
    await user.clear(name);
    await user.type(name, "doctors");
    expect(card("doctors").getByText("(100 rows, 1 columns)")).toBeInTheDocument();
  });

  it("does not accept a table name that is already used", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const name = screen.getByLabelText("name of table patients");
    await user.clear(name);
    await user.click(name);
    await user.paste("appointments"); // one change, so no valid half-typed name in between
    expect(name).toHaveClass("bad");
    expect(name).toHaveValue("appointments");
    expect(screen.getByRole("region", { name: "table patients" })).toBeInTheDocument();
    expect(card("patients").getByText("(300 rows, 3 columns)")).toBeInTheDocument();
  });

  it("removes a relationship but keeps the column", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "remove relationship patients to appointments" }));
    expect(screen.getByText("No relationships. Every table is generated on its own.")).toBeInTheDocument();
    expect(screen.getByLabelText("appointments column 2 name")).toHaveValue("patient_id");
  });

  it("adds a relationship between existing columns", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "remove relationship patients to appointments" }));
    await user.click(screen.getByRole("button", { name: "Add relationship" }));
    const form = within(screen.getByRole("group", { name: "add relationship" }));
    expect(form.getByLabelText("parent table")).toHaveValue("patients");
    expect(form.getByLabelText("parent column")).toHaveValue("patient_id");
    expect(form.getByLabelText("child table")).toHaveValue("appointments");
    expect(form.getByLabelText("child column")).toHaveValue("patient_id");
    await user.click(form.getByRole("button", { name: "Add" }));
    expect(screen.getByText("patients.patient_id → appointments.patient_id")).toBeInTheDocument();
  });

  it("cannot add a relationship when the child has no free column of that type", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "Add relationship" }));
    const form = within(screen.getByRole("group", { name: "add relationship" }));
    expect(form.getByRole("button", { name: "Add" })).toBeDisabled();
    expect(form.getByText(/needs a free column of type uuid/)).toBeInTheDocument();
  });

  it("offers a fix next to a row-limit error and applies it", async () => {
    const user = userEvent.setup();
    const errors: FieldError[] = [
      { table: null, column: null, field: null, relationship: 0, fix: { max_children: 40 },
        message: "patients -> appointments: appointments has 900 rows, but each of the 20 patients rows can have at most 8 appointments rows" },
    ];
    render(<Harness errors={errors} />);
    expect(screen.getByText(/can have at most 8 appointments rows/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "fix relationship patients to appointments" }));
    expect(screen.getByLabelText("appointments max children")).toHaveValue(40);
  });

  it("fixes every row-limit error at once", async () => {
    const user = userEvent.setup();
    const errors: FieldError[] = [
      { table: null, column: null, field: null, relationship: 0, fix: { max_children: 33 }, message: "too many rows" },
    ];
    render(<Harness errors={errors} />);
    await user.click(screen.getByRole("button", { name: "Fix row limits automatically" }));
    expect(screen.getByLabelText("appointments max children")).toHaveValue(33);
  });

  it("shows no fix button when nothing can be fixed", () => {
    render(<Harness />);
    expect(screen.queryByRole("button", { name: "Fix row limits automatically" })).not.toBeInTheDocument();
  });
});
