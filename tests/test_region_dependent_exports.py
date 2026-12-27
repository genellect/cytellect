"""Original-pixel replay includes automatic background and adopted parent masks."""
import numpy as np
import pytest
import tifffile
from cytellect_analysis.reading_contracts import FieldReading
from cytellect_analysis.region_contracts import RegionCompartmentRecipe
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_api.db import fields, jobs, revisions
from cytellect_api.storage import read_json, write_json
from cytellect_worker import regions
from region_bundles import unpacked
from sqlalchemy import update
from test_region_area_worker import execute_versioned
from test_region_compartment_worker import compartment_config
from test_region_nuclear_worker import install_detector, nuclear_fields
from test_region_worker import _record, execute

AUTOMATIC, AREA = {"version": "1.2.0", "mode": "automatic_background"}, {"version": "1.0.0", "mode": "area_only"}


def install_compartments(monkeypatch):
    """One nucleolus of one pixel in the nucleus 7."""
    def detect(**kwargs):
        nuclei = kwargs["nuclei"]
        children = np.zeros_like(nuclei)
        children[2, 2] = 1
        return {"nucleoli": children, "nucleoplasm": np.where(children, 0, nuclei)}, {"nucleolar_states": {"7": "candidate", "19": "candidate"}}

    monkeypatch.setattr(regions, "detect_compartments", detect)


def nucleoplasm_of(config):
    return {**config, "recipe": RegionCompartmentRecipe(
        region_set_id="nucleoplasm", label="Nucleoplasm", compartment="nucleoplasm", nuclear_revision_id="nuclear", nuclear_channel_id="dna",
        defining_channel_id="actin", nucleolar_revision_id="nucleoli").model_dump(mode="json")}


@pytest.mark.parametrize("compartment", [False, True])
def test_automatic_background_bundle_replays_original_pixels_and_parent_masks(tmp_path, monkeypatch, compartment):
    store, settings, config = nuclear_fields(tmp_path)
    install_detector(monkeypatch)
    if compartment:
        execute(store, settings, config, "nuclear")
        install_compartments(monkeypatch)
        execute(store, settings, compartment_config(config), "nucleoli")
        config = nucleoplasm_of(config)
    config = {**config, "backgrounds": {}, "measurement": AUTOMATIC}
    report = execute_versioned(store, settings, config, "measured")
    assert not report["field_failures"]
    if compartment:
        from cytellect_analysis.compartment_observations import describe_compartment_summary
        from cytellect_analysis.descriptive_contracts import parse_descriptive_request
        from cytellect_analysis.descriptive_figures import render_descriptive
        summary = read_json(store.safe_path("results", "measured", "f1", "compartment-summary.json"))
        spec = parse_descriptive_request({"mode": "descriptive", "selection": {
            "source": "compartment-summary", "version": "1.0.0", "region_set_id": "nucleoplasm",
            "metric": "nucleolar_count", "channel_id": None}})
        described = describe_compartment_summary(report, config["field_snapshot"], spec, {"f1": summary})
        described["revision_id"] = "measured"
        stat_root = store.safe_path("statistics")
        described["figure"] = render_descriptive(described, stat_root)
        write_json(stat_root / "result.json", described)
        with store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == "measured").values(reviewed=True, review_record={"confirmed_at": 1.0}))
            conn.execute(jobs.insert().values(id="summary-stats", workspace_id="w", revision_id="measured",
                kind="statistics", state="succeeded", payload=spec.model_dump(mode="json"), created=1.0,
                result_dir=store.relative_path(stat_root)))
    output = store.safe_path("export")
    regions.run_region_export(store, {"revision_id": "measured", "workspace_id": "w", "payload": {"include_raw": True}}, output)
    bundle = unpacked(output)
    assert read_json(bundle / "manifest.json")["format"] == "cytellect-region-reproducibility/4"
    verified = replay_region_bundle(bundle, bundle / "raw", tmp_path / "replay")
    assert verified["matched_saved_measurements"]
    if compartment:
        assert verified["matched_saved_descriptions"]
        assert (bundle / "statistics" / "0" / "result.json").is_file()
        assert (bundle / "dependencies" / "f1" / "nuclear.npy").is_file()
        assert (bundle / "dependencies" / "f1" / "nucleolar.npy").is_file()
        with (bundle / "dependencies" / "f1" / "nuclear.npy").open("ab") as file:
            file.write(b"corrupt")
        with pytest.raises(ValueError, match="region_bundle_file_hash_mismatch"):
            replay_region_bundle(bundle, bundle / "raw", tmp_path / "replay-corrupt")
        # The outlines of a parent are those its report records, byte for byte.
        with store.files.get("results/nuclear", "f1", "labels.npy").open("ab") as file:
            file.write(b" ")
        with pytest.raises(ValueError, match="region_bundle_parent_identity_mismatch"):
            regions.run_region_export(store, {"revision_id": "measured", "workspace_id": "w", "payload": {}}, tmp_path / "changed")


