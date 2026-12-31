"""Whatever a file is, its pictures come out with the values of the file. The planes made here hold numbers drawn at random:
they check the reading of a format, not of a biological image. The files of the makers are real ones (fixtures/public/formats)."""
import base64
import hashlib
import http.server
import itertools
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import tracemalloc
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path

import numpy as np
import psutil
import pytest
import tifffile
from cytellect_analysis import open_images as reading
from cytellect_analysis.acquisition_record import ChannelAcquisition
from cytellect_analysis.images import read_tiff
from cytellect_analysis.importing import write_copy
from cytellect_analysis.open_images import MissingPlane, NoPicture, open_images, storable
from defusedxml import ElementTree
from PIL import Image
from test_open_tiff import PIXELS, page, tiff
from traced_memory import start_tracing

FORMATS = Path(__file__).parents[1] / "fixtures/public/formats"
needs_fiji = pytest.mark.skipif(not os.environ.get("CYTELLECT_FIJI_EXECUTABLE"), reason="the general reader is part of Fiji")
RNG = np.random.default_rng(20261225)


def numbers(*shape, kind=np.uint16, top=4000):
    return RNG.integers(0, top, shape).astype(kind)


@pytest.fixture(autouse=True)
def without_the_general_reader(monkeypatch, request):
    """What the readers of this package do alone; the tests of the general reader ask for it."""
    if "general" not in request.fixturenames:
        monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
        monkeypatch.setattr(reading, "_general", None)


@pytest.fixture(scope="module")
def general():
    yield
    reading.close_general_reader()


def sizes(picture):
    return tuple(picture.sizes[axis] for axis in "CZTYX")


def kept_as(path, planes, picture, kind):
    """The planes as the import keeps them: an array of each, and our own OME-TIFF of all."""
    arrays = [path.with_name(f"channel-{index}.npy") for index in range(len(planes))]
    for array, plane in zip(arrays, planes, strict=True):
        np.save(array, plane)
    write_copy(path, arrays, picture, np.dtype(kind))


def every_plane(file, picture):
    c, z, t, y, x = sizes(picture)
    return np.stack([file.plane(picture, c=i, z=j, t=k) for i in range(c) for j in range(z) for k in range(t)]).reshape(c, z, t, y, x)


# The real files: sizes, the colours as the file names them, the pixel size, and the lens.
REAL = {
    "chchd10.czi": ((2, 1, 1, 512, 512), ["Alexa Fluor 555", "DAPI"], 0.131788, (63, 1.4)),
    "line-scan.czi": ((1, 1, 150, 1, 512), ["Ch1"], 0.207161, (20, .8)),
    "retina.lif": ((1, 1, 1, 512, 512), ["Green"], 1.51663, (20, .7)),
    "spleen.oib": ((2, 1, 1, 640, 640), ["DAPI", "Alexa Fluor 594"], 0.994, (20, .75)),
    "septin.lsm": ((3, 1, 1, 512, 512), ["DAPI", "Alexa Fluor 488", "Alexa Fluor 546"], 0.195684, (63, 1.4)),
}


@pytest.mark.parametrize("name", REAL)
def test_a_file_of_a_microscope_maker(name):
    shape, colours, size, lens = REAL[name]
    with open_images(FORMATS / name) as file:
        first = file.pictures[0]
        assert sizes(first) == shape and [channel.dye or channel.name for channel in first.channels] == colours
        assert first.pixel_size_um == pytest.approx((size, size), rel=1e-5) and (first.magnification, first.numerical_aperture) == pytest.approx(lens)
        assert file.plane(first).max() > 0


# How each of their colours was taken: gain, digital gain, power of the light, pinhole. The makers' own programs show these numbers.
TAKEN = {
    "chchd10.czi": [(688, 1, 4, 55.1564), (740, 1, 3, 90.2728)],
    "line-scan.czi": [(649.986, 1, .2, 28.5847)],
    "retina.lif": [(573, None, None, 60.6642)],
    "spleen.oib": [(521, 1, 10, 80), (708, 1, 20, 80)],
    "septin.lsm": [(849.617, 1, 4, 150.5119), (660.3617, 1, 2.2, 120.8663), (852.8511, 1, 2.4, 120.8663)],
}


# Of these files the voltage was not read before.
BEFORE = {"retina.lif": [None], "septin.lsm": [None] * 3}


def taken(channel):
    return {name: getattr(channel, name) for name in ChannelAcquisition.model_fields if name != "before" and getattr(channel, name) is not None}


@pytest.mark.parametrize("name", TAKEN)
def test_how_the_colours_of_a_scanned_image_were_taken(name):
    with open_images(FORMATS / name) as file:
        for channel, said in zip(file.pictures[0].channels, TAKEN[name], strict=True):
            assert (channel.gain, channel.digital_gain, channel.light_power, channel.pinhole_um) == pytest.approx(said, rel=1e-5, abs=1e-9)
            assert channel.scanned is True and channel.exposure_ms is None  # no camera
        # What was read before is kept beside it: comparisons 2.x go by it.
        assert [channel.before or (channel.exposure_ms, channel.gain) for channel in file.pictures[0].channels] == [
            (None, gain and pytest.approx(gain)) for gain in BEFORE.get(name, [gain for gain, *_ in TAKEN[name]])]


@needs_fiji
def test_how_the_colours_of_a_nikon_camera_were_taken(general):
    with open_images(FORMATS / "hippocampus.nd2") as file:
        assert [taken(channel) for channel in file.pictures[0].channels] == [
            {"exposure_ms": 800, "binning": "1x1", "detector": "Prime 95B, A19E203009", "scanned": False}] * 2


# What Nikon's program writes about a colour, from published files: a confocal microscope (doi.org/10.5281/zenodo.5775647), one with
# other detectors (zenodo.22793620), a camera (zenodo.4941242), and a program that was set to Chinese (zenodo.4662744).
CONFOCAL = """ Name: FITC
 Modality: Widefield Fluorescence, Laser Scan Confocal
 Camera Settings:
  {Scanner Selection}: Galvano
  CH1\t{Laser Wavelength}: 404.1\t{Laser Power}: 100.0
  \t{PMT HV}: 103\t{PMT Offset}: -2
  CH2\t{Laser Wavelength}: 488.0\t{Laser Power}: 14.0
  \t{PMT HV}: 87\t{PMT Offset}: 0
  {Pinhole Size(um)}: 53.9
  Stim1\t{Type}: Nothing
"""
SILICON = """ Modality: Widefield Fluorescence, Laser Scan Confocal
  CH2\t{Laser Wavelength}: 401.1\t{Laser Power}: 2.4
  CH3\t{Laser Wavelength}: 489.2\t{Laser Power}: 3.1
  CH2\t{Laser Wavelength}: 401.1\t{Gain}: 39
  CH3\t{Laser Wavelength}: 489.2\t{Gain}: 45
  TD\t{PMT HV}: 93\t{PMT Offset}: -34
  {Pinhole Size(um)}: 30.0
"""
CAMERA = """ Modality: Widefield Fluorescence
 Camera Settings:   Binning: 2x2
  Exposure: 0.3 s
  Multiplier: 300
  Conversion Gain: 1x
  SpectraIII/Celesta/Ziva, MultiLaser(Ziva):
     Line:5; ExW:577; Power: 20.0; Off
     Line:6; ExW:639; Power: 80.0; On
"""
CHINESE = """ 名称: fitc
 特征: 广域荧光
 照相机设置:   Binning: 1x1
  Exposure: 60 ms
  Conversion Gain: 增益 3
"""


@pytest.mark.parametrize(("text", "place", "said"), [
    (CONFOCAL, (1, 2), {"scanned": True, "gain": 87, "light_power": 14, "pinhole_um": 53.9, "exposure_ms": None}),
    # Four colours and two detectors: which of them made which is not known.
    (CONFOCAL, (1, 4), {"scanned": True, "gain": None, "light_power": None, "pinhole_um": 53.9, "exposure_ms": None}),
    (SILICON, (1, 3), {"scanned": True, "gain": 45, "light_power": 3.1, "pinhole_um": 30, "exposure_ms": None}),
    (SILICON, (2, 3), {"scanned": True, "gain": 93, "light_power": None, "pinhole_um": 30, "exposure_ms": None}),
    (CAMERA, (0, 1), {"scanned": False, "gain": 300, "light_power": 80, "binning": "2x2", "exposure_ms": 300}),
    (CHINESE, (0, 1), {"scanned": False, "gain": None, "light_power": None, "binning": "1x1", "exposure_ms": 60}),
    # Nothing says what it was: "Camera Name" can be a scanner (Nikon A1plus), and a binning stands beside a laser and a pinhole, too.
    (" Exposure: 3 s\n Camera Name: Nikon A1plus\n", (0, 1), {"scanned": None, "gain": None, "light_power": None, "binning": None, "exposure_ms": 3000}),
    (" Binning: 1x1\n CH1\t{HV}: 100\t{Laser Power}: 5\n Exposure: 3 s\n", (0, 1), {"scanned": None, "gain": None, "light_power": None, "binning": "1x1", "exposure_ms": 3000}),
    (" Binning: 1x1\n {Pinhole Size(um)}: 30.0\n Exposure: 3 s\n", (0, 1), {"scanned": None, "gain": None, "light_power": None, "binning": "1x1", "exposure_ms": 3000}),
    (" Modality: Widefield Fluorescence, Spinning Disk Confocal\n Binning: 1x1\n {Laser Power}: 5\n Exposure: 60 ms\n", (0, 1), {"scanned": False, "gain": None, "light_power": None, "binning": "1x1", "exposure_ms": 60})])
def test_how_a_colour_of_a_nikon_file_was_taken(text, place, said):
    assert reading._nikon_plane(text.replace("\n", "\r\n"), *place) == said


def test_a_laser_that_stands_before_the_colours_speaks_against_a_camera():
    """In a file of several colours each has its own lines, and what holds for all of them stands above."""
    colour = " Binning: 1x1\r\n Exposure: 3 s\r\n"
    assert reading._nikon_plane(colour, 0, 2)["scanned"] is False
    for line in ("{Pinhole Size(um)}: 30.0", "CH1\t{Laser Power}: 5"):
        assert reading._nikon_plane(colour, 0, 2, f"Metadata:\r\n {line}\r\n")["scanned"] is None


def test_a_colour_of_leica_is_called_what_the_step_that_took_it_says():
    """As in doi.org/10.5281/zenodo.7509202: a detector that is off in a step keeps a name there, and no picture was taken with that. A name
    that does not fit the laser of its own step stayed from before, and is none."""
    def step(on, line, *names):
        return ("<ATLConfocalSettingDefinition>" + "".join(f'<Detector Channel="{number}" IsActive="{int(number == on)}"/><MultiBand Channel="{number}" DyeName="Leica/{name}"/>'
                                                            for number, name in enumerate(names, 3)) + f'<LaserLineSetting LaserLine="{line}" IntensityDev="5"/></ATLConfocalSettingDefinition>')

    image = leica("<LDM_Block_Sequential_List>", step(5, 633, "ALEXA 488", "TRITC", "Cy5"), step(3, 488, "FITC", "TRITC", "Cy5"),
                  step(5, 561, "ALEXA 488", "TRITC", "ALEXA 488"), "</LDM_Block_Sequential_List>")
    assert [channel.dye for channel in reading._Lif._recorded(image)] == ["Cy5", "FITC", None]


def leica(*settings):
    return ElementTree.fromstring(f'<Element><Data><Image><Attachment Name="HardwareSetting">{"".join(settings)}</Attachment></Image></Data></Element>')


def test_how_the_colours_of_a_leica_file_were_taken():
    """The two steps of a scan as the newer files write them (doi.org/10.5281/zenodo.5011513 and zenodo.6643649): a step does not
    repeat what all of them share, and a laser may stay on that the colour is not lit with."""
    def step(first, second, more, pinhole=""):
        return (f'<ATLConfocalSettingDefinition {pinhole}><Detector Channel="1" Name="PMT 1" {first}/><Detector Channel="2" Name="PMT 2" {second}/>'
                f"{more}</ATLConfocalSettingDefinition>")

    def line(wavelength, power):
        return f'<LaserLineSetting LaserLine="{wavelength}" IntensityDev="{power}"/>'

    windows = '<MultiBand Channel="1" LeftWorld="410"/><MultiBand Channel="2" LeftWorld="580"/>'
    shared = step('IsActive="1" Gain="800"', 'IsActive="0" Gain="700"', windows, 'Pinhole="9.5E-05"')
    first = step('IsActive="1"', 'IsActive="0"', line(405, 5))
    second = step('IsActive="0"', 'IsActive="1"', line(405, 5) + line(561, 2) + line(633, 0), 'Pinhole="6E-05"')
    image = leica(shared, f"<LDM_Block_Sequential_Master>{shared}</LDM_Block_Sequential_Master>",
                  f"<LDM_Block_Sequential_List>{first}{second}</LDM_Block_Sequential_List>")
    assert [taken(channel) for channel in reading._Lif._recorded(image)] == [
        {"gain": 800, "detector": "PMT 1", "light_power": 5, "pinhole_um": pytest.approx(95), "scanned": True},
        {"gain": 700, "detector": "PMT 2", "light_power": 2, "pinhole_um": pytest.approx(60), "scanned": True}]
    camera = leica('<ATLCameraSettingDefinition><CameraFormat Binning="2"/><WideFieldChannelInfo ExposureTime="0.25" Gain="3" Intensity="4"/></ATLCameraSettingDefinition>')
    assert [taken(channel) for channel in reading._Lif._recorded(camera)] == [
        {"exposure_ms": 250, "gain": 3, "binning": "2x2", "light_power": 4, "scanned": False}]


def test_how_the_colours_of_an_olympus_file_were_taken():
    """The parts of the text that speak of it, after S-BIAD1362 (BioImage Archive)."""
    text = """<lsmimage:imageProperties><commonphase:channel id="a" order="1"><commonphase:laserDataId>LD405_1</commonphase:laserDataId>
      <fvCommonphase:pinholeDiameter>140.0</fvCommonphase:pinholeDiameter></commonphase:channel>
      <commonphase:channel id="all"><fvLsmimage:laserDataId>LD405_L</fvLsmimage:laserDataId><fvLsmimage:laserDataId>LD488_L</fvLsmimage:laserDataId></commonphase:channel>
      <lsmparam:mainLaser laserDataId="LD405_L"><commonparam:transmissivity>0.0</commonparam:transmissivity></lsmparam:mainLaser>
      <lsmparam:mainLaser laserDataId="LD405_1"><commonparam:power>100.0</commonparam:power><commonparam:transmissivity>1.5</commonparam:transmissivity></lsmparam:mainLaser>
      <lsmparam:pmt channelId="a" detectorId="D1"><lsmparam:voltage>565</lsmparam:voltage><lsmparam:gain>1.0</lsmparam:gain></lsmparam:pmt>
      <lsmparam:pmt channelId="silicon" detectorId="D2"><lsmparam:voltage>0</lsmparam:voltage><lsmparam:gain>2.0</lsmparam:gain></lsmparam:pmt>
      <commonphase:channel id="a" enable="true"><lsmimage:laserDataId>LD405_1</lsmimage:laserDataId></commonphase:channel></lsmimage:imageProperties>"""
    assert reading._Oir._taken(["<none/>", text]) == {
        "a": {"gain": 565, "digital_gain": 1, "light_power": 1.5, "pinhole_um": 140}, "silicon": {"gain": None, "digital_gain": 2}, "all": {}}
    assert reading._Oir._taken(["<none/>"]) == {}


