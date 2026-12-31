"""The same stain has one id in every field of a workspace, whatever the order of the colours in the files; two stains never
share one; and where only the order can say it, the field says that it was so."""
import pytest
from cytellect_analysis.colour_identity import (
    Colour,
    KnownColours,
    marker_of,
    name_in,
    related,
    stain_of,
)


def named(*names):
    return [Colour(name=name) for name in names]


def ids(known, colours):
    return [name for name, _ in known.identify(colours)]


def test_files_that_hold_their_colours_in_another_order():
    known = KnownColours()
    assert known.identify(named("DAPI", "GFP")) == [("dapi", "new"), ("gfp", "new")]
    assert known.identify(named("GFP", "DAPI")) == [("gfp", "name"), ("dapi", "name")]
    # One colour more, wherever it stands, and one less; and images that are added later.
    assert known.identify(named("Cy5", "GFP", "DAPI")) == [("cy5", "new"), ("gfp", "name"), ("dapi", "name")]
    assert known.identify(named("GFP")) == [("gfp", "name")]
    assert ids(known, named("DAPI", "Cy5")) == ["dapi", "cy5"]


@pytest.mark.parametrize(("text", "word"), [
    ("Alexa Fluor 488", "alexa488"), ("AF488", "alexa488"), ("Alexa 488 antibody", "alexa488"), ("a488", "alexa488"), ("ALEXA 488", "alexa488"),
    ("Leica/ALEXA 568", "alexa568"), ("SD DAPI", "dapi"), ("DAPI (405) CH1", "dapi"), ("Hoechst 33342", "hoechst"), ("EGFP", "gfp"), ("Cy3", "cy3"),
    ("TxRed", "texasred"), ("TexasRed", "texasred"), ("Texas Red", "texasred"), ("mCherry", "mcherry"), ("dTomato", "tomato"), ("DRAQ5", "draq5"),
    ("DAPI, GFP", None), ("CH1", None), ("", None), (None, None), ("NPM1", None)])
def test_the_ways_to_write_a_stain(text, word):
    assert stain_of(text) == word


def test_a_name_that_is_no_known_stain_still_tells_two_colours_apart():
    known = KnownColours()
    assert ids(known, named("DAPI", "NPM1")) == ["dapi", "npm1"]
    assert known.identify(named("npm 1", "FBL", "dapi")) == [("npm1", "name"), ("fbl", "new"), ("dapi", "name")]


def test_two_stains_never_share_an_id():
    known = KnownColours()
    known.identify(named("DAPI", "GFP"))
    # As many colours, in the same places, and another stain in the second.
    assert known.identify(named("DAPI", "Cy3")) == [("dapi", "name"), ("cy3", "new")]
    assert known.identify([Colour(dye="Alexa Fluor 405", excitation_nm=405), Colour(name="GFP")]) == [("alexa405", "new"), ("gfp", "name")]
    # Light through the sample is none of the stains, whatever its place.
    assert known.identify([Colour(name="T PMT", transmitted=True), Colour(name="GFP")]) == [("transmitted", "new"), ("gfp", "name")]
    assert known.identify([Colour(name="DAPI"), Colour(name="TD1", transmitted=True)]) == [("dapi", "name"), ("transmitted", "name")]


def test_a_dye_counts_before_the_name_of_the_detector():
    known = KnownColours()
    assert ids(known, [Colour("CH1", "DAPI"), Colour("CH3", "Alexa Fluor 546"), Colour("CH3", "Alexa Fluor 633")]) == ["dapi", "alexa546", "alexa633"]
    assert known.identify([Colour("CH2", "Alexa Fluor 633"), Colour("CH1", "Alexa Fluor 546")]) == [("alexa633", "name"), ("alexa546", "name")]


def test_wavelengths_where_a_name_is_missing():
    known = KnownColours()
    known.identify([Colour("CH1", "DAPI", 405), Colour("CH2", "Alexa Fluor 488", 488)])
    assert known.identify([Colour("Ch1-T1", None, 488), Colour("Ch1-T2", None, 405)]) == [("alexa488", "wavelength"), ("dapi", "wavelength")]
    # Another light is another stain, also in the same place under the same number.
    assert known.identify([Colour("CH1", None, 405), Colour("CH2", None, 561)]) == [("dapi", "wavelength"), ("ch2", "new")]


