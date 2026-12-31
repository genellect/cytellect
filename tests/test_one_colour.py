"""Which colours of several images are one (docs/methods.md, "One colour of many images"): one rule, whatever the order and the IDs."""
import copy
import json
import random

import numpy as np
import pytest
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.descriptive import describe_regions
from cytellect_analysis.older_results import as_before
from cytellect_analysis.one_colour import (
    Image,
    asked_for,
    colours_of,
    common_nuclear,
    known_id,
    name_of,
    of_all,
    offered,
)
from test_experiment_comparison import SELECTION, measured


def image(name, *channels, nuclear=None, **more):
    """``channels``: (ID, name), the name None where nobody gave one."""
    return Image(name, [{"channel_id": cid, "label": called or cid, "stain": called} for cid, called in channels], nuclear, **more)


def classes(images):
    return {(colour.name if not colour.nuclear else "NUCLEI", frozenset(colour.ids.items())) for colour in colours_of(images)}


def together(*names):
    """Which of these names, each in an image of its own, are one colour."""
    found = colours_of([image(str(index), ("c", name)) for index, name in enumerate(names)])
    return sorted(sorted(names[int(fid)] for fid in colour.ids) for colour in found)


@pytest.mark.parametrize("one,other,same", [
    ("NPM1", "npm1", True), ("Ki67", "Ki-67", True), ("EGFP", "GFP", True), ("488", "Alexa 488", True), ("Green", "GFP", True), ("nucleolin", "NCL", True),
    ("NPM1\u6297\u4f53", "anti-NPM1", True), ("NPM1", "Alexa 488 NPM1", True), ("B23", "NPM1 (568)", True), ("EdU 647", "EdU", True),
    ("488", "568", False), ("Red", "GFP", False), ("EdU", "NPM1", False), ("C3", "NPM1", False), ("CD8", "CD4", False), ("p53", "p21", False), ("Red", "NPM1", False),
    ("\u03b1-tubulin", "\u03b2-tubulin", False), ("+", "-", False), ("\u6297\u4f531", "\u6297\u4f532", False), ("Live", "Dead", False), ("NPM1-488", "NPM1-568", False)])
def test_two_names_are_one_colour_only_where_they_say_the_same(one, other, same):
    assert (len(together(one, other)) == 1) == (len(together(other, one)) == 1) == same


def test_a_part_of_a_name_belongs_to_the_one_whole_name_that_it_can_be():
    assert together("488", "NPM1-488", "Green") == [["488", "Green", "NPM1-488"]]
    # Two that it can be: it stands apart, and never makes one of them.
    assert together("488", "NPM1-488", "FBL-488") == [["488"], ["FBL-488"], ["NPM1-488"]]
    assert together("NPM1", "NPM1-488", "NPM1-568") == [["NPM1"], ["NPM1-488"], ["NPM1-568"]]
    assert together("Green", "GFP", "Alexa 488", "NPM1") == [["Alexa 488"], ["GFP"], ["Green"], ["NPM1"]]
    # An image that holds both says that they are two.
    assert len(colours_of([image("a", ("c1", "488"), ("c2", "NPM1-488")), image("b", ("c1", "488")), image("c", ("c1", "NPM1-488"))])) == 2


def test_the_nuclei_are_the_nuclei_and_nothing_else_is():
    """The colours of the third day have each other's IDs."""
    named = [image("1", ("ch1", "DAPI"), ("ch2", "EdU"), nuclear="ch1"), image("2", ("ch1", "Hoechst"), ("ch2", "EdU"), nuclear="ch1"),
             image("3", ("ch1", "EdU"), ("ch2", "DAPI"), nuclear="ch2")]
    assert classes(named) == {("NUCLEI", frozenset({("1", "ch1"), ("2", "ch1"), ("3", "ch2")})), ("EdU", frozenset({("1", "ch2"), ("2", "ch2"), ("3", "ch1")}))}
    unnamed = [image("1", ("ch1", None), ("ch2", None), nuclear="ch1"), image("2", ("ch1", None), ("ch2", None), nuclear="ch1"),
               image("3", ("ch1", None), ("ch2", None), nuclear="ch2")]
    # Nobody knows whether CH1 of that day is what CH2 was before.
    assert classes(unnamed) == {("NUCLEI", frozenset({("1", "ch1"), ("2", "ch1"), ("3", "ch2")})), (None, frozenset({("1", "ch2"), ("2", "ch2")})), (None, frozenset({("3", "ch1")}))}
    for images in (named, unnamed):
        colours, common = colours_of(images), common_nuclear(images)
        assert common == "ch1" and asked_for(colours, images, "ch1", common).nuclear and not asked_for(colours, images, "ch2", common).nuclear
        assert [(cid, colour.nuclear) for cid, colour in offered(images)] == [("ch1", True), ("ch2", False)]
    # The nuclear stain is the nuclear one also where it is called as another colour is elsewhere.
    assert len(colours_of([image("1", ("a", "H2B-GFP"), ("b", "EdU"), nuclear="a"), image("2", ("a", "DAPI"), ("b", "H2B-GFP"), nuclear="a")])) == 3


