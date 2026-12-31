"""What a person of another laboratory is answered, for every route of the API in the Web service: the table of test_route_access.py. The
two laboratories of the test of the running service (W23 of the plan) can be asked the same.

A route that is added needs a row here, or the tests fail. How to add one:

1. A route with the number of something in its path belongs in `CASES`, with a body as a researcher would send it: one of a wrong form is
   refused before anyone looks whose work it is about. `"{field}"` stands for the number of an image that the tests have made, and so do the
   other names in `NUMBERS`. A path takes the numbers of `IN_PATHS`, or those that the row names (`of=`). Where it has two, as that of a run in
   an analysis, the tests also send the second one of another laboratory behind the first one of one's own: that needs no row.
2. A route without a number in its path belongs in `OPEN`, with the reason why it needs none and what it answers. One that asks a ticket or
   an ID token instead of a person, below /v1/internal/, belongs in `INTERNAL`. A route that the contract does not show can only be in these two.
3. Where its body or its query has a number in it, `FOREIGN` needs an entry for each. `HERE` stands for the number. The person who asks,
   for work of their own, gets another answer with a number of their own than with one that does not exist, which shows that the number is
   looked at. With one of another laboratory the answer is that for a number that does not exist. The tests find a number by its name
   (`…_id`, `…_ids`, `…_fields` and a few more) or by its form (the type `Id`), so a plain text or a key of a dictionary with another name is
   not found: give it an entry all the same. What is found and is not the number of a row belongs in `NO_NUMBERS`, with the reason.

Nothing is imported here but the standard library, and nothing is asked.
"""

from dataclasses import dataclass, field
from typing import Any

# What the tests make in each laboratory, by name. All images are registered public ones.
NUMBERS = {
    "workspace": "an analysis of four images (BBBC039)",
    "field": "one of its images", "second": "another one", "third": "another one", "fourth": "another one", "fields": "all four",
    "revision": "the nuclei of the four, reviewed; the active one", "single": "the nuclei of one image", "nucleoli": "nucleoli in the nuclei of `single`",
    "chosen": "a revision that names the selection it was made with, without a saved result",
    "job": "a finished comparison (2.0.0)", "first_comparison": "one in the first form (1.0.0)", "figure": "a figure drawn again", "export": "an export",
    "table": "a table of values", "run": "a run of the analysis", "message": "a message to the AI", "import": "an import of files that have not arrived",
    "import_read": "the import that the fourth image came with",
    "early_workspace": "an analysis of the first releases, of one image (BBBC013)", "early_field": "its image",
    "early_revision": "its revision, reviewed; the active one", "early_other": "another one of the same image",
}
# Which of them a path takes, where the row does not say.
IN_PATHS = {"wid": "workspace", "fid": "field", "rid": "revision", "jid": "job", "tid": "table", "run_id": "run", "mid": "message", "iid": "import"}
EARLY = {"wid": "early_workspace", "fid": "early_field", "rid": "early_revision"}

TABLE = b"condition,experimental_unit,sample,field_id,acquisition_date,value,unit,assay\n" + b"".join(  # Synthetic (合成) numbers.
    b"%s,%s,%s,%s,d,%d,ng,RNA\n" % (group, *[group + b"%d" % value] * 3, value) for group in (b"A", b"B") for value in (1, 2, 3))
POLYGON = [[0, 0], [9, 0], [9, 9], [0, 9]]
DRAWN = {"confirmed": True, "polygon": POLYGON}
RECIPE = {"version": "1.2.0", "region_set_id": "nuclei", "label": "Nuclei", "source": "stardist_nuclear", "defining_channel_id": "dna", "nuclear_role_source": "recorded_stain"}
NUCLEOLI = {"version": "1.4.0", "region_set_id": "nucleoli", "label": "Nucleoli", "compartment": "nucleoli", "nuclear_revision_id": "{single}",
             "nuclear_channel_id": "dna", "defining_channel_id": "dna",
             "detector": {"engine": "cytellect-nucleolar-v2", "protocol_version": "2.0.0", "source": "dapi_poor"}}