def test_files_that_only_count_their_colours():
    known = KnownColours()
    assert known.identify(named("CH1", "CH2")) == [("ch1", "new"), ("ch2", "new")]
    assert known.identify(named("CH2", "CH1")) == [("ch2", "number"), ("ch1", "number")]
    assert known.identify(named("CH2", "CH3")) == [("ch2", "number"), ("ch3", "new")]
    # Another way to count says nothing about which is which: the order does.
    assert known.identify(named("ch00", "ch01")) == [("ch00", "new"), ("ch01", "new")]
    assert known.identify(named("w1", "w2")) == [("ch1", "position"), ("ch2", "position")]


def test_the_order_decides_only_where_a_file_says_nothing_and_the_field_says_so():
    known = KnownColours()
    assert known.identify([Colour(), Colour()]) == [("c1", "new"), ("c2", "new")]
    assert known.identify([Colour(), Colour()]) == [("c1", "position"), ("c2", "position")]
    # A colour that a file names is never matched by the order to one without a name, and none without a name to one that has one.
    assert known.identify(named("Cy3", "DAPI")) == [("cy3", "new"), ("dapi", "new")]
    assert known.identify([Colour(), Colour()]) == [("c1", "position"), ("c2", "position")]
    assert known.identify([Colour("DAPI"), Colour()]) == [("dapi", "name"), ("c2-2", "new")]
    # Another number of colours says nothing about which is which.
    assert known.identify([Colour(), Colour(), Colour()]) == [("c1-2", "new"), ("c2-3", "new"), ("c3", "new")]


def test_of_one_colour_alone_there_is_no_order():
    known = KnownColours()
    known.identify(named("DAPI"))
    # It is none that has a name, and all that say nothing are one.
    assert [known.identify([Colour()]) for _ in range(2)] == [[("c1", "new")], [("c1", "position")]]
    assert known.identify(named("CH1")) == [("ch1", "new")] and known.identify([Colour(excitation_nm=561)]) == [("c1-2", "new")]


def test_two_colours_of_one_name_keep_their_places():
    known = KnownColours()
    assert ids(known, named("Brightfield", "Brightfield")) == ["brightfield", "brightfield-2"]
    assert ids(known, named("Brightfield", "Brightfield")) == ["brightfield", "brightfield-2"]


def test_the_order_is_no_evidence_against_what_is_known():
    known = KnownColours()
    known.identify(named("Green", "Blue"))  # LAS X, where nobody chose a dye
    # DAPI is not what is shown in green, whatever its place.
    assert known.identify(named("DAPI", "Alexa Fluor 488")) == [("dapi", "new"), ("alexa488", "new")]
    assert known.identify(named("Alexa Fluor 488", "DAPI")) == [("alexa488", "name"), ("dapi", "name")]
    # A field with a colour that the other one does not have is of another kind: its order says nothing.
    known = KnownColours()
    known.identify([Colour(), Colour()])
    known.identify(named("DAPI", "GFP", "Cy5"))
    assert known.identify(named("DAPI", "FBL")) == [("dapi", "name"), ("fbl", "new")]
    assert known.identify([Colour("DAPI"), Colour("GFP"), Colour()]) == [("dapi", "name"), ("gfp", "name"), ("c3", "new")]


