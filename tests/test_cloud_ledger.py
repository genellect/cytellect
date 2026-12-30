"""What the analysis containers of the Web service cost, and the budget of the month (cloud/ledger.py). Nothing is calculated, and the time is a
number that the tests choose."""

import json
from datetime import UTC, datetime

import pytest
from cytellect_api.cloud import cli, job_queue, ledger
from cytellect_api.db import (
    BUDGET_JOBS_WAITING,
    DIRECT_JOBS_WAITING,
    Store,
    direct_jobs_waiting,
    direct_refusal,
    fields,
    jobs,
    usage_ledger,
)
from cytellect_api.workspace_runs import run_view
from cytellect_api.workspace_selection import selection_at, write_selection
from fake_containers import analysis, cloud, do, job, step, workspace
from sqlalchemy import event, update
from test_cloud_job_queue import CELLS, NOW, PLACES, cancel, claim, finish, reading, row, start, taken

ONE = ledger.worst_usd("cpu", 280 + 180 + 60)  # The most that the analysis of one image can cost: its container starts, works and is waited for.
MOST = ledger.worst_usd("cpu", 280 + 540 + 60)  # And that of any other job of these tests.
NEXT_MONTH = datetime(1970, 2, 1, tzinfo=UTC).timestamp()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path, workspace_retention_mode="manual")


def rows(store):
    return store.rows(usage_ledger)


def spent(store, now=NOW):
    return do(store, ledger.spent_usd, now)


def test_54_jobs_leave_54_rows_that_are_settled(store):
    wid, handed = workspace(store, "lab"), 0
    for index in range(54):
        job(store, wid, float(index))
    while given := claim(store):
        for one in given:
            assert start(store, one) and finish(store, one)
        handed += len(given)
    found = rows(store)
    assert handed == len(found) == 54 and {(one["state"], one["seconds"], one["lab_id"], one["workspace_id"], one["month"]) for one in found} == {
        ("settled", 1.0, "lab", wid, "1970-01")}
    assert spent(store) == pytest.approx(54 * ledger.UNIT_USD_PER_SECOND["cpu"]) and len({one["job_id"] for one in found}) == 54


def test_the_start_of_a_container_with_a_gpu_is_reserved_and_counted_as_well(store):
    wid = workspace(store, "lab")
    step(store, wid, config=CELLS)
    [one] = claim(store)
    assert one.pool == "gpu" and spent(store) == pytest.approx((280 + 180 + 60) * ledger.UNIT_USD_PER_SECOND["gpu"])
    start(store, one)
    do(store, ledger.settle, one.attempt, one.stage, NOW + 270, 270.0)  # 100 seconds to load the model, and 170 for the job
    assert spent(store) == pytest.approx(270 * ledger.UNIT_USD_PER_SECOND["gpu"])


def test_what_a_stage_can_cost_is_reserved_and_becomes_what_it_cost(store):
    wid = workspace(store, "lab")
    step(store, wid)
    [one] = claim(store)
    assert spent(store) == pytest.approx(ONE) and [(kept["state"], kept["usd"]) for kept in rows(store)] == [("reserved", None)]
    start(store, one)
    with store.transaction() as conn:
        assert job_queue.finish(store, conn, one.job, one.attempt, one.stage, result_dir="runs/x/output", error=None, outcome=None, seconds=20.0, now=NOW + 30)
    # A second time, and with another number, changes nothing.
    do(store, ledger.settle, one.attempt, one.stage, NOW + 40, 90.0)
    assert [(kept["state"], kept["seconds"], kept["settled"]) for kept in rows(store)] == [("settled", 20.0, NOW + 30)]
    assert spent(store) == pytest.approx(20 * ledger.UNIT_USD_PER_SECOND["cpu"])


@pytest.mark.parametrize("seconds", [None, -1.0, 1e9])
def test_seconds_that_nobody_knows_or_believes_count_as_the_most(store, seconds):
    step(store, workspace(store, "lab"))
    [one] = claim(store)
    do(store, ledger.settle, one.attempt, one.stage, NOW, seconds)
    assert spent(store) == pytest.approx(ONE)