NUCLEOPLASM = {**NUCLEOLI, "region_set_id": "nucleoplasm", "label": "Nucleoplasm", "compartment": "nucleoplasm"}
POLICY = {"version": "1.2.0", "mode": "automatic_background"}
ANALYSIS = {"field_ids": ["{field}"], "recipe": RECIPE, "measurement": POLICY}
SELECTION = {"source": "region", "region_set_id": "nuclei", "channel_id": "dna", "metric": "mean"}
DESCRIPTION = {"mode": "descriptive", "selection": SELECTION}
FIRST_COMPARISON = {
    "mode": "region-experimental-unit", "selection": SELECTION, "conditions": ["A", "B"],
    "design": {"kind": "independent", "confirmed": True, "unit_definition": "Independently allocated cultures"},
    "comparison_family": {"family_id": "planned-1", "kind": "control", "control": "A", "contrasts": [["A", "B"]]},
    "acquisition_review": {"confirmed": True, "basis": "same-settings"}, "missingness_confirmed": True, "plot": {"kind": "distribution", "language": "en"}}
COMPARISON = {**FIRST_COMPARISON, "version": "2.0.0", "test": "mann-whitney-u", "plot": {"kind": "box", "language": "en", "y_label": "Measured signal"}}
EARLY_ANALYSIS = {"field_ids": ["{early_field}"], "recipe": {"id": "gfp-nuclear-2d"}, "backgrounds": {"{early_field}": DRAWN}}
VALUES = {"metric": "value", "baseline": "A", "comparisons": [["A", "B"]], "independent_units_confirmed": True}
EARLY_STATISTICS = {**VALUES, "metric": "gfp_mean_corrected"}
SIZE = {"pixel_size_x_um": 0.5, "pixel_size_y_um": 0.5}
CHANNELS = {"version": 1, "assignments": [{"channel_id": "dna", "stain": "Hoechst", "role": "nuclear"}]}
SPECIFICATION = {"channel_assignment_version": 1, "target": "nuclei"}
GATED = [{"field_id": "{field}", "revision_id": "{revision}"}]
EXPERIMENT = {"version": "2.0.0", "control_group_id": "A", "groups": [{"id": "A", "label": "A"}, {"id": "B", "label": "B"}], "units": [{"id": "u1", "label": "1"}],
              "fields": {"{field}": {"group_id": "A", "unit_id": "u1"}}}
LIVE = {"experiment": EXPERIMENT, "images": GATED, "measures": [{"selection": SELECTION, "p_from": 2}]}
OTHERS = ("{second}", "{third}", "{fourth}")
COHORT = {"sources": [*GATED, *({"field_id": fid, "revision_id": "{revision}"} for fid in OTHERS)], "expected_active_revision_id": "{revision}",
          "metadata": {fid: {"condition": "A"} for fid in ("{field}", *OTHERS)}}
FILES = {"files": [{"path": "more.tif", "bytes": 1}]}
QUESTION = {"goal": "area", "transmission_confirmed": True}  # The service of the AI is off in the tests: nothing is sent.


@dataclass(frozen=True)
class Case:
    """What is sent, and which numbers its path takes where they are not the usual ones."""
    json: Any = None
    params: dict[str, Any] = field(default_factory=dict)
    files: dict[str, tuple[str, bytes]] = field(default_factory=dict)  # name: (its name, its content)
    data: dict[str, str] = field(default_factory=dict)
    content: bytes | None = None
    of: dict[str, str] = field(default_factory=dict)


