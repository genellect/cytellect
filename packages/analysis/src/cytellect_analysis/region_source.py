"""The identity of a reviewed region source. Apart from the statistics, so the API can accept a comparison without
loading them (genellect/cytellect#347): the first request of a session waited about half a second for the import."""
from __future__ import annotations

import hashlib

from .descriptive import ReportOfSeveral, region_report_measurement_policy
from .one_colour import GATED, READ
from .region_policy import MEASUREMENT_POLICY
from .saved_report import json_pieces


def source_fingerprint(report, config):
    if isinstance(report, ReportOfSeveral):
        if "fingerprint" not in report.checked:
            report.checked["fingerprint"] = _fingerprint(report, config)
        return report.checked["fingerprint"]
    return _fingerprint(report, config)


def _fingerprint(report, config):
    measurement = _measurement_policy(report, config)
    source = {key: config.get(key) for key in (
        "recipe", "field_ids", "field_snapshot", "backgrounds", "exclusions", "review_record")}
    if measurement is not None:
        source["measurement"] = measurement.model_dump(mode="json")
    digest = hashlib.sha256()
    saved = {key: value for key, value in report.items() if key not in (READ, GATED)}
    for piece in json_pieces({"report": saved, "source": source}, level=None):
        digest.update(piece.encode())
    return digest.hexdigest()


def _measurement_policy(report, config):
    measurement = region_report_measurement_policy(report)
    recorded = config.get("measurement")
    try:
        actual = MEASUREMENT_POLICY.validate_python(recorded) if recorded is not None else None
    except ValueError:
        raise ValueError("region_measurement_protocol_mismatch") from None
    if actual != measurement:
        raise ValueError("region_measurement_protocol_mismatch")
    return measurement