def test_a_container_that_works_until_nothing_more_is_waited_for_is_counted_in_full(store):
    """It may go on for a minute after its time for the run, and it was paid for while it started."""
    step(store, workspace(store, "lab"))
    [one] = claim(store)
    start(store, one)
    with store.transaction() as conn:
        assert job_queue.finish(store, conn, one.job, one.attempt, one.stage, result_dir="runs/x/output", error=None, outcome=None, seconds=239.0, now=NOW + 239)
    assert spent(store) == pytest.approx(239 * ledger.UNIT_USD_PER_SECOND["cpu"])


def test_an_attempt_that_never_comes_back_keeps_the_most(store):
    step(store, workspace(store, "lab"))
    [one] = claim(store)
    start(store, one)
    later = NOW + job_queue.REPORT_SECONDS + 1
    [again] = claim(store, later)
    assert again.attempt != one.attempt and {kept["id"]: kept["state"] for kept in rows(store)} == {f"{one.attempt}:main": "settled", f"{again.attempt}:main": "reserved"}
    assert spent(store) == pytest.approx(2 * ONE)
    # What the first one says at last is too late for the job, and for the ledger.
    assert not finish(store, one, later) and spent(store) == pytest.approx(2 * ONE)


def test_what_never_began_costs_nothing(store):
    wid = workspace(store, "lab")
    late, silent, unasked = (job(store, wid, float(index)) for index in range(3))
    handed = {one.job: one for one in claim(store)}
    assert len(rows(store)) == 3
    do(store, job_queue.give_back, [handed[unasked]])  # No container was started for it.
    cancel(store, silent)  # And nobody knows of one for these: the dispatcher stopped.
    do(store, job_queue.expire, NOW + job_queue.ACCEPT_SECONDS + 1)
    assert rows(store) == [] and spent(store) == 0 and row(store, late, "state") == "queued"


def test_a_container_that_starts_and_never_reaches_its_job_is_counted(store):
    """The provider bills it: images that break while they start would cost what they like, and the budget would not know."""
    wid = workspace(store, "lab")
    broken, refused = (job(store, wid, float(index)) for index in range(2))
    handed = {one.job: one for one in claim(store)}
    do(store, lambda conn: conn.execute(update(jobs).values(call_id="a call")))
    cancel(store, refused)
    assert start(store, handed[refused], NOW + 30) is start(store, handed[refused], NOW + 40) is None  # It comes after the researcher has cancelled.
    price = ledger.UNIT_USD_PER_SECOND["cpu"]
    assert spent(store) == pytest.approx(MOST + 30 * price)
    later = NOW + job_queue.ACCEPT_SECONDS + 1
    do(store, job_queue.expire, later)
    assert spent(store) == pytest.approx((job_queue.ACCEPT_SECONDS + 30) * price) and {kept["state"] for kept in rows(store)} == {"settled"}
    assert row(store, broken, "state", "call_id") == ("queued", None)
    # It is tried again as long as the budget pays for it, and no longer.
    assert claim(store, later, budget=spent(store)) == [] and row(store, broken, "waiting") == "budget"


def test_a_job_that_is_cancelled_while_it_runs_costs_what_it_took(store):
    jid = job(store, workspace(store, "lab"))
    [one] = claim(store)
    start(store, one)
    cancel(store, jid)
    assert not finish(store, one)
    assert [(kept["state"], kept["seconds"]) for kept in rows(store)] == [("settled", 1.0)]


def test_the_two_stages_of_an_analysis_with_the_gpu_have_a_row_each(store):
    cells = {"recipe": {"source": "cellpose_cell", "detector": {"engine": "cellpose-sam"}}}
    step(store, workspace(store, "lab"), config=cells)
    for pool in ("gpu", "cpu"):
        [one] = claim(store)
        assert one.pool == pool and start(store, one) and finish(store, one)
    assert sorted((kept["pool"], kept["id"].split(":")[1]) for kept in rows(store)) == [("cpu", "main"), ("gpu", "gpu")]


def test_the_budget_lets_through_what_it_can_pay_for(store):
    wid = workspace(store, "lab")
    waiting = [job(store, wid, float(index)) for index in range(4)]
    budget = 2.6 * MOST
    assert taken(claim(store, budget=budget)) == waiting[:2]
    assert [row(store, jid, "state", "waiting") for jid in waiting] == [("running", None)] * 2 + [("queued", "budget")] * 2
    assert claim(store, budget=budget) == []
    # A job that costs less than is left goes before one that costs more.
    small = step(store, wid)
    assert taken(claim(store, budget=budget)) == [small]
    # With a larger budget the others follow, without anybody's doing, and are marked no more.
    assert taken(claim(store, budget=3.5 * MOST + ONE)) == waiting[2:3]
    assert row(store, waiting[2], "waiting") is None and row(store, waiting[3], "waiting") == "budget"


