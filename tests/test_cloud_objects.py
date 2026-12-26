"""The object storage of the Web service (cytellect_api/cloud/objects.py): the names of its objects, what is asked of it, and the
addresses that are handed out for one object each.

The storage is one on this computer (fake_s3.py). With CYTELLECT_TEST_OBJECTS=real the same tests ask the bucket that the settings
CYTELLECT_OBJECT_… name, and delete what they wrote under incoming/: by hand, with the permission of the owner
(docs/drafts/cloud-migration/units-worker.md, K5-1).
"""

import http.client
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from cytellect_api.cloud import objects as window
from cytellect_api.cloud.objects import (
    AnswerBroken,
    ObjectExists,
    StorageError,
    belongs,
    check_storage,
    deletion_key,
    field_key,
    import_key,
    incoming_key,
    run_key,
    table_key,
    workspace_prefix,
)
from cytellect_api.config import Settings
from cytellect_api.db import uid
from fake_s3 import FakeS3

LAB, WORKSPACE, ITEM, ATTEMPT = (f"{number}0000000-0000-4000-8000-00000000000a" for number in range(1, 5))
# Read before the tests begin: each of them runs without the services of a developer (conftest.py).
REAL = {name.removeprefix("CYTELLECT_").lower(): value for name, value in os.environ.items()
        if name.startswith("CYTELLECT_OBJECT_")} if os.environ.get("CYTELLECT_TEST_OBJECTS") == "real" else None


# The names

def test_a_name_holds_numbers_and_fixed_words():
    kept = f"labs/{LAB}/{WORKSPACE}"
    assert workspace_prefix(LAB, WORKSPACE) == f"{kept}/"
    for name in ("ch0.tif", "ch12.tif", "ome.tif", "labels.tif", "array0.npy", "array31.npy", "outline0.npy", "outline7.npy"):
        assert field_key(LAB, WORKSPACE, ITEM, ATTEMPT, name) == f"{kept}/fields/{ITEM}/{ATTEMPT}/{name}.cyz"
    assert import_key(LAB, WORKSPACE, ITEM, ATTEMPT, 1203) == f"{kept}/imports/{ITEM}/{ATTEMPT}/1203.cyz"
    for name in ("table.json", "input.csv"):
        assert table_key(LAB, WORKSPACE, ITEM, name) == f"{kept}/tables/{ITEM}/{name}.cyz"
    assert run_key(LAB, WORKSPACE, ATTEMPT, 0) == f"{kept}/runs/{ATTEMPT}/0.cyz"
    assert run_key(LAB, WORKSPACE, ATTEMPT, 17, packed=False) == f"{kept}/runs/{ATTEMPT}/17.zip"
    assert [incoming_key(LAB, ITEM, sent) for sent in ("ch0.tif", "ome.tif", "labels.tif", 0, 4711)] == [
        f"incoming/{LAB}/{ITEM}/{name}" for name in ("ch0.tif", "ome.tif", "labels.tif", "0", "4711")]
    assert deletion_key(WORKSPACE, 1797638400123, "trash") == f"ledger/deletions/{WORKSPACE}/1797638400123-trash.json"


MADE = {
    "incoming": (lambda a, b: incoming_key(a, b, 0), 2), "workspace": (workspace_prefix, 2),
    "field": (lambda a, b, c, d: field_key(a, b, c, d, "ome.tif"), 4), "import": (lambda a, b, c, d: import_key(a, b, c, d, 0), 4),
    "table": (lambda a, b, c: table_key(a, b, c, "input.csv"), 3), "run": (lambda a, b, c: run_key(a, b, c, 0), 3),
    "deletion": (lambda a: deletion_key(a, 0, "purge"), 1),
}


@pytest.mark.parametrize("kind", MADE)
@pytest.mark.parametrize("wrong", ["", None, " ", "..", "*", "1", LAB.replace("-", ""), LAB.upper(), f"{LAB}/", f"{LAB}\n", f"{{{LAB}}}", f"{LAB}/{LAB}"])
def test_a_name_with_an_empty_number_is_refused(kind, wrong):
    """It would be the beginning of the names of a whole laboratory, or of all."""
    make, count = MADE[kind]
    assert make(*[LAB] * count).count(LAB) == count
    for place in range(count):
        with pytest.raises(ValueError, match="^object_name_invalid$"):
            make(*[wrong if number == place else LAB for number in range(count)])