@pytest.mark.parametrize(("written", "binning"), [("1x1", "1x1"), ("2.0x2.0", "2x2"), ((2, 1), "2x1"), ("4", "4x4"), ("Other", None), (None, None)])
def test_the_pixels_that_a_camera_put_together(written, binning):
    assert reading._binned(written) == binning


def rewritten(path, target, *changes):
    """A CZI with another record: the text is appended to the file, and its header leads there."""
    content = bytearray(path.read_bytes())
    place = struct.unpack_from("<q", content, 32 + 60)[0]
    allocated, _, length = struct.unpack_from("<qqi", content, place + 16)
    head, text = bytes(content[place:place + 32 + 256]), bytes(content[place + 32 + 256:place + 32 + 256 + length]).decode()
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new)
    segment = bytearray(head) + text.encode()
    struct.pack_into("<qqi", segment, 16, len(segment) - 32, len(segment) - 32, len(text.encode()))
    struct.pack_into("<q", content, 32 + 60, len(content))
    target.write_bytes(content + segment)
    return target


def test_the_colours_of_a_czi_are_told_apart_by_their_place(tmp_path):
    source = FORMATS / "chchd10.czi"
    said = [("Ch3-T2", "Alexa Fluor 555", 561, 576.37), ("Ch1-T4", "DAPI", 405, 446.66)]

    def told(path):
        with open_images(path) as file:
            return [(one.name, one.dye, one.excitation_nm, one.emission_nm) for one in file.pictures[0].channels]
    assert told(source) == [tuple(one[:2]) + (pytest.approx(one[2]), pytest.approx(one[3], abs=.01)) for one in said]
    # Two detectors of one name, as after a colour was copied: each keeps its own dye.
    same = told(rewritten(source, tmp_path / "same.czi", ('"Ch1-T4"', '"Ch3-T2"')))
    assert [(name, dye, round(light)) for name, dye, light, _ in same] == [("Ch3-T2", "Alexa Fluor 555", 561), ("Ch3-T2", "DAPI", 405)]
    # A name that somebody typed for the display does not part a colour from its settings, and a numbered dye is none.
    typed = told(rewritten(source, tmp_path / "typed.czi", ("<Fluor>DAPI</Fluor>", ""), ("<DyeName>DAPI</DyeName>", "<DyeName>Dye2</DyeName>")))
    assert [(name, dye, round(light)) for name, dye, light, _ in typed] == [("Ch3-T2", "Alexa Fluor 555", 561), ("Ch1-T4", None, 405)]


@needs_fiji
@pytest.mark.parametrize(("name", "shape"), [("hippocampus.nd2", (2, 1, 1, 194, 194))])
def test_a_file_that_only_the_general_reader_knows(general, name, shape):
    with open_images(FORMATS / name) as file:
        first = file.pictures[0]
        assert isinstance(file, reading._General) and sizes(first) == shape and file.plane(first).max() > 0
        assert first.pixel_size_um and first.channels[0].name


def nikon(path, frame, *others, packed=False):
    """The real Nikon file with other pixels: rows, columns, and for each of its two colours blue, green and red, as a colour
    camera writes them. There is no list of the loops that belong to an experiment. ``others``: further frames."""
    content = (FORMATS / "hippocampus.nd2").read_bytes()

    def part(place):
        short, length = struct.unpack_from("<IQ", content, place + 4)
        return content[place + 16 + short:place + 16 + short + length]

    def setting(text, name, *values):
        name, given = f"{name}\0".encode("utf-16-le"), iter(values)
        return re.sub(re.escape(name) + rb".{4}", lambda found: name + struct.pack("<I", next(given)) if values else found[0], text, count=len(values), flags=re.S)

    listed = part(struct.unpack("<Q", content[-8:])[0])
    parts = {name: part(struct.unpack("<Q", place)[0]) for name, place in re.findall(rb"([^!]{3,60}!)(.{8}).{8}", listed, re.S) if not name.startswith((b"ND2", b"ImageMetadataLV"))}
    height, width, values = frame.shape
    for name, value in (("uiWidth", width), ("uiTileWidth", width), ("uiWidthBytes", width * values * frame.itemsize), ("uiHeight", height), ("uiTileHeight", height),
                        ("uiComp", values), ("uiBpcInMemory", 8 * frame.itemsize), ("uiBpcSignificant", 8 * frame.itemsize), ("uiSequenceCount", 1 + len(others)),
                        ("eCompression", 0 if packed else 2)):
        parts[b"ImageAttributesLV!"] = setting(parts[b"ImageAttributesLV!"], name, value)
    said = setting(parts[b"ImageMetadataSeqLV|0!"], "uiCompCount", values, *([3, 3] if values > 2 else [1, 1]))
    frames = {b"ImageMetadataSeqLV|%d!" % index: said for index in range(1 + len(others))} | {
        b"ImageDataSeq|%d!" % index: bytes(8) + (zlib.compress(one.tobytes()) if packed else one.tobytes()) for index, one in enumerate((frame, *others))}
    parts |= frames
    chunk = lambda name, data: b"\xda\xce\xbe\x0a" + struct.pack("<IQ", len(name), len(data)) + name + data  # noqa: E731
    out, places = bytearray(content[:112]), {}
    for name in (b"ImageAttributesLV!", *frames, *(name for name in parts if not name.startswith(b"Image")), b"ImageTextInfoLV!", b"ImageCalibrationLV|0!"):
        places[name] = len(out)
        out += chunk(name, parts[name])
    index = b"".join(name + struct.pack("<QQ", place, len(parts[name])) for name, place in places.items())
    end = b"ND2 CHUNK MAP SIGNATURE 0000001!" + struct.pack("<Q", len(out))
    path.write_bytes(bytes(out) + chunk(b"ND2 FILEMAP SIGNATURE NAME 0001!", index + end))


@needs_fiji
@pytest.mark.parametrize("name", ["image", "image.dat", "image.tif", "image.czi", "2024.12.24"])
def test_the_contents_say_what_a_file_is_whatever_its_name(general, tmp_path, name):
    (tmp_path / name).write_bytes((FORMATS / "hippocampus.nd2").read_bytes())
    with open_images(FORMATS / "hippocampus.nd2") as whole, open_images(tmp_path / name) as file:
        assert file.format == whole.format == "Nikon ND2" and [replace(one, name="") for one in file.pictures] == [replace(one, name="") for one in whole.pictures]
        assert all(np.array_equal(file.plane(file.pictures[0], c=c), whole.plane(whole.pictures[0], c=c)) for c in range(2))


@needs_fiji
def test_a_single_image_of_a_nikon_camera_for_colours(general, tmp_path, monkeypatch):
    """The general reader would look for loops through all of the pixels, for minutes, and show two colour pictures as stripes."""
    monkeypatch.setattr(reading, "ROOM", reading.Room(seconds=60))
    frame = numbers(1500, 2000, 6, kind=np.uint8, top=256)
    nikon(tmp_path / "camera.nd2", frame)
    with open_images(tmp_path / "camera.nd2") as file:
        picture = file.pictures[0]
        assert sizes(picture) == (6, 1, 1, 1500, 2000) and picture.samples == 3 and not picture.colours
        assert [channel.name for channel in picture.channels] == [f"SD {name} {colour}" for name in ("GFP", "DAPI") for colour in ("Red", "Green", "Blue")]
        assert all(np.array_equal(file.plane(picture, c=c), frame[..., place]) for c, place in enumerate((2, 1, 0, 5, 4, 3)))


@needs_fiji
@pytest.mark.parametrize(("kind", "packed"), [(np.uint8, False), (np.uint16, False), (np.uint16, True)])
@pytest.mark.parametrize("values", [6, 2], ids=["a camera for colours", "a camera for grey"])
@pytest.mark.parametrize("count", [1, 3])
def test_frames_of_a_nikon_camera_that_nothing_names(general, tmp_path, kind, packed, values, count):
    """The general reader makes heights and colours of them that the file does not have. They come as the file counts them."""
    frames = numbers(count, 60, 50, values, kind=kind, top=np.iinfo(kind).max)
    nikon(tmp_path / "a.nd2", *frames, packed=packed)
    with open_images(tmp_path / "a.nd2") as file:
        picture = file.pictures[0]
        assert len(file.pictures) == 1 and picture.planes == values * count and picture.unnamed == ("Z" if count > 1 else "") and picture.dtype == kind
        assert picture.samples == (3 if values > 2 else 1) and picture.sizes["C"] == values
        for index, (c, place) in itertools.product(range(count), enumerate((2, 1, 0, 5, 4, 3) if values > 2 else (0, 1))):
            assert np.array_equal(file.plane(picture, c=c, z=index), frames[index, ..., place]), (index, c)


@needs_fiji
@pytest.mark.parametrize("name", REAL)
def test_two_readers_see_the_same_values(general, name):
    with open_images(FORMATS / name) as file:
        other = reading._General(FORMATS / name)
        assert not isinstance(file, reading._General)
        for mine, theirs in zip([one for one in file.pictures if not one.beside], other.pictures, strict=True):
            assert np.array_equal(every_plane(file, mine), every_plane(other, theirs))
            for fact in ("pixel_size_um", "z_step_um", "time_step_s", "magnification", "numerical_aperture"):
                assert getattr(mine, fact) == (pytest.approx(getattr(theirs, fact), rel=1e-3) if getattr(theirs, fact) else None), fact


@pytest.mark.parametrize(("name", "lens"), [("Plan-Apochromat 63x/1.40 Oil DIC M27", (63, 1.4)), ("HCX PL APO CS  20.0x0.70 DRY  UV", (20, .7)), ("C-Apochromat 40x/1,2 W corr", (40, 1.2)),
                                            ("UPLSAPO  60X O NA:1.35", (None, None)), ("Dummy3", (None, None)), (None, (None, None))])
def test_the_lens_by_its_name(name, lens):
    assert reading._lens(name) == lens


def test_the_lens_of_an_olympus_file():
    lens = '<commonimage:objectiveLens id="x"><opticalelement:naValue>1.3</opticalelement:naValue><opticalelement:magnification>40.0</opticalelement:magnification></commonimage:objectiveLens>'
    texts = reading._Oir._texts({"a": ["<none/>", {"b": f"<image><other:magnification>7</other:magnification>{lens}</image>".encode()}]})
    assert reading._Oir._optics(texts) == (40, 1.3) and reading._Oir._optics(["<none/>"]) == (None, None)


@pytest.mark.parametrize(("name", "library"), [("chchd10.czi", "czifile"), ("retina.lif", "liffile"), ("spleen.oib", "oiffile"), ("septin.lsm", "tifffile")])
def test_a_file_names_what_read_it(name, library):
    with open_images(FORMATS / name) as file:
        assert file.version == f"{library} {version(library)}"


@needs_fiji
def test_the_general_reader_names_its_version(general):
    with open_images(FORMATS / "hippocampus.nd2") as file:
        jar = next(name for name in json.loads((Path(__file__).parents[1] / "engines/fiji/images.lock.json").read_text())["jars"] if "formats-api" in name)
        assert file.version == f"Bio-Formats {jar.removeprefix('jars/formats-api-').removesuffix('.jar')}"


def test_the_real_files_are_the_published_ones():
    for one in json.loads((FORMATS / "sources.json").read_text(encoding="utf-8"))["files"]:
        content = (FORMATS / one["file"]).read_bytes()
        assert len(content) == one["bytes"] and hashlib.sha256(content).hexdigest() == one["sha256"] and one["licence"] in ("CC0 1.0", "CC BY 4.0")


def test_a_hyperstack_of_imagej_keeps_its_axes_and_names(tmp_path):
    stack = numbers(3, 4, 2, 20, 30)  # T, Z, C
    tifffile.imwrite(tmp_path / "a.tif", stack, imagej=True, resolution=(5, 5),
                     metadata={"axes": "TZCYX", "unit": "um", "spacing": .5, "finterval": 2., "Labels": ["DAPI", "Ki67"] * 12})
    with open_images(tmp_path / "a.tif") as file:
        picture = file.pictures[0]
        assert sizes(picture) == (2, 4, 3, 20, 30) and np.array_equal(every_plane(file, picture), stack.transpose(2, 1, 0, 3, 4))
        assert [channel.name for channel in picture.channels] == ["DAPI", "Ki67"] and picture.pixel_size_um == (.2, .2)
        assert (picture.z_step_um, picture.time_step_s, picture.unnamed) == (.5, 2, "")


@pytest.mark.parametrize("kind", ["u1", "u2", "u4", "i1", "i2", "i4", "f2", "f4", "f8", "?"])
def test_every_type_of_value_is_kept(tmp_path, kind):
    plane = (RNG.normal(0, 50, (16, 16)) if np.dtype(kind).kind in "if" else RNG.integers(0, 200, (16, 16))).astype(kind)
    tifffile.imwrite(tmp_path / "a.tif", plane)
    with open_images(tmp_path / "a.tif") as file:
        read = file.plane(file.pictures[0])
        assert np.array_equal(read, plane) and (read.dtype == plane.dtype or kind == "?")
        # What is kept of it for the analysis holds the same values.
        kept_as(tmp_path / "b.ome.tif", [storable(read)], file.pictures[0], storable(read).dtype)
        assert np.array_equal(tifffile.imread(tmp_path / "b.ome.tif"), plane)


def described(path, xml, planes):
    """A TIFF with an OME record of its own."""
    text = f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">{xml}</OME>'
    with tifffile.TiffWriter(path) as out:
        for index, plane in enumerate(planes):
            out.write(plane, contiguous=False, metadata=None, description=text.encode() if index == 0 else None)
    return path


def pixels(sizes, inside="", more=""):
    sizes = {**dict.fromkeys("CZT", 1), "X": 12, "Y": 10, **sizes}
    return (f'<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint16" {" ".join(f"Size{axis}=\"{length}\"" for axis, length in sizes.items())} {more}>'
            f'<Channel ID="Channel:0:0" SamplesPerPixel="1"/><TiffData/>{inside}</Pixels></Image>')


