"""Test helper: an object storage on this computer, which stands in for that of the Web service. The standard library alone.

It answers what the service and its containers ask of any storage of this kind (S3): PUT, GET, HEAD, lists in pages, DELETE of one
object and of many, and an object that is sent in parts. Every request has to be signed (version 4), in a header or in its address, and what was signed has to be what
arrives. As the bucket of the service does, it keeps what lies under `labs/` and `ledger/` for 14 days. Like other storages than
Amazon's own it knows no checksum of an object that is written. Its refusals are those of Cloudflare R2: what is kept cannot be
written either (409, whatever the request asks for besides), and one name can be written once a second (429).
https://developers.cloudflare.com/r2/buckets/bucket-locks/ and …/r2/api/error-codes/

    with FakeS3() as storage:
        objects = Objects.open(Settings(folder, **storage.settings))

What it holds is `storage.objects`, by name, and can be changed there. `storage.asked` lists the requests that were answered.
"""

import contextlib
import hashlib
import hmac
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote
from xml.sax.saxutils import escape, unescape

DAYS_KEPT = 14
XML = 'xmlns="http://s3.amazonaws.com/doc/2006-03-01/"'


@dataclass
class Kept:
    data: bytes
    headers: dict[str, str]
    written: float


@dataclass
class Sending:
    key: str
    headers: dict[str, str]
    begun: float
    parts: dict[int, bytes]


class Refused(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


class FakeS3:
    region = "auto"

    def __init__(self) -> None:
        self.objects: dict[str, Kept] = {}
        self.sending: dict[str, Sending] = {}  # what comes in parts and is not put together, by its number
        self.asked: list[tuple[str, str]] = []  # the method and the name; "" for a list, and for a DELETE of many
        self.bucket, self.access_key, self.secret = "bucket-of-the-tests", "key-of-the-tests", "secret-of-the-tests"
        self.origin = ""  # of the screens that may ask from a browser, as the bucket is set up to allow it (contracts.md, section 5.3)
        self.later = 0.0  # seconds by which its clock is ahead
        self.page = 1000  # names in one answer to a list
        self.busy = 0  # so many of the next requests to put the parts of an object together are answered with 429
        self.failing = 0  # so many of the next requests are answered with 503
        self.denied: set[str] = set()  # the methods that the key may not use
        self.lost = 0  # so many of the next objects are written, and the answer never comes
        self.cut = 0  # of so many of the next GET, the body ends half-way
        self.hold: Callable[[str, str], None] = lambda method, key: None  # called before a request is answered
        self.lock = threading.Lock()
        self._server = _Server(("127.0.0.1", 0), type("Handler", (_Handler,), {"storage": self}))
        self.endpoint = f"http://127.0.0.1:{self._server.server_port}"

    @property
    def settings(self) -> dict[str, str]:
        """For cytellect_api.config.Settings."""
        return {"object_endpoint": self.endpoint, "object_bucket": self.bucket, "object_region": self.region,
                "object_access_key_id": self.access_key, "object_secret_access_key": self.secret}

    def __enter__(self) -> "FakeS3":
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *_error) -> None:
        self._server.shutdown()
        self._server.server_close()

    def now(self) -> float:
        return time.time() + self.later

    def locked(self, key: str) -> bool:
        return key.startswith(("labs/", "ledger/")) and key in self.objects and self.now() - self.objects[key].written < DAYS_KEPT * 86400


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # With the 5 of the library, eight connections at once wait for a second.