def test_the_name_of_a_file_a_colour_or_a_place_is_no_part_of_a_name():
    """Colours get their ids from what the file and the researcher call them (docs/generic-regions.md, "Imports")."""
    made = [*(lambda name=name: field_key(LAB, WORKSPACE, ITEM, ATTEMPT, name) for name in (
                "", "channel-dapi.npy", "outline-alexa488-tubulin.npy", "HeLa siNPM1.czi", "ch.tif", "ch00.tif", "ch-1.tif", "ch0.tif\n", "ch٣.tif",
                "ch0.tif.cyz", "ch0.npy", "ome0.tif", "labels.npy", "array.npy", "array0.tif", "../ome.tif", "x/ome.tif", "OME.tif")),
            *(lambda name=name: table_key(LAB, WORKSPACE, ITEM, name) for name in ("", "table.csv", "siNPM1.csv", "table.json/x")),
            *(lambda sent=sent: incoming_key(LAB, ITEM, sent) for sent in ("", "0", "ch0", "array0.npy", "HeLa.czi", "../ome.tif", "ome.tif/x", None, 1.0, -1)),
            *(lambda number=number: run_key(LAB, WORKSPACE, ATTEMPT, number) for number in ("0", "result.json", -1, 1.0, True, None)),
            lambda: import_key(LAB, WORKSPACE, ITEM, ATTEMPT, "HeLa.czi"), lambda: import_key(LAB, WORKSPACE, ITEM, ATTEMPT, -1),
            lambda: deletion_key(WORKSPACE, -1, "purge"), lambda: deletion_key(WORKSPACE, 0, "siNPM1")]
    for make in made:
        with pytest.raises(ValueError, match="^object_name_invalid$"):
            make()


def test_an_object_belongs_to_one_workspace_of_one_laboratory():
    own = [incoming_key(LAB, ITEM, 0), field_key(LAB, WORKSPACE, ITEM, ATTEMPT, "ome.tif"), run_key(LAB, WORKSPACE, ATTEMPT, 0)]
    assert all(belongs(key, LAB, WORKSPACE) for key in own)
    for key in own:
        assert not belongs(key, ITEM, WORKSPACE) and not belongs(key, None, WORKSPACE)
    assert not belongs(field_key(LAB, ITEM, ITEM, ATTEMPT, "ome.tif"), LAB, WORKSPACE)  # Another one of the same laboratory.
    assert not belongs(deletion_key(WORKSPACE, 0, "purge"), LAB, WORKSPACE) and not belongs("", LAB, WORKSPACE)


# What is asked of the storage

@pytest.fixture
def storage():
    """One that this test may change, on this computer."""
    pytest.importorskip("boto3")
    if REAL:
        pytest.skip("needs a storage whose clock and faults the test chooses")
    with FakeS3() as fake:
        yield fake


@pytest.fixture
def settings(tmp_path, request):
    """Those of the storage that is tested."""
    pytest.importorskip("boto3")
    if REAL:
        return Settings(tmp_path, **REAL)
    return Settings(tmp_path, **request.getfixturevalue("storage").settings)


@pytest.fixture
def objects(settings):
    return window.Objects.open(settings)


@pytest.fixture
def key(objects):
    """Makes names under incoming/, all of one laboratory. At the end nothing of it is left."""
    lab, receipt = uid(), uid()
    yield lambda number=0: incoming_key(lab, receipt, number)
    left = [name for name, _, _ in objects.list(f"incoming/{lab}/")]
    assert objects.delete(left) == [] and list(objects.list(f"incoming/{lab}/")) == []