def test_the_time_between_images_is_the_one_that_passed(tmp_path):
    """The moments at which they were taken go before the plan, and after a pause there is no one step for all."""
    def told(moments, more="", unit="s"):
        planes = "".join(f'<Plane TheC="0" TheZ="0" TheT="{index}" DeltaT="{moment}" DeltaTUnit="{unit}"/>' for index, moment in enumerate(moments))
        with open_images(described(tmp_path / "a.ome.tif", pixels({"T": 5}, planes, more), numbers(5, 10, 12))) as file:
            picture = file.pictures[0]
            assert picture.sizes["T"] == 5
            return picture.time_step_s, picture.moments_s
    planned = 'TimeIncrement="10" TimeIncrementUnit="s"'
    assert told([], planned) == (10, ()) and told([]) == (None, ())
    assert told([100, 101.1, 102, 102.9, 104], planned) == (pytest.approx(1, abs=.03), (0, 1.1, 2, 2.9, 4))
    assert told([2, 4, 6, 8, 10], unit="min") == (pytest.approx(120), (0, 120, 240, 360, 480))
    assert told([0, 1, 2, 33, 34], planned) == (None, (0, 1, 2, 33, 34))  # as when a laser bleached a spot in between
    assert told([0, 1, 2], planned) == (10, ())  # of some images only


def test_a_pixel_of_a_metre_is_no_size(tmp_path):
    """As some Leica files have it that were computed from others. The size of the other pictures stays."""
    content = (FORMATS / "retina.lif").read_bytes()
    (tmp_path / "a.lif").write_bytes(content.replace('Length="7.750000e-004"'.encode("utf-16-le"), 'Length="7.750000e+002"'.encode("utf-16-le")))
    with open_images(FORMATS / "retina.lif") as whole, open_images(tmp_path / "a.lif") as file:
        assert [round(picture.pixel_size_um[0], 5) for picture in whole.pictures] == [1.51663, .48147, .48147, 1.51663]
        assert [picture.pixel_size_um for picture in file.pictures] == [one.pixel_size_um if one.pixel_size_um[0] < 1 else None for one in whole.pictures]


@pytest.mark.parametrize(("written", "dye"), [("Alexa Fluor 488", "Alexa Fluor 488"), ("Dye2", None), ("Dye 5", None), ("None", None), ("DyLight 405", "DyLight 405")])
def test_a_placeholder_is_no_stain(tmp_path, written, dye):
    channel = f'<Channel ID="Channel:0:0" SamplesPerPixel="1" Name="Ch1" Fluor="{written}"/>'
    with open_images(described(tmp_path / "a.ome.tif", pixels({}).replace('<Channel ID="Channel:0:0" SamplesPerPixel="1"/>', channel), numbers(1, 10, 12))) as file:
        assert (file.pictures[0].channels[0].name, file.pictures[0].channels[0].dye) == ("Ch1", dye)


@pytest.mark.parametrize(("unit", "number"), [("nm", 488), ("µm", .488), ("Å", 4880), ("pm", 488000), ("m", 4.88e-7)])
def test_wavelengths_are_nanometres_whatever_the_file_counts_in(tmp_path, unit, number):
    channel = f'<Channel ID="Channel:0:0" SamplesPerPixel="1" ExcitationWavelength="{number}" ExcitationWavelengthUnit="{unit}" EmissionWavelength="1"/>'
    with open_images(described(tmp_path / "a.ome.tif", pixels({}).replace('<Channel ID="Channel:0:0" SamplesPerPixel="1"/>', channel), numbers(1, 10, 12))) as file:
        assert (file.pictures[0].channels[0].excitation_nm, file.pictures[0].channels[0].emission_nm) == (pytest.approx(488), None)


def test_a_czi_knows_when_its_images_were_taken():
    """150 lines, 0.1 s apart: by the time beside each of them, not by the step that was planned."""
    with open_images(FORMATS / "line-scan.czi") as file:
        picture = file.pictures[0]
        assert picture.time_step_s == pytest.approx(.1, rel=1e-3) and len(picture.moments_s) == 150 and picture.moments_s[:2] == (0, pytest.approx(.1, abs=.01))


def test_where_the_focus_stood_for_a_file_of_one_plane(tmp_path):
    """One height of a stack that lies in a file for each: the import puts them in order."""
    plane = '<Plane TheC="0" TheZ="{}" TheT="0" PositionX="1" PositionY="2" PositionZ="{}" PositionZUnit="{}"/>'
    for text, planes, height in (((plane.format(0, 5.5, "µm")), 1, 5.5), (plane.format(0, 0.0055, "mm"), 1, 5.5), (plane.format(0, 1, "µm") + plane.format(1, 2, "µm"), 2, None), ("", 1, None)):
        with open_images(described(tmp_path / "a.ome.tif", pixels({"Z": planes}, text), numbers(planes, 10, 12))) as file:
            assert file.pictures[0].height_um == (pytest.approx(height) if height else None)
    text = "<MetaData><PlaneInfo>" + "".join(f'<prop id="{name}" type="float" value="{value}"/>' for name, value in (("z-position", 7.25), ("stage-position-x", 1), ("stage-position-y", 2))) + "</PlaneInfo></MetaData>"
    tifffile.imwrite(tmp_path / "b.tif", numbers(10, 12), description=text, software="MetaSeries", metadata=None)
    with open_images(tmp_path / "b.tif") as file:
        assert (file.pictures[0].height_um, file.pictures[0].place_um) == (7.25, (1, 2))


def test_values_outside_of_32_bits_go_into_a_fraction():
    assert storable(np.array([[1, 2 ** 40]])).dtype == np.float64 and storable(np.array([[1, 70000]])).dtype == np.uint32
    assert storable(np.array([[-1, 70000]])).dtype == np.int32


def test_a_place_of_the_stage_below_zero():
    """The older files of MetaMorph keep it as a fraction, and tifffile reads its upper part without a sign."""
    for upper, lower in ((-1681059, 100), (-1126, 1), (-5, 10), (174826680, 1000), (0, 1)):
        assert reading._below_zero((upper % 2 ** 32) / lower) == pytest.approx(upper / lower)


def test_a_value_is_never_written_as_another_one(tmp_path):
    """Two colours of one picture, whose values do not fit into one type."""
    colours = [np.array([[1, 70000]]), np.array([[-5, 3]])]
    with open_images(described(tmp_path / "a.ome.tif", pixels({}), numbers(1, 10, 12))) as file:
        picture = replace(file.pictures[0], sizes={"C": 2, "Z": 1, "T": 1, "Y": 1, "X": 2}, channels=file.pictures[0].channels * 2)
    with pytest.raises(ValueError, match="do_not_fit"):
        kept_as(tmp_path / "b.ome.tif", [storable(colour) for colour in colours], picture, storable(colours[0]).dtype)
    kept_as(tmp_path / "b.ome.tif", colours, picture, np.float64)
    assert tifffile.imread(tmp_path / "b.ome.tif").tolist() == [[[1, 70000]], [[-5, 3]]]


@pytest.mark.parametrize("planar", ["contig", "separate"])
def test_a_colour_picture_is_its_red_green_and_blue(tmp_path, planar):
    picture = numbers(16, 24, 3, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "a.tif", picture if planar == "contig" else np.moveaxis(picture, -1, 0), photometric="rgb", planarconfig=planar)
    with open_images(tmp_path / "a.tif") as file:
        first = file.pictures[0]
        assert first.colours and [channel.name for channel in first.channels] == ["Red", "Green", "Blue"]
        assert np.array_equal(every_plane(file, first)[:, 0, 0], np.moveaxis(picture, -1, 0))


@pytest.mark.parametrize("extra", ["unassalpha", "assocalpha", "unspecified"])
def test_a_colour_picture_with_a_fourth_value(tmp_path, extra):
    values = numbers(12, 14, 4, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "a.tif", values, photometric="rgb", metadata=None, extrasamples=[extra])
    with open_images(tmp_path / "a.tif") as file:
        picture, kept = file.pictures[0], 4 if extra == "unspecified" else 3
        assert np.array_equal(every_plane(file, picture)[:, 0, 0], np.moveaxis(values[..., :kept], -1, 0)) and picture.colours is (kept == 3)
        assert [channel.name for channel in picture.channels] == ["Red", "Green", "Blue", "4"][:kept]


@pytest.mark.parametrize("kind", ["u1", "u2"])
@pytest.mark.parametrize("count", [2, 3, 4, 5, 6])
def test_colours_that_lie_together_in_a_pixel_are_all_kept(tmp_path, count, kind):
    """Stains that a program saved as the values of one pixel. Only what the file calls transparency is none of them."""
    values = numbers(12, 14, count, kind=np.dtype(kind).type, top=200)
    tifffile.imwrite(tmp_path / "stains.tif", values, photometric="minisblack", planarconfig="contig", metadata=None)
    with open_images(tmp_path / "stains.tif") as file:
        picture = file.pictures[0]
        assert picture.sizes["C"] == count and not picture.colours and picture.samples == 1
        assert np.array_equal(every_plane(file, picture)[:, 0, 0], np.moveaxis(values, -1, 0)) and "Red" not in [channel.name for channel in picture.channels]
    for extra, kept in (("unassalpha", count - 1), ("assocalpha", count - 1), ("unspecified", count)):
        tifffile.imwrite(tmp_path / "more.tif", values, photometric="minisblack", planarconfig="contig", metadata=None, extrasamples=["unspecified"] * (count - 2) + [extra])
        with open_images(tmp_path / "more.tif") as file:
            assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], np.moveaxis(values[..., :kept], -1, 0)), extra


def test_a_picture_for_print_is_the_red_green_and_blue_that_it_shows(tmp_path):
    shown = numbers(12, 14, 3, kind=np.uint8, top=255)
    inks = Image.fromarray(shown).convert("CMYK")
    inks.save(tmp_path / "print.tif")
    deep = np.asarray(inks).astype(np.uint16) * 257
    tifffile.imwrite(tmp_path / "deep.tif", deep, photometric="separated", planarconfig="contig", metadata=None)
    with open_images(tmp_path / "print.tif") as file:
        assert file.pictures[0].colours and np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], np.moveaxis(shown, -1, 0))
    with open_images(tmp_path / "deep.tif") as file:
        assert file.pictures[0].colours and np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0] // 257, np.moveaxis(shown, -1, 0))


def test_a_picture_that_shows_large_values_as_dark_says_so(tmp_path):
    values, ramp = numbers(12, 14, kind=np.uint8, top=255), np.stack([np.arange(256, dtype=np.uint16) * 257] * 3)
    for more, dark in (({"photometric": "miniswhite"}, True), ({"photometric": "minisblack"}, False), ({"photometric": "palette", "colormap": ramp}, False),
                       ({"photometric": "palette", "colormap": ramp[:, ::-1]}, True)):
        tifffile.imwrite(tmp_path / "a.tif", values, metadata=None, **more)
        with open_images(tmp_path / "a.tif") as file:
            assert file.pictures[0].inverted is dark and np.array_equal(file.plane(file.pictures[0]), values)


@pytest.mark.parametrize("order", ["<", ">"])
def test_numbers_with_a_sign_that_imagej_keeps_without_one(tmp_path, order):
    values = RNG.integers(-3000, 3000, (3, 12, 14)).astype(np.int16)
    kept = (values.astype(np.int32) + 32768).astype(np.uint16)
    for offset, expected in ((-32768, values), (-100, kept)):  # any other line is a calibration, and the values stay as they are
        text = f"ImageJ=1.54p\nimages=3\nslices=3\nspacing=0.5\nunit=micron\ncf=0\nc0={offset}.0\nc1=1.0\nvunit=Gray Value\nloop=false\n"
        with tifffile.TiffWriter(tmp_path / "a.tif", byteorder=order) as out:
            for index, plane in enumerate(kept):
                out.write(plane, contiguous=False, metadata=None, description=text if index == 0 else None)
        with open_images(tmp_path / "a.tif") as file:
            picture = file.pictures[0]
            assert picture.dtype == expected.dtype == file.plane(picture).dtype and np.array_equal(every_plane(file, picture)[0, :, 0], expected)


@pytest.mark.parametrize(("text", "step"), [("finterval=5\n", 5), ("finterval=5\ntunit=min\n", 300), ("finterval=500\ntunit=ms\n", .5), ("finterval=2\ntunit=hr\n", 7200),
                                            ("fps=7.0\n", None), ("finterval=0.0\nfps=7.0\n", None), ("finterval=3\ntunit=frames\n", None)])
def test_the_times_of_imagej_have_a_unit_and_are_no_speed(tmp_path, text, step):
    """"fps" is how fast somebody last played the film. The first lines are as ImageJ 1.54p writes them."""
    with tifffile.TiffWriter(tmp_path / "a.tif") as out:
        for index, plane in enumerate(numbers(4, 10, 12)):
            out.write(plane, contiguous=False, metadata=None, description=f"ImageJ=1.54p\nimages=4\nframes=4\nhyperstack=true\n{text}loop=false\n" if index == 0 else None)
    with open_images(tmp_path / "a.tif") as file:
        assert file.pictures[0].sizes["T"] == 4 and file.pictures[0].time_step_s == (pytest.approx(step) if step else None)


def test_planes_that_the_file_does_not_name(tmp_path):
    for name, planes, expected in (("eight", numbers(8, 32, 32), (1, 8)), ("three", numbers(3, 32, 32), (3, 1))):
        with tifffile.TiffWriter(tmp_path / f"{name}.tif") as out:
            for plane in planes:
                out.write(plane, contiguous=False, metadata=None, photometric="minisblack")
        with open_images(tmp_path / f"{name}.tif") as file:
            picture = file.pictures[0]
            assert (picture.sizes["C"], picture.sizes["Z"]) == expected and picture.unnamed, name
            assert np.array_equal(every_plane(file, picture).reshape(planes.shape), planes)


@needs_fiji
def test_red_green_and_blue_say_nothing_about_the_planes(general, tmp_path):
    """Photographs in one file, and a film in colours: no reader knows what their planes are, and Bio-Formats calls them times."""
    values = numbers(6, 10, 12, 3, kind=np.uint8, top=255)
    with tifffile.TiffWriter(tmp_path / "photographs.tif") as out:
        for one in values[:4]:
            out.write(one, photometric="rgb", contiguous=False, metadata=None)
    tifffile.imwrite(tmp_path / "film.tif", values, imagej=True, metadata={"axes": "ZYXS", "hyperstack": False})
    for name, count in (("photographs", 4), ("film", 6)):
        with open_images(tmp_path / f"{name}.tif") as file:
            picture = file.pictures[0]
            assert picture.unnamed and picture.sizes[picture.unnamed] in (count, 3 * count), name
            assert sorted(plane.tobytes() for plane in every_plane(file, picture).reshape(-1, 10, 12)) == sorted(values[number, ..., colour].tobytes() for number in range(count) for colour in range(3))


