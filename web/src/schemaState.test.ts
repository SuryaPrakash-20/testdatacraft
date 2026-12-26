import { addColumn, parseParams, removeColumn, setTableRows, settingsForProfile, totalRows, updateColumn, updateRelationship } from "./schemaState";
import { hospital, meta } from "./testFixtures";

describe("schema edits", () => {
  it("changes rows without touching the original", () => {
    const original = hospital();
    const next = setTableRows(original, "patients", 450);
    expect(next.tables[0].rows).toBe(450);
    expect(original.tables[0].rows).toBe(300);
    expect(totalRows(next)).toBe(450 + 900);
  });

  it("keeps row counts at least 1 and whole", () => {
    expect(setTableRows(hospital(), "patients", 0).tables[0].rows).toBe(1);
    expect(setTableRows(hospital(), "patients", 12.9).tables[0].rows).toBe(12);
    expect(setTableRows(hospital(), "patients", NaN).tables[0].rows).toBe(1);
  });

  it("adds columns with unique names", () => {
    let s = addColumn(hospital(), "patients");
    s = addColumn(s, "patients");
    expect(s.tables[0].columns.map((c) => c.name).slice(-2)).toEqual(["new_column", "new_column_2"]);
    expect(s.tables[1].columns).toHaveLength(2);
  });

  it("removes a column by position", () => {
    const s = removeColumn(hospital(), "patients", 1);
    expect(s.tables[0].columns.map((c) => c.name)).toEqual(["patient_id", "age"]);
  });

  it("renaming a key column keeps relationships pointing at it", () => {
    let s = updateColumn(hospital(), "patients", 0, { name: "pid" });
    expect(s.relationships[0].parent_column).toBe("pid");
    s = updateColumn(s, "appointments", 1, { name: "pid_ref" });
    expect(s.relationships[0].child_column).toBe("pid_ref");
  });

  it("renaming an unrelated column leaves relationships alone", () => {
    const s = updateColumn(hospital(), "patients", 1, { name: "name" });
    expect(s.relationships).toEqual(hospital().relationships);
  });

  it("edits relationship cardinality", () => {
    const s = updateRelationship(hospital(), 0, { max_children: 20 });
    expect(s.relationships[0]).toMatchObject({ min_children: 0, max_children: 20 });
  });
});

describe("parseParams", () => {
  it("accepts empty text and JSON objects", () => {
    expect(parseParams("")).toEqual({ ok: true, value: {} });
    expect(parseParams('{"min": 1}')).toEqual({ ok: true, value: { min: 1 } });
  });
  it("rejects anything else", () => {
    expect(parseParams("{bad")).toMatchObject({ ok: false });
    expect(parseParams("[1,2]")).toMatchObject({ ok: false });
    expect(parseParams("5")).toMatchObject({ ok: false });
    expect(parseParams("null")).toMatchObject({ ok: false });
  });
});

describe("settingsForProfile", () => {
  it("uses profile defaults", () => {
    expect(settingsForProfile(meta, "pipeline_testing")).toMatchObject({ mode: "mixed", manifest: true, scale: 1, format: "csv" });
  });
  it("falls back to csv when the profile's format is unavailable", () => {
    expect(settingsForProfile(meta, "load_testing")).toMatchObject({ scale: 100, format: "csv" });
  });
  it("has neutral defaults without a profile", () => {
    expect(settingsForProfile(meta, null, 7)).toEqual({ profile: null, mode: "clean", format: "csv", scale: 1, manifest: true, seed: 7 });
  });
});

import { addRelationship, addTable, applyAllFixes, applyFix, canRenameTable, childColumnOptions, parentKeyColumns, removeRelationship, removeTable, renameTable } from "./schemaState";

describe("tables", () => {
  it("adds a table with a key column and unique names", () => {
    let s = addTable(hospital());
    s = addTable(s);
    const added = s.tables.slice(2);
    expect(added.map((t) => t.name)).toEqual(["new_table", "new_table_2"]);
    expect(added[0]).toMatchObject({ rows: 100, columns: [{ name: "new_table_id", type: "uuid", primary_key: true }] });
    expect(s.relationships).toHaveLength(1);
  });

  it("removing a table also removes its relationships", () => {
    const s = removeTable(hospital(), "appointments");
    expect(s.tables.map((t) => t.name)).toEqual(["patients"]);
    expect(s.relationships).toEqual([]);
    expect(removeTable(hospital(), "patients").relationships).toEqual([]);
  });

  it("renames a table everywhere", () => {
    const s = renameTable(hospital(), "patients", "people");
    expect(s.tables[0].name).toBe("people");
    expect(s.relationships[0].parent_table).toBe("people");
    expect(renameTable(hospital(), "appointments", "visits").relationships[0].child_table).toBe("visits");
  });

  it("refuses empty and duplicate names", () => {
    const s = hospital();
    expect(canRenameTable(s, "patients", "appointments")).toBe(false);
    expect(canRenameTable(s, "patients", "   ")).toBe(false);
    expect(canRenameTable(s, "patients", "patients")).toBe(true);
    expect(renameTable(s, "patients", "appointments")).toBe(s);
    expect(renameTable(s, "patients", "")).toBe(s);
  });
});

describe("relationships", () => {
  it("removes and adds them", () => {
    const removed = removeRelationship(hospital(), 0);
    expect(removed.relationships).toEqual([]);
    const back = addRelationship(removed, { parent_table: "patients", parent_column: "patient_id", child_table: "appointments", child_column: "patient_id" });
    expect(back.relationships[0]).toMatchObject({ min_children: 0, max_children: 10 });
  });

  it("offers only keys as parents", () => {
    expect(parentKeyColumns(hospital().tables[0]).map((c) => c.name)).toEqual(["patient_id"]);
    expect(parentKeyColumns(undefined)).toEqual([]);
  });

  it("offers only free columns of the right type as children", () => {
    const s = hospital();
    expect(childColumnOptions(s, "appointments", "uuid").map((c) => c.name)).toEqual([]); // already linked, other is a key
    const freed = removeRelationship(s, 0);
    expect(childColumnOptions(freed, "appointments", "uuid").map((c) => c.name)).toEqual(["patient_id"]);
    expect(childColumnOptions(freed, "appointments", "int")).toEqual([]);
  });

  it("applies suggested fixes", () => {
    expect(applyFix(hospital(), 0, { max_children: 40 }).relationships[0].max_children).toBe(40);
    const errors = [
      { table: null, column: null, field: null, message: "x", relationship: 0, fix: { min_children: 0, max_children: 25 } },
      { table: "patients", column: null, field: null, message: "unrelated" },
    ];
    expect(applyAllFixes(hospital(), errors).relationships[0]).toMatchObject({ max_children: 25 });
    expect(applyAllFixes(hospital(), [errors[1]])).toEqual(hospital());
  });
});