def test_two_recorded_names_that_differ_never_share_an_id():
    """A word is no number of a detector because it ends in one, and what a dye was bound to is a part of its name."""
    known = KnownColours()
    markers = "CD3 CD4 CD8 CD11 CD20 CD31 CD138 CDC42 CDC20 CDT1 SMC1 SMC3 WT1 FLT1 SDC1 EXT1 EMC2 C3 C4 T7 Live Dead NPM1 FBL PD-L1 Ki-67 p53 p21 H3K9me3 H3K27me3".split()
    found = [ids(known, named("DAPI", marker))[1] for marker in markers]
    assert len({*found, "dapi"}) == len(markers) + 1 and all(Colour(marker, among_names=True).stain for marker in markers)
    assert ids(known, named("Ki67", "DAPI", "PDL1")) == [found[markers.index("Ki-67")], "dapi", found[markers.index("PD-L1")]]
    for first, second in ((Colour("NPM1-AF488"), Colour("FBL-AF488")), (Colour("GFP-NPM1"), Colour("FBL-GFP")),
                          (Colour("NPM1", "Alexa Fluor 488"), Colour("FBL", "Alexa Fluor 488")), (Colour("AF488"), Colour("NPM1-AF488"))):
        known = KnownColours()
        assert known.identify([Colour("DAPI"), first])[1][0] != known.identify([Colour("DAPI"), second])[1][0]
    # The same name in another order of its parts, with the track of its microscope, and in short as the makers write it.
    known = KnownColours()
    known.identify([Colour("GFP-NPM1"), Colour("Hoechst 33342")])
    assert [how for _, how in known.identify([Colour("NPM1-EGFP-T2"), Colour("H3342-T3", "Hoechst 33342")])] == ["name"] * 2


@pytest.mark.parametrize(("dye", "names"), [
    ("Alexa Fluor 594", ("ER", "AR", "PR", "AXL", "LXR", "FXR", "LAR", "EXO1", "LEF1")), ("Texas Red", ("TEAD", "TEAD1", "TAX", "RAD")),
    ("Rhodamine", ("RHOA", "RHOB", "RHOD", "RAN")), ("DyLight 488", ("DLG", "DLG1", "DIG")), ("Alexa Fluor 488", ("AURKA", "ALX", None))])
def test_what_a_dye_was_bound_to_counts_however_short_its_name_is(dye, names):
    """The letters of a receptor may all occur in the name of its dye."""
    known = KnownColours()
    found = [known.identify([Colour("DAPI", "DAPI"), Colour(name, dye)])[1] for name in names]
    assert len({one for one, _ in found}) == len(names) and {how for _, how in found} == {"new"}
    # And each of them is found again.
    assert [known.identify([Colour(name, dye), Colour("DAPI", "DAPI")])[0] for name in names] == [(one, "name") for one, _ in found]


def test_two_colours_of_one_name_are_known_by_their_light_in_whatever_order_they_come():
    """One stain in two lights, or two detectors behind it: a file may call both the same."""
    first, second = Colour("DAPI", None, 405), Colour("DAPI", None, 488)
    known = KnownColours()
    assert known.identify([first, second]) == [("dapi", "new"), ("dapi-2", "new")]
    assert known.identify([second, first]) == [("dapi-2", "name"), ("dapi", "name")]
    # Without a light, by how each of them is written.
    first, second = Colour("GFP low", "EGFP"), Colour("GFP high", "EGFP")
    known = KnownColours()
    names = [name for name, _ in known.identify([first, second])]
    assert [name for name, _ in known.identify([second, first])] == names[::-1]


def test_numbers_count_where_a_file_has_no_names():
    assert KnownColours().identify(named("C1", "C2", "C3")) == [("c1", "new"), ("c2", "new"), ("c3", "new")]
    assert Colour("C3").stain is None and Colour("Live").stain is None and Colour("Ch2-T1").stain is None and Colour("OP4CH").stain is None
    assert all(Colour(text).stain is None for text in ("CH1_Projection", "3D SIM 640", "Red camera", "ch1sk1fk1fl1", "Fluorescence", "ch 0", "Rainbow"))


def test_recorded_light_decides_before_the_order():
    known = KnownColours()
    first, second = Colour("GFP", None, 488), Colour("GFP", None, 561)  # one name twice in a file
    assert ids(known, [first, second]) == ["gfp", "gfp-2"] and ids(known, [second, first]) == ["gfp-2", "gfp"] and ids(known, [second]) == ["gfp-2"]
    # Where the light is the same, the way in which they are written.
    known = KnownColours()
    dye = "Alexa Fluor 488"
    assert ids(known, [Colour("CH2", dye), Colour("CH3", dye)]) == ["alexa488", "alexa488-2"] and ids(known, [Colour("CH3", dye), Colour("CH2", dye)]) == ["alexa488-2", "alexa488"]


def said(known, *colours):
    return known.identify([Colour(name, called=called) for name, called in colours])