def test_slices_of_imagej_are_heights_only_with_a_distance(tmp_path):
    for name, more, unnamed in (("film", {}, True), ("stack", {"spacing": .3, "unit": "um"}, False)):
        tifffile.imwrite(tmp_path / f"{name}.tif", numbers(6, 16, 16), imagej=True, metadata={"axes": "ZYX", "hyperstack": False, **more})
        with open_images(tmp_path / f"{name}.tif") as file:
            assert file.pictures[0].sizes["Z"] == 6 and bool(file.pictures[0].unnamed) is unnamed, name


def tables():
    """Colour tables as programs for microscopes have them: one colour, heat, ice, the rainbow, and steps of 16 colours."""
    ramp = np.arange(256)
    heat = np.stack([np.interp(ramp, (0, 64, 128, 255), one) for one in ((0, 160, 255, 255), (0, 0, 90, 255), (0, 200, 0, 255))])
    ice = np.stack([np.interp(ramp, (0, 60, 120, 200, 255), one) for one in ((0, 20, 90, 230, 140), (156, 200, 120, 40, 0), (140, 230, 255, 180, 60))])
    turn = ramp / 256 * 6
    rainbow = np.stack([np.clip(np.abs((turn - shift) % 6 - 3) - 1, 0, 1) * 255 for shift in (0, 2, 4)])
    return {"green": np.stack([ramp * 0, ramp, ramp * 0]), "turned round": np.stack([255 - ramp] * 3), "heat": heat, "ice": ice, "rainbow": rainbow}


@pytest.mark.parametrize("name", tables())
def test_a_colour_table_only_shows_the_values(tmp_path, name):
    table, values, film = tables()[name].astype(np.uint8), numbers(16, 16, kind=np.uint8, top=255), numbers(4, 16, 16, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "a.tif", values, colormap=table.astype(np.uint16) * 257, photometric="palette")
    picture = Image.fromarray(values, "P")
    picture.putpalette(table.T.tobytes())
    films = [Image.fromarray(plane, "P") for plane in film]
    for one in films:
        one.putpalette(table.T.tobytes())
    picture.save(tmp_path / "a.png")
    films[0].save(tmp_path / "a.gif", save_all=True, append_images=films[1:], optimize=False)
    for ending in ("tif", "png"):
        with open_images(tmp_path / f"a.{ending}") as file:
            assert not file.pictures[0].colours and np.array_equal(file.plane(file.pictures[0]), values), ending
    with open_images(tmp_path / "a.gif") as file:
        assert np.array_equal(every_plane(file, file.pictures[0])[0, 0], film)


@pytest.mark.parametrize("ending", ["tif", "png", "gif"])
def test_a_colour_table_that_holds_the_picture(tmp_path, ending):
    """A photograph with 256 colours of its own: a number is only the name of a colour. The same table may as well show what was
    measured, and the values are the numbers then. The pixels tell which it is: neighbours are alike in what is real."""
    ramp, names = np.arange(256), RNG.permutation(256)
    table = np.empty((256, 3), np.uint8)
    table[names] = np.stack([ramp, 255 - ramp, np.abs(255 - 2 * ramp)], axis=-1)  # no order from one number to the next
    smooth = np.add.outer(np.arange(40), 5 * np.arange(43)).astype(np.uint8)

    def opened(values, **more):
        if ending == "tif":
            tifffile.imwrite(tmp_path / "a.tif", values, colormap=table.T.astype(np.uint16) * 257, photometric="palette", metadata=None, **more)
        else:
            picture = Image.fromarray(values, "P")
            picture.putpalette(table.tobytes())
            picture.save(tmp_path / f"a.{ending}", optimize=False)
        with open_images(tmp_path / f"a.{ending}") as file:
            return file.pictures[0].colours, every_plane(file, file.pictures[0])[:, 0, 0]
    colours, planes = opened(names[smooth].astype(np.uint8))
    assert colours and np.array_equal(np.moveaxis(planes, 0, -1), table[names[smooth]])
    for measured in (smooth, numbers(40, 43, kind=np.uint8, top=256)):  # in doubt, as with values that have nothing to do with each other, they stay what they are
        colours, planes = opened(measured)
        assert not colours and np.array_equal(planes[0], measured)
    if ending == "tif":  # a program that measures says that its numbers are the image: those of areas, for example, with a colour for each
        colours, planes = opened(names[smooth].astype(np.uint8), description="ImageJ=1.54p\nloop=false\n")
        assert not colours and np.array_equal(planes[0], names[smooth])


def test_more_colours_and_pixels_than_the_analysis_takes_today(tmp_path):
    many = numbers(9, 12, 14)
    tifffile.imwrite(tmp_path / "many.ome.tif", many, metadata={"axes": "CYX", "Channel": {"Name": [f"stain {i}" for i in range(9)]}}, photometric="minisblack")
    wide = numbers(1, 9000, kind=np.uint8, top=255)
    tifffile.imwrite(tmp_path / "wide.tif", wide)
    with open_images(tmp_path / "many.ome.tif") as file:
        assert sizes(file.pictures[0]) == (9, 1, 1, 12, 14) and file.pictures[0].channels[8].name == "stain 8"
        assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], many)
    with open_images(tmp_path / "wide.tif") as file:
        assert np.array_equal(file.plane(file.pictures[0]), wide)


def test_screen_pictures(tmp_path):
    deep = numbers(10, 12, 3, top=65535)
    import imagecodecs
    (tmp_path / "deep.png").write_bytes(imagecodecs.png_encode(deep))
    grey = numbers(10, 12, top=65535)
    Image.fromarray(grey).save(tmp_path / "grey.png")
    clear = np.dstack([deep.astype(np.uint8), np.full((10, 12), 99, np.uint8)])
    Image.fromarray(clear, "RGBA").save(tmp_path / "clear.png")
    frames = [Image.fromarray(numbers(8, 8, kind=np.uint8, top=255), "L") for _ in range(4)]
    frames[0].save(tmp_path / "moving.gif", save_all=True, append_images=frames[1:])
    Image.fromarray(deep.astype(np.uint8)).save(tmp_path / "small.jpg", quality=95)
    with open_images(tmp_path / "deep.png") as file:  # 16 bits of each colour
        assert np.array_equal(every_plane(file, file.pictures[0])[:, 0, 0], np.moveaxis(deep, -1, 0))
    with open_images(tmp_path / "grey.png") as file:
        assert sizes(file.pictures[0]) == (1, 1, 1, 10, 12) and np.array_equal(file.plane(file.pictures[0]), grey)
    with open_images(tmp_path / "clear.png") as file:
        assert sizes(file.pictures[0]) == (3, 1, 1, 10, 12) and np.array_equal(file.plane(file.pictures[0], c=2), clear[..., 2])
    with open_images(tmp_path / "moving.gif") as file:
        assert file.pictures[0].sizes["T"] == 4
    with open_images(tmp_path / "small.jpg") as file:
        assert file.pictures[0].colours and file.format == "JPEG"


@needs_fiji
def test_a_plain_grey_map_of_16_bits(general, tmp_path):
    """The general reader takes its two bytes in the wrong order."""
    values = numbers(10, 12, top=65535)
    (tmp_path / "a.pgm").write_bytes(b"P5\n12 10\n65535\n" + values.astype(">u2").tobytes())
    with open_images(tmp_path / "a.pgm") as file:
        assert np.array_equal(file.plane(file.pictures[0]), values)


def fluoview(path, order, planes, times=""):
    """A recording of FV1000 as a text and a folder: ``planes`` by the name that each file has there."""
    folder = path.with_name(f"{path.name}.files")
    folder.mkdir()
    for name, plane in planes.items():
        tifffile.imwrite(folder / name, plane, metadata=None)
    (folder / "s_C001.pty").write_text("[Acquisition Parameters Common]\r\nMagnification=60.0\r\nObjectiveLens NAValue=1.45\r\n", encoding="utf-16")
    path.write_text(f"""[Version Info]\r\nFileVersion="2.1.2.3"\r\n[ProfileSaveInfo]\r\nName="{path.name}"\r\nVersion="1"\r\n
        [Axis Parameter Common]\r\nAxisOrder="{order}"\r\n[Axis 4 Parameters Common]\r\nAxisCode="T"\r\n{times}
        [Reference Image Parameter]\r\nWidthConvertValue=0.05\r\nWidthUnit="um"\r\nHeightConvertValue=0.05\r\nHeightUnit="um"\r\nValidBitCounts=12
        [Channel 1 Parameters]\r\nCH Name="CHS1"\r\nDyeName="Fluo-4"\r\n[Channel 2 Parameters]\r\nCH Name="TD1"\r\nDyeName="None"\r\n""".replace("\n        ", "\n"), encoding="utf-16")
    return path


def test_a_line_that_is_scanned_again_and_again_is_a_time_series(tmp_path):
    """Beside it lies the picture on which the line was drawn. It is no result, and marked."""
    lines, reference = numbers(2, 40, 16), numbers(2, 32, 32)
    planes = {**{f"s_C00{index + 1}.tif": one for index, one in enumerate(lines)}, **{f"s_C00{index + 1}-R00{index + 1}.tif": one for index, one in enumerate(reference)}}
    path = fluoview(tmp_path / "line.oif", "XTC", planes, "MaxSize=40\r\nStartPosition=0.0\r\nEndPosition=80.0\r\nInterval=0")
    with open_images(path) as file:
        found = {picture.beside: picture for picture in file.pictures}
        assert set(found) == {None, "reference"} and sizes(found[None]) == (2, 1, 40, 1, 16) and sizes(found["reference"]) == (2, 1, 1, 32, 32)
        assert np.array_equal(every_plane(file, found[None])[:, 0, :, 0], lines) and np.array_equal(every_plane(file, found["reference"])[:, 0, 0], reference)
        assert found[None].time_step_s == pytest.approx(.002) and [channel.dye for channel in found[None].channels] == ["Fluo-4", None]
        assert (found[None].magnification, found[None].numerical_aperture, found[None].bits) == (60, 1.45, 12) and len(file.files) == 5


def test_the_name_of_a_file_says_nothing(tmp_path):
    plane = numbers(8, 8)
    tifffile.imwrite(tmp_path / "saved again.oir", plane)
    Image.fromarray(plane).save(tmp_path / "exported.png")
    (tmp_path / "exported.png").rename(tmp_path / "renamed.tif")
    shutil.copyfile(FORMATS / "spleen.oib", tmp_path / "no ending")
    for name, format in (("saved again.oir", "TIFF"), ("renamed.tif", "PNG"), ("no ending", "OIB")):
        with open_images(tmp_path / name) as file:
            assert file.format == format


def test_a_file_that_ends_too_early_gives_what_it_holds(tmp_path):
    stack = numbers(6, 200, 200)
    tifffile.imwrite(tmp_path / "whole.tif", stack, compression="zlib", metadata={"axes": "ZYX"})
    with tifffile.TiffFile(tmp_path / "whole.tif") as whole:
        end = whole.pages[3].dataoffsets[0] + 10
    # As when a copy over the network stopped: the record speaks of six planes, and the fourth breaks off.
    (tmp_path / "part.tif").write_bytes((tmp_path / "whole.tif").read_bytes()[:end])
    with open_images(tmp_path / "part.tif") as file:
        picture = file.pictures[0]
        axis = next(axis for axis in "ZC" if picture.sizes[axis] > 1)
        for index in range(3):
            assert np.array_equal(file.plane(picture, **{axis.lower(): index}), stack[index])
        with pytest.raises((ValueError, IndexError, RuntimeError)):
            file.plane(picture, **{axis.lower(): 3})


def cut(path, target, share=0.6):
    content = path.read_bytes()
    target.write_bytes(content[:int(len(content) * share)])
    return target


def test_a_file_that_was_cut_off_never_gives_planes_of_zeros(general, tmp_path):
    """As after a copy that stopped. The libraries fill what is not there with zeros, and Bio-Formats does so in silence."""
    values = numbers(300, 300)
    tifffile.imwrite(tmp_path / "one.tif", values, metadata=None)
    tifffile.imwrite(tmp_path / "tiles.tif", values, metadata=None, tile=(64, 64), compression="zlib")
    Image.fromarray(values.astype(np.uint8)).save(tmp_path / "a.png")
    Image.fromarray(values.astype(np.uint8)).save(tmp_path / "a.jpg")
    for whole in (*(tmp_path / name for name in ("one.tif", "tiles.tif", "a.png", "a.jpg")), FORMATS / "septin.lsm"):
        with pytest.raises(NoPicture) as said, open_images(cut(whole, tmp_path / f"cut{whole.suffix}")):
            pass
        assert said.value.why == "cut_off", whole.name
    # The pages that are there are used, and the file says that there were more.
    stack = numbers(6, 100, 100)
    with tifffile.TiffWriter(tmp_path / "pages.tif") as out:
        for plane in stack:
            out.write(plane, contiguous=False, metadata=None)
    with open_images(cut(tmp_path / "pages.tif", tmp_path / "cut.tif")) as file:
        picture = file.pictures[0]
        assert file.cut and all(np.array_equal(file.plane(picture, c=index), stack[index]) for index in range(3))
        with pytest.raises(MissingPlane):
            file.plane(picture, c=3)
    with open_images(tmp_path / "pages.tif") as file:
        assert not file.cut
    with open_images(FORMATS / "retina.lif") as whole, open_images(cut(FORMATS / "retina.lif", tmp_path / "cut.lif")) as part:
        assert part.cut and not whole.cut and np.array_equal(part.plane(part.pictures[0]), whole.plane(whole.pictures[0]))
        with pytest.raises(MissingPlane):
            part.plane(part.pictures[-1])


@needs_fiji
@pytest.mark.parametrize("name", [*REAL, "hippocampus.nd2"])
def test_a_real_file_that_was_cut_off_has_its_own_planes_or_none(general, tmp_path, name):
    """At any length. What Bio-Formats made of the Nikon file was another picture, and it said nothing."""
    with open_images(FORMATS / name) as whole:
        assert not whole.cut
        known = {(picture.series, *picture.turn.values()): (picture, every_plane(whole, picture)) for picture in whole.pictures}
    for share in (.2, .5, .8, .95, .99):
        try:
            with open_images(cut(FORMATS / name, tmp_path / f"cut{Path(name).suffix}", share)) as file:
                # What it does not say it has to have: the last kilobytes of a Nikon file hold its list of contents once more.
                assert file.cut or [every_plane(file, picture).tobytes() for picture in file.pictures] == [planes.tobytes() for _, planes in known.values()], share
                for picture in file.pictures:
                    original, planes = known[picture.series, *picture.turn.values()]
                    for c, z, t in np.ndindex(*sizes(picture)[:3]):
                        with suppress(MissingPlane):
                            plane = file.plane(picture, c=c, z=z, t=t)
                            # Of the colours that are left each has its own name, when the record is left, too. Else nobody says which they are.
                            own = [index for index, channel in enumerate(original.channels) if channel == picture.channels[c]] or range(len(planes))
                            meant = planes.reshape(-1, *plane.shape) if picture.unnamed else [planes[index, z, t] for index in own]
                            assert any(np.array_equal(plane, one) for one in meant), (share, c, z, t)
        except NoPicture as said:
            assert said.why == "cut_off", (share, said.tried)