def _hmac(key: bytes, text: str) -> bytes:
    return hmac.new(key, text.encode(), hashlib.sha256).digest()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    storage: FakeS3

    def log_message(self, *_arguments) -> None:
        pass

    def do_GET(self) -> None:
        self._answer()

    do_PUT = do_HEAD = do_DELETE = do_POST = do_GET

    def do_OPTIONS(self) -> None:
        """What a browser asks before it sends anything from another site."""
        wanted = {name.strip().lower() for name in self.headers.get("access-control-request-headers", "").split(",") if name.strip()}
        allowed = self._from_the_screens() and self.headers.get("access-control-request-method") in ("PUT", "GET", "HEAD") and wanted <= {"content-type", "if-none-match"}
        self.send_response(204 if allowed else 403)
        for name, value in {"Access-Control-Allow-Origin": self.storage.origin, "Access-Control-Allow-Methods": "PUT, GET, HEAD",
                            "Access-Control-Allow-Headers": "content-type, if-none-match"}.items() if allowed else ():
            self.send_header(name, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _from_the_screens(self) -> bool:
        return bool(self.storage.origin) and self.headers.get("origin") == self.storage.origin

    def _answer(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        self.broken_off = len(body) < int(self.headers.get("content-length", 0))
        path, _, self.query = self.path.partition("?")
        _, bucket, key = (*unquote(path).split("/", 2), "")[:3]
        storage = self.storage
        try:
            storage.hold(self.command, key)
            with storage.lock:
                if storage.failing:
                    storage.failing -= 1
                    raise Refused(503, "SlowDown")
                self._signed(path, body)
                if bucket != storage.bucket:
                    raise Refused(404, "NoSuchBucket")
                storage.asked.append((self.command, key))
                if self.command in storage.denied:
                    raise Refused(403, "AccessDenied")
                status, headers, answer = self._done(key, dict(parse_qsl(self.query, keep_blank_values=True)), body)
                if self.command == "PUT" and storage.lost:
                    storage.lost, self.close_connection = storage.lost - 1, True
                    return
        except Refused as refused:
            status, headers = refused.status, {"Content-Type": "application/xml"}
            answer = f"<Error><Code>{refused.code}</Code><Message>{refused.code}</Message></Error>".encode()
        with contextlib.suppress(ConnectionError):  # Whoever asked may not have waited.
            self.send_response(status)
            for name, value in (headers if status == 204 else {**headers, "Content-Length": str(len(answer))}).items():
                self.send_header(name, value)
            if self._from_the_screens() and status != 403:  # An address whose time is over is answered without: the browser is told nothing.
                self.send_header("Access-Control-Allow-Origin", storage.origin)
                self.send_header("Access-Control-Expose-Headers", "etag")
            self.end_headers()
            if self.command == "GET" and key and status == 200 and storage.cut:
                storage.cut -= 1
                answer, self.close_connection = answer[:len(answer) // 2], True
            if self.command != "HEAD" and status != 204:
                self.wfile.write(answer)

    def _signed(self, path: str, body: bytes) -> None:
        """Refuses a request that is not signed, was signed for something else, or whose time is over."""
        pairs = sorted((name, value) for name, _, value in (part.partition("=") for part in self.query.split("&") if part))
        given = {name: unquote(value) for name, value in pairs}
        if "X-Amz-Signature" in given:
            signature, content = given["X-Amz-Signature"], "UNSIGNED-PAYLOAD"
            pairs = [(name, value) for name, value in pairs if name != "X-Amz-Signature"]
            stamp, lasts, early = given["X-Amz-Date"], int(given["X-Amz-Expires"]), 0
            credential, names = given["X-Amz-Credential"], given["X-Amz-SignedHeaders"]
        elif self.headers.get("authorization", "").startswith("AWS4-HMAC-SHA256 "):
            parts = dict(part.strip().split("=", 1) for part in self.headers["authorization"].partition(" ")[2].split(","))
            credential, names, signature = parts["Credential"], parts["SignedHeaders"], parts["Signature"]
            stamp, content, lasts, early = self.headers["x-amz-date"], self.headers["x-amz-content-sha256"], 900, 900
        else:
            raise Refused(403, "AccessDenied")
        begun = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).timestamp()
        if not begun - early - 1 <= self.storage.now() <= begun + lasts:
            raise Refused(403, "AccessDenied")
        access_key, _, scope = credential.partition("/")
        if content != "UNSIGNED-PAYLOAD" and content != hashlib.sha256(body).hexdigest():
            raise Refused(400, "XAmzContentSHA256Mismatch")
        asked = "\n".join([self.command, path, "&".join(f"{name}={value}" for name, value in pairs),
                           *(f"{name}:{' '.join(self.headers.get(name, '').split())}" for name in names.split(";")), "", names, content])
        key = f"AWS4{self.storage.secret}".encode()
        for part in (stamp[:8], self.storage.region, "s3", "aws4_request"):
            key = _hmac(key, part)
        text = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(asked.encode()).hexdigest()])
        if (access_key, scope) != (self.storage.access_key, f"{stamp[:8]}/{self.storage.region}/s3/aws4_request") or not hmac.compare_digest(
                _hmac(key, text).hex(), signature):
            raise Refused(403, "SignatureDoesNotMatch")

    def _done(self, key: str, query: dict[str, str], body: bytes) -> tuple[int, dict[str, str], bytes]:
        objects, xml = self.storage.objects, {"Content-Type": "application/xml"}
        if "uploads" in query or "uploadId" in query:
            return self._in_parts(key, query, body, xml)
        if self.command == "PUT":
            if any(name.lower().startswith(("x-amz-checksum", "x-amz-sdk-checksum", "x-amz-trailer")) for name in (*self.headers, *query)):
                raise Refused(501, "NotImplemented")
            if key in objects and self.storage.now() - objects[key].written < 1:
                raise Refused(429, "TooManyRequests")
            if self.storage.locked(key):
                raise Refused(409, "ObjectLockedByBucketPolicy")
            if self.headers.get("if-none-match") == "*" and key in objects:
                raise Refused(412, "PreconditionFailed")
            if self.broken_off:
                raise Refused(400, "IncompleteBody")
            objects[key] = Kept(body, {name: self.headers[name] for name in ("Content-Type", "Content-Disposition") if name in self.headers},
                                self.storage.now())
            return 200, {}, b""
        if self.command == "POST" and "delete" in query:
            answers = []
            for name in (unescape(text) for text in re.findall(r"<(?:\w+:)?Key>([^<]*)</", body.decode())):
                if self.storage.locked(name):
                    answers.append(f"<Error><Key>{escape(name)}</Key><Code>ObjectLockedByBucketPolicy</Code><Message>locked</Message></Error>")
                else:
                    objects.pop(name, None)
            return 200, xml, f"<DeleteResult {XML}>{''.join(answers)}</DeleteResult>".encode()
        if self.command == "DELETE":
            if self.storage.locked(key):
                raise Refused(409, "ObjectLockedByBucketPolicy")
            objects.pop(key, None)
            return 204, {}, b""
        if not key:
            return 200, xml, self._list(query)
        if key not in objects:
            raise Refused(404, "NoSuchKey")
        return 200, objects[key].headers, objects[key].data

    def _in_parts(self, key: str, query: dict[str, str], body: bytes, xml: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        """An object that is sent in parts of one size and at least 5 MiB, but for the last one, which may be shorter. As R2 says it, a part
        that is sent once more and breaks off is lost: the one before it is gone as well."""
        storage = self.storage
        if "uploads" in query and self.command == "POST":
            number = f"sending-{len(storage.asked)}"
            storage.sending[number] = Sending(key, {"Content-Type": self.headers.get("Content-Type", "")}, storage.now(), {})
            return 200, xml, f"<InitiateMultipartUploadResult {XML}><Key>{escape(key)}</Key><UploadId>{number}</UploadId></InitiateMultipartUploadResult>".encode()
        if "uploads" in query:
            found = sorted((one.key, number, one) for number, one in storage.sending.items() if one.key.startswith(query.get("prefix", "")))
            after = (query.get("key-marker", ""), query.get("upload-id-marker", ""))
            found = [one for one in found if one[:2] > after]
            shown = found[:storage.page]
            entries = "".join(f"<Upload><Key>{escape(name)}</Key><UploadId>{number}</UploadId><Initiated>{datetime.fromtimestamp(one.begun, UTC):%Y-%m-%dT%H:%M:%S.%fZ}</Initiated></Upload>"
                              for name, number, one in shown)
            more = len(found) > len(shown)
            last = f"<NextKeyMarker>{escape(shown[-1][0])}</NextKeyMarker><NextUploadIdMarker>{shown[-1][1]}</NextUploadIdMarker>" if more else ""
            return 200, xml, f"<ListMultipartUploadsResult {XML}><IsTruncated>{str(more).lower()}</IsTruncated>{last}{entries}</ListMultipartUploadsResult>".encode()
        one = storage.sending.get(query["uploadId"])
        if one is None or one.key != key:
            raise Refused(404, "NoSuchUpload")
        if self.command == "DELETE":
            del storage.sending[query["uploadId"]]
            return 204, {}, b""
        if self.command == "PUT":
            if self.headers.get("if-none-match"):
                raise Refused(501, "NotImplemented")
            one.parts.pop(int(query["partNumber"]), None)
            if self.broken_off:
                raise Refused(400, "IncompleteBody")
            one.parts[int(query["partNumber"])] = body
            return 200, {"ETag": f'"{hashlib.md5(body).hexdigest()}"'}, b""
        if self.command == "GET":
            numbers = [number for number in sorted(one.parts) if number > int(query.get("part-number-marker") or 0)]
            shown_ = numbers[:storage.page]
            entries = "".join(f'<Part><PartNumber>{number}</PartNumber><ETag>"{hashlib.md5(one.parts[number]).hexdigest()}"</ETag><Size>{len(one.parts[number])}</Size></Part>'
                              for number in shown_)
            more = len(numbers) > len(shown_)
            last = f"<NextPartNumberMarker>{shown_[-1]}</NextPartNumberMarker>" if more else ""
            return 200, xml, f"<ListPartsResult {XML}><IsTruncated>{str(more).lower()}</IsTruncated>{last}{entries}</ListPartsResult>".encode()
        if storage.busy:
            storage.busy -= 1
            raise Refused(429, "TooManyRequests")
        named = [(int(number), etag) for number, etag in re.findall(r"<PartNumber>(\d+)</PartNumber><ETag>([^<]*)</", re.sub(r"<ETag>([^<]*)</ETag><PartNumber>(\d+)</PartNumber>", r"<PartNumber>\2</PartNumber><ETag>\1</ETag>", body.decode()))]
        if not named or named != sorted(named) or any(
                number not in one.parts or unescape(etag, {"&quot;": '"'}).strip('"') != hashlib.md5(one.parts[number]).hexdigest() for number, etag in named):
            raise Refused(400, "InvalidPart")
        if any(len(one.parts[number]) < 5 * 1024**2 for number, _ in named[:-1]):
            raise Refused(400, "EntityTooSmall")
        if len({len(one.parts[number]) for number, _ in named[:-1]}) > 1 or len(one.parts[named[-1][0]]) > len(one.parts[named[0][0]]):
            raise Refused(400, "InvalidPart")
        storage.objects[key] = Kept(b"".join(one.parts[number] for number, _ in named), one.headers, storage.now())
        del storage.sending[query["uploadId"]]
        return 200, xml, f"<CompleteMultipartUploadResult {XML}><Key>{escape(key)}</Key></CompleteMultipartUploadResult>".encode()

    def _list(self, query: dict[str, str]) -> bytes:
        """The names after the last one of the page before, in their order."""
        names = sorted(name for name in self.storage.objects if name.startswith(query.get("prefix", "")) and name > query.get("continuation-token", ""))
        shown = names[:self.storage.page]
        entries = "".join(
            f"<Contents><Key>{escape(name)}</Key><Size>{len(self.storage.objects[name].data)}</Size><LastModified>"
            f"{datetime.fromtimestamp(self.storage.objects[name].written, UTC):%Y-%m-%dT%H:%M:%S.000Z}</LastModified></Contents>" for name in shown)
        more = len(names) > len(shown)
        after = f"<NextContinuationToken>{escape(shown[-1])}</NextContinuationToken>" if more else ""
        return f"<ListBucketResult {XML}><KeyCount>{len(shown)}</KeyCount><IsTruncated>{str(more).lower()}</IsTruncated>{after}{entries}</ListBucketResult>".encode()