CASES: dict[tuple[str, str], Case] = {
    # An analysis
    ("GET", "/v1/workspaces/{wid}"): Case(),
    ("DELETE", "/v1/workspaces/{wid}"): Case(),
    ("POST", "/v1/workspaces/{wid}/touch"): Case(),
    ("POST", "/v1/workspaces/{wid}/engine/warm"): Case(),
    ("GET", "/v1/workspaces/{wid}/revisions"): Case(),
    ("GET", "/v1/workspaces/{wid}/jobs"): Case(),
    ("GET", "/v1/workspaces/{wid}/adopted-results"): Case(),
    ("POST", "/v1/workspaces/{wid}/current"): Case({"revision_id": "{revision}"}),
    ("GET", "/v1/workspaces/{wid}/selection"): Case(),
    ("POST", "/v1/workspaces/{wid}/selection"): Case({"version": 0, "entries": [{"id": "{field}", "field_id": "{field}"}]}),
    ("GET", "/v1/workspaces/{wid}/analysis-spec"): Case(),
    ("PUT", "/v1/workspaces/{wid}/analysis-spec"): Case({"version": 1, "spec": SPECIFICATION}),
    ("GET", "/v1/workspaces/{wid}/channel-assignments"): Case(),
    ("PUT", "/v1/workspaces/{wid}/channel-assignments"): Case(CHANNELS),
    ("GET", "/v1/workspaces/{wid}/colours"): Case(),
    ("GET", "/v1/workspaces/{wid}/field-links"): Case(),
    ("PUT", "/v1/workspaces/{wid}/field-links/{fid}"): Case({"version": 0, "selection_version": 0, "kind": "analysis"}),
    ("GET", "/v1/workspaces/{wid}/acquisition"): Case(),
    # Its images
    ("GET", "/v1/workspaces/{wid}/fields"): Case(of=EARLY),
    ("GET", "/v1/fields/{fid}/preview"): Case(of=EARLY),
    ("GET", "/v1/workspaces/{wid}/region-fields"): Case(),
    ("GET", "/v1/region-fields/{fid}/preview"): Case(params={"channel_id": "dna"}),
    ("PUT", "/v1/workspaces/{wid}/region-fields/{fid}/calibration"): Case(SIZE),
    ("PUT", "/v1/workspaces/{wid}/calibration"): Case({**SIZE, "field_ids": ["{field}"]}),
    ("GET", "/v1/workspaces/{wid}/waiting-edits"): Case(),
    ("GET", "/v1/workspaces/{wid}/imports"): Case(),
    ("POST", "/v1/workspaces/{wid}/imports"): Case({"client_import_id": "00000000-0000-4000-8000-000000000001", **FILES}),
    ("GET", "/v1/workspaces/{wid}/imports/{iid}"): Case(),
    ("DELETE", "/v1/workspaces/{wid}/imports/{iid}"): Case(),
    ("PUT", "/v1/workspaces/{wid}/imports/{iid}/arrangement"): Case({"version": 0}),
    ("GET", "/v1/workspaces/{wid}/imports/{iid}/files"): Case(),
    ("POST", "/v1/workspaces/{wid}/imports/{iid}/files"): Case(FILES),
    ("POST", "/v1/workspaces/{wid}/imports/{iid}/addresses"): Case({"numbers": [0]}),
    ("POST", "/v1/workspaces/{wid}/imports/{iid}/arrived"): Case({"numbers": [0]}),
    ("DELETE", "/v1/workspaces/{wid}/imports/{iid}/files/{number}"): Case(),
    ("POST", "/v1/workspaces/{wid}/imports/{iid}/start"): Case(),
    ("PUT", "/v1/workspaces/{wid}/reading"): Case({"field_id": "{field}", "reading": None}),
    # What is measured
    ("POST", "/v1/workspaces/{wid}/analyses"): Case(EARLY_ANALYSIS, of=EARLY),
    ("POST", "/v1/workspaces/{wid}/region-analyses"): Case(ANALYSIS),
    ("POST", "/v1/workspaces/{wid}/region-cohorts"): Case(COHORT),
    ("POST", "/v1/workspaces/{wid}/gfp-gate"): Case({"gfp_channel_id": "dna", "method": "batch_otsu", "fields": GATED}),
    ("POST", "/v1/workspaces/{wid}/channel-gate"): Case({"fields": GATED, "filter": {
        "version": "1.0.0", "gate_protocol": "channel-gate/1.0.0", "channel_id": "dna", "method": "manual", "threshold": 1.0, "keep": "positive"}}),
    ("POST", "/v1/workspaces/{wid}/live-comparison"): Case(LIVE),
    ("GET", "/v1/workspaces/{wid}/runs"): Case(),
    ("POST", "/v1/workspaces/{wid}/runs"): Case({"request_id": "another", "spec_version": 1, "target": "nuclei", "field_ids": ["{field}"]}),
    ("GET", "/v1/workspaces/{wid}/runs/current"): Case(),
    ("GET", "/v1/workspaces/{wid}/runs/waiting"): Case(),
    ("GET", "/v1/workspaces/{wid}/runs/{run_id}"): Case(),
    ("POST", "/v1/workspaces/{wid}/runs/{run_id}/accept"): Case({"field_ids": ["{field}"]}),
    ("POST", "/v1/workspaces/{wid}/runs/{run_id}/cancel"): Case(),
    # A result
    ("GET", "/v1/revisions/{rid}"): Case(),
    ("GET", "/v1/revisions/{rid}/measurements"): Case(of=EARLY),
    ("GET", "/v1/revisions/{rid}/fields/{fid}/masks"): Case(of=EARLY),
    ("POST", "/v1/revisions/{rid}/edits"): Case({"field_id": "{early_field}", "layer": "nuclei", "operation": "delete", "ids": [1]}, of=EARLY),
    ("POST", "/v1/revisions/{rid}/reconfigure"): Case(EARLY_ANALYSIS, of=EARLY),
    ("POST", "/v1/revisions/{rid}/resegment"): Case({"field_ids": ["{early_field}"]}, of=EARLY),
    ("POST", "/v1/revisions/{rid}/statistics"): Case(EARLY_STATISTICS, of=EARLY),
    ("POST", "/v1/revisions/{rid}/review"): Case({}),
    ("POST", "/v1/revisions/{rid}/export"): Case(),
    ("GET", "/v1/revisions/{rid}/compartment-ledger"): Case(of={"rid": "nucleoli"}),
    ("GET", "/v1/revisions/{rid}/compartment-summary"): Case(params={"field_id": "{field}"}, of={"rid": "nucleoli"}),
    ("GET", "/v1/revisions/{rid}/region-compartment-status"): Case(of={"rid": "nucleoli"}),
    ("GET", "/v1/revisions/{rid}/region-measurements"): Case(),
    ("GET", "/v1/revisions/{rid}/region-masks"): Case(params={"field_id": "{field}"}),
    ("GET", "/v1/revisions/{rid}/region-result"): Case(params={"field_id": "{field}"}),
    ("POST", "/v1/revisions/{rid}/region-edits"): Case({"field_id": "{field}", "region_set_id": "nuclei", "operation": "delete", "ids": [1]}),
    ("POST", "/v1/revisions/{rid}/region-reconfigure"): Case({**ANALYSIS, "field_ids": "{fields}"}),
    ("POST", "/v1/revisions/{rid}/region-metadata"): Case({"fields": {"{field}": {"condition": "C"}}}),
    ("POST", "/v1/revisions/{rid}/region-corrections"): Case({
        "field_id": "{field}", "region_set_id": "nuclei", "operation": "delete", "ids": [1], "expected_mask_revision_id": "{single}",
        "selection_version": 0, "channel_assignment_version": 0}, of={"rid": "single"}),
    ("GET", "/v1/revisions/{rid}/nucleus-table"): Case(params={"field_id": "{field}"}),
    ("GET", "/v1/revisions/{rid}/nucleus-table.zip"): Case(params={"field_id": "{field}"}),
    **{("GET", f"/v1/revisions/{{rid}}/{table}"): Case(params={
        "field_id": "{field}", "target_revision_id": "{revision}", "reference_revision_id": "{revision}", "channel_id": "dna"})
       for table in ("region-partition", "region-partition.csv")},
    ("GET", "/v1/revisions/{rid}/workspace-selection"): Case(of={"rid": "chosen"}),
    ("POST", "/v1/revisions/{rid}/descriptive"): Case(DESCRIPTION),
    ("POST", "/v1/revisions/{rid}/descriptive-preview"): Case(DESCRIPTION),
    ("POST", "/v1/revisions/{rid}/region-comparisons"): Case(FIRST_COMPARISON),
    ("POST", "/v1/revisions/{rid}/common-statistics"): Case(COMPARISON),
    # A job
    ("GET", "/v1/jobs/{jid}"): Case(),
    ("POST", "/v1/jobs/{jid}/cancel"): Case(),
    ("POST", "/v1/jobs/{jid}/retry"): Case(),
    ("GET", "/v1/jobs/{jid}/result"): Case(),
    ("GET", "/v1/jobs/{jid}/observations"): Case(),
    ("GET", "/v1/jobs/{jid}/region-comparison"): Case(of={"jid": "first_comparison"}),
    ("GET", "/v1/jobs/{jid}/common-statistics"): Case(),
    ("GET", "/v1/jobs/{jid}/figure-render"): Case(of={"jid": "figure"}),
    ("POST", "/v1/jobs/{jid}/figure-render"): Case({"request_id": "another", "plot": {"y_label": "Signal"}}),
    ("POST", "/v1/jobs/{jid}/publication-package"): Case({"request_id": "another", "analysis_job_id": "{export}"}, of={"jid": "figure"}),
    ("GET", "/v1/jobs/{jid}/files/{name}"): Case(of={"name": "figure.svg"}),
    ("GET", "/v1/jobs/{jid}/files/{name}/link"): Case(of={"jid": "export", "name": "analysis.zip"}),
    ("GET", "/v1/jobs/{jid}/discussion"): Case(),
    ("POST", "/v1/jobs/{jid}/discussion"): Case({"transmission_confirmed": True}),
    ("GET", "/v1/jobs/{jid}/discussion-history"): Case(),
    # Tables of values
    ("GET", "/v1/workspaces/{wid}/tables"): Case(),
    ("POST", "/v1/workspaces/{wid}/tables"): Case(files={"file": ("table.csv", TABLE)}),
    ("POST", "/v1/tables/{tid}/statistics"): Case(VALUES),
    ("POST", "/v1/tables/{tid}/descriptive"): Case({"mode": "descriptive", "selection": {"source": "numerical"}}),
    # The AI
    ("GET", "/v1/workspaces/{wid}/assistant-messages"): Case(),
    ("PATCH", "/v1/workspaces/{wid}/assistant-messages/{mid}"): Case({"effect": "none"}),
    ("POST", "/v1/workspaces/{wid}/proposal-drafts"): Case(QUESTION),
}