@needs_fiji
def test_what_the_general_reader_fills_in_is_no_plane(general, tmp_path):
    """A file without a list of its contents: Bio-Formats gives as many planes as its head speaks of, and zeros for the rest."""
    values, colours = numbers(5, 30, 40, top=60000), numbers(4, 30, 40, 3, kind=np.uint8, top=256)
    whole = nrrd(tmp_path / "whole.nrrd", values)
    end = len(whole.read_bytes()) - 2 * 30 * 40 * 2 - 7
    (tmp_path / "cut.nrrd").write_bytes(whole.read_bytes()[:end])
    with open_images(whole) as file:
        assert not file.cut and np.array_equal(every_plane(file, file.pictures[0]).reshape(values.shape), values)
    with open_images(tmp_path / "cut.nrrd") as file:
        assert file.cut
        for index in range(5):
            place = dict(zip("czt", np.unravel_index(index, sizes(file.pictures[0])[:3]), strict=True))
            if index < 2:
                assert np.array_equal(file.plane(file.pictures[0], **place), values[index])
            else:
                with pytest.raises(MissingPlane):
                    file.plane(file.pictures[0], **place)
    # Red, green and blue in one pixel, which the library takes apart. Black rows at the end of a whole picture are values.
    colours[1, 20:] = 0
    head = "NRRD0004\ntype: uint8\ndimension: 4\nsizes: 3 40 30 4\nkinds: RGB-color domain domain domain\nencoding: raw\nendian: little\n\n"
    (tmp_path / "colours.nrrd").write_bytes(head.encode() + colours.tobytes()[:-30 * 40 * 3 - 5])
    with open_images(tmp_path / "colours.nrrd") as file:
        picture = file.pictures[0]
        assert file.cut and picture.samples == 3 and picture.planes == 12
        for index in range(4):
            place = {"z" if picture.sizes["Z"] == 4 else "t": index}
            for c in range(3):
                if index < 2:
                    assert np.array_equal(file.plane(picture, c=c, **place), colours[index, ..., c]), (index, c)
                else:
                    with pytest.raises(MissingPlane):
                        file.plane(picture, c=c, **place)


@needs_fiji
def test_a_deltavision_file_that_was_cut_off(general, tmp_path):
    values = numbers(2, 3, 24, 32)  # C, Z; and the last row comes first
    head = np.zeros(512, "<i2")
    head[:8].view("<i4")[:] = 32, 24, 6, 6  # the last one: 16 bits without a sign
    head[[48, 90, 91, 98]] = -16224, 1, 0, 2  # the mark of the format, one time, the heights in the fastest turn, two colours
    whole = head.tobytes() + values.tobytes()
    (tmp_path / "whole.dv").write_bytes(whole)
    with open_images(tmp_path / "whole.dv") as file:
        assert not file.cut and np.array_equal(every_plane(file, file.pictures[0])[:, :, 0], values[..., ::-1, :])
    # As also when a recording was stopped. Of the planes that are left Bio-Formats would make two colours at two heights.
    (tmp_path / "cut.dv").write_bytes(whole[:-2 * 24 * 32 * 2 - 9])
    with open_images(tmp_path / "cut.dv") as file:
        assert file.cut and sizes(file.pictures[0])[:3] == (2, 3, 1)
        for number, (c, z) in enumerate(np.ndindex(2, 3)):
            if number < 3:
                assert np.array_equal(file.plane(file.pictures[0], c=c, z=z), values[c, z, ::-1])
            else:
                with pytest.raises(MissingPlane):
                    file.plane(file.pictures[0], c=c, z=z)


@needs_fiji
def test_a_nikon_file_with_zeros_behind_its_end_is_whole(general, tmp_path):
    """As from a tape, or a copy in blocks."""
    (tmp_path / "a.nd2").write_bytes((FORMATS / "hippocampus.nd2").read_bytes() + bytes(5000))
    with open_images(tmp_path / "a.nd2") as file, open_images(FORMATS / "hippocampus.nd2") as other:
        assert not file.cut and np.array_equal(every_plane(file, file.pictures[0]), every_plane(other, other.pictures[0]))


def test_a_tiff_whose_page_stands_before_its_lists(tmp_path):
    """The list of its strips and its description stand behind the pixels, as in many files of the Cell Image Library."""
    values = numbers(64, 48, kind=np.uint8, top=256)
    lists = struct.pack("<8I", *range(0, 8 * 8 * 48, 8 * 48)) + struct.pack("<8I", *[8 * 48] * 8) + b"numbers\0"
    pages = [[(256, 3, 1, 48), (257, 3, 1, 64), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (270, 2, 8, 64 * 48 + 64), (273, 4, 8, 64 * 48),
              (277, 3, 1, 1), (278, 3, 1, 8), (279, 4, 8, 64 * 48 + 32)]]
    whole = bytearray(tiff(pages, [None], values.tobytes() + lists))
    start = len(whole) - len(lists) - values.size
    whole[start + values.size:start + values.size + 32] = struct.pack("<8I", *range(start, start + 8 * 8 * 48, 8 * 48))
    at = whole.index(struct.pack("<HHI", 279, 4, 8)) + 8
    whole[at:at + 4] = struct.pack("<I", start + values.size + 32)  # only some of its values are counted from the last page
    (tmp_path / "whole.tif").write_bytes(whole)
    with open_images(tmp_path / "whole.tif") as file:
        assert not file.cut and np.array_equal(file.plane(file.pictures[0]), values)
    (tmp_path / "words.tif").write_bytes(whole[:-5])  # only its description is lost: every pixel is there
    with open_images(tmp_path / "words.tif") as file:
        assert not file.cut and np.array_equal(file.plane(file.pictures[0]), values)
    (tmp_path / "lists.tif").write_bytes(whole[:-len(lists)])
    with pytest.raises(NoPicture) as said, open_images(tmp_path / "lists.tif"):
        pass
    assert said.value.why == "cut_off"


def test_a_page_of_a_damaged_size_takes_no_memory(tmp_path):
    """Four rows are there, in one strip, and by the damaged number there are 16 million."""
    tifffile.imwrite(tmp_path / "a.tif", numbers(4, 50), metadata=None, compression="zlib")
    whole, rows = (tmp_path / "a.tif").read_bytes(), struct.pack("<HHII", 257, 4, 1, 4)
    assert rows in whole
    (tmp_path / "a.tif").write_bytes(whole.replace(rows, struct.pack("<HHII", 257, 4, 1, 1 << 24)))
    start_tracing()
    try:
        with pytest.raises(NoPicture), open_images(tmp_path / "a.tif"):
            pass
        assert tracemalloc.get_traced_memory()[1] < 20e6
    finally:
        tracemalloc.stop()


def test_a_stack_of_pages_with_their_lists_behind_them(tmp_path):
    """As Bio-Formats and Fiji write them: the page in which the file ends has lost its strips, and the others are whole."""
    values = numbers(5, 64, 48, kind=np.uint8, top=256)
    path = tmp_path / "whole.tif"
    strips, content, starts = 8, bytearray(b"II*\0" + struct.pack("<I", 8)), []
    for number, plane in enumerate(values):
        start = len(content)
        starts.append(start)
        first = start + 2 + 10 * 12 + 4
        lists = first + plane.size
        tags = [(256, 3, 1, 48), (257, 3, 1, 64), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (273, 4, strips, lists), (277, 3, 1, 1), (278, 3, 1, 8),
                (279, 4, strips, lists + 4 * strips), (296, 3, 1, 1)]
        content += struct.pack("<H", len(tags)) + b"".join(struct.pack("<HHII", *tag) for tag in tags)
        content += struct.pack("<I", lists + 8 * strips if number < len(values) - 1 else 0) + plane.tobytes()
        content += struct.pack("<8I", *(first + 8 * 48 * strip for strip in range(strips))) + struct.pack("<8I", *[8 * 48] * strips)
    path.write_bytes(content)
    with open_images(path) as file:
        assert not file.cut and np.array_equal(every_plane(file, file.pictures[0]).reshape(values.shape), values)
    (tmp_path / "cut.tif").write_bytes(content[:starts[3] + 1000])
    with open_images(tmp_path / "cut.tif") as file:
        picture = file.pictures[0]
        assert isinstance(file, reading._Tiff) and file.cut and picture.unnamed and np.array_equal(every_plane(file, picture).reshape(3, 64, 48), values[:3])


def test_a_part_of_an_olympus_folder_that_is_not_there(tmp_path):
    planes = {f"s_C00{c + 1}Z00{z + 1}.tif": numbers(24, 30) for c in range(2) for z in range(3)}
    path = fluoview(tmp_path / "stack.oif", "XYZC", planes)
    parts = path.with_name("stack.oif.files")
    (parts / "s_C002Z002.tif").unlink()
    whole = (parts / "s_C001Z003.tif").read_bytes()
    (parts / "s_C001Z003.tif").write_bytes(whole[:-100])
    with open_images(path) as file:
        picture = file.pictures[0]
        assert sizes(picture) == (2, 3, 1, 24, 30)
        for c, z in np.ndindex(2, 3):
            if (c, z) in ((1, 1), (0, 2)):
                with pytest.raises(MissingPlane):
                    file.plane(picture, c=c, z=z)
            else:
                assert np.array_equal(file.plane(picture, c=c, z=z), planes[f"s_C00{c + 1}Z00{z + 1}.tif"])


@pytest.mark.parametrize("form", ["pages behind the pixels", "one page"])
def test_a_stack_of_imagej_that_breaks_off_gives_its_whole_planes(tmp_path, form):
    """Its pixels lie in one piece behind the first page. That page is whole, and so are the planes before the break."""
    stack, end = numbers(3, 2, 2, 40, 50), 7  # T, Z, C
    tifffile.imwrite(tmp_path / "whole.tif", stack, imagej=True, metadata={"axes": "TZCYX", "spacing": .5, "unit": "um"})
    with tifffile.TiffFile(tmp_path / "whole.tif") as tif:
        text, start = tif.pages.first.description, tif.pages.first.dataoffsets[0]
    if form == "one page":  # as ImageJ writes more than 4 GB
        tifffile.imwrite(tmp_path / "whole.tif", stack[0, 0, 0], description=text, metadata=None)
        with tifffile.TiffFile(tmp_path / "whole.tif") as tif:
            start = tif.pages.first.dataoffsets[0]
        (tmp_path / "whole.tif").write_bytes((tmp_path / "whole.tif").read_bytes()[:start] + stack.tobytes())
    (tmp_path / "part.tif").write_bytes((tmp_path / "whole.tif").read_bytes()[:start + end * 40 * 50 * 2 + 100])
    for name in ("whole", "part"):
        with open_images(tmp_path / f"{name}.tif") as file:
            picture = file.pictures[0]
            assert sizes(picture) == (2, 2, 3, 40, 50) and picture.z_step_um == .5 and file.cut is (name == "part")
            for number, (t, z, c) in enumerate(np.ndindex(3, 2, 2)):
                if name == "whole" or number < end:
                    assert np.array_equal(file.plane(picture, c=c, z=z, t=t), stack[t, z, c]), (name, number)
                else:
                    with pytest.raises(MissingPlane):
                        file.plane(picture, c=c, z=z, t=t)


@needs_fiji
def test_a_list_of_pages_that_leads_back_has_come_to_its_end(general, tmp_path):
    """To the first page, to one in the middle, or to the last one itself, as some programs write it: every page is there."""
    planes = numbers(3, 8, 8)
    with tifffile.TiffWriter(tmp_path / "pages.tif") as out:
        for plane in planes:
            out.write(plane, contiguous=False, metadata=None)
    content = bytearray((tmp_path / "pages.tif").read_bytes())
    with tifffile.TiffFile(tmp_path / "pages.tif") as tif:
        starts, last = [page.offset for page in tif.pages], tif.pages.next_page_offset
    for back in (0, 1, 2):
        content[last:last + 4] = struct.pack("<I", starts[back])
        (tmp_path / "ring.tif").write_bytes(content)
        with open_images(tmp_path / "ring.tif") as file:
            assert not file.cut and np.array_equal(every_plane(file, file.pictures[0]).reshape(planes.shape), planes)
    # Thousands of pages within the first one, and all of them the same.
    (tmp_path / "nested.tif").write_bytes(tiff([[*page(), (330, 4, 50_000, 64)]], [None], PIXELS + struct.pack("<50000I", *[8] * 50_000)))
    with open_images(tmp_path / "nested.tif") as file:
        assert file.pictures[0].planes == 1 and len(file.pictures) == 1