def test_a_colour_without_a_name_is_known_by_its_place_in_images_taken_alike():
    two = [image(str(n), ("dapi", "DAPI"), ("c2", None), nuclear="dapi") for n in range(2)]
    assert len(colours_of(two)) == 2
    # One colour more: what stands at the second place is not known. A name at the same place says what it is.
    assert len(colours_of([*two, image("x", ("dapi", "DAPI"), ("c2", None), ("c3", None), nuclear="dapi")])) == 4
    known = image("x", ("dapi", "DAPI"), ("c2", "NPM1"), nuclear="dapi")
    assert classes([*two, known]) == {("NUCLEI", frozenset({("0", "dapi"), ("1", "dapi"), ("x", "dapi")})), ("NPM1", frozenset({("0", "c2"), ("1", "c2"), ("x", "c2")}))}
    # Two names at that place say nothing.
    assert len(colours_of([*two, known, image("y", ("dapi", "DAPI"), ("c2", "FBL"), nuclear="dapi")])) == 4


def test_unnamed_colours_are_one_only_where_their_files_name_the_same_stain():
    """The stain in the name of a file with several colours is the name of none of them, and red of one stain is not red of another."""
    def exported(name, stain, *ids, before=False):
        """``before``: as such a picture was read until 2026-12-30, with the stain in the name of each colour."""
        return Image(name, [{"channel_id": cid, "label": f"{stain} {shade}" if before else shade, "stain": None, "identity_source": "filename" if before else "ome_metadata",
                             **({} if before else {"of_file": f"{stain} {shade}"})} for cid, shade in zip(ids, ("Red", "Green"), strict=True)])
    images = [exported("old", "GFP", "gfp", "gfp-2", before=True), exported("new", "GFP", "gfp", "gfp-2"), exported("other", "RFP", "red", "green")]
    assert sorted(sorted(colour.ids.items()) for colour in colours_of(images)) == [
        [("new", "gfp"), ("old", "gfp")], [("new", "gfp-2"), ("old", "gfp-2")], [("other", "green")], [("other", "red")]]
    assert {colour.name for colour in colours_of(images[1:])} == {"Red", "Green"}


def test_equal_numbers_are_decided_by_the_order_on_the_screen_and_images_left_out_by_nobody():
    def shown(*names, **left):
        images = [image(str(n), ("dna", "DAPI"), ("c2", name), nuclear="dna", left_out=str(n) in left.get("out", ())) for n, name in enumerate(names)]
        return asked_for(colours_of(images), images, "c2", common_nuclear(images)).name
    assert shown("EdU", "NPM1") == "EdU" and shown("NPM1", "EdU") == "NPM1" and shown("NPM1", "EdU", "EdU") == "EdU"
    assert shown("NPM1", "EdU", "EdU", out=("1",)) == "NPM1"


def test_every_named_stain_can_be_asked_for_also_where_one_place_holds_two():
    """Two antibodies that were named by hand in one place."""
    images = [image(str(n), ("ch1", None), ("ch2", name), nuclear="ch1") for n, name in enumerate(("NPM1", "NPM1", "NPM1", "FBL", "FBL"))]
    found, colours, common = offered(images), colours_of(images), common_nuclear(images)
    assert [colour.name for _, colour in found] == [None, "NPM1", "FBL"] and [cid for cid, _ in found[:2]] == ["ch1", "ch2"] and len({cid for cid, _ in found}) == 3
    assert [asked_for(colours, images, cid, common).name for cid, _ in found] == [None, "NPM1", "FBL"]
    # The ID holds the name, and stays when more images come.
    more = [*images, *(image(f"x{n}", ("ch1", None), ("ch2", "FBL"), nuclear="ch1") for n in range(3))]
    assert asked_for(colours_of(more), more, found[2][0], "ch1").name == "FBL" and known_id(found[2][0], images[0].channels) and not known_id("ch3--x", images[0].channels)