def test_another_month_has_its_whole_budget(store):
    """What a job costs belongs to the month in which it was handed over, also when it ends in the next."""
    wid = workspace(store, "lab")
    first, second = (job(store, wid, float(index)) for index in range(2))
    [one] = claim(store, NEXT_MONTH - 1, budget=MOST)
    start(store, one, NEXT_MONTH - 1)
    assert taken(claim(store, NEXT_MONTH - 1, budget=MOST)) == [] and row(store, second, "waiting") == "budget"
    assert taken(claim(store, NEXT_MONTH, budget=MOST)) == [second]
    assert finish(store, one, NEXT_MONTH + 1) and sorted((kept["job_id"] == first, kept["month"]) for kept in rows(store)) == [(False, "1970-02"), (True, "1970-01")]


def test_what_was_not_used_goes_back_to_the_budget(store):
    wid = workspace(store, "lab")
    first, second = (job(store, wid, float(index)) for index in range(2))
    [one] = claim(store, budget=1.5 * MOST)
    assert (one.job, row(store, second, "waiting")) == (first, "budget")
    start(store, one)
    finish(store, one)
    assert taken(claim(store, budget=1.5 * MOST)) == [second]


@pytest.mark.parametrize("reason", ["workers", "storage"])
def test_what_already_keeps_a_job_back_stays_its_reason(store, reason):
    jid = job(store, workspace(store, "lab"))
    do(store, lambda conn: conn.execute(update(jobs).where(jobs.c.id == jid).values(waiting=reason)))
    assert claim(store, budget=0.0, probe=True) == [] and row(store, jid, "waiting") == reason
    assert taken(claim(store, probe=True)) == [jid]


def test_a_probe_takes_a_job_that_the_budget_can_pay_for(store):
    wid = workspace(store, "lab")
    large, small = job(store, wid), step(store, wid)
    for jid, handed in ((large, 1.0), (small, 2.0)):
        do(store, lambda conn: conn.execute(update(jobs).where(jobs.c.id == jid).values(waiting="workers", handed=handed)))
    assert taken(claim(store, probe=True, budget=ONE)) == [small] and row(store, large, "waiting") == "workers"


def test_a_changed_reading_waits_for_the_budget_beside_another_import_of_the_workspace(store):
    """One is read at a time, and each says why it waits."""
    wid = workspace(store, "lab")
    held, changed = reading(store, wid, 1.0), reading(store, wid, 2.0)
    assert claim(store, budget=0.0) == [] and {row(store, jid, "waiting") for jid in (held, changed)} == {"budget"}
    [one] = claim(store)
    assert one.job == held and claim(store) == [] and row(store, changed, "waiting") is None
    assert start(store, one) and finish(store, one) and taken(claim(store)) == [changed]


def test_a_correction_that_waited_for_the_budget_is_adopted_with_no_screen_open(store):
    wid = workspace(store, "lab")
    config = {"field_ids": ["image"], "analysis_kind": "region-2d", "recipe": {"source": "manual", "region_set_id": "cell"}}
    before = analysis(store, wid, config, "succeeded", {"measured": ["image"], "masks": {}, "failures": {}})
    after = analysis(store, wid, {**config, "reuse_revision": before})
    do(store, lambda conn: conn.execute(fields.insert().values(id="image", workspace_id=wid, metadata={}, image_info={}, position=1)))
    do(store, write_selection, wid, {"version": 3, "entries": [{"id": "image", "field_id": "image", "revision_id": before, "exclusion_reason": None}]})
    jid = job(store, wid, kind="analysis", rid=after, payload={"adopt": {"field_id": "image", "corrected": before, "target": "cell", "targets": {}}})
    assert claim(store, budget=0.0) == [] and row(store, jid, "waiting") == "budget"
    [one] = claim(store, budget=MOST)
    assert start(store, one) and finish(store, one, outcome={"measured": ["image"], "masks": {}, "failures": {}})
    adopted = do(store, selection_at, wid)
    assert (adopted["version"], adopted["entries"][0]["revision_id"]) == (4, after)


