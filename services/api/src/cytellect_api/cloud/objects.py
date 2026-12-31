"""The object storage of the Web service (docs/drafts/cloud-migration/contracts.md, section 5): how its objects are named, and what
is asked of it. Any storage that answers as Amazon S3 does will do.

A name is made here alone, of fixed words and of numbers. The name of a file, a condition or a stain is in no name and in no header:
the database says which object is which file (`fields.storage` and the columns like it). One file is one object, and is never
written over.
"""

import contextlib
import logging
import re
import secrets
import threading
import time
from collections.abc import Generator, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any, Literal, NamedTuple

from ..config import Settings
from ..db import uid
from ..files import StorageError

UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
NUMBER = r"(0|[1-9][0-9]*)"
# The originals that were registered as images, the arrays of an image and the planes that its outlines are detected on.
FIELD_FILE = re.compile(rf"(ch{NUMBER}|ome|labels)\.tif|(array|outline){NUMBER}\.npy")
PIECE = 1024**2
CONNECTIONS = 40  # that are kept open: as many requests as one container answers at the same time
SECONDS = {"connect_timeout": 5, "read_timeout": 30}  # for which one try waits, for the next piece of an answer too
LINK_SECONDS = 900  # for which an address is good


def _numbers(*values: str) -> str:
    """Numbers as parts of a name. An empty one would widen the name to the images of everybody."""
    if not all(isinstance(value, str) and UUID.fullmatch(value) for value in values):
        raise ValueError("object_name_invalid")
    return "/".join(values)