@pytest.mark.parametrize("version", ["2.1.0", "3.0.0"])
def test_the_rarer_of_two_stains_in_one_place_has_its_own_result(version):
    stains = {f"{group}{n}": "FBL" if n > 1 else "NPM1" for group in VALUES for n in range(4)}
    report, config, asked = saved(VALUES, stains=stains)
    images = [Image(fid, own["image_info"]["channels"], "dna") for fid, own in config["field_snapshot"].items()]
    for cid, colour in offered(images):
        if not colour.nuclear:
            _, result = compared(report, config, asked, cid, version)
            held = {fid for fid, name in stains.items() if name == colour.name}
            assert {row["field_id"] for row in result["plot_data"]} == held and {row["channel_id"] for row in result["plot_data"]} == {"actin"} and result["channel"]["stain"] == colour.name
            assert [item["stain"] for item in result["other_stains"]] == [{"FBL": "NPM1", "NPM1": "FBL"}[colour.name]]


def test_an_experiment_whose_other_group_has_another_stain_is_left_out_and_the_others_are_compared():
    report, config, asked = saved(VALUES, stains={"drug3": "NPM1"})
    found, result = compared(report, config, asked, "actin", "2.1.0")
    assert {row["field_id"] for row in result["plot_data"]} == {f"{group}{n}" for group in VALUES for n in range(3)} and len(found[1]) == 1
    assert result["other_stains"] == [{"channel_id": "actin", "stain": "NPM1", "field_ids": ["drug3"]}, {"channel_id": "actin", "stain": None, "unpaired": True, "field_ids": ["DMSO3"]}]
    assert {row["field_id"] for row in compared(report, config, asked, "actin", "3.0.0")[1]["plot_data"]} == {fid for fid in report["field_tables"]} - {"drug3"}


SPELT = {"NPM1": ["NPM1", "npm1", "B23"], "EdU": ["EdU", "edu", "Ed-U"], "488": ["488", "488 nm"], "NPM1-488": ["NPM1-488", "npm1 (488)", "488 anti-NPM1"], "Green": ["Green", "green"],
         "FBL-568": ["FBL-568", "fibrillarin 568"], None: [None]}


@pytest.mark.parametrize("seed", range(300))
def test_the_order_the_ids_and_the_spelling_change_nothing(seed):
    rng = random.Random(seed)
    ids, whole = ["c1", "c2", "c3", "c4"], rng.random() < .5
    names = [name for name in SPELT if name is not None] if whole else [*SPELT, None, None]
    truth = []
    for number in range(rng.randint(2, 7)):
        own = rng.sample(ids, rng.randint(2, 4))
        truth.append((str(number), [(cid, name) for cid, name in zip(own, [rng.choice(["DAPI", "Hoechst"]), *rng.sample(names, len(own) - 1)], strict=True)], rng.random() < .85))

    def parted(images, back):
        found = colours_of(images)
        assert all(len({fid for fid in colour.ids}) == len(colour.channels) for colour in found)  # never two of one image
        assert sum(len(colour.ids) for colour in found) == sum(len(one.channels) for one in images)
        assert sum(colour.nuclear for colour in found) == 1
        return {(colour.nuclear, frozenset((back[fid], *own[fid][cid]) for fid, cid in colour.ids.items())) for colour in found}

    def drawn(rename, fids, shuffle):
        images, own, back = [], {}, dict(zip(fids, [name for name, _, _ in truth], strict=True))
        for fid, (_, channels, _) in zip(fids, truth, strict=True):
            to = rename()
            own[fid] = {to[cid]: (cid, name) for cid, name in channels}
            pairs = [(to[cid], rng.choice(SPELT.get(name, [name])) if shuffle else name) for cid, name in channels]
            nuclear = pairs[0][0]
            if shuffle:
                rng.shuffle(pairs)
            images.append(image(fid, *pairs, nuclear=nuclear))
        if shuffle:
            rng.shuffle(images)
        return images, own, back
    images, own, back = drawn(lambda: dict(zip(ids, ids, strict=True)), [name for name, _, _ in truth], False)
    expected = parted(images, back)
    same = dict(zip(ids, rng.sample(["k", "l", "m", "n"], 4), strict=True))
    for _ in range(3):
        # Where every colour has a name, each image may call them as it likes; without one the ID is the place.
        rename = (lambda: dict(zip(ids, rng.sample(ids, 4), strict=True))) if whole else (lambda: same)
        images, own, back = drawn(rename, [f"f{number}" for number in rng.sample(range(100), len(truth))], True)
        assert parted(images, back) == expected