def test_a_stain_in_the_name_of_a_file_of_several_colours_tells_such_files_apart_and_names_none():
    known = KnownColours()
    assert said(known, (None, "GFP"), (None, "GFP")) == [("c1", "new"), ("c2", "new")]
    assert said(known, (None, "GFP"), (None, "GFP")) == [("c1", "position"), ("c2", "position")]
    # Another stain, and none: without the names they would have gone with those by their order.
    assert said(known, (None, "RFP"), (None, "RFP")) == [("c1-2", "apart"), ("c2-2", "apart")]
    assert said(known, (None, None), (None, None)) == [("c1-3", "apart"), ("c2-3", "apart")]
    assert said(known, (None, "RFP"), (None, "RFP")) == [("c1-2", "position"), ("c2-2", "position")]
    # A colour that is named by its own record is none of these, and DAPI is not Hoechst when nobody knows which colour it is.
    assert said(known, ("GFP", None), ("Cy5", None)) == [("gfp", "new"), ("cy5", "new")]
    known = KnownColours()
    assert [how for called in ("DAPI", "Hoechst") for _, how in said(known, *((None, called),) * 2)] == ["new"] * 2 + ["apart"] * 2


@pytest.mark.parametrize(("names", "how"), [(("Ch1", "Ch2"), "number"), (("Red", "Green"), "shade")])
def test_numbers_and_shades_join_only_files_that_name_the_same(names, how):
    known = KnownColours()
    for stain, found in (("GFP", "new"), ("RFP", "apart"), ("GFP", how)):
        assert [one for _, one in said(known, *((name, f"{stain} {name}") for name in names))] == [found] * 2
    # In whatever order they come.
    assert said(known, *((name, f"GFP {name}") for name in names[::-1])) == [(names[1].lower(), how), (names[0].lower(), how)]


def test_the_wavelengths_go_before_the_names_of_the_files():
    known = KnownColours()
    known.identify([Colour(None, None, 405, called="GFP"), Colour(None, None, 488, called="GFP")])
    assert known.identify([Colour(None, None, 488, called="RFP"), Colour(None, None, 405, called="RFP")]) == [("c2", "wavelength"), ("c1", "wavelength")]


def test_the_same_stain_joins_nothing_that_the_files_themselves_tell_apart():
    """Another detector, another light, and another number of colours."""
    known = KnownColours()
    assert said(known, ("Ch1", "GFP Ch1"), ("Ch2", "GFP Ch2")) == [("ch1", "new"), ("ch2", "new")]
    assert said(known, ("Ch2", "GFP Ch2"), ("Ch3", "GFP Ch3")) == [("ch2", "number"), ("ch3", "new")]
    known = KnownColours()
    first, second = ([Colour(None, None, light, called="GFP") for light in lights] for lights in ((405, 488), (561, 640)))
    assert known.identify(first) == [("c1", "new"), ("c2", "new")] and known.identify(second) == [("c1-2", "new"), ("c2-2", "new")]
    assert known.identify(first[::-1]) == [("c2", "position"), ("c1", "position")]
    known = KnownColours()
    assert said(known, *((None, "GFP"),) * 2) == [("c1", "new"), ("c2", "new")] and said(known, *((None, "GFP"),) * 3) == [("c1-2", "new"), ("c2-2", "new"), ("c3", "new")]
    # The same of an analysis that was read earlier.
    known = KnownColours()
    known.add_field(field_before(("GFP Ch1", "GFP Ch2"), ("gfp", "gfp-2")))
    assert said(known, ("Ch2", "GFP Ch2"), ("Ch3", "GFP Ch3")) == [("gfp-2", "number"), ("ch3", "new")]


@pytest.mark.parametrize(("one", "other"), [("100ms", "200ms"), ("20x", "40x"), ("488nm", "490nm"), ("488", "490"), ("ex488", "ex490"), ("50um", "80um"), ("2D", "3D")])
def test_how_an_image_was_taken_is_no_number_of_a_detector(one, other):
    known = KnownColours()
    first = said(known, *((f"{name} {one}", f"GFP {name} {one}") for name in ("Ch1", "Ch2")))
    second = said(known, *((f"{name} {other}", f"GFP {name} {other}") for name in ("Ch1", "Ch2")))
    assert [how for _, how in first] == ["new"] * 2 and [name for name, _ in second] == [name for name, _ in first]
    # Another detector stays another one.
    assert said(known, *((f"{name} {other}", f"GFP {name} {other}") for name in ("Ch2", "Ch3")))[1][0] not in [name for name, _ in first]