@pytest.mark.parametrize("measurement", [AUTOMATIC, AREA], ids=["with intensities", "areas alone"])
@pytest.mark.parametrize("compartment", ["nucleoli", "nucleoplasm"])
def test_parts_of_nuclei_in_a_stack_are_replayed_with_the_saturated_pixels_of_its_planes(tmp_path, monkeypatch, compartment, measurement):
    """A bundle holds the sum of the planes, which does not show where one of them was cut off. The table of the nuclei says it, so that
    has to go with them, also when of the parts only the areas were measured. Random numbers, as from a camera of 12 bits."""
    store, settings, config = nuclear_fields(tmp_path)
    stack = np.random.default_rng(5).integers(100, 900, (2, 3, 8, 8)).astype(np.uint16)  # colours, planes
    stack[:, 1, 2, 2:4], stack[0, 2, 4, 4] = 4095, 4095
    folder, info = store.safe_path("workspaces", "w", "fields", "f1"), config["field_snapshot"]["f1"]["image_info"]
    for name, planes in (("channel", stack.sum(axis=1, dtype=np.uint16)), ("outline", stack.max(axis=1))):
        for cid, plane in zip(("dna", "actin"), planes, strict=True):
            np.save(folder / f"{name}-{cid}.npy", plane, allow_pickle=False)
        info[f"{name}_arrays"] = {cid: _record(folder / f"{name}-{cid}.npy") for cid in ("dna", "actin")}
    tifffile.imwrite(folder / "ome.tif", stack.sum(axis=1, dtype=np.uint16), photometric="minisblack")
    info.update(inputs={"ome": _record(folder / "ome.tif")}, reading=FieldReading.model_validate({
        "import_id": "i", "sources": [{"path": "stack.tif", "sha256": "0" * 64, "bytes": 1}], "format": "TIFF", "reader": "tifffile", "reader_version": "1",
        "form": "TIFF C2 Z", "colours": [{"channel_id": cid, "number": index} for index, cid in enumerate(("dna", "actin"))],
        "heights": {"count": 3, "mode": "projection", "first": 0, "last": 2, "step_um": None}}).model_dump(mode="json"))
    with store.transaction() as conn:
        conn.execute(update(fields).values(image_info=info))
    install_detector(monkeypatch)
    install_compartments(monkeypatch)
    config = {**config, "backgrounds": {}, "measurement": AUTOMATIC}
    nuclei = execute_versioned(store, settings, config, "nuclear")
    shares = {(row["region_id"], row["channel_id"]): row["storage_limit_fraction"] for row in nuclei["field_tables"]["f1"]["rows"]}
    assert shares == {(7, "dna"): 0.5, (7, "actin"): 0.5, (19, "dna"): 0.25, (19, "actin"): 0}
    config["measurement"] = measurement
    assert execute_versioned(store, settings, compartment_config(config), "nucleoli")["field_failures"] == []
    if compartment == "nucleoplasm":
        assert execute_versioned(store, settings, nucleoplasm_of(config), "nucleoplasm")["field_failures"] == []
    output = store.safe_path("export")
    regions.run_region_export(store, {"revision_id": compartment, "workspace_id": "w", "payload": {"include_raw": True}}, output)
    bundle = unpacked(output)
    for cid, planes in zip(("dna", "actin"), stack, strict=True):
        np.testing.assert_array_equal(np.load(bundle / f"masks/f1/saturated-{cid}.npy"), (planes == 4095).any(axis=0))
    assert replay_region_bundle(bundle, bundle / "raw", tmp_path / "replay")["matched_saved_measurements"]
    (bundle / "masks/f1/saturated-dna.npy").unlink()
    with pytest.raises(ValueError, match="region_bundle_file_hash_mismatch"):
        replay_region_bundle(bundle, bundle / "raw", tmp_path / "without")