def saved(values, swapped=(), stains=None, left=None):
    """A saved set of nuclei with the measured colour "actin" and that of the nuclei "dna"; in ``swapped`` images each has the ID of the other."""
    report, config, asked = measured(values, control="DMSO")
    report["recipe"] = config["recipe"] = {**config["recipe"], "source": "stardist_nuclear", "defining_channel_id": "dna", "nuclear_role_source": "recorded_stain", "version": "1.2.0",
                                           "detector": {"model": "Versatile (fluorescent nuclei)"}}
    for fid, table in report["field_tables"].items():
        table["region_set"].update(source="stardist_nuclear", defining_channel_id="dna")
        stain = (stains or {}).get(fid, "EdU")
        for channels in ([item["channel"] for item in table["channel_provenance"]], config["field_snapshot"][fid]["image_info"]["channels"]):
            channels[0].update(stain=stain, label=stain or "actin")
        for row in table["rows"]:
            if row["channel_id"] == "dna":
                row.update({name: row[name] * 10 for name in ("mean", "median", "integrated")})
        if fid in swapped:
            other = {"actin": "dna", "dna": "actin"}
            table["region_set"]["defining_channel_id"] = "actin"
            for own in [*(item["channel"] for item in table["channel_provenance"]), *config["field_snapshot"][fid]["image_info"]["channels"], *table["rows"]]:
                own["channel_id"] = other[own["channel_id"]]
                if "label" in own and own["stain"] is None:
                    own["label"] = own["channel_id"]
    if swapped:
        report["nuclear_channels"] = config["nuclear_channels"] = dict.fromkeys(swapped, "actin")
    return report, config, asked


VALUES = {"DMSO": [1, 2, 3.5, 3], "drug": [4, 6, 9, 7]}
OLD = {"mode": "region-experimental-unit", "version": "2.1.0", "conditions": ["DMSO", "drug"], "acquisition_review": {"basis": "file-records", "version": "acquisition-record/1.0.0"},
       "design": {"kind": "paired", "runs": "separate", "unit_definition": "culture", "pairing_basis": "p"}, "comparison_family": {"family_id": "f", "kind": "planned", "contrasts": [["drug", "DMSO"]]}, "test": "paired-t"}


def compared(report, config, asked, channel, version, metric="mean"):
    selection = {**SELECTION, "metric": metric, "channel_id": channel}
    result = analyze_region_comparison(report, config, {**(asked if version == "3.0.0" else OLD), "selection": selection})
    return ({(row["condition"], row["experimental_unit"]): round(row["value"], 9) for row in result["unit_summary"]}, [round(row["p_value"], 9) for row in result["comparisons"]],
            result["channel"]["stain"], result["acquisition"]["test_withheld"]), result


@pytest.mark.parametrize("version", ["2.1.0", "3.0.0"])
def test_no_figure_of_a_stain_holds_the_nuclei_of_another_day(version):
    plain, day = saved(VALUES), ("DMSO3", "drug3")
    swapped = saved(VALUES, swapped=day)
    for channel in ("actin", "dna"):
        (expected, _), (found, result) = compared(*plain, channel, version), compared(*swapped, channel, version)
        assert found == expected and "other_stains" not in result
        assert {source["field_id"] for source in result["source_fields"] if source.get("measured_channel_id")} == {*day}
    # Without a name nobody knows that it is the same colour: these images are left out, and it is said. The nuclei stay compared.
    unnamed = saved(VALUES, swapped=day, stains=dict.fromkeys([f"{group}{n}" for group in VALUES for n in range(4)]))
    (values, *_), result = compared(*unnamed, "actin", version)
    assert {(row["field_id"]) for row in result["plot_data"]} == {f"{group}{n}" for group in VALUES for n in range(3)} and max(values.values()) < 100
    assert result["other_stains"] == [{"channel_id": "actin", "stain": None, "unnamed": True, "field_ids": [*day]}]
    assert compared(*unnamed, "dna", version)[0] == compared(*plain, "dna", version)[0]
    shown = describe_regions(unnamed[0], unnamed[1]["field_snapshot"], {"mode": "descriptive", "selection": {**SELECTION, "metric": "mean", "channel_id": "actin"}})
    assert {row["field_id"] for row in shown["plot_data"]} == {row["field_id"] for row in result["plot_data"]} and shown["other_stains"] == result["other_stains"]