def field_before(names, ids, source="filename", files=1):
    """A field as it was saved before 2026-12-30."""
    return {"channels": [{"channel_id": one, "label": name, "stain": None, "identity_source": source} for one, name in zip(ids, names, strict=True)],
            "reading": {"colours": [{"channel_id": one, "name": name} for one, name in zip(ids, names, strict=True)], "files": files}}


def test_the_colours_of_an_analysis_that_is_there_are_found_again():
    for names, ids, now in ((("GFP", "GFP"), ("gfp", "gfp-2"), (None, None)), (("GFP Ch1", "GFP Ch2"), ("gfp", "gfp-2"), ("Ch1", "Ch2")),
                            (("DAPI Red", "DAPI Green", "DAPI Blue"), ("dapi", "dapi-2", "dapi-3"), ("Red", "Green", "Blue")),
                            (("EdU Red", "EdU Green", "EdU Blue"), ("edured", "edugreen", "edublue"), ("Red", "Green", "Blue"))):
        known = KnownColours()
        known.add_field({**field_before(names, ids), "given": {ids[1]: {"role": "nuclear", "stain": "Lamin"}}})
        assert [one for one, _ in said(known, *zip(now, names, strict=True))] == [*ids]
        other = [name.replace(names[0].split()[0], "RFP") for name in names]
        assert {how for _, how in said(known, *zip(now, other, strict=True))}.isdisjoint(("position", "number", "shade"))
    # One colour has a name of its own.
    known, before = KnownColours(), field_before(("DAPI", "GFP"), ("dapi", "gfp"))
    before["channels"][0]["identity_source"] = "ome_metadata"
    known.add_field(before)
    assert said(known, ("DAPI", None), (None, "GFP")) == [("dapi", "name"), ("gfp", "position")]
    # Two files with a colour each: these are names.
    known = KnownColours()
    known.add_field(field_before(("DAPI", "GFP"), ("dapi", "gfp"), files=2))
    assert known.identify([Colour("GFP"), Colour("DAPI")]) == [("gfp", "name"), ("dapi", "name")]


def test_exported_colours_are_their_own():
    known = KnownColours()
    known.identify(named("Red", "Green", "Blue"))
    assert known.identify(named("Blue")) == [("blue", "shade")]
    assert related(Colour(name="Green"), Colour(name="GFP")) == "unknown"


def test_the_shade_in_which_a_stain_is_shown_is_said_and_that_of_a_bright_picture_is_none():
    """A picture that was exported in the colours of the screen goes with the stains that are shown in them, and that is no name. The
    red of a photograph is no stain, whichever came first."""
    lif = [Colour("Blue", "DAPI"), Colour("Green", "Alexa Fluor 488"), Colour("Gray", "Alexa Fluor 647")]
    photograph = [Colour(shade, bright=True) for shade in ("Red", "Green", "Blue")]
    known = KnownColours()
    assert ids(known, lif) == ["dapi", "alexa488", "alexa647"]
    for _ in range(2):  # the second one is no more certain than the first
        assert known.identify(named("Red", "Green", "Blue")) == [("red", "new" if _ == 0 else "shade"), ("alexa488", "shade"), ("dapi", "shade")]
    assert known.identify(photograph) == [("red-2", "new"), ("green", "new"), ("blue", "new")]
    assert ids(known, photograph) == ["red-2", "green", "blue"] and ids(known, lif) == ["dapi", "alexa488", "alexa647"]
    known = KnownColours()
    assert ids(known, photograph) == ["red", "green", "blue"] and ids(known, lif) == ["dapi", "alexa488", "alexa647"]
    # Also as they are saved.
    saved = [{"channel_id": name, "name": shade} for name, shade in (("red", "Red"), ("green", "Green"), ("blue", "Blue"))]
    for bright, expected in ((True, ["dapi", "alexa488", "alexa647"]), (False, ["blue", "green", "alexa647"])):
        known = KnownColours()
        known.add_field({"channels": saved, "reading": {"colours": saved, "bright_ground": bright}})
        assert ids(known, lif) == expected


