"""What the analysis containers of the Web service cost, and the budget of the month (cloud/ledger.py). Nothing is calculated, and the time is a
number that the tests choose."""

import json
from datetime import UTC, datetime

import pytest
from cytellect_api.cloud import cli, job_queue, ledger
from cytellect_api.db import Store, jobs, usage_ledger
from cytellect_api.workspace_runs import run_view
from fake_containers import cloud, do, job, step, workspace
from sqlalchemy import update
from test_cloud_job_queue import CELLS, NOW, PLACES, cancel, claim, finish, row, start, taken

ONE = ledger.worst_usd("cpu", 180)  # The most that the analysis of one image can cost.
MOST = ledger.worst_usd("cpu", 540)  # And that of any other job of these tests.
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
    assert one.pool == "gpu" and spent(store) == pytest.approx((180 + 180) * ledger.UNIT_USD_PER_SECOND["gpu"])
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
    late, refused, silent, unasked = (job(store, wid, float(index)) for index in range(4))
    handed = {one.job: one for one in claim(store)}
    assert len(rows(store)) == 4
    do(store, job_queue.give_back, [handed[unasked]])  # No container was started for it.
    cancel(store, refused)
    assert start(store, handed[refused]) is None  # Its container comes after the researcher has cancelled.
    cancel(store, silent)  # And this one never comes.
    do(store, job_queue.expire, NOW + job_queue.ACCEPT_SECONDS + 1)
    assert rows(store) == [] and spent(store) == 0 and row(store, late, "state") == "queued"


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
    budget = 2.5 * MOST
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