@pytest.mark.parametrize("seed", range(12))
def test_a_result_is_the_same_whatever_the_images_and_colours_are_numbered(seed):
    rng, fids = random.Random(seed), [f"{group}{n}" for group in VALUES for n in range(4)]
    stains = {fid: rng.choice(["EdU", "EdU", "NPM1", "NPM1-488"]) for fid in fids}
    swapped = rng.sample(fids, rng.randint(1, 3))
    first = next((fid for fid in fids if fid not in swapped))
    order = rng.sample(fids, len(fids))
    results = []
    for turn in range(3):
        report, config, asked = saved(VALUES, swapped=swapped, stains=stains)
        report["image_order"] = config["image_order"] = order
        to = dict(zip(fids, [f"x{n}" for n in rng.sample(range(100, 999), len(fids))] if turn else fids, strict=True))
        metadata = {to[fid]: copy.deepcopy(config["field_snapshot"][fid]["metadata"]) for fid in fids}
        text = json.dumps([report, config])
        for fid in fids:
            text = text.replace(f'"{fid}"', f'"{to[fid]}"')
        report, config = json.loads(text)
        config["field_ids"] = sorted(config["field_ids"])
        for fid, own in metadata.items():
            config["field_snapshot"][fid]["metadata"] = own
        for version in ("2.1.0", "3.0.0"):
            try:
                found, result = compared(report, config, asked, "actin", version)
            except ValueError as problem:
                results.append((version, str(problem)))
                continue
            back = {own: fid for fid, own in to.items()}
            results.append((version, found, sorted((item["stain"] or "", sorted(back[fid] for fid in item["field_ids"])) for item in result.get("other_stains", []))))
    assert first and results[:2] == results[2:4] == results[4:]


def test_a_gate_reads_the_same_colour_in_every_image():
    """Who counts by the brightness of a stain, where that stain has the ID of the nuclei on one day; also where the measured colour is missing somewhere."""
    gate = {"version": "1.1.0", "gate_protocol": "gfp-gate/3.0.0", "gfp_channel_id": "actin", "method": "manual", "threshold": 23.0, "keep": "positive"}
    selection = {**SELECTION, "metric": "mean", "channel_id": "dna", "gfp_gate": gate}

    def kept(report, config, _):
        found = describe_regions(report, config["field_snapshot"], {"mode": "descriptive", "selection": selection})
        return {(row["field_id"], row["region_id"]): (row["value"], row["gfp_mean"]) for row in found["plot_data"]}
    plain, swapped = kept(*saved(VALUES)), kept(*saved(VALUES, swapped=("DMSO3", "drug3")))
    assert plain == swapped and 0 < len(plain) < 16 and all(23 < seen < 100 for _, seen in plain.values())


def test_a_result_names_a_stain_as_most_of_its_images_do():
    def of(*stains):
        return of_all([{"channel_id": f"c{index}", "label": stain or "c", "stain": stain} for index, stain in enumerate(stains)])["stain"]
    assert of(None, "DAPI", "dapi", "DAPI") == "DAPI" and of("Hoechst", None, "dapi") == "dapi or Hoechst" and of(None, None) is None
    with as_before():  # results of earlier versions took the first image
        assert of("dapi", "DAPI") == "dapi"


def test_names_keep_what_tells_them_apart():
    assert name_of("NPM1 (488)") == name_of("npm1-488") != name_of("NPM1") and name_of("488").lines == {"488"} and name_of("Green").shade == "green"
    assert name_of("\u6297\u4f53") == name_of("\u6297\u4f53") != name_of("\u4e00\u6b21\u6297\u4f53")
    assert np.all([not name_of(text).part_of(name_of(text)) for text in ("488", "Green", "NPM1", "NPM1-488", "\u6297\u4f53")])