def test_an_object_is_written_read_and_deleted(objects, key, tmp_path):
    large = bytes(range(256)) * 12_345  # three pieces and a part of one
    (tmp_path / "large").write_bytes(large)
    for number, (content, given) in enumerate([(b"", b""), (b"text", b"text"), (large, large), (large, tmp_path / "large")]):
        objects.put(key(number), given)
        assert objects.get(key(number)) == content and objects.size(key(number)) == len(content)
        pieces = list(objects.stream(key(number)))
        assert b"".join(pieces) == content and max(map(len, pieces), default=0) <= 1024**2
    prefix = key(0).rpartition("/")[0]
    assert [(name, size) for name, size, _ in objects.list(f"{prefix}/")] == [(key(0), 0), (key(1), 4), (key(2), len(large)), (key(3), len(large))]
    assert objects.delete([key(1), key(2), key(77)]) == []  # One that was never there is not missed.
    assert [name for name, _, _ in objects.list(f"{prefix}/")] == [key(0), key(3)]
    assert objects.delete([]) == []


def test_what_is_not_there_is_not_found(objects, key):
    assert objects.size(key()) is None
    for ask in (objects.get, lambda name: next(objects.stream(name))):
        with pytest.raises(FileNotFoundError, match="^stored_file_missing$"):
            ask(key())


def test_a_second_write_is_refused(objects, key, tmp_path):
    objects.put(key(), b"first")
    (tmp_path / "second").write_bytes(b"second")
    for second in (b"second", tmp_path / "second", b"first"):
        with pytest.raises(ObjectExists, match="^stored_file_exists$"):
            objects.put(key(), second)
    assert objects.get(key()) == b"first"


def test_a_second_write_of_what_is_kept_is_refused_alike(storage, objects, waits, monkeypatch):
    """R2 looks first whether the object is kept from being changed, and answers otherwise then (contracts.md, section 5.1)."""
    slept = []
    monkeypatch.setattr(window, "time", SimpleNamespace(sleep=lambda seconds: slept.append(seconds) or setattr(storage, "later", storage.later + seconds)))
    kept, sent = run_key(LAB, WORKSPACE, ATTEMPT, 0), incoming_key(LAB, ITEM, 0)
    for name in (kept, sent):
        objects.put(name, b"first")
        for _ in range(2):  # At once, when the name cannot be written yet, and later.
            with pytest.raises(ObjectExists, match="^stored_file_exists$"):
                objects.put(name, b"second")
            storage.later += 5
        assert objects.get(name) == b"first"
    assert slept == [1, 1]
    storage.objects[kept].written -= 14 * 86400  # Then it can be deleted, and still not be written over.
    with pytest.raises(ObjectExists):
        objects.put(kept, b"second")


@pytest.mark.parametrize("prefix", ["labs/", "incoming/"])
def test_an_object_whose_answer_was_lost_is_known_to_be_there(storage, objects, tmp_path, prefix):
    """The library asks once more by itself, and is told that there is one of this name."""
    name = run_key(LAB, WORKSPACE, ATTEMPT, 0) if prefix == "labs/" else incoming_key(LAB, ITEM, 0)
    (tmp_path / "result").write_bytes(b"a result" * 1000)
    storage.lost = 1
    with pytest.raises(ObjectExists):
        objects.put(name, tmp_path / "result")
    assert objects.get(name) == b"a result" * 1000


def test_what_may_not_be_read_is_not_called_missing(storage, objects):
    """And what may not be written is not called there."""
    name = incoming_key(LAB, ITEM, 0)
    objects.put(name, b"text")
    storage.denied = {"GET", "HEAD", "PUT", "POST"}
    for ask, code in ((lambda: objects.get(name), "AccessDenied"), (lambda: objects.size(name), "403"), (lambda: list(objects.list("incoming/")), "AccessDenied"),
                      (lambda: objects.put(incoming_key(LAB, ITEM, 1), b"text"), "AccessDenied"), (lambda: objects.delete([name]), "AccessDenied")):
        with pytest.raises(StorageError, match=f"^{code}$"):
            ask()