@dataclass(frozen=True)
class Open:
    """A route that names nobody's work: why, what it answers a person, and what it answers one who does not say who asks."""
    reason: str
    status: int = 200
    nobody: int = 401
    case: Case = Case()


OPEN: dict[tuple[str, str], Open] = {
    # The two that anyone may ask are in SERVICE of test_cloud_identity.py, too.
    ("GET", "/v1/health"): Open("asked by the machines that watch the service", nobody=200),
    ("GET", "/v1/ready"): Open("asked by the machines that watch the service", nobody=200),
    ("GET", "/v1/session"): Open("says that this person is known"),
    ("GET", "/v1/workspaces"): Open("lists the analyses of the laboratory that asks, and no other"),
    ("GET", "/v1/workspace-cards"): Open("says of the last used of them what the list shows, and of others only where they are named (FOREIGN)"),
    ("POST", "/v1/workspaces"): Open("makes one of the laboratory that asks", 201, case=Case({"title": "w"})),
    ("GET", "/v1/ai/status"): Open("says whether the service of the AI is set up"),
    ("POST", "/v1/ai/check"): Open("asks that service which version it has"),
    ("POST", "/v1/plans/preview"): Open("calculates from what is sent alone", case=Case({"format": "cytellect-analysis-plan", "version": "2.0.0", "answers": {
        "measurement": "mean", "region": "custom", "definition": "imported", "signal": "other", "input": "grayscale-2d", "comparison": "descriptive"}})),
}

