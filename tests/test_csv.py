import pytest
from cytellect_analysis.contracts import StatisticsRequest
from cytellect_analysis.descriptive import describe_numeric
from cytellect_analysis.descriptive_contracts import parse_descriptive_request
from cytellect_analysis.numerical_csv import analyze_numeric, parse_numeric_csv

HEADER = "condition,experimental_unit,sample,field_id,acquisition_date,value,unit,assay\n"


def content():
    return (HEADER + "\n".join(f"{group},{group}{i},{group}{i},{group}{i},date,{i+offset},ng,RNA"
                               for group, offset in (("A", 1), ("B", 3)) for i in range(3))).encode()


def test_numeric_import_analysis_distinguishes_observations_from_cells():
    parsed = parse_numeric_csv(content())
    assert parsed["metadata"]["unit"] == "ng"
    spec = StatisticsRequest(metric="value", baseline="A", comparisons=[("A", "B")],
                             independent_units_confirmed=True)
    result = analyze_numeric(parsed["rows"], spec)
    assert result["counts"][0]["observations"] == 3
    assert "cells" not in result["counts"][0]
    assert result["comparisons"][0]["estimate"] == -2


@pytest.mark.parametrize("body", [
    b"condition,value\nA,1\n",
    (HEADER + "A,a,s,f,d,nan,ng,RNA").encode(),
    (HEADER + "A,a,s,f,d,1,ng,RNA\nA,a,s,f,d,2,ug,RNA").encode(),
    (HEADER + "A,a,s,f,d,1,ng,RNA\nB,b,s,f,d,2,ng,RNA").encode(),
    (HEADER + "A,a,s,f,d,1,ng,RNA,extra").encode(),
])
def test_reject_invalid_csv(body):
    with pytest.raises(ValueError):
        parse_numeric_csv(body)


def test_no_implicit_gfp_model_for_numeric_assay():
    rows = parse_numeric_csv(content())["rows"]
    request = StatisticsRequest(metric="value", mode="exploratory", baseline="A", comparisons=[("A", "B")])
    with pytest.raises(ValueError, match="numeric_assay_requires"):
        analyze_numeric(rows, request)


def test_native_region_sensitivity_cannot_be_attached_to_numeric_table():
    rows = parse_numeric_csv(content())["rows"]
    request = StatisticsRequest(metric="value", baseline="A", comparisons=[("A", "B")],
                                independent_units_confirmed=True, sensitivity_region_revision_ids=["alternate"])
    with pytest.raises(ValueError, match="image_sensitivities_not_applicable"):
        analyze_numeric(rows, request)


def test_explicit_descriptive_import_preserves_unknown_study_metadata():
    raw = b"field_id,value,unit\nfield-a,-2,ng\nfield-a,0,ng\nfield-b,4,ng\n"
    with pytest.raises(ValueError, match="numeric_csv_columns_invalid"):
        parse_numeric_csv(raw)
    parsed = parse_numeric_csv(raw, mode="descriptive")
    assert parsed["metadata"]["conditions"] == []
    assert parsed["metadata"]["import_mode"] == "descriptive"
    assert all(row[key] is None for row in parsed["rows"]
               for key in ("condition", "sample", "experimental_unit", "acquisition_date", "pair"))
    spec = parse_descriptive_request({"mode": "descriptive", "selection": {"source": "numerical"}})
    result = describe_numeric(parsed["rows"], spec)
    assert result["counts"]["observations"] == 3
    assert result["counts"]["experimental_units"] is None
    assert result["field_summary"][0]["median"] == -1
    assert result["field_summary"][1]["median"] == 4
    with pytest.raises(ValueError, match="numeric_csv_metadata_invalid"):
        analyze_numeric(parsed["rows"], specification_for_missing_metadata())


def specification_for_missing_metadata():
    return StatisticsRequest(metric="value", baseline="A", comparisons=[("A", "B")],
                             independent_units_confirmed=True)


@pytest.mark.parametrize("raw", [b"field_id,value\n,1\n", b"field_id,value\nf,nan\n",
                                     b"field_id,value\nf,1,extra\n",
                                     b"field_id,value,condition\nf,1,A\nf,2,B\n"])
def test_descriptive_import_keeps_source_validation(raw):
    with pytest.raises(ValueError):
        parse_numeric_csv(raw, mode="descriptive")


PAIRED = "condition,experimental_unit,sample,field_id,pair,value,unit\n" + "\n".join(
    f"{group},{run} {group},{run} {group},{run} {group},{run},{value},a.u."
    for run, before, after in (("Rep1", 10, 14), ("Rep2", 12, 19), ("Rep3", 11, 13))
    for group, value in (("Untreated", before), ("ActD", after)))