def test_of_several_writes_at_once_one_is_kept(objects, key):
    begin, kept, refused = threading.Barrier(8), [], []

    def write(number):
        begin.wait(30)
        try:
            objects.put(key(), str(number).encode() * 100_000)
            kept.append(number)
        except ObjectExists:
            refused.append(number)

    threads = [threading.Thread(target=write, args=(number,)) for number in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(kept) == 1 and len(refused) == 7
    assert objects.get(key()) == str(kept[0]).encode() * 100_000


def test_a_list_goes_on_after_its_first_page(storage, objects):
    storage.page = 3
    names = sorted(incoming_key(LAB, ITEM, number) for number in range(8))
    for number, name in enumerate(names):
        objects.put(name, bytes(number))
    storage.objects[names[0]].written -= 1000
    objects.put(incoming_key(ITEM, LAB, 0), b"of another laboratory")
    found = list(objects.list(f"incoming/{LAB}/"))
    assert [(name, size) for name, size, _ in found] == [(name, number) for number, name in enumerate(names)]
    assert storage.asked.count(("GET", "")) == 3
    written = [when for _, _, when in objects.list("incoming/")]
    assert len(written) == 9 and 990 < max(written) - min(written) < 1100


def test_what_is_kept_for_14_days_is_named_when_it_is_deleted(storage, objects):
    kept, sent = run_key(LAB, WORKSPACE, ATTEMPT, 0), incoming_key(LAB, ITEM, 0)
    objects.put(kept, b"kept")
    objects.put(sent, b"sent")
    assert objects.delete([sent, kept]) == [kept] and list(storage.objects) == [kept]
    storage.objects[kept].written -= 14 * 86400
    assert objects.delete([kept]) == [] and not storage.objects


def test_more_names_are_deleted_than_one_request_takes(storage, objects):
    names = [incoming_key(LAB, ITEM, number) for number in range(2001)]
    objects.put(names[-1], b"")
    assert objects.delete(iter(names)) == [] and not storage.objects
    assert [method for method, _ in storage.asked] == ["PUT", "POST", "POST", "POST"]


# When it does not answer

@pytest.fixture
def waits(monkeypatch, objects):
    """The seconds between two tries, which are not waited."""
    waited: list[float] = []
    monkeypatch.setattr("botocore.endpoint.time", SimpleNamespace(sleep=waited.append))
    return waited


def test_a_fault_that_passes_is_not_noticed(storage, objects, waits):
    for ask, answer in ((lambda: objects.put(incoming_key(LAB, ITEM, 0), b"text"), None), (lambda: objects.get(incoming_key(LAB, ITEM, 0)), b"text"),
                        (lambda: objects.size(incoming_key(LAB, ITEM, 0)), 4), (lambda: len(list(objects.list("incoming/"))), 1),
                        (lambda: objects.delete([incoming_key(LAB, ITEM, 0)]), [])):
        storage.failing = 2
        assert ask() == answer and storage.failing == 0
    assert len(waits) == 10


def test_a_fault_that_stays_ends_after_three_tries_and_is_not_called_missing(storage, objects, waits):
    objects.put(incoming_key(LAB, ITEM, 0), b"text")
    for ask in (lambda: objects.put(incoming_key(LAB, ITEM, 1), b"text"), lambda: objects.get(incoming_key(LAB, ITEM, 0)),
                lambda: objects.delete([incoming_key(LAB, ITEM, 0)]), lambda: list(objects.list("incoming/"))):
        storage.failing = 4
        with pytest.raises(StorageError, match="^SlowDown$"):
            ask()
        assert storage.failing == 1
    storage.failing = 4
    with pytest.raises(StorageError, match="^503$"):  # An answer to HEAD has no text.
        objects.size(incoming_key(LAB, ITEM, 0))
    storage.failing = 0
    assert objects.get(incoming_key(LAB, ITEM, 0)) == b"text"


def test_a_storage_that_falls_silent_is_not_waited_for(storage, settings, waits, monkeypatch):
    assert window.SECONDS == {"connect_timeout": 5, "read_timeout": 30}
    monkeypatch.setitem(window.SECONDS, "read_timeout", 0.2)
    objects, silent, asked = window.Objects.open(settings), threading.Event(), []
    objects.put(incoming_key(LAB, ITEM, 0), b"text")
    storage.hold = lambda method, key: asked.append(method) or silent.wait(30)
    begun = time.monotonic()
    with pytest.raises(StorageError, match="^ReadTimeoutError$"):
        objects.get(incoming_key(LAB, ITEM, 0))
    assert asked == ["GET"] * 3 and time.monotonic() - begun < 20
    silent.set()


def test_an_answer_that_breaks_off_is_no_object(storage, objects):
    objects.put(incoming_key(LAB, ITEM, 0), bytes(3_000_000))
    storage.cut = 1
    with pytest.raises(AnswerBroken, match="^[A-Za-z]+$"):
        objects.get(incoming_key(LAB, ITEM, 0))
    assert objects.get(incoming_key(LAB, ITEM, 0)) == bytes(3_000_000)


def test_a_fault_of_tls_in_the_middle_of_an_answer_is_one_that_breaks_off(storage, objects, monkeypatch):
    """The library passes it on as it comes, with the address in its text."""
    from urllib3.exceptions import SSLError
    from urllib3.response import HTTPResponse

    objects.put(incoming_key(LAB, ITEM, 0), bytes(3_000_000))
    read, pieces = HTTPResponse.read, []

    def broken(answer, *args, **options):
        pieces.append(answer)
        if len(pieces) > 1:
            raise SSLError(f"{storage.endpoint}: decryption failed or bad record mac")
        return read(answer, *args, **options)

    monkeypatch.setattr(HTTPResponse, "read", broken)
    with pytest.raises(AnswerBroken, match="^SSLError$") as failed:
        objects.get(incoming_key(LAB, ITEM, 0))
    assert failed.value.__cause__ is None and failed.value.__suppress_context__


def test_nothing_of_the_address_is_logged_when_many_ask_at_once(storage, objects, caplog):
    many = window.CONNECTIONS + 8
    objects.put(incoming_key(LAB, ITEM, 0), b"text")
    together = threading.Barrier(many)
    storage.hold = lambda method, name: together.wait(30)
    with ThreadPoolExecutor(many) as threads:
        assert set(threads.map(lambda _: objects.get(incoming_key(LAB, ITEM, 0)), range(many))) == {b"text"}
    assert not caplog.records


def test_a_fault_is_named_without_the_address(storage, tmp_path, waits):
    """Its text is written to the log and shown by `cytellect cloud check`."""
    def refused(**changed):
        with pytest.raises(StorageError) as failed:
            window.Objects.open(Settings(tmp_path, **{**storage.settings, **changed})).get(incoming_key(LAB, ITEM, 0))
        # No earlier error, whose text holds the address, is shown with it.
        assert failed.value.__cause__ is None and failed.value.__suppress_context__
        assert not isinstance(failed.value, FileNotFoundError)
        return str(failed.value)

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        nobody = f"http://127.0.0.1:{free.getsockname()[1]}"
    assert refused(object_secret_access_key="another") == "SignatureDoesNotMatch"
    assert refused(object_access_key_id="another") == "SignatureDoesNotMatch"
    assert refused(object_bucket="another-bucket") == "NoSuchBucket"
    assert refused(object_endpoint=nobody) == "EndpointConnectionError"


# The addresses that are handed out

def ask(address, method, body=None, headers=None, key=None):
    """As a browser or a container does, which know the address alone. The status, the content and the headers of the answer."""
    parts = urlsplit(address)
    connection = (http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection)(parts.netloc, timeout=30)
    path = parts.path if key is None else f"{parts.path.partition('/incoming/')[0]}/{key}"
    try:
        connection.request(method, f"{path}?{parts.query}" if parts.query else path, body, headers or {})
        answer = connection.getresponse()
        return answer.status, answer.read(), {name.lower(): value for name, value in answer.getheaders()}
    finally:
        connection.close()


SENT = {"content-type": "application/octet-stream", "if-none-match": "*"}


def test_a_link_opens_only_its_own_object(objects, key, request):
    """TN-03 of docs/drafts/cloud-migration/tests.md."""
    objects.put(key(0), b"mine")
    objects.put(key(1), b"another")
    get, put, head = objects.url("GET", key(0)), objects.url("PUT", key(2), headers={"content-type": SENT["content-type"]}), objects.url("HEAD", key(0))
    assert ask(get, "GET")[:2] == (200, b"mine")
    status, content, headers = ask(head, "HEAD")
    assert (status, content, headers["content-length"]) == (200, b"", "4")
    # Another object, another thing to do with it, and no signature.
    assert ask(get, "GET", key=key(1))[0] == 403
    assert [ask(get, method, b"changed", SENT)[0] for method in ("PUT", "DELETE")] == [403, 403]
    assert [ask(address, "GET")[0] for address in (head, put)] == [403, 403]
    assert ask(get.partition("?")[0], "GET")[0] in (400, 401, 403)
    # It is written once, by whoever says so, and as the kind of file that was announced.
    assert ask(put, "PUT", b"sent", {"content-type": SENT["content-type"]})[0] == 403
    assert ask(put, "PUT", b"sent", {**SENT, "content-type": "text/html"})[0] == 403
    assert ask(put, "PUT", b"sent", SENT, key=key(3))[0] == 403
    assert objects.size(key(2)) is None and objects.size(key(3)) is None
    assert ask(put, "PUT", b"sent", SENT)[0] == 200 and objects.get(key(2)) == b"sent"
    time.sleep(1.1)  # One name can be written once a second.
    assert ask(put, "PUT", b"again", SENT)[0] == 412 and objects.get(key(2)) == b"sent"
    if not REAL:
        storage = request.getfixturevalue("storage")
        for later, status in ((890, 200), (901, 403)):
            storage.later = later
            assert ask(get, "GET")[0] == status and ask(put, "PUT", b"again", SENT)[0] == (412 if status == 200 else 403)
        storage.later = 0


def test_an_address_has_the_bucket_in_the_name_of_its_host():
    """Tigris takes no other form for a new bucket (scripts/cloud_measure.py)."""
    pytest.importorskip("boto3")
    objects = window.Objects("https://storage.example", "bucket-1", "an-id", "a-secret")
    for method in ("GET", "PUT", "HEAD"):
        address = urlsplit(objects.url(method, incoming_key(LAB, ITEM, 0)))
        assert (address.scheme, address.netloc, address.path) == ("https", "bucket-1.storage.example", f"/incoming/{LAB}/{ITEM}/0")
        assert "a-secret" not in address.query


def test_a_link_to_a_download_carries_its_name(objects, key):
    """The name that the browser gives the file is written with the object, by whoever wrote it."""
    named = 'attachment; filename="cytellect.zip"'
    objects.put(key(0), b"PK", content_type="application/zip", disposition=named)
    put = objects.url("PUT", key(1), headers={"Content-Type": "application/zip", "Content-Disposition": named})
    assert ask(put, "PUT", b"PK", {"content-type": "application/zip", "if-none-match": "*"})[0] == 403
    assert ask(put, "PUT", b"PK", {"content-type": "application/zip", "content-disposition": named, "if-none-match": "*"})[0] == 200
    for number in (0, 1):
        status, content, headers = ask(objects.url("GET", key(number)), "GET")
        assert (status, content, headers["content-type"], headers["content-disposition"]) == (200, b"PK", "application/zip", named)


# `cytellect cloud check`

def test_the_storage_is_checked_and_nothing_stays(settings, objects, request):
    check_storage(settings)
    if not REAL:
        storage = request.getfixturevalue("storage")
        assert [method for method, _ in storage.asked] == ["PUT", "GET", "POST", "HEAD"] and not storage.objects
        assert all(name.startswith("incoming/") for method, name in storage.asked if name)


def test_a_storage_that_does_not_do_its_work_is_found(storage, settings, tmp_path, monkeypatch):
    with pytest.raises(StorageError, match="^SignatureDoesNotMatch$"):
        check_storage(Settings(tmp_path, **{**storage.settings, "object_secret_access_key": "another"}))

    def changed(method, name):
        if method == "GET":
            storage.objects[name].data = b"other"

    storage.hold = changed
    with pytest.raises(StorageError, match="^OtherContent$"):
        check_storage(settings)
    storage.hold = lambda method, name: None
    assert not storage.objects  # It is deleted all the same.
    monkeypatch.setattr(storage, "locked", lambda name: name in storage.objects)
    with pytest.raises(StorageError, match="^NotDeleted$"):
        check_storage(settings)


def test_neither_the_keys_nor_the_address_are_shown(storage, tmp_path):
    settings = Settings(tmp_path, **storage.settings)
    assert not [value for value in (storage.secret, storage.access_key, storage.endpoint, storage.bucket) if value in repr(settings)]