def test_what_is_saved_with_a_field_is_enough_to_know_its_colours_again():
    known = KnownColours()
    known.add_field({"channels": [{"channel_id": "c1", "label": "c1", "stain": None}, {"channel_id": "c2", "label": "Hoechst 33342", "stain": "Hoechst 33342"}]})
    known.add_field({"channels": [{"channel_id": "x", "label": "Channel 1", "stain": None}], "reading": {"colours": [
        {"channel_id": "x", "number": 0, "name": "Ch1", "excitation_nm": 561.0}]}})
    assert known.identify([Colour("Hoechst"), Colour("y", None, 561)]) == [("c2", "name"), ("x", "wavelength")]


def test_names_that_no_id_can_hold():
    for name in ids(KnownColours(), named("核", "488/640_50um_1x", "x" * 200, "..")):
        assert name and len(name) <= 80 and set(name) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")


def test_the_stains_of_the_nuclei_share_an_id_and_each_keeps_its_name():
    known = KnownColours()
    assert known.identify(named("DAPI", "NPM1")) == [("dapi", "new"), ("npm1", "new")]
    assert known.identify(named("NPM1", "Hoechst 33342")) == [("npm1", "name"), ("dapi", "nuclear")]
    # Where a file has two of them, each goes with its own kind; and no other stain goes with one of the nuclei.
    assert known.identify(named("Hoechst", "DRAQ5", "FBL")) == [("dapi", "name"), ("draq5", "new"), ("fbl", "new")]
    assert known.identify(named("DRAQ5", "DAPI")) == [("draq5", "name"), ("dapi", "name")]


def test_what_the_researcher_said_of_a_colour_is_known_too():
    first = {"channels": [{"channel_id": "c1", "label": "c1", "stain": None}, {"channel_id": "c2", "label": "c2", "stain": None}]}
    known = KnownColours()
    known.add_field({**first, "given": {"c1": {"stain": None, "role": "measure"}, "c2": {"stain": None, "role": "nuclear"}}})
    assert known.identify(named("DAPI", "NPM1")) == [("c2", "nuclear"), ("npm1", "new")]
    known = KnownColours()
    known.add_field({**first, "given": {"c1": {"stain": "NPM1", "role": "measure"}, "c2": {"stain": "Hoechst", "role": "nuclear"}}})
    assert known.identify(named("DAPI", "NPM1")) == [("c2", "nuclear"), ("c1", "name")]


def test_a_name_that_the_researcher_gave_does_not_part_the_images_of_one_microscope():
    known = KnownColours()
    known.add_field({"channels": [{"channel_id": "c1", "label": "c1", "stain": None}, {"channel_id": "c2", "label": "c2", "stain": None}],
                     "given": {"c1": {"stain": "DAPI", "role": "nuclear"}, "c2": {"stain": "NPM1", "role": "measure"}}})
    assert known.identify([Colour(), Colour()]) == [("c1", "position"), ("c2", "position")]


def test_a_name_is_what_somebody_wrote_and_no_number():
    def of(label, stain=None, source="ome_metadata", name="c2"):
        return name_in({"channel_id": name, "label": label, "stain": stain, "identity_source": source})
    assert [of(label) for label in ("c2", "CH2", "C3", "ch1sk1fk1fl1", "Cam1")] == [None] * 5 and of("CH1", "CH1") is None
    assert (of("EdU"), of("488"), of("Green"), of("c2", "C3")) == ("EdU", "488", "Green", "C3")
    # An ID that was made of the name in the file says it, too; one that stands for nothing does not.
    assert of("edu", source="filename", name="edu") == "edu" and of("edu", source="unresolved", name="edu") is None


def test_a_marker_is_known_beside_the_dye_that_a_record_writes_behind_it():
    """As in nucleolar-definition.test.ts: both sides read the same names."""
    assert [marker_of(name) for name in ("NCL (Opal 570)", "FBL (Opal 570)", " npm1 ", "CD8", "(Opal 520)", None)] == ["ncl", "fbl", "npm1", "cd8", "", ""]