# Asked by the service's own machines, which show a ticket or an ID token: (method, path): the status of the answer without one, 401 or 403.
INTERNAL: dict[tuple[str, str], int] = {
    ("POST", "/v1/internal/maintenance/tick"): 403,
    **{("POST", f"/v1/internal/worker/{name}"): 401 for name in ("start", "claim", "heartbeat", "outputs", "reading", "finish")},
}


HERE = "{here}"


@dataclass(frozen=True)
class At:
    """Where a number stands: what is sent instead of the same parts of the row in `CASES`. `number`: the kind of it, by its name in
    `NUMBERS`. `of`: as there. `unread`: why the number changes nothing. `later`: who looks at it, where that is only when the job runs."""
    given: dict[str, Any]
    number: str = "field"
    of: dict[str, str] = field(default_factory=dict)
    unread: str = ""
    later: str = ""


def _entry(**more: Any) -> dict[str, Any]:
    return {"entries": [{"id": "{field}", "field_id": "{field}", **more}]}


def _cohort(fid: str = "{field}", rid: str = "{revision}") -> dict[str, Any]:
    """The cohort with this image or this revision in the first place."""
    return {"sources": [{"field_id": fid, "revision_id": rid}, *COHORT["sources"][1:]], "metadata": {fid: {"condition": "A"}, **dict.fromkeys(OTHERS, {"condition": "A"})}}


