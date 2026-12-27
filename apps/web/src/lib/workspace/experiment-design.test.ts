import { describe, expect, it } from "vitest";
import { comparisonDefaults, declareStrata, emptyDesign, fieldMetadata, givenByDesign, labelProblem, newId, orderedFields, readiness, removeStrata, runPreparation, withRunPreparation, type PlainExperimentDesign as ExperimentDesign } from "./experiment-design";

// The same cases as tests/test_experiment_design.py, so both derivations agree.
const design = (overrides: Partial<ExperimentDesign> = {}): ExperimentDesign => ({
  version: "1.0.0", layout: "pair",
  groups: [{ id: "dmso", label: "DMSO" }, { id: "drug", label: "Drug 1 uM" }],
  control_group_id: "dmso",
  runs: [{ id: "r1", label: "2026-10-01", performed_on: "2026-10-01", acquired_on: "2026-10-02" },
    { id: "r2", label: "2026-10-08", performed_on: "2026-10-08", acquired_on: null }],
  independence_confirmed: true,
  fields: {
    f1: { group_id: "dmso", run_id: "r1", sample: null, acquired_on: null },
    f2: { group_id: "drug", run_id: "r1", sample: null, acquired_on: "2026-10-03" },
    f3: { group_id: "dmso", run_id: "r2", sample: "CS1", acquired_on: null },
    f4: { group_id: "dmso", run_id: "r2", sample: "CS2", acquired_on: null },
    f5: { group_id: "drug", run_id: "r2", sample: "CS1", acquired_on: null },
  },
  ...overrides,
});

describe("experiment design 1.0.0", () => {
  it("derives the metadata of the existing comparison ledgers", () => {
    const derived = fieldMetadata(design());
    expect(derived.f1).toEqual({ condition: "DMSO", experimental_unit: "2026-10-01 · DMSO", sample: "2026-10-01 · DMSO",
      acquisition_date: "2026-10-02", pair: "2026-10-01", repeat_length: null });
    expect(derived.f2.acquisition_date).toBe("2026-10-03");
    expect([derived.f3.sample, derived.f4.sample]).toEqual(["2026-10-08 · CS1", "2026-10-08 · CS2"]);
    expect(derived.f3.experimental_unit).toBe(derived.f4.experimental_unit);
    expect([derived.f5.sample, derived.f5.experimental_unit]).toEqual(["2026-10-08 · CS1", "2026-10-08 · Drug 1 uM"]);
    expect(derived.f3.acquisition_date).toBeNull();
    expect(Object.keys(derived)).toEqual(["f1", "f2", "f3", "f4", "f5"]);
  });

  it("has no pairs for one group and puts the treatment first for two", () => {
    const single = design({ layout: "single", groups: [{ id: "wt", label: "WT" }], control_group_id: null,
      fields: { f1: { group_id: "wt", run_id: "r1", sample: null, acquired_on: null } } });
    expect(fieldMetadata(single).f1.pair).toBeNull();
    expect(() => comparisonDefaults(single)).toThrow("experiment_design_control_required");
    expect(comparisonDefaults(design()).contrasts).toEqual([["Drug 1 uM", "DMSO"]]);
    expect(comparisonDefaults(design({ control_group_id: "drug" })).contrasts).toEqual([["DMSO", "Drug 1 uM"]]);
  });

  it("reports what blocks inference in the API order", () => {
    const incomplete = design({ independence_confirmed: false, fields: {
      f1: { group_id: "dmso", run_id: "r1", sample: null, acquired_on: null },
      f2: { group_id: "drug", run_id: "r1", sample: null, acquired_on: null },
      f3: { group_id: "dmso", run_id: "r2", sample: null, acquired_on: null } } });
    expect(readiness(incomplete, ["f1", "f2", "f3", "f9"])).toEqual([
      { code: "experiment_design_unassigned_fields", field_ids: ["f9"] },
      { code: "experiment_design_missing_combination", run_id: "r2", group_ids: ["drug"] },
    ]);
    // Dates, acquisition and independence hold nothing back (genellect/cytellect#337).
    expect(readiness(design(), ["f1", "f2", "f3", "f4", "f5"])).toEqual([]);
    expect(readiness(emptyDesign("pair"), [])).toEqual([{ code: "experiment_design_no_runs" }]);
  });

  it("keeps how the runs were prepared, additive to designs saved before (genellect/cytellect#337)", () => {
    expect(runPreparation(emptyDesign("pair"))).toBeNull();
    // A saved declaration of independence is the answer 「別々に用意した」.
    expect(runPreparation(design())).toBe("separate");
    for (const value of ["separate", "shared", "unknown"] as const) {
      const chosen = withRunPreparation(design(), value);
      expect(runPreparation(chosen)).toBe(value);
      expect(chosen.independence_confirmed).toBe(value === "separate");
    }
    // Strata keep the answer, and an acquisition statement saved earlier.
    const stated = declareStrata(design({ acquisition_confirmed: true }), "細胞株", ["U2OS"]);
    expect([stated.acquisition_confirmed, removeStrata(stated).acquisition_confirmed]).toEqual([true, true]);
    expect("acquisition_confirmed" in removeStrata(declareStrata(design(), "細胞株", ["U2OS"]))).toBe(false);
  });

  it("checks labels and creates stable identifiers", () => {
    expect(labelProblem("ActD 1 µM")).toBeNull();
    expect(labelProblem(" WT")).not.toBeNull();
    expect(labelProblem("A · B")).not.toBeNull();
    expect(labelProblem("x".repeat(25))).not.toBeNull();
    expect(newId("2026-10-01", [])).toBe("2026-10-01");
    expect(newId("ActD 1 µM", [])).toBe("ActD-1-M");
    expect(newId("ActD 1", ["ActD-1"])).toBe("ActD-1-2");
    expect(newId("対照", [])).toBe("item");
  });
});