@pytest.mark.parametrize("form", ["tiles", "one piece"])
def test_a_large_picture_is_only_begun_when_it_is_opened(tmp_path, form):
    """A slide has more pixels than the memory. Whether its pixels can be unpacked is told by the first of them."""
    side, tile = 12_288, np.full((512, 512), 7, ">u2")
    more = {"tile": (512, 512), "compression": "zlib"} if form == "tiles" else {}
    tiles = itertools.repeat(tile, (side // 512) ** 2) if form == "tiles" else (np.broadcast_to(tile[0, :1], (side, side)))
    tifffile.imwrite(tmp_path / "a.tif", tiles, shape=(side, side), dtype=">u2", byteorder=">", photometric="minisblack", metadata=None, **more)
    start_tracing()
    try:
        with open_images(tmp_path / "a.tif") as file:
            assert sizes(file.pictures[0]) == (1, 1, 1, side, side) and tracemalloc.get_traced_memory()[1] < 30_000_000
            assert int(file.plane(file.pictures[0])[-1, -1]) == 7
    finally:
        tracemalloc.stop()


def test_files_of_a_set_say_what_is_missing(tmp_path):
    (tmp_path / "Image_01.vsi").write_bytes(b"II*\0")
    with pytest.raises(NoPicture) as alone, open_images(tmp_path / "Image_01.vsi"):
        pass
    assert alone.value.absent == ("_Image_01_",) and alone.value.why == "companions_missing"
    (tmp_path / "_Image_01_/stack1").mkdir(parents=True)  # the folders of a copy that stopped
    with pytest.raises(NoPicture) as alone, open_images(tmp_path / "Image_01.vsi"):
        pass
    assert alone.value.why == "companions_missing"
    companion = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:1">'
                 '<BinaryOnly MetadataFile="plate.companion.ome" UUID="urn:uuid:2"/></OME>')
    tifffile.imwrite(tmp_path / "one.ome.tif", numbers(8, 8), description=companion, metadata=None)
    with open_images(tmp_path / "one.ome.tif") as file:
        assert file.absent == ("plate.companion.ome",) and file.plane(file.pictures[0]).shape == (8, 8)


def test_a_missing_plane_is_not_made_up(tmp_path):
    tifffile.imwrite(tmp_path / "a.ome.tif", numbers(3, 8, 8), metadata={"axes": "ZYX"}, photometric="minisblack")
    with open_images(tmp_path / "a.ome.tif") as file:
        file.pictures[0].where.read({"Z": 0})
        with pytest.raises(IndexError):
            file.plane(file.pictures[0], z=3)
    assert issubclass(MissingPlane, ValueError)


# Without the general reader a file of an unknown format may still be one that it knows; that is said, too.
@pytest.mark.parametrize(("content", "why"), [
    (b"", "empty"), (b"OIB ", "reader_missing"), (b"a,b\n1,2\n", "reader_missing"), (bytes(500), "reader_missing"),
    (b"\x89PNG\r\n\x1a\n broken", "cut_off"), (b"II*\0" + bytes(200), "reader_missing"), (b"II*\0\x08\0\0\0", "cut_off")], ids=range(7))
def test_a_file_without_a_picture_says_why(tmp_path, content, why):
    (tmp_path / "x.tif").write_bytes(content)
    with pytest.raises(NoPicture) as said, open_images(tmp_path / "x.tif"):
        pass
    assert said.value.why == why, said.value.tried


@pytest.mark.parametrize("begins", [reading.NIKON, reading.COMPOUND, reading.HDF5, b"ZISRAWFILE", b"OLYMPUSRAWFORMAT", b"p\0\0\0", *reading.TIFFS, bytes(96) + b"\xa0\xc0", bytes(96) + b"\xc0\xa0",
                                    b"\x89PNG\r\n\x1a\n", b"GIF89a", b"\xff\xd8\xff", b"RIFF\0\0\0\0WEBP", b"P5 ", b"<OME"], ids=lambda begins: repr(begins[-8:]))
def test_a_file_that_holds_nonsense_is_no_accident(tmp_path, begins):
    """Whatever stands behind the first bytes, and however little of it: numbers as large as they can be, or places behind the end."""
    path = tmp_path / "x"
    for filled in (b"\xff", b"\0", b"\x09", b"\x80\x01\0\0"):
        for length in (0, 1, 7, 21, 60, 99, 499, 512, 1021, 5000):
            path.write_bytes(begins + (filled * length)[:length] + (b"ND2 CHUNK MAP SIGNATURE 0000001!" + b"\xff" * 8 if begins == reading.NIKON else b""))
            with suppress(NoPicture, MemoryError), open_images(path):
                pass
    if begins in (b"II+\0", b"MM\0+"):  # a page that is there, with more tags than any file could hold
        order = "<" if begins[:1] == b"I" else ">"
        path.write_bytes(begins + struct.pack(f"{order}HHQQ", 8, 0, 16, 2 ** 63) + bytes(400))
        with pytest.raises(NoPicture), open_images(path):
            pass


@needs_fiji
def test_only_a_reader_that_knows_the_format_calls_a_file_damaged(general, tmp_path):
    for name, content, why in (("notes.docx", b"PK\x03\x04 text", "unknown"), ("x.bin", bytes(range(256)) * 20, "unknown"),
                               ("a.oib", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(900), "damaged"), ("x.fake", b"", "empty"),
                               ("x&sizeX=8&sizeY=8.fake", b"8", "unknown")):  # a name that makes a picture up
        (tmp_path / name).write_bytes(content)
        with pytest.raises(NoPicture) as said, open_images(tmp_path / name):
            pass
        assert said.value.why == why, (name, said.value.tried)


def nrrd(path, planes, more=""):
    """A format that only the general reader knows: a text, and behind it the numbers, or the name of the file that has them."""
    kind = {"u1": "uint8", "u2": "uint16"}[planes.dtype.str[1:]]
    head = f"NRRD0004\ntype: {kind}\ndimension: 3\nsizes: {planes.shape[2]} {planes.shape[1]} {planes.shape[0]}\nendian: little\nencoding: raw\n{more}\n"
    path.write_bytes(head.encode() + (b"" if more else planes.tobytes()))
    return path


@needs_fiji
def test_every_open_file_of_the_general_reader_gives_its_own_planes(general, tmp_path):
    """More files than it keeps open, planes asked for in any order, and a reader that ends in between."""
    values = {nrrd(tmp_path / f"{number}.nrrd", one): one for number, one in enumerate(numbers(7, 3, 10, 40))}
    opened = {path: open_images(path) for path in values}
    try:
        files = {path: one.__enter__() for path, one in opened.items()}
        for turn in range(3):
            for path, file in files.items():
                picture = file.pictures[0]
                assert isinstance(file, reading._General) and np.array_equal(every_plane(file, picture).reshape(3, 10, 40), values[path]), (turn, path)
            if turn == 1:
                reading.close_general_reader()
        assert len(reading._general.held) <= reading._General.HELD
    finally:
        for one in opened.values():
            one.__exit__(None, None, None)
    assert reading._general.held == []  # nothing keeps a file that is closed: on Windows nobody could delete it


@needs_fiji
def test_threads_get_the_planes_of_their_own_files(general, tmp_path):
    values = {nrrd(tmp_path / f"{number}.nrrd", one): one for number, one in enumerate(numbers(4, 6, 20, 20))}
    tifffile.imwrite(tmp_path / "shared.tif", stack := numbers(40, 64, 64), compression="zlib", metadata={"axes": "ZYX"})

    def read(path):
        for _ in range(5):
            with open_images(path) as file:
                assert np.array_equal(every_plane(file, file.pictures[0]).reshape(values[path].shape), values[path])
        return True

    with ThreadPoolExecutor(4) as pool:
        assert all(pool.map(read, values))
        with open_images(tmp_path / "shared.tif") as file:  # one file, asked by several threads
            picture = file.pictures[0]
            order = RNG.integers(0, 40, 400).tolist()
            assert all(pool.map(lambda z: np.array_equal(file.plane(picture, z=z), stack[z]), order))


def ome(files, own, shape=(20, 30), colours=("DAPI", "GFP", "Cy5"), quote='"', more="", size='PhysicalSizeX="0.2" PhysicalSizeY="0.2"'):
    """An OME record in which each colour lies in a file of its own: ``files`` by the names that the record gives them."""
    data = "".join(f'<TiffData IFD="0" FirstC="{index}" FirstZ="0" FirstT="0" PlaneCount="1"><UUID FileName={quote}{name}{quote}>urn:uuid:{index}</UUID></TiffData>'
                   for index, name in enumerate(files))
    channels = "".join(f'<Channel ID="Channel:0:{index}" SamplesPerPixel="1" Name="{name}" Fluor="{name}"/>' for index, name in enumerate(colours[:len(files)]))
    return (f'<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{own}">{more}'
            f'<Image ID="Image:0" Name="field"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint16" SizeX="{shape[1]}" SizeY="{shape[0]}" '
            f'SizeC="{len(files)}" SizeZ="1" SizeT="1" {size}>{channels}{data}</Pixels></Image></OME>').encode()


def colour_files(folder, names, called=None, **more):
    """A set of OME files, one for each colour, with 100, 200 and 300 for their values."""
    folder.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(names):
        tifffile.imwrite(folder / name, np.full((20, 30), 100 * (index + 1), np.uint16), description=ome(called or names, index, **more), metadata=None)
    return [folder / name for name in names]


def seen(file, picture):
    """The first value of each colour, by its name. None where the plane is missing."""
    found = {}
    for index, channel in enumerate(picture.channels):
        try:
            found[channel.name] = int(file.plane(picture, c=index)[0, 0])
        except MissingPlane:
            found[channel.name] = None
    return found


@pytest.mark.parametrize("called", ["{}", "raw/{}", "C:\\data\\raw\\{}", "/home/lab/raw/{}"])
def test_a_set_with_a_file_for_each_colour(tmp_path, called):
    """Whichever of them is opened, and also when the set was moved from the folder that its record speaks of."""
    names = ["f_C0.ome.tif", "f_C1.ome.tif", "f_C2.ome.tif"]
    for path in colour_files(tmp_path, names, [called.format(name) for name in names]):
        with open_images(path) as file:
            assert len(file.pictures) == 1 and seen(file, file.pictures[0]) == {"DAPI": 100, "GFP": 200, "Cy5": 300}
            assert sorted(Path(name).name for name in file.files) == [name for name in names if name != path.name] and not file.absent
            assert file.pictures[0].pixel_size_um == (.2, .2) and len(file.pictures[0].files) == 3
    alone = tmp_path / "alone" / names[1]
    alone.parent.mkdir()
    shutil.copy(tmp_path / names[1], alone)
    with open_images(alone) as file:
        assert seen(file, file.pictures[0]) == {"DAPI": None, "GFP": 200, "Cy5": None}
        assert file.absent == (called.format(names[0]), called.format(names[2])) and not file.files


@needs_fiji
def test_a_record_in_a_file_of_its_own(general, tmp_path):
    """A plate: the record of all wells in one text, and each file with pixels only names it. Bio-Formats reads the same."""
    values, folder = numbers(3, 2, 20, 30), tmp_path / "plate"
    folder.mkdir()
    images = "".join(
        f'<Image ID="Image:{well}" Name="well {well}"><Pixels ID="Pixels:{well}" DimensionOrder="XYCZT" Type="uint16" SizeX="30" SizeY="20" SizeC="2" SizeZ="1" SizeT="1" '
        f'PhysicalSizeX="0.5" PhysicalSizeY="0.5"><Channel ID="Channel:{well}:0" SamplesPerPixel="1" Name="DAPI"/><Channel ID="Channel:{well}:1" SamplesPerPixel="1" Name="Cy5"/>'
        + "".join(f'<TiffData IFD="{index}" FirstC="{index}" FirstZ="0" FirstT="0" PlaneCount="1"><UUID FileName="well{well}.ome.tiff">urn:uuid:0000000{well}-0000-0000-0000-000000000000</UUID></TiffData>' for index in range(2))
        + "</Pixels></Image>" for well in range(3))
    space = 'xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"'
    index = "urn:uuid:00000009-0000-0000-0000-000000000000"
    (folder / "plate.companion.ome").write_text(f'<?xml version="1.0" encoding="UTF-8"?><OME {space} UUID="{index}">{images}</OME>')
    for well, planes in enumerate(values):
        described(folder / f"well{well}.ome.tiff", f'<BinaryOnly MetadataFile="plate.companion.ome" UUID="{index}"/>', planes)
    for name in ("plate.companion.ome", "well1.ome.tiff"):
        with open_images(folder / name) as file:
            assert isinstance(file, reading._Tiff) and [picture.name for picture in file.pictures] == ["well 0", "well 1", "well 2"]
            assert {name, *(Path(one).name for one in file.files)} == {one.name for one in folder.iterdir()} and not file.absent
            other = reading._General(folder / name)
            for picture, theirs, planes in zip(file.pictures, other.pictures, values, strict=True):
                assert np.array_equal(every_plane(file, picture)[:, 0, 0], planes) and np.array_equal(every_plane(other, theirs)[:, 0, 0], planes)
                assert [channel.name for channel in picture.channels] == ["DAPI", "Cy5"] and picture.pixel_size_um == (.5, .5) and len(picture.files) == 1
    (folder / "well1.ome.tiff").unlink()
    with open_images(folder / "plate.companion.ome") as file:
        assert [picture.name for picture in file.pictures] == ["well 0", "well 2"] and file.absent == ("well1.ome.tiff",)
    for well in (0, 2):
        (folder / f"well{well}.ome.tiff").unlink()
    with pytest.raises(NoPicture) as said, open_images(folder / "plate.companion.ome"):
        pass
    assert said.value.why == "companions_missing" and said.value.absent == ("well0.ome.tiff", "well1.ome.tiff", "well2.ome.tiff")


@needs_fiji
def test_a_record_in_a_file_of_its_own_leads_to_no_other_folder(general, elsewhere):
    """Neither from the record to the pixels, nor from the pixels to the record."""
    folder, outside = elsewhere / "mine", elsewhere / "other"
    space = 'xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"'
    text = '<TiffData IFD="0"><UUID FileName="{name}">urn:uuid:00000001-0000-0000-0000-000000000000</UUID></TiffData>'
    for name in (str(outside / "secret.tif"), f"../{outside.name}/secret.tif"):
        (folder / "plate.companion.ome").write_text(f'<?xml version="1.0"?><OME {space} UUID="urn:uuid:9">{pixels({}, text.format(name=name))}</OME>')
        with pytest.raises(NoPicture) as said, open_images(folder / "plate.companion.ome"):
            pass
        assert said.value.why == "companions_missing" and said.value.absent == (name,)
    (folder / "plate.companion.ome").unlink()
    record = pixels({}, text.format(name="own.ome.tif")).replace("<Image", '<Image Name="elsewhere"', 1)
    (outside / "plate.companion.ome").write_text(f'<?xml version="1.0"?><OME {space} UUID="urn:uuid:9">{record}</OME>')
    named = f"../{outside.name}/plate.companion.ome"
    with open_images(described(folder / "own.ome.tif", f'<BinaryOnly MetadataFile="{named}" UUID="urn:uuid:9"/>', numbers(1, 10, 12))) as file:
        assert file.absent == (named,) and file.files == () and "elsewhere" not in [picture.name for picture in file.pictures]


def test_one_position_of_a_set_keeps_its_names_and_its_size(tmp_path):
    """As from Micro-Manager: each file has the record of all positions, and only one of them was brought."""
    names = ["s_MMStack_Pos0.ome.tif", "s_MMStack_Pos1.ome.tif"]
    images = "".join(
        f'<Image ID="Image:{image}" Name="Pos{image}"><Pixels ID="Pixels:{image}" DimensionOrder="XYCZT" Type="uint16" SizeX="30" SizeY="20" SizeC="2" SizeZ="1" SizeT="1" '
        f'PhysicalSizeX="0.2" PhysicalSizeY="0.2">' + "".join(f'<Channel ID="Channel:{image}:{index}" SamplesPerPixel="1" Name="{colour}{image}"/>' for index, colour in enumerate("AB"))
        + "".join(f'<TiffData IFD="{index}" FirstC="{index}" FirstZ="0" FirstT="0" PlaneCount="1"><UUID FileName="{name}">urn:uuid:{image}</UUID></TiffData>' for index in range(2))
        + "</Pixels></Image>" for image, name in enumerate(names))
    for image, name in enumerate(names):
        record = f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{image}">{images}</OME>'
        with tifffile.TiffWriter(tmp_path / name) as out:
            for index in range(2):
                out.write(np.full((20, 30), 10 * image + index, np.uint16), contiguous=False, metadata=None, description=record if index == 0 else None)
    with open_images(tmp_path / names[1]) as file:
        assert [(one.name, seen(file, one)) for one in file.pictures] == [("Pos0", {"A0": 0, "B0": 1}), ("Pos1", {"A1": 10, "B1": 11})]
    (tmp_path / names[0]).unlink()
    with open_images(tmp_path / names[1]) as file:
        picture, = file.pictures
        assert picture.name == "Pos1" and seen(file, picture) == {"A1": 10, "B1": 11} and picture.pixel_size_um == (.2, .2)
        assert file.absent == (names[0],)


SECRET = 31337


@pytest.fixture
def elsewhere(tmp_path):
    """Two folders: ``mine``, with the files that somebody chose, and one of somebody else."""
    (tmp_path / "mine").mkdir()
    (tmp_path / "other").mkdir()
    tifffile.imwrite(tmp_path / "other/secret.tif", np.full((20, 30), SECRET, np.uint16), metadata=None)
    np.full((3, 20, 30), SECRET, np.uint16).tofile(tmp_path / "other/secret.raw")
    return tmp_path


def values_of(file):
    """Every value that comes out of a file."""
    found = set[int]()
    for picture in file.pictures:
        for c, z, t in np.ndindex(*(picture.sizes[axis] for axis in "CZT")):
            try:
                found |= set(np.unique(file.plane(picture, c=c, z=z, t=t)).tolist())
            except MissingPlane:
                pass
    return found


@pytest.mark.parametrize("name", ["../other/secret.tif", "..&#47;other&#47;secret.tif", "{}/other/secret.tif", "linked.tif", "inner/linked.tif", "//host/share/secret.tif"])
@pytest.mark.parametrize("quote", ["'", '"'])
def test_names_in_an_ome_record_lead_to_no_other_folder(elsewhere, name, quote):
    mine, name = elsewhere / "mine", name.format(elsewhere)
    (mine / "inner").mkdir()
    for link in ("linked.tif", "inner/linked.tif"):
        (mine / link).symlink_to(elsewhere / "other/secret.tif")
    # Also behind the first megabytes, where Bio-Formats and Fiji write the record.
    for size in ((20, 30), (1600, 1600)):
        path = mine / f"own-{size[0]}.ome.tif"
        tifffile.imwrite(path, np.ones(size, np.uint16), description="x", metadata=None)
        record, content = ome([path.name, name], 0, size, quote=quote) + b"\0", bytearray(path.read_bytes())
        with tifffile.TiffFile(path) as tif:
            entry = tif.pages.first.tags["ImageDescription"].offset
        content[entry:entry + 12] = struct.pack("<HHII", 270, 2, len(record), len(content))
        path.write_bytes(content + record)
        with open_images(path) as file:
            assert values_of(file) == {1} and seen(file, file.pictures[0]) == {"DAPI": 1, "GFP": None}
            assert file.absent == (name.replace("&#47;", "/"),) and not file.files
    # Within a folder that holds both, the same name is one of the set.
    if name == "../other/secret.tif":
        with open_images(mine / "own-20.ome.tif", elsewhere) as file:
            assert seen(file, file.pictures[0]) == {"DAPI": 1, "GFP": SECRET} and not file.absent


# Four small HDF5 files as BigDataViewer writes them (h5py, compressed): the planes hold 7, 8, 9 and 10, or lie in another file.
HDF5 = {
    "right": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf7}U}DP>=wn8KHCslwQFE6K4d=NkGK~q2{Bj3kh;{1*!gz24MDZutR7ChEXsQfrqPO0Emu&@-?9J2_{r^#RdjoIzHaTF~l)GBr?D?I6j_%p~L_L5b4x_NP8I>'
        'SRr~CVSI?qj7*Fu>7E%aA27pd39y);f;|HVSj2(Bgqy+SKU4uLP!uH3!~`*r1DaEq84Xw<DkRWcR51u*<AXgqjVqrQKz%WRjktUsz=7S@qhMs`^9^jM>WWf}^K(i|GV}9_A^E;EDJ8Qkvlu2oYCaG4'
        '^LJqc=2lqkw}lHeKi`4!|L{QTBba+xP}QNQcUXN@!i%bI4wS!#e|W_oBpjLG;iJHeUp*|J&)^(Q`_!#>1i)efz=&W$N{P7Zn-$O$&V%NXhCvY?azHG?0Pzd1x&}RuLh2d@oOR787_DoN>l#>@CBuuJ'
        '7olwvs^x9$=@-3DAk<d+B82MhQ82R8FRblyhaY>N2$qgLXq0|qpbn@JA};;@5gSdvqv;nj{mv0WRcC-!4pW+bA#GGfc)BwYKs6sd9ghOi%7GLS2){*)xN;ywa<m*6Ee9~mfhA(7>XK7)a*AnK4%mpG'
        'mILVNcog6&2iVa1sumEM86p535@8TQ>dWC1NA9~aA*Bd--<28CcjX55X+aD|xV;?U5-BA$Ehn)g6>dHUwC~Hz#4<+;VYLX<N~95F2P%$%Akvk~=wK#U090=<VyQP&h}3^a4V8~8y)lgj^(YtxqhJ(_'
        'f>AIEM!_f;1w$TG#JxS_&db2S!?NI?)gSJ4ecl`;rVcHP92*%F`4o;YudDIj2mnM1=Su'),
    "link": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf)<~f8Ve$!3nh{EOK<O1sFmXn(98^1lAk=(xbs<5nt{~O_(E!XI4t5Bwz%U9%BJgl^3;@v)P`(C~KEZ^luGqi;OvlH&IEFaJheQUr2FJ%UFq9a803w|l5NR(X'
        '11m%iBa9ERnURSRCEYWl<pX9oEddr2RIq2@0E;*<m~b<g{D&%F1&V^?nV293azJwmGot|uM1=&Jiz)^|Y<#dsr*Y-;0;n%0uo0Kf130kzdK8T8e7=DVRb5ePaehu|NoIatF(luYCZ%MSWfsE(NX_TL'
        'e*P|uz}yO}{kCwS=I1+5{vRG_eFSqa3#vNw^bV`9N_bJ#&4Kdw@DH!}gM=d!JbV<G@vDdB^BJ6@X`j0FjsRFp02mQ0NGTC_eX|0Z!g<hK(l98(Lk@^V7$APZRo9^BQAl0GfU~X{1*3Hha$N%}vt)SD'
        '^CGluLbbe&J^iBB35428UxZNIJqkv4`h~S!?(k#p6T#B42aVEi4AcQNLd2!tKVqZlcQpNCrr$Y2sOk*R%3(^=FQkpi2v2t=0;uMrr{ht8s~liKDF+0gG3Wvn$Y2<4hm8XA+hI$@Xxk1$F9&QyQ0+;9'
        '@>|44;|L#Mf|mf;b2t~Y&j|x;&=Q@I!+|w9H7BQ7m4QJ|Pd~pTBeh7sIJHDC!<0cEGGMC@Y`f?i=z~=;004uE+r<'),
    "inside": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf)<~f8Ve$!3nh{EOK<O1sFmXn(98^1lAk=(xbs<5nt{~O_(E!XI4t5Bwz%U9%BJgl^3;@v)P`(C~KEZ^luGqi;OvlH&IEFaJheQUr2FJ%UFq9a803w|l5NR(X'
        '11m%iBa9ERnURSRCEYWl<pX9oEddr2RIq2@0E;*<m~b<g{D&%F1&V^?nV293azJwmGot|uM1=&Jiz)^|Y<#dsr*Y-;0;n%0uo0Kf130kzdK8T8e7=DVRb5ePaehu|NoIatF(luYCZ%MSWfsE(NX_TL'
        'e*P|uz}yO}{kCwS=I1+5{vRG_eFSqa3#vNw^bV`9N_bJ#&4Kdw@DH!}gM=d!JbV<G@vDdB^BJ6@X`j0FjsRFp02mQ0NGTC_eX|0Z!g<hK(l98(Lk@^V7$APZRo9^BQAl0GfU~X{1*3Hha$N%}vt)SD'
        '^CGluLbbe&J^iBB35428UxZNIJqkv4`h~S!?(k#p6T#B42aVEi4AcQNLd2!tKVqZlcQpNCrr$Y2sOk*R%3(^=FQkpi2v2t=0;uMrr{ht8s~liKDF+0gG3Wvn$Y2<4hm8XA+hI$@Xxk1$F9&QyQ0+;9'
        '@>|44;|L#Mf|mf;b2t~Y&j|x;&=Q@I!+|w9H7BPS*tsjpOwTCM%P?iohm6$f0~;;+2Kr!Wm_7h_ciFT'),
    "external": ('c-rgqaB<`1lHy_j0S*oZ76t(ZWbhvf?nt5XVe$!3nh{EOK<O1sFmXn(oCH){5NbZUx{x4OSCH!eXaHsp2RnpTU>F4>5qP*d27u@YC|?6gpI|~&S8QMarsLyX977!ALm~rQgX7~F7)lI40Fh1&h_siH'
        'ffb^M5ypqu%*e!ulJ1$&@&PlPmH>+hD%dk{fJGb_Ot=|L{zDb80!2acOiU01IiNX(nbCj+qCx`AMHPb}Ha^&+)41|^0n`^0*oe#L0UX$UJqkv4KHtEGs;(%tI6tSfBr`v+7?STxlTtFvGK*mXq~`Nr'
        'KYtfSU~Yxgep|Ru^Ya}j{|^teK7zTI1yvn-dWY3lCA_HW=0N#-_=i{gLBf#<9zF`p_|?Pm`3%m{v`^i7M*u7)0E`G0q?CxezF7fH;XG(AX&4mYAqT`F3=qHIs%y~mD5S1oz**Ofg3-DLxvqhgSu(un'
        'c@f$+p<3R?o_^8m1VU}4FG8s99t9&i{leNVclfdQiD2p2gGT8$2I_zsA>z{SAF<K&JDPqm)9)N1RCNYu<uIk`7t%&$gr_?b0aWwR)A1-EtsF=Zf$&?zh${!CNRE~RqvZf*Ij}?wRb6swPEIim%K;k^'
        ')N%kl9ghNB<p3L6U)2IaGeZQRLm~_!NPRhc;>dkhCZrUB-gjjO_K6vx)`H?O1V=dnD{l~eU6{xLv=ZKds_9t)t==k;L{+D!r=MSvky@l*oSIyeTB28!SdKMax{MBnk_7-2hu<C'),
}


@needs_fiji
def test_the_general_reader_follows_no_name_in_hdf5(general, elsewhere):
    """It is read by a library in C, and such a file may take parts of its tree or its numbers from other files."""
    for folder, name in (("mine", "right"), ("mine", "link"), ("mine", "inside"), ("mine", "external"), ("other", "right")):
        (elsewhere / folder / f"{'set' if folder == 'other' else name}.h5").write_bytes(zlib.decompress(base64.b85decode(HDF5[name])))
        (elsewhere / folder / f"{name}.xml").write_text(f"""<?xml version="1.0"?><SpimData version="0.2"><SequenceDescription><ImageLoader format="bdv.hdf5">
            <hdf5 type="relative">{name}.h5</hdf5></ImageLoader><ViewSetups><ViewSetup><id>0</id><size>30 20 4</size><voxelSize><unit>um</unit>
            <size>0.2 0.2 1.0</size></voxelSize><attributes><channel>0</channel></attributes></ViewSetup></ViewSetups><Timepoints type="range">
            <first>0</first><last>0</last></Timepoints></SequenceDescription></SpimData>""")
    for name in ("right", "inside"):
        with open_images(elsewhere / f"mine/{name}.xml") as file:
            assert [int(file.plane(file.pictures[0], z=z)[0, 0]) for z in range(4)] == [7, 8, 9, 10], name
    for name in ("link", "external"):
        with pytest.raises(NoPicture), open_images(elsewhere / f"mine/{name}.xml"):
            pass
    with open_images(elsewhere / "mine/link.xml", elsewhere) as file:
        assert int(file.plane(file.pictures[0])[0, 0]) == 7


@needs_fiji
def test_an_hdf5_file_that_was_cut_off_says_so(general, tmp_path):
    whole = zlib.decompress(base64.b85decode(HDF5["right"]))
    (tmp_path / "set.h5").write_bytes(whole)
    assert not reading._ends_short(tmp_path / "set.h5")
    (tmp_path / "cut.h5").write_bytes(whole[:-1])
    with pytest.raises(NoPicture) as said, open_images(tmp_path / "cut.h5"):
        pass
    assert said.value.why == "cut_off"


@needs_fiji
def test_the_general_reader_follows_no_name_to_another_folder(general, elsewhere):
    mine, own = elsewhere / "mine", numbers(3, 20, 30)
    (mine / "linked.raw").symlink_to(elsewhere / "other/secret.raw")
    own.tofile(mine / "own.raw")
    asked = []

    class Web(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)

    server = http.server.HTTPServer(("127.0.0.1", 0), Web)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_address[1]}/secret.raw"
    with open_images(nrrd(mine / "right.nrrd", own, "data file: own.raw\n")) as file:
        assert np.array_equal(every_plane(file, file.pictures[0]).reshape(own.shape), own) and [Path(name).name for name in file.files] == ["own.raw"]
    for number, name in enumerate(("../other/secret.raw", str(elsewhere / "other/secret.raw"), "linked.raw", address)):
        with pytest.raises(NoPicture), open_images(nrrd(mine / f"{number}.nrrd", own, f"data file: {name}\n")):
            pass
    for number, name in enumerate(("../other/secret.tif", str(elsewhere / "other/secret.tif"), address)):
        (mine / f"{number}.pattern").write_text(name)
        with pytest.raises(NoPicture), open_images(mine / f"{number}.pattern"):
            pass
    server.shutdown()
    assert asked == []
    # A TIFF that the general reader is asked about, because it does not say what its four pages are.
    record = ome(["four.ome.tif", "../other/secret.tif"], 0).replace(b'SizeZ="1"', b'SizeZ="2"')
    with tifffile.TiffWriter(mine / "four.ome.tif") as out:
        for index in range(4):
            out.write(np.full((20, 30), index, np.uint16), contiguous=False, metadata=None, description=record if index == 0 else None)
    with open_images(mine / "four.ome.tif") as file:
        assert SECRET not in values_of(file) and 0 in values_of(file)


def micromanager(path, stack, position, positions, record=b"", listed=False):
    """A stack as Micro-Manager writes it: a summary behind the header, pages of one length, and the list of them at the end,
    or in a file beside it (``listed``). ``stack``: colours, heights, times, rows and columns. Gives the places of the pixels."""
    summary = json.dumps({"MicroManagerVersion": "2.0.1", "Channels": stack.shape[0], "Slices": stack.shape[1], "Frames": stack.shape[2], "Positions": positions,
                          "ChNames": ["DAPI", "Cy5"], "PixelSize_um": .325, "z-step_um": .5, "Interval_ms": 2000, "TimeFirst": False, "SlicesFirst": True,
                          "Prefix": path.name.split("_MMStack")[0], "Width": stack.shape[4], "Height": stack.shape[3]}).encode()
    content, index, starts = bytearray(24 if listed else 40) + summary + bytes(-len(summary) % 2), [], []
    content[:8] = struct.pack("<HHI", 0x4949, 42, len(content))
    order = [(c, z, t) for t in range(stack.shape[2]) for z in range(stack.shape[1]) for c in range(stack.shape[0])]
    for number, (c, z, t) in enumerate(order):
        start, pixels, more = len(content), stack[c, z, t].astype("<u2").tobytes(), record if number == 0 else b""
        index.append((c, z, t, position, start))
        behind = start + 162 + (12 + len(more) if more else 0)  # the pixels follow the page at once
        starts.append(behind)
        note = json.dumps({"ChannelIndex": c}).encode()
        tags = [(256, 3, 1, stack.shape[4]), (257, 3, 1, stack.shape[3]), (258, 3, 1, 16), (259, 3, 1, 1), (262, 3, 1, 1),
                *([(270, 2, len(more), start + 174)] if more else []), (273, 4, 1, behind), (277, 3, 1, 1), (278, 3, 1, stack.shape[3]), (279, 4, 1, len(pixels)),
                (282, 5, 1, behind + len(pixels)), (283, 5, 1, behind + len(pixels) + 8), (296, 3, 1, 1), (51123, 2, len(note), behind + len(pixels) + 16)]
        end = behind + len(pixels) + 16 + len(note)
        content += struct.pack("<H", len(tags)) + b"".join(struct.pack("<HHII", *tag) for tag in tags)
        content += struct.pack("<I", end + end % 2 if number + 1 < len(order) else 0) + more + pixels + struct.pack("<4I", 1, 1, 1, 1) + note
        content += bytes(len(content) % 2)
    if listed:
        content[8:24] = struct.pack("<4I", 483729, 2, 2355492, len(summary))
    else:
        content[8:40] = struct.pack("<8I", 54773648, len(content), 0, 0, 0, 0, 2355492, len(summary))
        content += struct.pack("<2I", 3453623, len(index)) + b"".join(struct.pack("<5I", *one) for one in index)
    path.write_bytes(content)
    return starts


def test_the_stacks_of_micromanager(elsewhere):
    """Each position in a file of its own, as it writes them by default, with a record of OME or without one."""
    mine, stacks = elsewhere / "mine", numbers(2, 2, 3, 4, 20, 30)
    for position, stack in enumerate(stacks):
        micromanager(mine / f"run_MMStack_Pos{position}.ome.tif", stack, position, 2)
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        assert [sizes(picture) for picture in file.pictures] == [(2, 3, 4, 20, 30)] * 2 and [Path(name).name for name in file.files] == ["run_MMStack_Pos0.ome.tif"]
        for picture, stack in zip(file.pictures, stacks, strict=True):
            assert np.array_equal(every_plane(file, picture), stack) and [channel.name for channel in picture.channels] == ["DAPI", "Cy5"]
            assert (picture.pixel_size_um, picture.z_step_um, picture.time_step_s, picture.unnamed) == ((.325, .325), .5, 2, "")
    (mine / "run_MMStack_Pos0.ome.tif").unlink()
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        assert np.array_equal(every_plane(file, file.pictures[0]), stacks[1]) and len(file.pictures) == 1 and not file.files
    # The record of OME in the first page has the name of each position.
    images = "".join(f'<Image ID="Image:{image}" Name="well {image}"><Pixels ID="Pixels:{image}" DimensionOrder="XYCZT" Type="uint16" SizeX="30" SizeY="20" SizeC="2" SizeZ="3" '
                     f'SizeT="4" PhysicalSizeX="0.325" PhysicalSizeY="0.325"><Channel ID="Channel:{image}:0" Name="Hoechst"/><Channel ID="Channel:{image}:1" Name="Cy5"/>'
                     f'<TiffData IFD="0" PlaneCount="24"><UUID FileName="run_MMStack_Pos{image}.ome.tif">urn:uuid:{image}</UUID></TiffData></Pixels></Image>' for image in range(2))
    for position, stack in enumerate(stacks):
        record = f'<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:{position}">{images}</OME>'.encode()
        micromanager(mine / f"run_MMStack_Pos{position}.ome.tif", stack, position, 2, record + bytes(1 + len(record) % 2))
    with open_images(mine / "run_MMStack_Pos0.ome.tif") as file:
        assert [(picture.name, picture.channels[0].name, picture.series) for picture in file.pictures] == [("well 0", "Hoechst", 0), ("well 1", "Hoechst", 1)]
        assert all(np.array_equal(every_plane(file, picture), stack) for picture, stack in zip(file.pictures, stacks, strict=True))
    (mine / "run_MMStack_Pos0.ome.tif").unlink()
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        picture, = file.pictures
        assert picture.name == "well 1" and np.array_equal(every_plane(file, picture), stacks[1]) and file.absent == ("run_MMStack_Pos0.ome.tif",)
    # A stack beside it that is only a link to one of somebody else.
    micromanager(elsewhere / "other/run_MMStack_Pos0.ome.tif", np.full(stacks[0].shape, SECRET), 0, 2)
    (mine / "run_MMStack_Pos0.ome.tif").symlink_to(elsewhere / "other/run_MMStack_Pos0.ome.tif")
    with open_images(mine / "run_MMStack_Pos1.ome.tif") as file:
        assert SECRET not in values_of(file) and set(np.unique(stacks[1])) <= values_of(file) and file.absent == ("run_MMStack_Pos0.ome.tif",)


def test_the_list_of_an_ndtiff_leads_to_no_other_folder(elsewhere):
    """The other way in which Micro-Manager writes: the names of the files stand in a list beside them."""
    mine, stack = elsewhere / "mine", numbers(2, 3, 4, 20, 30)
    starts = micromanager(mine / "NDTiffStack.tif", stack, 0, 1, listed=True)
    micromanager(elsewhere / "other/NDTiffStack.tif", np.full(stack.shape, SECRET), 0, 1, listed=True)

    def entry(place, name, start):
        axes = json.dumps(dict(zip(("channel", "z", "time"), map(int, place), strict=True))).encode()
        return struct.pack("<I", len(axes)) + axes + struct.pack("<I", len(name)) + name.encode() + struct.pack("<IiiiiIii", start, 30, 20, 1, 0, 0, 0, 0)

    order = [(c, z, t) for t in range(4) for z in range(3) for c in range(2)]
    (mine / "NDTiff.index").write_bytes(b"".join(entry(place, "NDTiffStack.tif", start) for place, start in zip(order, starts, strict=True)))
    with open_images(mine / "NDTiffStack.tif") as file:
        picture, = file.pictures
        assert np.array_equal(every_plane(file, picture), stack) and picture.pixel_size_um == (.325, .325) and picture.channels[1].name == "Cy5"
    (mine / "NDTiff.index").write_bytes(b"".join(entry(place, "../other/NDTiffStack.tif", start) for place, start in zip(order, starts, strict=True)))
    with open_images(mine / "NDTiffStack.tif") as file:
        assert values_of(file) == set(np.unique(stack).tolist()) and file.absent == ("../other/NDTiffStack.tif",)


def test_a_folder_of_olympus_follows_no_link(elsewhere):
    mine = elsewhere / "mine"
    shutil.copy(FORMATS / "spleen.oib", mine / "a.oif")
    (mine / "a.oif.files").mkdir()
    (mine / "a.oif.files/s_C001.tif").symlink_to(elsewhere / "other/secret.tif")
    with pytest.raises(NoPicture), open_images(mine / "a.oif"):
        pass


@needs_fiji
def test_a_file_with_a_japanese_name(general, tmp_path, monkeypatch):
    """Also on a computer that was set to no language, as a container is."""
    reading.close_general_reader()
    monkeypatch.setenv("LC_ALL", "C")
    values = numbers(3, 10, 40)
    with open_images(nrrd(tmp_path / "核小体 ①.nrrd", values)) as file:
        assert np.array_equal(every_plane(file, file.pictures[0]).reshape(3, 10, 40), values)
    reading.close_general_reader()


@needs_fiji
def test_the_general_reader_ends_with_the_process_that_asked(general, tmp_path):
    """Also when that one was stopped in the middle of a question, as at a time limit: then nobody else would end it."""
    nikon(tmp_path / "long.nd2", numbers(1500, 2000, 6, kind=np.uint8, top=256))
    code = ("import sys; from pathlib import Path; from cytellect_analysis import open_images as reading; reader = reading.general_reader();"
            "print(reader._process.pid, reader.scratch, flush=True); path = Path(sys.argv[1]);"
            "reader.ask(file=1, open=str(path), folder=str(path.parent), looped=True)")
    asking = subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "long.nd2")], stdout=subprocess.PIPE, text=True)
    pid, scratch = asking.stdout.readline().split()
    java = psutil.Process(int(pid))
    time.sleep(5)
    assert java.is_running() and asking.poll() is None
    asking.kill()
    asking.wait()
    java.wait(30)
    assert not Path(scratch).exists()


@needs_fiji
@pytest.mark.skipif(sys.platform != "linux", reason="asks the system which files a process has open")
def test_a_file_is_let_go_when_it_is_closed(general, tmp_path):
    """On Windows nobody could rename or replace it otherwise."""
    java = psutil.Process(reading.general_reader()._process.pid)

    def held():
        return [one.path for one in java.open_files() if one.path.startswith(str(tmp_path))]
    with open_images(nrrd(tmp_path / "a.nrrd", numbers(2, 20, 40))) as file, open_images(nrrd(tmp_path / "b.nrrd", numbers(2, 20, 40))) as other:
        file.plane(file.pictures[0]), other.plane(other.pictures[0])
        assert held()
    assert not held() and not reading.general_reader().held
    (tmp_path / "broken.nd2").write_bytes((FORMATS / "hippocampus.nd2").read_bytes()[:9000])
    with pytest.raises(NoPicture), open_images(tmp_path / "broken.nd2"):
        pass
    assert not held()


@needs_fiji
def test_the_general_reader_only_begins_a_large_plane_when_it_opens_a_file(general, tmp_path, monkeypatch):
    whole = nrrd(tmp_path / "large.nrrd", np.zeros((1, 2, 40), np.uint8))
    size = 9000
    head = whole.read_bytes()[:-80].replace(b"sizes: 40 2 1", f"sizes: {size} {size} 1".encode())
    with whole.open("wb") as out:
        out.write(head)
        out.truncate(len(head) + size * size)  # nothing on the disk but its length
    asked, ask = [], reading._GeneralReader.ask
    monkeypatch.setattr(reading._GeneralReader, "ask", lambda reader, **request: asked.append(request) or ask(reader, **request))
    with open_images(whole) as file:
        assert sizes(file.pictures[0]) == (1, 1, 1, size, size) and any("series" in one for one in asked) and not any("plane" in one for one in asked)
        assert not file.plane(file.pictures[0]).any() and asked[-1]["plane"]


@needs_fiji
def test_the_end_of_the_memory_is_not_said_of_the_file(general, monkeypatch):
    reading.close_general_reader()
    monkeypatch.setattr(reading, "ROOM", reading.Room(heap_mb=2048, seconds=0.001))
    with pytest.raises(reading.OutOfRoom) as said, open_images(FORMATS / "hippocampus.nd2"):
        pass
    assert said.value.why == "time"


@needs_fiji
def test_a_file_that_is_open_is_not_lost_for_want_of_a_better_name(general, tmp_path, monkeypatch):
    """The general reader is only asked what the planes are called. The planes themselves are there."""
    values = numbers(6, 10, 12)
    with tifffile.TiffWriter(tmp_path / "a.tif") as out:
        for plane in values:
            out.write(plane, contiguous=False, metadata=None)
    reading.close_general_reader()
    monkeypatch.setattr(reading, "ROOM", reading.Room(seconds=0.001))
    with open_images(tmp_path / "a.tif") as file:
        assert file.pictures[0].unnamed == "Z" and np.array_equal(every_plane(file, file.pictures[0])[0, :, 0], values)


def test_a_picture_that_no_reader_can_unpack_says_so():
    """The photons of a lifetime image, which Leica packs in a way of its own. The picture made from them can be read."""
    from liffile import LifFlimImage
    with pytest.raises(MissingPlane):
        reading._Lif._reader(object.__new__(reading._Lif), object.__new__(LifFlimImage), {})({"H": 0})


@needs_fiji
def test_a_general_reader_that_does_not_start_says_nothing_of_the_file(general, tmp_path, monkeypatch):
    """As with a Fiji that lacks a library, or that brings a Java which the program does not know."""
    whole = nrrd(tmp_path / "a.nrrd", numbers(2, 20, 40))
    assets = Path(__file__).parents[1] / "engines/fiji"
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/images.lock.json").write_text((assets / "images.lock.json").read_text())
    (tmp_path / "assets/CytellectImages.java").write_text((assets / "CytellectImages.java").read_text().replace("import loci.formats.*;", "import loci.formats.missing.*;"))
    reading.close_general_reader()
    with monkeypatch.context() as other:
        other.setenv("CYTELLECT_ENGINE_ASSETS", str(tmp_path / "assets"))
        with pytest.raises(NoPicture) as said, open_images(whole):
            pass
        assert said.value.why == "reader_missing" and "does_not_start" in said.value.tried["General"]
    with open_images(whole) as file:
        assert file.pictures


@needs_fiji
def test_the_general_reader_goes_on_after_a_broken_file(general, tmp_path):
    (tmp_path / "broken.nd2").write_bytes((FORMATS / "hippocampus.nd2").read_bytes()[:3000])
    with pytest.raises(NoPicture), open_images(tmp_path / "broken.nd2"):
        pass
    with open_images(FORMATS / "hippocampus.nd2") as file:
        assert file.plane(file.pictures[0]).shape == (194, 194)


def test_what_is_kept_for_the_analysis_is_read_by_the_rest_of_the_product(tmp_path):
    with open_images(FORMATS / "spleen.oib") as file:
        picture = file.pictures[0]
        planes = [file.plane(picture, c=index) for index in range(2)]
        kept_as(tmp_path / "ome.tif", planes, picture, planes[0].dtype)
    assert np.array_equal(read_tiff(tmp_path / "ome.tif", channel_indices=[0, 1]), np.stack(planes))
    with open_images(tmp_path / "ome.tif") as file:
        again = file.pictures[0]
        assert [channel.dye for channel in again.channels] == ["DAPI", "Alexa Fluor 594"]
        assert (again.pixel_size_um, again.acquired, again.bits) == (picture.pixel_size_um, picture.acquired, picture.bits)
        assert again.channels[0].emission_nm == 461