def test_a_table_names_its_own_groups_runs_and_missing_dates():
    from cytellect_analysis.numerical_csv import table_design

    rows = parse_numeric_csv(PAIRED.encode(), mode="descriptive")["rows"]
    assert table_design(rows) == {
        "comparable": True, "paired": True, "runs": ["Rep1", "Rep2", "Rep3"], "dates": [], "undated_rows": 6,
        "units": {"ActD": ["Rep1 ActD", "Rep2 ActD", "Rep3 ActD"], "Untreated": ["Rep1 Untreated", "Rep2 Untreated", "Rep3 Untreated"]}}
    incomplete = [row for row in rows if row["experimental_unit"] != "Rep3 ActD"]
    assert table_design(incomplete)["paired"] is False and table_design(incomplete)["comparable"] is True
    assert table_design(parse_numeric_csv(b"field_id,value\na,1\n", mode="descriptive")["rows"])["comparable"] is False


@pytest.mark.parametrize("runs", ["separate", "shared", "unknown", "not_stated"])
def test_a_table_is_described_whatever_is_known_about_its_runs(runs, tmp_path):
    import hashlib

    from cytellect_analysis.figures import render_figures
    from cytellect_analysis.numeric_export import build_numeric_bundle, replay_numeric

    rows = parse_numeric_csv(PAIRED.encode(), mode="descriptive")["rows"]
    request = StatisticsRequest(metric="value", baseline="Untreated", comparisons=[("ActD", "Untreated")], paired=True,
                                comparison_family="baseline", runs=runs)
    result = analyze_numeric(rows, request)
    # The means and each run's difference need no answer about the runs; the p value and its interval do.
    assert result["differences"] == [{"group_a": "ActD", "group_b": "Untreated", "mean_a": pytest.approx(46 / 3), "mean_b": 11.0,
        "difference": pytest.approx(13 / 3), "runs": [
            {"pair": "Rep1", "value_a": 14.0, "value_b": 10.0, "difference": 4.0},
            {"pair": "Rep2", "value_a": 19.0, "value_b": 12.0, "difference": 7.0},
            {"pair": "Rep3", "value_a": 13.0, "value_b": 11.0, "difference": 2.0}]}]
    assert bool(result["comparisons"]) is (runs == "separate")
    assert all((mean["ci_low"] is not None) is (runs == "separate") for mean in result["means"])
    result["table_id"] = "table"
    output = tmp_path / "job"
    result["figure"] = render_figures(result, output)
    assert all((output / name).is_file() for name in result["figure"]["source_files"])
    caption = (output / "figure-caption.md").read_text(encoding="utf-8")
    assert ("No test or confidence interval" in caption) is (runs != "separate")
    build_numeric_bundle(output, content=PAIRED.encode(), table_id="table", result=result, provenance={})
    source = tmp_path / "input.csv"
    source.write_bytes(PAIRED.encode())
    assert hashlib.sha256(source.read_bytes()).hexdigest()
    replayed = replay_numeric(output / "bundle", source, tmp_path / "replayed")
    assert replayed["differences"] == result["differences"] and replayed["comparisons"] == result["comparisons"]


def test_a_request_saved_before_the_choice_keeps_its_rules():
    rows = parse_numeric_csv(PAIRED.encode(), mode="descriptive")["rows"]
    earlier = StatisticsRequest(metric="value", baseline="Untreated", comparisons=[("ActD", "Untreated")], paired=True,
                                independent_units_confirmed=True)
    assert "runs" not in earlier.model_dump()
    with pytest.raises(ValueError, match="numeric_csv_metadata_invalid"):
        analyze_numeric(rows, earlier)


def test_one_run_per_group_is_described_with_the_researchers_answer_kept():
    rows = [{"condition": group, "experimental_unit": f"u-{group}", "sample": "s", "field_id": f"f-{group}", "acquisition_date": "d",
             "pair": None, "repeat_length": None, "value": value} for group, value in (("A", 1.0), ("B", 3.0))]
    result = analyze_numeric(rows, StatisticsRequest(metric="value", baseline="A", comparisons=[("B", "A")], runs="separate"))
    assert result["spec"]["runs"] == "separate" and result["comparisons"] == []
    assert result["differences"][0]["difference"] == 2.0
    assert "fewer_than_two_units_in_a_group_not_tested" in result["warnings"]