def test_jobs_that_only_wait_for_their_turn_no_longer_wait_for_the_budget(store):
    wid = workspace(store, "lab")
    waiting = [job(store, wid, float(index)) for index in range(30)]
    assert claim(store, budget=0.0) == [] and {row(store, jid, "waiting") for jid in waiting} == {"budget"}
    # A caller that has only containers of the other kind says nothing of these.
    assert claim(store, containers={"gpu": 4}) == [] and {row(store, jid, "waiting") for jid in waiting} == {"budget"}
    assert taken(claim(store, budget=1000.0)) == waiting[:9] and {row(store, jid, "waiting") for jid in waiting} == {None}


def test_a_long_queue_without_a_budget_is_asked_once(store):
    """Everybody waits for the transaction, and jobs pile up until the month is over."""
    wid = workspace(store, "lab")
    with store.transaction() as conn:
        conn.execute(jobs.insert(), [{"id": f"{index:04}", "workspace_id": wid, "revision_id": "r", "kind": "export", "state": "queued", "payload": {},
                                      "created": float(index), "attempts": 0, "lab_id": "lab", "stage": "main", "pool": "cpu"} for index in range(400)])
    said = []
    event.listen(store.engine, "before_cursor_execute", lambda conn, cursor, statement, *_: said.append(statement))
    assert claim(store, budget=0.0) == [] and sum(text.startswith("UPDATE jobs") for text in said) == 1
    said.clear()
    assert claim(store, budget=0.0) == [] and not any(text.startswith("UPDATE jobs") for text in said)


def test_what_waits_for_the_budget_refuses_no_other_request(store):
    wid, other = workspace(store, "lab"), workspace(store, "another")
    for index in range(BUDGET_JOBS_WAITING - 1):
        job(store, wid, float(index))
    claim(store, budget=0.0)
    with store.read() as conn:
        assert direct_jobs_waiting(conn, wid) == 0 and direct_refusal(conn, wid) is None
    job(store, wid)
    claim(store, budget=0.0)
    with store.read() as conn:  # It ends somewhere, and says why.
        assert (direct_refusal(conn, wid), direct_refusal(conn, other)) == ("service_budget_exhausted", None)
    for index in range(DIRECT_JOBS_WAITING):
        job(store, other)
    with store.read() as conn:
        assert direct_refusal(conn, other) == "queue_full"


def test_containers_that_fetch_their_jobs_are_asked_for_within_the_budget(store):
    wid = workspace(store, "lab")
    for index in range(3):
        job(store, wid, float(index))
    assert do(store, job_queue.wanted, NOW, containers=PLACES, budget=2.5 * MOST) == {"cpu": 2} and rows(store) == []


def test_a_step_of_a_run_says_why_it_waits(store):
    wid = workspace(store, "lab")
    jid = step(store, wid)
    run = {"id": "r", "workspace_id": wid, "spec_version": 1, "target": "nuclei", "state": "running", "created": 1.0, "updated": 1.0,
           "steps": [{"state": "queued", "job_id": jid, "field_id": "image-0"}]}
    assert "waiting" not in do(store, lambda conn: run_view(run, conn))["steps"][0]
    claim(store, budget=0.0)
    assert do(store, lambda conn: run_view(run, conn))["steps"][0]["waiting"] == "budget"
    [one] = claim(store)
    start(store, one)
    shown = do(store, lambda conn: run_view(run, conn))["steps"][0]
    assert shown["state"] == "running" and "waiting" not in shown


def test_the_command_adds_up_a_month(store, monkeypatch, capsys):
    for lab in ("a", "b"):
        job(store, workspace(store, lab))
    first, second = claim(store)
    start(store, first)
    finish(store, first)
    monkeypatch.setattr(cli, "in_service", lambda: cloud(store.root))
    assert cli.main(["ledger", "--month", "2027-01"]) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == []
    found = {one["lab_id"]: one for one in do(store, ledger.of_month, "1970-01")}
    assert sorted((one["pool"], one["jobs"], one["seconds"]) for one in found.values()) == [("cpu", 1, 0.0), ("cpu", 1, 1.0)]
    assert sum(one["reserved_usd"] for one in found.values()) == pytest.approx(MOST)
    with pytest.raises(SystemExit):
        cli.main(["ledger", "--month", "2027-13"])