def _chosen(**more: Any) -> dict[str, Any]:
    """The selection that a cohort is made with."""
    return {"workspace_selection": {"version": 0, "entries": [{"id": one["field_id"], **one} for one in [{**GATED[0], **more}, *COHORT["sources"][1:]]]}}


def _exclusion() -> dict[str, Any]:
    return {"exclusions": [{"field_id": HERE, "reason": "out of focus"}]}


_OTHER_RECIPE = "compared with the recipe of the analysis in the path"
_NOT_THAT_READING = "only a reading of the same import that was stopped before it began counts"
_PATH_COUNTS = "the revision in the path is the one that is used"

FOREIGN: dict[tuple[str, str], dict[str, At]] = {
    ("GET", "/v1/workspace-cards"): {"ids": At({"ids": [HERE]}, "workspace")},
    ("POST", "/v1/workspaces/{wid}/current"): {"revision_id": At({"revision_id": HERE}, "single")},
    ("POST", "/v1/workspaces/{wid}/selection"): {
        "entries.field_id": At({"entries": [{"id": "another", "field_id": HERE}]}),
        "entries.revision_id": At(_entry(revision_id=HERE), "single"),
        "entries.target_revisions": At(_entry(target_revisions={"nuclei": HERE}), "single")},
    ("PUT", "/v1/workspaces/{wid}/analysis-spec"): {"spec.selection.field_ids": At({"spec": {**SPECIFICATION, "selection": {"field_ids": [HERE]}}})},
    ("PUT", "/v1/workspaces/{wid}/channel-assignments"): {"field_ids": At({"field_ids": [HERE]})},
    ("PUT", "/v1/workspaces/{wid}/field-links/{fid}"): {"reference_for_field_id": At({"kind": "reference", "reference_for_field_id": HERE}, "second")},
    ("PUT", "/v1/workspaces/{wid}/calibration"): {"field_ids": At({"field_ids": [HERE]})},
    ("PUT", "/v1/workspaces/{wid}/reading"): {
        "field_id": At({"field_id": HERE}), "stopped": At({"stopped": [HERE]}, "job", unread=_NOT_THAT_READING)},
    ("PUT", "/v1/workspaces/{wid}/imports/{iid}/arrangement"): {
        "change": At({"change": [HERE]}, "fourth", of={"iid": "import_read"}), "stopped": At({"stopped": [HERE]}, "job", unread=_NOT_THAT_READING)},
    ("POST", "/v1/workspaces/{wid}/runs/{run_id}/accept"): {"field_ids": At({"field_ids": [HERE]})},
    ("POST", "/v1/workspaces/{wid}/analyses"): {
        "field_ids": At({"field_ids": [HERE]}, "early_field"),
        "exclusions.field_id": At(_exclusion(), "early_field"),
        "reuse_revision": At({"reuse_revision": HERE}, "early_revision")},
    ("POST", "/v1/workspaces/{wid}/region-analyses"): {
        "field_ids": At({"field_ids": [HERE]}),
        "exclusions.field_id": At(_exclusion()),
        "reuse_revision": At({"reuse_revision": HERE}, "single"),
        "recipe.nuclear_revision_id": At({"recipe": {**NUCLEOLI, "nuclear_revision_id": HERE}}, "single"),
        "recipe.nucleolar_revision_id": At({"recipe": {**NUCLEOPLASM, "nucleolar_revision_id": HERE}}, "nucleoli",
                                           later="the container that makes the nucleoplasm of them")},
    ("POST", "/v1/workspaces/{wid}/region-cohorts"): {
        "sources.field_id": At(_cohort(fid=HERE)),
        "sources.revision_id": At(_cohort(rid=HERE), "revision"),
        "expected_active_revision_id": At({"expected_active_revision_id": HERE}, "revision"),
        "workspace_selection.entries.field_id": At(_chosen(field_id=HERE)),
        "workspace_selection.entries.revision_id": At(_chosen(revision_id=HERE), "revision"),
        "workspace_selection.entries.target_revisions": At(_chosen(target_revisions={"nuclei": HERE}), "single", unread="compared with the selection that is saved")},
    **{("POST", f"/v1/workspaces/{{wid}}/{gate}"): {
        "fields.field_id": At({"fields": [{"field_id": HERE, "revision_id": "{revision}"}]}),
        "fields.revision_id": At({"fields": [{"field_id": "{field}", "revision_id": HERE}]}, "revision")} for gate in ("gfp-gate", "channel-gate")},
    ("POST", "/v1/workspaces/{wid}/live-comparison"): {
        "images.field_id": At({"images": [{"field_id": HERE, "revision_id": "{revision}"}]}),
        "images.revision_id": At({"images": [{"field_id": "{field}", "revision_id": HERE}]}, "revision"),
        "left_out": At({"left_out": [HERE]}, "second")},
    ("POST", "/v1/workspaces/{wid}/runs"): {"field_ids": At({"field_ids": [HERE]})},
    ("POST", "/v1/workspaces/{wid}/proposal-drafts"): {
        "field_id": At({"field_id": HERE}), "message_id": At({"message_id": HERE}, "message")},
    ("POST", "/v1/revisions/{rid}/edits"): {"field_id": At({"field_id": HERE}, "early_field")},
    ("POST", "/v1/revisions/{rid}/reconfigure"): {
        "field_ids": At({"field_ids": [HERE]}, "early_field"), "exclusions.field_id": At(_exclusion(), "early_field"),
        "reuse_revision": At({"reuse_revision": HERE}, "early_revision", unread=_PATH_COUNTS)},
    ("POST", "/v1/revisions/{rid}/resegment"): {
        "field_ids": At({"field_ids": [HERE]}, "early_field"), "exclusions.field_id": At(_exclusion(), "early_field")},
    ("POST", "/v1/revisions/{rid}/statistics"): {
        "sensitivity_region_revision_ids": At({"sensitivity_region_revision_ids": [HERE]}, "early_other")},
    ("POST", "/v1/tables/{tid}/statistics"): {
        "sensitivity_region_revision_ids": At({"sensitivity_region_revision_ids": [HERE]}, "early_other", unread="a table has no regions, and the job ends with that")},
    ("GET", "/v1/revisions/{rid}/compartment-ledger"): {"field_id": At({"field_id": HERE})},
    **{("GET", f"/v1/revisions/{{rid}}/{part}"): {"field_id": At({"field_id": HERE})} for part in ("compartment-summary", "region-masks", "region-result")},
    ("POST", "/v1/revisions/{rid}/region-edits"): {
        "field_id": At({"field_id": HERE}), "expected_mask_revision_id": At({"expected_mask_revision_id": HERE}, "revision")},
    ("POST", "/v1/revisions/{rid}/region-corrections"): {
        "field_id": At({"field_id": HERE}), "expected_mask_revision_id": At({"expected_mask_revision_id": HERE}, "single")},
    ("POST", "/v1/revisions/{rid}/region-reconfigure"): {
        "field_ids": At({"field_ids": [HERE]}, "field", of={"rid": "single"}), "exclusions.field_id": At(_exclusion()),
        "reuse_revision": At({"reuse_revision": HERE}, "single", unread=_PATH_COUNTS),
        "recipe.nuclear_revision_id": At({"recipe": {**NUCLEOLI, "nuclear_revision_id": HERE}}, "single", unread=_OTHER_RECIPE),
        "recipe.nucleolar_revision_id": At({"recipe": {**NUCLEOPLASM, "nucleolar_revision_id": HERE}}, "nucleoli", unread=_OTHER_RECIPE)},
    **{("GET", f"/v1/revisions/{{rid}}/{table}"): {
        "field_id": At({"field_id": HERE}), "nucleolar_revision_id": At({"nucleolar_revision_id": HERE}, "nucleoli")} for table in ("nucleus-table", "nucleus-table.zip")},
    **{("GET", f"/v1/revisions/{{rid}}/{table}"): {
        "field_id": At({"field_id": HERE}), "target_revision_id": At({"target_revision_id": HERE}, "single"),
        "reference_revision_id": At({"reference_revision_id": HERE}, "single")} for table in ("region-partition", "region-partition.csv")},
    ("POST", "/v1/jobs/{jid}/publication-package"): {"analysis_job_id": At({"analysis_job_id": HERE}, "export")},
}

