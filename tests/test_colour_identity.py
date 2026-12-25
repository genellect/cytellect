"""The same stain has one id in every field of a workspace, whatever the order of the colours in the files; two stains never
share one; and where only the order can say it, the field says that it was so."""
import pytest
from cytellect_analysis.colour_identity import Colour, KnownColours, related, stain_of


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
    # "Cy3" in one file, no name in another, as many colours: by the order. From then on the id is known as Cy3.
    assert known.identify(named("Cy3", "DAPI")) == [("c1", "position"), ("c2", "position")]
    assert known.identify(named("DAPI", "Cy3")) == [("c2", "name"), ("c1", "name")]
    assert known.identify(named("GFP", "DAPI")) == [("gfp", "new"), ("c2", "name")]
    # Another number of colours says nothing about which is which.
    assert known.identify([Colour(), Colour(), Colour()]) == [("c1-2", "new"), ("c2-2", "new"), ("c3", "new")]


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
    assert known.identify([Colour("DAPI"), Colour("GFP"), Colour()]) == [("dapi", "name"), ("gfp", "name"), ("cy5", "position")]


def test_exported_colours_are_their_own():
    known = KnownColours()
    known.identify(named("Red", "Green", "Blue"))
    assert known.identify(named("Blue")) == [("blue", "name")]
    assert related(Colour(name="Green"), Colour(name="GFP")) == "unknown"


def test_what_is_saved_with_a_field_is_enough_to_know_its_colours_again():
    known = KnownColours()
    known.add_field({"channels": [{"channel_id": "c1", "label": "c1", "stain": None}, {"channel_id": "c2", "label": "Hoechst 33342", "stain": "Hoechst 33342"}]})
    known.add_field({"channels": [{"channel_id": "x", "label": "Channel 1", "stain": None}], "reading": {"colours": [
        {"channel_id": "x", "number": 0, "name": "Ch1", "excitation_nm": 561.0}]}})
    assert known.identify([Colour("Hoechst"), Colour("y", None, 561)]) == [("c2", "name"), ("x", "wavelength")]


def test_names_that_no_id_can_hold():
    for name in ids(KnownColours(), named("核", "488/640_50um_1x", "x" * 200, "..")):
        assert name and len(name) <= 80 and set(name) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")