def _place(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("object_name_invalid")
    return value


def incoming_prefix(lab: str, import_: str) -> str:
    """Of all that was sent for an import and is not packed yet."""
    return f"incoming/{_numbers(lab, import_)}/"


def incoming_key(lab: str, receipt: str, sent: str | int, copy: int = 0) -> str:
    """Where a file lies as the browser sent it, until it is packed: an original of one image by its name (`ch0.tif`), a file of
    an import by its place in the list of the files that were chosen. `copy`: how often that file was sent anew before, for no object is
    written over."""
    if isinstance(sent, str) and not re.fullmatch(rf"(ch{NUMBER}|ome|labels)\.tif", sent):
        raise ValueError("object_name_invalid")
    if isinstance(sent, str):
        return f"incoming/{_numbers(lab, receipt)}/{sent}"
    return f"{incoming_prefix(lab, receipt)}{_place(sent)}{f'-{copy}' if _place(copy) else ''}"


def workspace_prefix(lab: str, workspace: str) -> str:
    """Of all that is kept for a workspace. What was sent for it and is not packed yet lies under incoming/."""
    return f"labs/{_numbers(lab, workspace)}/"


def field_key(lab: str, workspace: str, field: str, attempt: str, name: str) -> str:
    if not FIELD_FILE.fullmatch(name):
        raise ValueError("object_name_invalid")
    return f"{workspace_prefix(lab, workspace)}fields/{_numbers(field, attempt)}/{name}.cyz"


def import_prefix(lab: str, workspace: str, import_: str) -> str:
    """Of the files of an import that are packed."""
    return f"{workspace_prefix(lab, workspace)}imports/{_numbers(import_)}/"


def import_key(lab: str, workspace: str, import_: str, attempt: str, number: int) -> str:
    """A file that a researcher chose, by its place in the list of the files of its import."""
    return f"{import_prefix(lab, workspace, import_)}{_numbers(attempt)}/{_place(number)}.cyz"


def table_key(lab: str, workspace: str, table: str, name: str) -> str:
    if name not in ("table.json", "input.csv"):
        raise ValueError("object_name_invalid")
    return f"{workspace_prefix(lab, workspace)}tables/{_numbers(table)}/{name}.cyz"


def run_place(lab: str, workspace: str, attempt: str) -> str:
    """Of all files of a result: what the database records as its place (`result_dir`)."""
    return f"{workspace_prefix(lab, workspace)}runs/{_numbers(attempt)}"


def run_key(lab: str, workspace: str, attempt: str, number: int, *, packed: bool = True) -> str:
    """A file of a result. A ZIP is not packed a second time: it is downloaded as it is."""
    return f"{run_place(lab, workspace, attempt)}/{_place(number)}.{'cyz' if packed else 'zip'}"


def deletion_key(workspace: str, milliseconds: int, event: Literal["trash", "restore", "purge"]) -> str:
    if event not in ("trash", "restore", "purge"):
        raise ValueError("object_name_invalid")
    return f"ledger/deletions/{_numbers(workspace)}/{_place(milliseconds):013}-{event}.json"


def belongs(key: str, lab: str | None, workspace: str) -> bool:
    """Whether a name that a row of the workspace records is one of its laboratory."""
    return lab is not None and key.startswith((workspace_prefix(lab, workspace), f"incoming/{_numbers(lab)}/"))


class ObjectExists(FileExistsError):
    """An object of this name is there. The storage may have written it for the same request, whose answer was lost."""


class Part(NamedTuple):
    number: int  # from 1
    size: int
    etag: str  # by which the storage knows its content


class AnswerBroken(StorageError):
    """The answer ended, or stopped to come, in the middle of an object. Asked for once more it may come whole."""


@contextlib.contextmanager
def _asked(broken: type[StorageError] = StorageError) -> Iterator[None]:
    """Around a request: what this module's callers know instead of the errors of the library, whose text holds the address."""
    from botocore.exceptions import BotoCoreError, ClientError
    from urllib3.exceptions import HTTPError

    try:
        yield
    except ClientError as error:
        code = str(error.response.get("Error", {}).get("Code", ""))
        # Where objects are kept from being changed for a time, that is looked at first (contracts.md, section 5.1).
        if code in ("PreconditionFailed", "412", "ObjectLockedByBucketPolicy"):
            raise ObjectExists("stored_file_exists") from None
        if code in ("NoSuchKey", "NoSuchUpload", "404"):  # Without a text where the storage was only asked for the head. Not NoSuchBucket.
            raise FileNotFoundError("stored_file_missing") from None
        raise StorageError(code if re.fullmatch(r"[A-Za-z0-9]{1,64}", code) else "unknown") from None
    except (BotoCoreError, HTTPError) as error:  # The second is a fault of TLS while an answer is read, which the first leaves as it is.
        raise broken(type(error).__name__) from None


class Objects:
    """The bucket of one environment. Several threads may use it at once."""

    def __init__(self, endpoint: str, bucket: str, access_key_id: str, secret_access_key: str, region: str = "auto"):
        self._bucket, self._lock, self._made = bucket, threading.Lock(), None
        self._address = {"endpoint_url": endpoint, "region_name": region, "aws_access_key_id": access_key_id, "aws_secret_access_key": secret_access_key}
        # What it writes to the log as a warning holds the address, as when more ask at the same time than it keeps connections for.
        logging.getLogger("urllib3").setLevel(logging.ERROR)

    @property
    def _client(self) -> Any:
        """Made for the first file that is asked for: it takes a second, for which the start of the service would keep everyone waiting."""
        with self._lock:
            if self._made is None:
                import boto3
                from botocore.config import Config

                self._made = boto3.client(
                    "s3", **self._address,
                    # The bucket in the host's name: not every storage takes it in the path. An address of numbers, as in the tests, has it
                    # there all the same. No checksum that only Amazon knows: whoever reads compares the SHA-256 of the file.
                    config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}, **SECONDS,
                                  retries={"mode": "standard", "total_max_attempts": 3}, max_pool_connections=CONNECTIONS,
                                  request_checksum_calculation="when_required", response_checksum_validation="when_required"))
            return self._made

    def prepare(self) -> None:
        """So that the first who asks for a file does not wait for the library."""
        _ = self._client

    @classmethod
    def open(cls, settings: Settings) -> "Objects":
        return cls(settings.object_endpoint, settings.object_bucket, settings.object_access_key_id,
                   settings.object_secret_access_key, settings.object_region)

    def put(self, key: str, data: bytes | Path, *, content_type: str = "application/octet-stream", disposition: str | None = None) -> None:
        """Write an object, from memory or from a file, which is read as it is sent. ObjectExists where the name is taken."""
        more = {} if disposition is None else {"ContentDisposition": disposition}
        for last in (False, True):
            try:
                with (data.open("rb") if isinstance(data, Path) else contextlib.nullcontext(data)) as body, _asked():
                    self._client.put_object(Bucket=self._bucket, Key=key, Body=body, ContentType=content_type, IfNoneMatch="*", **more)
                return
            except StorageError as refused:
                # One name can be written once a second. This one was, a moment ago: by the same request, whose answer was lost.
                if last or str(refused) != "TooManyRequests":
                    raise
            time.sleep(1)

    def stream(self, key: str) -> Generator[bytes, None, None]:
        """An object in pieces of 1 MiB, asked for when the first is taken. FileNotFoundError where there is none."""
        with _asked():
            body = self._client.get_object(Bucket=self._bucket, Key=key)["Body"]
        with contextlib.closing(body), _asked(broken=AnswerBroken):
            yield from body.iter_chunks(PIECE)

    def get(self, key: str) -> bytes:
        return b"".join(self.stream(key))

    def size(self, key: str) -> int | None:
        """How many bytes an object has; None where there is none."""
        try:
            with _asked():
                return self._client.head_object(Bucket=self._bucket, Key=key)["ContentLength"]
        except FileNotFoundError:
            return None

    def delete(self, keys: Iterable[str]) -> list[str]:
        """Delete objects. Returns the names of those that are still there; one that was not there counts as deleted."""
        names, left = list(keys), []
        for start in range(0, len(names), 1000):  # as many as one request takes
            some = [{"Key": name} for name in names[start:start + 1000]]
            with _asked():
                answer = self._client.delete_objects(Bucket=self._bucket, Delete={"Objects": some, "Quiet": True})
            left += [refused["Key"] for refused in answer.get("Errors", ())]
        return left

    # --- a file that comes in parts ---

    def begin(self, key: str) -> str:
        """Begins an object that is sent in parts. Returns what the storage calls this sending."""
        with _asked():
            return self._client.create_multipart_upload(Bucket=self._bucket, Key=key, ContentType="application/octet-stream")["UploadId"]

    def uploads(self, prefix: str) -> Iterator[tuple[str, str, float]]:
        """The name, the sending and the time of its beginning of each object that has begun to come and is not put together."""
        with _asked():
            for page in self._client.get_paginator("list_multipart_uploads").paginate(Bucket=self._bucket, Prefix=prefix):
                for found in page.get("Uploads", ()):
                    yield found["Key"], found["UploadId"], found["Initiated"].timestamp()

    def parts(self, key: str, upload: str) -> list[Part]:
        """The parts that have come; none of a sending that the storage has thrown away."""
        try:
            with _asked():
                pages = self._client.get_paginator("list_parts").paginate(Bucket=self._bucket, Key=key, UploadId=upload)
                return [Part(part["PartNumber"], part["Size"], part["ETag"]) for page in pages for part in page.get("Parts", ())]
        except FileNotFoundError:
            return []

    def join(self, key: str, upload: str, parts: Iterable[Part]) -> None:
        """Puts these parts together, and no others: StorageError("InvalidPart") when one of them is not there any more as it was.
        FileNotFoundError when it is done already, or was given up."""
        named = [{"PartNumber": part.number, "ETag": part.etag} for part in sorted(parts)]
        with _asked():
            self._client.complete_multipart_upload(Bucket=self._bucket, Key=key, UploadId=upload, MultipartUpload={"Parts": named})

    def abort(self, key: str, upload: str) -> None:
        with contextlib.suppress(FileNotFoundError), _asked():
            self._client.abort_multipart_upload(Bucket=self._bucket, Key=key, UploadId=upload)

    def part_url(self, key: str, upload: str, number: int, size: int) -> str:
        """An address to which anybody may send this part, of this size, for LINK_SECONDS. Sent twice, the later one counts. Where that one
        breaks off, the storage has neither."""
        return self._client.generate_presigned_url("upload_part", ExpiresIn=LINK_SECONDS, Params={
            "Bucket": self._bucket, "Key": key, "UploadId": upload, "PartNumber": number, "ContentLength": size})

    def delete_quietly(self, keys: Iterable[str]) -> None:
        """What cannot be deleted now stays, and is swept away later."""
        with contextlib.suppress(StorageError):
            self.delete(keys)

    def list(self, prefix: str) -> Iterator[tuple[str, int, float]]:
        """The name, the size and the time of writing of each object whose name begins so, in the order of the names."""
        with _asked():
            for page in self._client.get_paginator("list_objects_v2").paginate(Bucket=self._bucket, Prefix=prefix):
                for found in page.get("Contents", ()):
                    yield found["Key"], found["Size"], found["LastModified"].timestamp()

    def url(self, method: Literal["GET", "PUT", "HEAD"], key: str, *, headers: Mapping[str, str] | None = None, size: int | None = None) -> str:
        """An address with which anybody may do this one thing with this one object for LINK_SECONDS. Whoever sends to it has to send
        `If-None-Match: *` and the `headers` that are given here (content-type, content-disposition), which are signed with it. So is the
        `size` of what is sent, where it is given: a browser says it by itself."""
        given = {{"content-type": "ContentType", "content-disposition": "ContentDisposition"}[name.lower()]: value
                 for name, value in (headers or {}).items()}
        return self._client.generate_presigned_url(f"{method.lower()}_object", ExpiresIn=LINK_SECONDS, Params={
            "Bucket": self._bucket, "Key": key, **({"IfNoneMatch": "*"} if method == "PUT" else {}), **({} if size is None else {"ContentLength": size}), **given})


def check_storage(settings: Settings) -> None:
    """For `cytellect cloud check`: whether the storage of these settings lets an object be written, read and deleted. It lies under
    incoming/, where nothing is kept from being deleted. StorageError where it does not."""
    objects, key, content = Objects.open(settings), incoming_key(uid(), uid(), 0), secrets.token_bytes(1024)
    objects.put(key, content)
    try:
        same = objects.get(key) == content
    finally:
        objects.delete([key])
    if not same or objects.size(key) is not None:
        raise StorageError("OtherContent" if not same else "NotDeleted")