# What looks like the number of a row and is none, and names of images that are only looked for among those of the analysis in the path. By
# the last part of its name; where that is also what a row could be called, by the whole name, or by the path and the name. Everything else
# that looks so is an entry of `FOREIGN`.
_IN_THE_REQUEST = "a part of the experiment in the request"
NO_NUMBERS: dict[str, str] = {
    **dict.fromkeys(("channel_id", "gfp_channel_id", "nuclear_channel_id", "defining_channel_id", "x_channel_id", "confirmed_channel_ids",
                     *(f"spec.{name}.channel" for name in ("metrics", "figure_proposals", "processing.nuclei", "processing.nucleoli", "processing.cells", "processing.signal",
                                                           "additional_analyses.x", "additional_analyses.y", "statistics.method.x", "statistics.method.y"))), "a colour of an image"),
    **dict.fromkeys(("region_id", "nucleus_id", *(f"/v1/revisions/{{rid}}/{name}" for name in ("edits ids", "edits parent_id", "region-edits ids", "region-corrections ids"))), "a region of an outline"),
    **dict.fromkeys(("region_set_id", "recipe.id", "candidate_id", "plan_candidate_id", "family_id"), "a name in the request, or one that this code knows"),
    **dict.fromkeys(("group_id", "control_group_id", "level_id", "stratum_id", "unit_id", "spec.experiment.strata.levels"), _IN_THE_REQUEST),
    **dict.fromkeys((*(f"experiment.{name}.id" for name in ("groups", "second.levels", "units")),
                     *(f"spec.experiment.{name}.id" for name in ("groups", "second.levels", "units", "factors", "factors.levels", "runs", "strata")),
                     "spec.experiment.fields.run_id", "entries.intake.target.run_id", "workspace_selection.entries.intake.target.run_id"), _IN_THE_REQUEST),
    **dict.fromkeys(("request_id", "client_import_id", "entries.id", "workspace_selection.entries.id"), "chosen by who asks, and looked for in their analysis alone"),
    **dict.fromkeys(("control_field_ids", "gfp_negative_control_fields", "accept_invalidated_fields", "image_fields"), "among the images of the analysis"),
    "/v1/workspaces/{wid}/runs nuclear_channels": "a colour for images that `field_ids` has to name as well",
}