describe("editing an experiment design", () => {
  it("adds runs, assigns fields with samples and widens one group to two", async () => {
    const { addRun, assignFields, expandToPair, fieldsIn, removeRun, unassignField, updateRun } = await import("./experiment-design");
    let value = emptyDesign("single");
    value = addRun(value, { label: "2026-10-01", performed_on: "2026-10-01" });
    value = addRun(value, { label: "2026-10-01b" });
    expect(value.runs!.map(run => run.id)).toEqual(["2026-10-01", "2026-10-01b"]);
    value = assignFields(value, ["f1", "f2"], { group_id: "group-1", run_id: "2026-10-01", sample: "CS1" });
    value = updateRun(value, "2026-10-01", { acquired_on: "2026-10-02" });
    expect(fieldMetadata(value).f1).toMatchObject({ sample: "2026-10-01 · CS1", acquisition_date: "2026-10-02", pair: null });
    expect(() => removeRun(value, "2026-10-01")).toThrow("experiment_design_run_in_use");
    expect(removeRun(value, "2026-10-01b").runs).toHaveLength(1);
    const pair = expandToPair(value);
    expect(pair.layout).toBe("pair");
    expect(pair.control_group_id).toBe("group-1");
    expect(pair.groups.map(group => group.label)).toEqual(["群 1", "処理"]);
    expect(pair.fields).toEqual(value.fields);
    expect(fieldMetadata(pair).f1.pair).toBe("2026-10-01");
    expect(fieldsIn(pair, "group-1", "2026-10-01").map(([id]) => id)).toEqual(["f1", "f2"]);
    expect(Object.keys(unassignField(pair, "f1").fields!)).toEqual(["f2"]);
  });
});

describe("the group and run saved with the statistics", () => {
  it("are known to come from a design, unlike typed ones", () => {
    const pair = fieldMetadata(design()).f1;
    expect(givenByDesign(pair)).toBe(true);
    expect(givenByDesign({...pair, pair: null})).toBe(true);
    expect(givenByDesign({condition: "ActD", experimental_unit: "2026-10-01", pair: null})).toBe(false);
    expect(givenByDesign({condition: "ActD", experimental_unit: null})).toBe(false);
    expect(givenByDesign(undefined)).toBe(false);
  });
});

describe("the order of the field list (#317 B10)", () => {
  it("lists by group (control first), run and name with numbers compared as numbers, then unassigned fields by name", () => {
    const value: ExperimentDesign = {version: "1.0.0", layout: "pair", independence_confirmed: false,
      groups: [{id: "actd", label: "ActD"}, {id: "dmso", label: "DMSO"}], control_group_id: "dmso",
      runs: [{id: "rep1", label: "Rep1"}, {id: "rep2", label: "Rep2"}],
      fields: {a: {group_id: "actd", run_id: "rep2"}, b: {group_id: "dmso", run_id: "rep2"}, c: {group_id: "dmso", run_id: "rep1"},
        d: {group_id: "actd", run_id: "rep1"}, e: {group_id: "dmso", run_id: "rep1"}}};
    const fields = [{id: "a", label: "ActD_Rep2_1"}, {id: "x", label: "extra 10"}, {id: "b", label: "DMSO_Rep2_1"}, {id: "c", label: "DMSO_Rep1_10"},
      {id: "y", label: "extra 9"}, {id: "d", label: "ActD_Rep1_1"}, {id: "e", label: "DMSO_Rep1_2"}];
    expect(orderedFields(fields, value).map(field => field.label)).toEqual(
      ["DMSO_Rep1_2", "DMSO_Rep1_10", "DMSO_Rep2_1", "ActD_Rep1_1", "ActD_Rep2_1", "extra 9", "extra 10"]);
    // Without a design, by name; the list itself is left as it was.
    expect(orderedFields(fields, null).map(field => field.id)).toEqual(["d", "a", "e", "c", "b", "y", "x"]);
    expect(fields[0].id).toBe("a");
  });
});
