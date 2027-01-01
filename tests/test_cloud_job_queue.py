"""The queue of the Web service (cloud/job_queue.py): each job runs once, whoever asks, and no laboratory waits for the work of another.

Every write of the service takes one lock, so two callers never interleave inside a transaction. What can go wrong lies between the
transactions: a caller that stops, a container that never comes, comes late, comes twice or goes without a word, and a researcher who
cancels meanwhile. Each has a test here. Nothing is calculated: the jobs have no images. The time is a number that the tests choose.
"""

import threading
import time
from collections import Counter

import pytest
from cytellect_api import outcomes
from cytellect_api.cloud import job_queue
from cytellect_api.db import (
    DIRECT_JOBS_WAITING,
    Store,
    attempts,
    direct_jobs_waiting,
    events,
    imports,
    jobs,
    revisions,
    run_step,
    service_flags,
    uid,
    workspaces,
)
from cytellect_api.workspace_runs import run_view
from fake_containers import MANUAL, analysis, do, job, step, workspace
from sqlalchemy import event, func, select, update
from test_concurrent_actions import JOB_SECONDS, ROUNDS, together

PLACES = {"cpu": 9, "gpu": 4}
CELLS = {"recipe": {"source": "cellpose_cell", "detector": {"engine": "cellpose-sam"}}}
NOW = 1000.0


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path, workspace_retention_mode="manual")


def claim(store, now=NOW, containers=PLACES, **options):
    return do(store, job_queue.claim, now, containers=containers, **options)


def start(store, one, now=NOW, **other):
    mine = {"job_id": one.job, "attempt": one.attempt, "stage": one.stage, **other}
    return do(store, job_queue.start, mine["job_id"], mine["attempt"], mine["stage"], "a version", now)


def finish(store, one, now=NOW, error=None, outcome=None, **other):
    mine = {"job_id": one.job, "attempt": one.attempt, "stage": one.stage, **other}
    with store.transaction() as conn:
        return job_queue.finish(store, conn, mine["job_id"], mine["attempt"], mine["stage"], result_dir=None if error else f"runs/{one.attempt}/output",
                                error=error, outcome=outcome, seconds=1.0, now=now)


def cancel(store, jid):
    """As the route does (app.py)."""
    do(store, lambda conn: conn.execute(update(jobs).where(jobs.c.id == jid, jobs.c.state.in_(["queued", "running"])).values(state="cancelled")))


def row(store, jid, *names):
    found = store.one(jobs, id=jid)
    return tuple(found[name] for name in names) if len(names) > 1 else found[names[0]] if names else dict(found)


def taken(handed):
    return [one.job for one in handed]


# Two and more callers

@pytest.mark.parametrize("callers", [8, 24])
@pytest.mark.parametrize("turn", range(ROUNDS))
def test_54_jobs_are_handed_over_54_times(store, callers, turn):
    """DB-02 of tests.md: many requests at the same moment, and then one more whenever a job ends."""
    wid = workspace(store, "lab")
    waiting = [job(store, wid, float(index)) for index in range(54)]
    done, in_use, threads = [], [], []  # Appended to by all threads.

    def work(one):
        begun = start(store, one)
        time.sleep(JOB_SECONDS)
        done.append((one.job, begun is not None and finish(store, one)))
        hand_over()

    def hand_over():
        with store.transaction() as conn:
            handed = job_queue.claim(conn, NOW, containers=PLACES)
            in_use.append(conn.execute(select(func.count()).where(job_queue.HAS_CONTAINER)).scalar_one())
        for one in handed:
            thread = threading.Thread(target=work, args=(one,), daemon=True)
            threads.append(thread)
            thread.start()

    def request():
        hand_over()
        for thread in threads:  # The list grows meanwhile.
            thread.join(300)

    together(store, *[request] * callers)
    assert Counter(jid for jid, _ in done) == Counter(waiting) and all(ended for _, ended in done)
    assert max(in_use) == PLACES["cpu"]
    assert {(found["state"], found["attempts"], found["lease_until"]) for found in store.rows(jobs)} == {("succeeded", 1, 0)}
    assert len(store.rows(attempts)) == len(store.rows(events)) == 54


def test_a_ticket_that_is_shown_twice_starts_one_container(store):
    """The provider delivers a call again, or was asked twice because its first answer did not come."""
    job(store, workspace(store))
    one, = claim(store)
    begun = together(store, *[lambda: start(store, one)] * 4)
    assert sum(found is not None for found in begun) == 1 and len(store.rows(attempts)) == 1
    before = row(store, one.job)
    assert start(store, one, NOW + 100) is None and row(store, one.job) == before
    ended = together(store, *[lambda: finish(store, one)] * 4)
    assert Counter(ended) == {True: 1, False: 3} and len(store.rows(events)) == 1


# Whose turn it is

def test_the_containers_are_filled_and_each_pool_is_counted_apart(store):
    wid = workspace(store, "lab")
    cells = [step(store, wid, field, config=CELLS) for field in range(6)]
    others = [step(store, wid, field) for field in range(20)]
    handed = claim(store)
    assert Counter(one.pool for one in handed) == PLACES
    assert set(taken(handed)) == {*cells[:4], *others[:9]} and claim(store) == []
    finish(store, next(one for one in handed if one.pool == "cpu"))
    assert taken(claim(store)) == [others[9]]
    assert claim(store, containers={"cpu": 4, "gpu": 0}) == []  # Fewer than run now, after another version was put in place.


def test_a_laboratory_with_much_to_do_does_not_hold_another_one_back(store):
    first, second = workspace(store, "a"), workspace(store, "b")
    many = [step(store, first, field) for field in range(40)]
    running = claim(store)
    assert taken(running) == many[:9]
    few = [step(store, second, field, run=2.0) for field in range(3)]
    direct = job(store, first, 3.0)

    def next_ones(count):
        """What is handed over when the jobs that have run longest end, one after another."""
        came = []
        for _ in range(count):
            finish(store, running.pop(0))
            came += claim(store)
            running.extend(came[-1:])
        return taken(came)

    assert next_ones(5) == [direct, *few, many[9]]
    # When both have much to do they share the containers, whoever asked first.
    for field in range(3, 30):
        step(store, second, field, run=2.0)
    shares = []
    for _ in range(16):
        next_ones(1)
        shares.append(Counter(row(store, one.job, "lab_id") for one in running))
    assert shares[0] == {"a": 5, "b": 4} and all(share["a"] + share["b"] == 9 and abs(share["a"] - share["b"]) == 1 for share in shares)


def test_every_container_a_laboratory_uses_counts_for_its_turn(store):
    """Also those of the jobs that somebody asked for by itself, and of a cancelled job that has not stopped."""
    first, second = workspace(store, "a"), workspace(store, "b")
    job(store, first), job(store, first)
    begun = claim(store)
    cancel(store, begun[0].job)
    mine, theirs = step(store, first, run=1.0), [step(store, second, field, run=2.0) for field in range(3)]
    assert taken(claim(store)) == [*theirs[:2], mine, theirs[2]]


def test_the_order_inside_a_laboratory_is_that_of_a_pc(store, tmp_path):
    """The same jobs, handed over one after another: by the queue, and by the Store.claim of the PC version."""
    pc = Store(tmp_path / "pc", workspace_retention_mode="manual")
    wid = workspace(store, "lab")
    places = [(run, field, index) for run in (3.0, 1.0) for index in range(3) for field in (2, 0, 1)]
    for number, (run, field, index) in enumerate(places):
        step(store, wid, field, index, run)
        if number % 5 == 0:
            job(store, wid, 50.0 - number, kind="export")
    for table in (workspaces, revisions, jobs):
        do(pc, lambda conn: conn.execute(table.insert(), [dict(found) for found in store.rows(table)]))
    here, there = [], []
    while handed := claim(store, containers={"cpu": 1}):
        here += taken(handed)
        finish(store, handed[0])
    while found := pc.claim():
        there.append(found["id"])
        pc.finish(found, "a result")
        do(pc, lambda conn: conn.execute(update(jobs).where(jobs.c.id == found["id"]).values(lease_until=0)))
    assert here == there and len(here) == len(places) + 4


@pytest.mark.parametrize(("policy", "values", "found"), [
    ("manual", {"expires": 1.0}, 1), ("manual", {"deleted": True, "expires": NOW + 1}, 0),
    ("ttl", {"expires": NOW + 1}, 1), ("ttl", {"expires": NOW - 1}, 0), ("ttl", {"deleted": True, "expires": NOW + 1}, 0)])
def test_only_jobs_of_a_workspace_that_is_there_are_handed_over(tmp_path, policy, values, found):
    store = Store(tmp_path, workspace_retention_mode=policy)
    job(store, workspace(store, "lab", **values))
    assert len(claim(store)) == found


def test_no_new_analysis_begins_while_they_are_stopped(store):
    wid = workspace(store, "lab")
    analysed = [step(store, wid), step(store, wid, 1, config=CELLS)]
    others = {job(store, wid, kind="analysis", rid=analysis(store, wid, {"field_ids": ["a", "b"], "cohort_sources": {"a": {}, "b": {}}, **MANUAL})),
              *(job(store, wid, kind=kind) for kind in ("statistics", "table-statistics", "figure-render", "export"))}
    do(store, lambda conn: conn.execute(service_flags.insert().values(key="accept_analysis", value=False, updated=1.0)))
    assert set(taken(claim(store))) == others and claim(store) == []
    do(store, lambda conn: conn.execute(update(service_flags).values(value=True)))
    assert set(taken(claim(store, containers=PLACES))) == set(analysed)


# What it reads

def test_a_hand_over_reads_nothing_that_a_researcher_has_written(store):
    """Everybody waits meanwhile. What the queue has to know stands in columns since the job was made, so neither a large configuration nor
    any text in one can hold up the jobs of others. One job here for each thing that can become of one."""
    wid, statements = workspace(store, "lab"), []
    gone, revoked, lost, begun, _ = (step(store, wid, field, config=config) for field, config in enumerate([MANUAL, MANUAL, CELLS, MANUAL, MANUAL]))
    handed = {one.job: one for one in claim(store)}
    cancel(store, revoked)
    start(store, handed[begun], NOW + 200)
    marked = [step(store, wid, 7), step(store, wid, 8, config=CELLS)]
    do(store, lambda conn: conn.execute(update(jobs).where(jobs.c.id.in_(marked)).values(waiting="workers", dispatches=5)))
    job(store, wid), job(store, wid, kind="analysis", rid=analysis(store, wid, {"field_ids": ["a", "b"], "cohort_sources": {"a": {}}, **MANUAL}))

    def heard(_connection, _cursor, statement, *_):
        statements.append(statement)

    event.listen(store.engine, "before_cursor_execute", heard)
    try:
        assert do(store, job_queue.heartbeat, begun, handed[begun].attempt, NOW + 210)
        do(store, job_queue.give_back, [handed[lost]])
        assert do(store, job_queue.wanted, NOW + 281, containers=PLACES, probe=True) == {"cpu": 5, "gpu": 1}
        later = claim(store, NOW + 281, probe=True)
    finally:
        event.remove(store.engine, "before_cursor_execute", heard)
    assert len(later) == 6 and gone in taken(later) and row(store, revoked, "lease_until") == 0
    read = [statement for statement in statements if "SELECT" in statement]
    assert len(read) > 8 and not [statement for statement in read if "config" in statement or "payload" in statement]


# Which containers a job is for, and how long it may take

def test_a_job_is_for_the_containers_that_can_do_it(store):
    wid, other = workspace(store, "lab"), workspace(store)
    outlined = analysis(store, wid, {"field_ids": ["a", "b"], **CELLS}, "succeeded", {"version": 1, "measured": [], "masks": {"a": {}, "b": {}}, "failures": {}})
    unread = analysis(store, wid, {"field_ids": ["a"], **CELLS}, "succeeded")
    nucleoli = {"source": "fiji_nuclear_compartment", "detector": {"engine": "cellpose-sam-ncl-parent"}, "compartment": "nucleoli"}

    def analysed(**config):
        return job(store, wid, kind="analysis", rid=analysis(store, wid, config))

    one, two = {"field_ids": ["a"]}, {"field_ids": ["a", "b"]}
    expected = {
        # Outlines that Cellpose has to find: of the cells, or of the nucleoli.
        analysed(**one, **CELLS): ("gpu", 180), analysed(**two, **CELLS): ("gpu", 180),
        analysed(**one, recipe=nucleoli): ("gpu", 180), analysed(**one, recipe={**nucleoli, "nucleolar_revision_id": None}): ("gpu", 180),
        analysed(**one, recipe={"detector": {"engine": "cellpose-sam-ncl"}}): ("gpu", 180),
        # One image more than the analysis whose outlines are kept, and one whose outlines nobody could read.
        analysed(field_ids=["a", "c"], reuse_revision=outlined, **CELLS): ("gpu", 180), analysed(**one, reuse_revision=unread, **CELLS): ("gpu", 180),
        # Outlines that are there: a correction or another measurement, what the nucleoli leave of the nuclei, and a comparison.
        analysed(**two, reuse_revision=outlined, region_edit={}, **CELLS): ("cpu", 540), analysed(**one, reuse_revision=outlined, **CELLS): ("cpu", 180),
        analysed(**one, recipe={**nucleoli, "nucleolar_revision_id": "n"}): ("cpu", 180),
        analysed(**two, cohort_sources={"a": {}, "b": {}}, **CELLS): ("cpu", 540),
        # Found by something else.
        analysed(**one, **MANUAL): ("cpu", 180), analysed(**two, recipe={"detector": {"engine": "fiji-stardist-2d"}}): ("cpu", 540),
        analysed(**one, recipe={"id": "ncl-hoechst-2d", "nucleolar_method": "otsu"}): ("cpu", 180),
        # Not an analysis: of one whose outlines Cellpose found, and of a table, which is no revision.
        job(store, wid, rid=unread): ("cpu", 540), job(store, wid, kind="export", rid=unread): ("cpu", 540),
        job(store, other, kind="table-statistics", rid="a table"): ("cpu", 540),
    }
    handed = claim(store, containers={"cpu": 100, "gpu": 100})
    assert {one.job: (one.pool, one.run_seconds) for one in handed} == expected
    assert all(one.stage == {"gpu": "gpu", "cpu": "main"}[one.pool] and one.expires == NOW + 280 for one in handed)
    for one in handed:
        assert row(store, one.job, "pool", "stage", "lab_id") == (one.pool, one.stage, None if one.job == list(expected)[-1] else "lab")


def test_a_job_that_is_handed_over_waits_for_its_container(store):
    wid = workspace(store, "lab")
    jid = step(store, wid)
    one, = claim(store)
    found = row(store, jid)
    assert {name: found[name] for name in ("state", "lease", "lease_until", "attempts", "dispatches", "started", "waiting")} == {
        "state": "running", "lease": one.attempt, "lease_until": NOW + 280, "attempts": 1, "dispatches": 1, "started": None, "waiting": None}
    assert store.one(revisions, id=found["revision_id"])["state"] == "running"
    assert store.rows(attempts) == []  # The screens show it as waiting until one has started (workspace_runs.run_view).
    begun = start(store, one, NOW + 279)
    assert begun == store.one(jobs, id=jid)
    assert (begun["started"], begun["lease_until"], begun["dispatches"], begun["version"]) == (NOW + 279, NOW + 279 + 240, 0, "a version")
    assert [dict(made) for made in store.rows(attempts)] == [
        {"id": one.attempt, "workspace_id": wid, "job_id": jid, "created": NOW + 279, "outputs": None, "worker": None}]


# A container that does not come

def test_a_job_without_a_container_waits_again_and_no_run_is_counted(store):
    """Whoever handed it over stopped before a container was asked for, or the provider did not start one."""
    jid = step(store, workspace(store, "lab"))
    first, = claim(store)
    assert claim(store, NOW + 280) == []
    late = NOW + 281
    second, = claim(store, late)
    assert (second.job, second.attempt != first.attempt) == (jid, True) and row(store, jid, "attempts", "dispatches") == (1, 2)
    # The container comes after all: with the old ticket it gets nothing.
    before = row(store, jid)
    assert start(store, first, late) is None and row(store, jid) == before
    assert start(store, second, late) is not None


def test_a_container_that_comes_too_late_is_refused_before_anybody_else_has_asked(store):
    jid = job(store, workspace(store))
    one, = claim(store)
    for now in (NOW + 280, NOW + 1000):
        assert start(store, one, now) is None
    assert store.rows(attempts) == [] and row(store, jid, "state", "started") == ("running", None)
    assert do(store, job_queue.expire, NOW + 281) == 1 and row(store, jid, "state", "attempts", "lease", "lease_until") == ("queued", 0, None, 0)


def test_when_no_container_starts_the_jobs_wait_and_are_tried_one_at_a_time(store):
    wid = workspace(store, "lab")
    here = {step(store, wid, field) for field in range(3)}
    there = {step(store, wid, field, config=CELLS) for field in range(2)}
    now = NOW
    for turn in range(5):
        assert set(taken(claim(store, now))) == here | there, turn
        now += 281
    # Five times nobody came: they have not failed, and are not handed over like the others.
    assert claim(store, now) == []
    assert {row(store, jid, "state", "waiting", "attempts", "dispatches") for jid in here | there} == {("queued", "workers", 0, 5)}
    new = step(store, wid, 9)
    assert taken(claim(store, now)) == [new]
    # The maintenance, every ten minutes, tries one of each pool.
    for _ in range(2):
        tried = claim(store, now, probe=True)
        assert Counter(one.pool for one in tried) == {"cpu": 1, "gpu": 1} and set(taken(tried)) <= here | there | {new}
        now += 600
        assert do(store, job_queue.expire, now) in (2, 3)  # The new one is back as well.
        assert {row(store, jid, "waiting") for jid in here | there} == {"workers"}
        cancel(store, new)
    # One starts: the others of its pool have their turn again. Those of the other pool still wait.
    started = next(one for one in claim(store, now, probe=True) if one.pool == "cpu")
    assert start(store, started, now) is not None
    left = here - {started.job}
    assert {row(store, jid, "waiting", "dispatches") for jid in left} == {(None, 0)}
    assert set(taken(claim(store, now))) == left
    assert Counter(row(store, jid, "state", "waiting") for jid in there) == {("running", None): 1, ("queued", "workers"): 1}


def test_a_job_that_could_not_be_handed_over_is_given_back(store):
    wid = workspace(store, "lab")
    begun, again, lost = (step(store, wid, field) for field in range(3))
    # Nobody came for them once already: that is not forgotten.
    assert len(claim(store, NOW - 300)) == 3
    handed = claim(store)
    # The answer of the provider did not come in time, but the container did. And another caller has taken a job back meanwhile.
    assert start(store, handed[0]) is not None
    do(store, lambda conn: conn.execute(update(jobs).where(jobs.c.id == again).values(lease_until=NOW - 1)))
    newer, = claim(store)
    before = {jid: row(store, jid) for jid in (begun, again)}
    assert before[again]["lease"] == newer.attempt != handed[1].attempt
    do(store, job_queue.give_back, handed)
    assert {jid: row(store, jid) for jid in before} == before
    assert row(store, lost, "state", "lease", "lease_until", "attempts", "dispatches", "waiting") == ("queued", None, 0, 0, 1, "workers")
    assert claim(store) == []  # Any container that starts gives it its turn again, as above.


# A container that goes without a word

@pytest.mark.parametrize(("config", "stage"), [(MANUAL, "main"), (CELLS, "gpu")])
def test_a_job_whose_containers_vanish_runs_twice_and_then_has_failed(store, config, stage):
    jid = step(store, workspace(store, "lab"), config=config)
    now = NOW
    for turn in (1, 2):
        one, = claim(store, now)
        assert (one.job, one.stage, row(store, jid, "attempts")) == (jid, stage, turn)
        start(store, one, now)
        assert claim(store, now + 240) == [] and row(store, jid, "state") == "running"
        now += 241
    rid = row(store, jid, "revision_id")
    assert store.one(revisions, id=rid)["state"] == "running"
    assert do(store, job_queue.expire, now) == 0
    assert row(store, jid, "state", "error", "lease", "lease_until") == ("failed", "worker_interrupted", None, 0)
    assert store.one(revisions, id=rid)["state"] == "failed" and claim(store, now) == []
    assert not finish(store, one, now) and row(store, jid, "state") == "failed"


def test_the_gpu_and_the_cpu_have_two_runs_each(store):
    jid, now = step(store, workspace(store, "lab"), config=CELLS), NOW
    for stage in ("gpu", "main"):
        lost, = claim(store, now)
        start(store, lost, now)
        now += 241
        one, = claim(store, now)
        assert (one.stage, row(store, jid, "attempts")) == (stage, 2)
        start(store, one, now)
        assert finish(store, one, now, outcome={"version": 1})
    assert row(store, jid, "state", "error") == ("succeeded", None)


# The search for nuclei in large images

def nuclei(*millions, engine="fiji-stardist-2d", **more):
    """An analysis that searches the nuclei of images of so many million pixels."""
    shapes = {f"i{at}": {"image_info": {"shape": [1000, round(1000 * size)]}} for at, size in enumerate(millions)}
    return {"field_ids": [*shapes], "field_snapshot": shapes, "recipe": {"source": "stardist_nuclear", "detector": {"engine": engine}}, **more}


@pytest.mark.parametrize(("config", "seconds"), [
    (nuclei(1), 180), (nuclei(2.5), 180), (nuclei(4), 240), (nuclei(37.0), 1725), (nuclei(43.4), 2013), (nuclei(168.5), 7200), (nuclei(900), 7200),
    (nuclei(1, 1), 540), (nuclei(20, 20), 1860),  # several images in one job: their pixels together
    (nuclei(43.4, recipe=MANUAL["recipe"]), 180), (nuclei(43.4, engine="fiji-nucleolar-compartments"), 180),  # another measurement, other outlines
    (nuclei(43.4, field_snapshot={}), 180),  # a size that nobody kept
])
def test_the_search_for_nuclei_gets_time_for_the_pixels(store, config, seconds):
    jid = job(store, workspace(store, "lab"), kind="analysis", rid=analysis(store, workspace(store, "lab"), config))
    one, = claim(store)
    assert (one.job, one.pool, one.run_seconds) == (jid, "cpu", seconds)
    assert start(store, one) is not None
    for now in range(30, seconds + 60, 30):
        assert do(store, job_queue.heartbeat, jid, one.attempt, NOW + now)
    assert not do(store, job_queue.heartbeat, jid, one.attempt, NOW + seconds + 61)


def test_outlines_that_are_kept_need_no_more_time_in_a_large_image(store):
    wid = workspace(store, "lab")
    saved = analysis(store, wid, nuclei(43.4), "succeeded", {"masks": {"i0": {}}})
    job(store, wid, kind="analysis", rid=analysis(store, wid, nuclei(43.4, reuse_revision=saved)))
    assert [one.run_seconds for one in claim(store)] == [180]


def test_large_images_take_a_third_of_the_containers_and_leave_the_others(store):
    large, other = workspace(store, "a"), workspace(store, "b")
    long = [step(store, large, field, config=nuclei(40)) for field in range(5)]
    first = claim(store)
    assert taken(first) == long[:3] and claim(store) == []
    # The other six containers are there for everything else, also for other work of the same laboratory; an import is no such job.
    usual = [step(store, large, 9, run=2.0), *(step(store, other, field) for field in range(4))]
    assert {*taken(claim(store))} == {*usual}
    # They say that they wait for those, and no longer once one of them is through.
    assert {row(store, jid, "state", "waiting") for jid in long[3:]} == {("queued", "large")}
    start(store, first[0])
    assert finish(store, first[0]) and taken(claim(store)) == [long[3]]
    assert [row(store, jid, "waiting") for jid in long[3:]] == [None, "large"]


def test_a_large_image_that_the_budget_keeps_back_says_so_and_then_what_else_it_waits_for(store):
    wid = workspace(store, "a")
    long = [step(store, wid, field, config=nuclei(40)) for field in range(2)]
    assert claim(store, containers={"cpu": 3}, budget=0) == [] and {row(store, jid, "waiting") for jid in long} == {"budget"}
    assert taken(claim(store, containers={"cpu": 3})) == long[:1] and row(store, long[1], "waiting") == "large"


@pytest.mark.parametrize(("config", "long"), [(nuclei(40), True), (nuclei(8), None), (MANUAL, None)])
def test_a_running_step_says_that_it_is_the_search_in_a_large_image(store, config, long):
    jid = step(store, workspace(store, "a"), config=config)
    run = {**dict.fromkeys(("id", "workspace_id", "spec_version", "target", "state", "created", "updated")), "steps": [{"job_id": jid, "state": "queued"}]}
    one, = claim(store)
    start(store, one)
    [shown] = do(store, lambda conn: run_view(run, conn))["steps"]
    assert (shown["state"], shown.get("long")) == ("running", long)


def test_where_there_are_few_containers_one_large_image_is_still_done(store):
    wid = workspace(store, "a")
    long = [step(store, wid, field, config=nuclei(40)) for field in range(2)]
    assert taken(claim(store, containers={"cpu": 2})) == long[:1] and claim(store, containers={"cpu": 2}) == []
    assert do(store, job_queue.wanted, NOW, containers={"cpu": 9}) == {"cpu": 1}


@pytest.mark.parametrize(("fields", "config", "seconds"), [(1, MANUAL, 180), (2, MANUAL, 540), (2, CELLS, 180)])
def test_a_container_that_hangs_does_not_keep_its_job(store, fields, config, seconds):
    """It still reports. A run gets no longer than its time and a minute."""
    wid = workspace(store, "lab")
    jid = job(store, wid, kind="analysis", rid=analysis(store, wid, {"field_ids": list(range(fields)), **config}))
    one, = claim(store)
    assert not do(store, job_queue.heartbeat, jid, one.attempt, NOW)  # Nobody has started.
    start(store, one)
    now, deadlines = NOW, []
    while len(deadlines) < 50 and do(store, job_queue.heartbeat, jid, one.attempt, now):
        deadlines.append(row(store, jid, "lease_until"))
        now += 30
    end = NOW + seconds + 60
    assert deadlines == [min(NOW + 30 * turn + 240, end) for turn in range(len(deadlines))] and deadlines[-1] == end == now
    assert not finish(store, one, end) and taken(claim(store, end + 1)) == [jid]


def test_a_word_from_an_older_attempt_changes_nothing(store):
    """Nor one for another job, or for another stage of the same."""
    jid = step(store, workspace(store, "lab"))
    old, = claim(store)
    start(store, old)
    new, = claim(store, NOW + 241)
    assert start(store, new, NOW + 242, stage="gpu") is None and start(store, new, NOW + 242, job_id="another") is None
    assert start(store, new, NOW + 242) is not None
    before = row(store, jid)
    assert not do(store, job_queue.heartbeat, jid, old.attempt, NOW + 243) and start(store, old, NOW + 243) is None
    assert not finish(store, old, NOW + 243) and not finish(store, old, NOW + 243, error="worker_interrupted")
    assert not finish(store, new, NOW + 243, stage="gpu") and not finish(store, new, NOW + 243, job_id="another")
    assert row(store, jid) == before and store.rows(events) == []


# What a researcher cancels

def test_a_cancelled_job_keeps_its_container_until_that_one_answers(store):
    wid = workspace(store, "lab")
    waiting = [job(store, wid, float(index)) for index in range(4)]
    places = {"cpu": 1}
    one, = claim(store, containers=places)
    start(store, one)
    cancel(store, one.job)
    assert claim(store, NOW + 239, containers=places) == []
    before = row(store, one.job)
    assert not do(store, job_queue.heartbeat, one.job, one.attempt, NOW + 30) and start(store, one, NOW + 30) is None
    assert row(store, one.job) == before
    assert not finish(store, one, NOW + 31)  # Cancelled stays cancelled, whatever the container brings.
    assert row(store, one.job, "state", "lease_until", "result_dir") == ("cancelled", 0, None)
    # One that is cancelled before it has started is free at its first word.
    second, = claim(store, NOW + 31, containers=places)
    cancel(store, second.job)
    assert claim(store, NOW + 32, containers=places) == [] and start(store, second, NOW + 33) is None
    third, = claim(store, NOW + 33, containers=places)
    # And one that says nothing, when its time is over.
    start(store, third, NOW + 33)
    cancel(store, third.job)
    assert claim(store, NOW + 33 + 240, containers=places) == []
    assert taken(claim(store, NOW + 33 + 241, containers=places)) == [waiting[3]]
    assert row(store, third.job, "state", "lease_until") == ("cancelled", 0)
    # What was cancelled while it waited uses no container.
    fifth = job(store, wid)
    cancel(store, fifth)
    assert [found.id for found in do(store, lambda conn: conn.execute(select(jobs.c.id).where(jobs.c.lease_until > 0)).all())] == [waiting[3]]


def test_a_job_that_is_cancelled_before_its_container_comes_does_not_come_back(store):
    """The container never comes. When its time is over the place is free, and nobody has asked for the job any more."""
    jid = step(store, workspace(store, "lab"))
    claim(store)
    cancel(store, jid)
    assert claim(store, NOW + 280) == [] and row(store, jid, "lease_until") == NOW + 280
    assert do(store, job_queue.expire, NOW + 281) == 0 and claim(store, NOW + 281) == []
    assert row(store, jid, "state", "lease_until", "attempts", "waiting") == ("cancelled", 0, 1, None)


@pytest.mark.parametrize("error", [None, "job_cancelled", "worker_interrupted", "storage_unavailable"])
@pytest.mark.parametrize("config", [MANUAL, CELLS], ids=["cpu", "gpu"])
def test_what_is_cancelled_stays_cancelled(store, config, error):
    """Whatever its container says when it goes."""
    jid = step(store, workspace(store, "lab"), config=config)
    one, = claim(store)
    start(store, one)
    cancel(store, jid)
    assert not finish(store, one, NOW + 1, error, {}) and claim(store, NOW + 2) == []
    assert row(store, jid, "state", "lease_until", "result_dir", "attempts", "waiting") == ("cancelled", 0, None, 1, None)


def test_a_cancelled_job_that_nobody_could_hand_over_uses_no_container(store):
    one, = claim(store) if job(store, workspace(store)) else ()
    cancel(store, one.job)
    do(store, job_queue.give_back, [one])
    assert row(store, one.job, "state", "lease_until", "waiting") == ("cancelled", 0, None)


# The end

def test_a_result_is_published_once_and_frees_the_container(store):
    wid = workspace(store, "lab")
    jid = step(store, wid)
    outcome = outcomes.analysis_outcome({"field_tables": {"image-0": {}}, "field_masks": {"image-0": {}}})
    one, = claim(store)
    start(store, one)
    assert finish(store, one, NOW + 239, outcome=outcome)
    found = row(store, jid)
    assert (found["state"], found["error"], found["result_dir"], found["lease"], found["lease_until"]) == (
        "succeeded", None, f"runs/{one.attempt}/output", one.attempt, 0)
    revision = store.one(revisions, id=found["revision_id"])
    assert (revision["state"], revision["result_dir"], revision["outcome"]) == ("succeeded", found["result_dir"], outcome)
    assert not finish(store, one) and not finish(store, one, error="analysis_failed") and row(store, jid) == found
    assert [event["data"] for event in store.rows(events)] == [{"kind": "analysis", "state": "succeeded", "attempt": 1}]


def test_an_analysis_that_failed_is_not_repeated(store):
    jid = step(store, workspace(store, "lab"), config=CELLS)
    one, = claim(store)
    start(store, one)
    assert finish(store, one, error="job_time_limit")
    assert row(store, jid, "state", "error", "stage", "lease_until") == ("failed", "job_time_limit", "gpu", 0)
    assert store.one(revisions, id=row(store, jid, "revision_id"))["state"] == "failed" and claim(store) == []


@pytest.mark.parametrize("error", [None, "analysis_failed", "worker_interrupted", "storage_unavailable"])
@pytest.mark.parametrize("config", [MANUAL, CELLS], ids=["cpu", "gpu"])
def test_an_end_that_comes_too_late_is_refused(store, config, error):
    """Nobody has taken the job back yet. That is left to whoever asks for it next."""
    jid = step(store, workspace(store, "lab"), config=config)
    one, = claim(store)
    start(store, one)
    before = row(store, jid)
    assert not finish(store, one, NOW + 240, error, {}) and row(store, jid) == before and store.rows(events) == []
    assert store.one(revisions, id=row(store, jid, "revision_id"))["state"] == "running"
    assert taken(claim(store, NOW + 241)) == [jid] and row(store, jid, "attempts") == 2


def test_after_the_gpu_a_job_waits_for_a_cpu(store):
    wid = workspace(store, "lab")
    jid = step(store, wid, 3, 1, config=CELLS)
    one, = claim(store)
    do(store, lambda conn: conn.execute(update(jobs).values(call_id="a call")))  # As the dispatcher does.
    start(store, one)
    assert finish(store, one)
    found = row(store, jid)
    assert {name: found[name] for name in ("state", "stage", "pool", "attempts", "started", "lease", "call_id", "lease_until", "result_dir")} == {
        "state": "queued", "stage": "main", "pool": "cpu", "attempts": 0, "started": None, "lease": None, "call_id": None, "lease_until": 0,
        "result_dir": None}
    assert found["payload"]["gpu_result_dir"] == f"runs/{one.attempt}/output" and run_step(found["payload"])["field"] == 3
    assert store.one(revisions, id=found["revision_id"])["state"] == "running" and store.rows(events) == []
    main, = claim(store)
    assert (main.job, main.stage, main.pool, main.run_seconds) == (jid, "main", "cpu", 180)
    start(store, main)
    assert finish(store, main) and row(store, jid, "state", "result_dir") == ("succeeded", f"runs/{main.attempt}/output")


@pytest.mark.parametrize(("config", "stage"), [(MANUAL, "main"), (CELLS, "gpu")])
def test_a_container_that_is_stopped_gives_its_job_back_at_once(store, config, stage):
    jid = step(store, workspace(store, "lab"), config=config)
    for turn in (1, 2):
        one, = claim(store)
        start(store, one)
        assert (one.stage, row(store, jid, "attempts")) == (stage, turn) and finish(store, one, error="worker_interrupted")
    assert row(store, jid, "state", "error", "lease_until") == ("failed", "worker_interrupted", 0) and claim(store) == []


@pytest.mark.parametrize("kind", ["statistics", "export"])
def test_what_becomes_of_a_statistic_changes_nothing_of_its_analysis(store, kind):
    """The analysis has ended, and its results are shown, compared and saved meanwhile."""
    wid = workspace(store, "lab")
    rid = analysis(store, wid, {"field_ids": ["a"], **MANUAL}, "succeeded", {"version": 1, "measured": ["a"], "masks": {}, "failures": {}})
    before = store.one(revisions, id=rid)
    vanished, now = job(store, wid, kind=kind, rid=rid), NOW
    for _ in range(2):
        one, = claim(store, now)
        assert store.one(revisions, id=rid) == before and start(store, one, now) is not None
        now += 241
    assert do(store, job_queue.expire, now) == 0 and row(store, vanished, "state", "error") == ("failed", "worker_interrupted")
    job(store, wid, kind=kind, rid=rid)
    one, = claim(store, now)
    start(store, one, now)
    assert finish(store, one, now) and row(store, one.job, "state") == "succeeded" and store.one(revisions, id=rid) == before


def test_jobs_wait_while_the_storage_cannot_be_reached(store):
    wid = workspace(store, "lab")
    kept = [step(store, wid, field) for field in range(2)]
    cells = step(store, wid, config=CELLS)
    for one in claim(store):
        start(store, one)
        assert finish(store, one, error="storage_unavailable")
    # No failure of theirs: no run is counted.
    assert {row(store, jid, "state", "waiting", "attempts", "lease") for jid in (*kept, cells)} == {("queued", "storage", 0, None)}
    assert claim(store) == []
    first, second = claim(store, probe=True)
    assert {first.pool, second.pool} == {"cpu", "gpu"}
    begun = first if first.pool == "cpu" else second
    left = next(jid for jid in kept if jid != begun.job)
    start(store, begun)
    assert row(store, left, "waiting") == "storage"  # A start says nothing of the storage, and neither does a failure.
    assert finish(store, begun, error="analysis_failed") and row(store, left, "waiting") == "storage"
    job(store, wid)
    other, = claim(store)
    start(store, other)
    assert finish(store, other) and row(store, left, "waiting") is None
    assert taken(claim(store)) == [left] and row(store, cells, "state") == "running"


@pytest.mark.parametrize("waiting", ["workers", "storage"])
def test_the_maintenance_tries_another_job_each_time(store, waiting):
    """One that never goes, for a reason of its own, keeps no other one back: neither one of its laboratory nor one of another."""
    first, second, now = workspace(store, "a"), workspace(store, "b"), NOW
    broken = job(store, first)  # Its turn is before that of all others.
    others = [step(store, first), *(step(store, second, field) for field in range(2))]

    def end(handed):
        """What stops them: no container comes, or it does not reach the storage."""
        for one in handed if waiting == "storage" else ():
            start(store, one, now)
            finish(store, one, now, error="storage_unavailable")

    while handed := claim(store, now):
        end(handed)
        now += 281
    assert {row(store, jid, "state", "waiting") for jid in (broken, *others)} == {("queued", waiting)}
    tried = []
    for _ in range(8):
        now += 600
        one, = claim(store, now, probe=True)
        tried.append(one.job)
        end([one])
    assert tried[:4] == tried[4:] and set(tried) == {broken, *others} and tried[0] == broken
    # Now the others can go, and the broken one cannot. The second try is one of theirs, and lets them all go.
    now += 600
    end(claim(store, now, probe=True))
    now += 600
    good, = claim(store, now, probe=True)
    assert good.job in others and start(store, good, now) is not None and finish(store, good, now)
    assert set(others) - {good.job} <= set(taken(claim(store, now)))


def test_a_job_that_was_marked_before_anybody_tried_it_stops_nobody(store):
    """The queue marks a job after a try. Whoever else does so must not end the maintenance for all."""
    wid = workspace(store, "lab")
    tried, untried = job(store, wid, 1.0), job(store, wid, 2.0)
    do(store, job_queue.give_back, claim(store, limit=1))
    do(store, lambda conn: conn.execute(update(jobs).where(jobs.c.id == untried).values(waiting="workers")))
    assert [taken(claim(store, now, probe=True)) for now in (NOW + 1, NOW + 2)] == [[untried], [tried]]


# Containers that fetch their jobs

def test_a_container_that_fetches_gets_one_job_of_its_pool(store):
    wid = workspace(store, "lab")
    cells = [step(store, wid, field, config=CELLS) for field in range(6)]
    others = [step(store, wid, field) for field in range(3)]

    def wanted():
        return do(store, job_queue.wanted, NOW, containers=PLACES)

    assert wanted() == {"cpu": 3, "gpu": 4} and {row(store, jid, "state") for jid in cells + others} == {"queued"}
    assert taken(claim(store, containers={"cpu": 9}, limit=1)) == others[:1]
    assert taken(claim(store, containers={"gpu": 4}, limit=1)) == cells[:1]
    assert wanted() == {"cpu": 2, "gpu": 3}


# Who is refused

def test_the_work_of_one_laboratory_refuses_nothing_to_another(store):
    first, second, third = workspace(store, "a"), workspace(store, "a"), workspace(store, "b")
    nobodys, on_a_pc = workspace(store), workspace(store)
    for wid in (first, second):
        for _ in range(DIRECT_JOBS_WAITING // 2):
            job(store, wid)
    step(store, first)
    with store.read() as conn:
        waiting = {wid: direct_jobs_waiting(conn, wid) for wid in (first, second, third)}
    assert waiting == {first: DIRECT_JOBS_WAITING, second: DIRECT_JOBS_WAITING, third: 0}
    # Where a workspace has no laboratory, all jobs count, as they did.
    with store.read() as conn:
        assert direct_jobs_waiting(conn, nobodys) == direct_jobs_waiting(conn, on_a_pc) == direct_jobs_waiting(conn) == DIRECT_JOBS_WAITING


# Imports

def reading(store, wid, created=1.0, size=1):
    """An import of one file, and the job that reads it."""
    iid = uid()
    do(store, lambda conn: conn.execute(imports.insert().values(
        id=iid, workspace_id=wid, client_import_id=iid, fingerprint="f", created=created, files=[{"path": "a.tif", "place": "a.tif", "bytes": size}], choices={},
        receiving=False, revised=1, listed=0, version=0, progress={"files": 1, "bytes": size, "read": 0}, found={}, seen={})))
    return job(store, wid, created, kind="import", rid=iid)


def test_one_claim_hands_over_one_import_of_a_workspace(store):
    one, two = workspace(store, "lab"), workspace(store, "lab")
    waiting = [reading(store, one, 1.0), reading(store, one, 2.0), reading(store, two, 3.0)]
    handed = claim(store)
    assert taken(handed) == [waiting[0], waiting[2]] and claim(store) == []
    start(store, handed[0])
    assert finish(store, handed[0]) and taken(claim(store)) == [waiting[1]]


def test_a_long_import_keeps_its_container_as_long_as_it_may_take(store):
    jid = reading(store, workspace(store, "lab"), size=20 * 10**9)
    [one] = claim(store)
    assert one.run_seconds == 3502
    start(store, one)
    for later in range(200, 3401, 200):
        assert do(store, job_queue.heartbeat, one.job, one.attempt, NOW + later), later
        assert row(store, jid, "lease_until") > NOW + later + 60
    assert do(store, job_queue.heartbeat, one.job, one.attempt, NOW + 3500) and row(store, jid, "lease_until") == NOW + 3502 + job_queue.SPARE_SECONDS


def test_an_import_that_does_not_reach_the_storage_ends_after_some_tries_and_keeps_what_it_knows(store):
    jid, tried = reading(store, workspace(store, "lab")), []
    while row(store, jid, "state") == "queued":
        [one] = claim(store, probe=bool(tried))
        start(store, one)
        with store.transaction() as conn:
            job_queue.finish(store, conn, one.job, one.attempt, one.stage, result_dir=None, error="storage_unavailable", outcome=None, seconds=1.0, now=NOW, carried={"lost": {"a": "time"}})
        tried.append(row(store, jid, "attempts"))
    assert row(store, jid, "state", "error") == ("failed", "storage_unavailable") and len(tried) == job_queue.RETURNS + 1
    assert row(store, jid, "payload")["carried"] == {"lost": {"a": "time"}}


def test_a_container_that_reads_no_imports_is_no_sign_for_those_that_wait(store):
    """For some minutes of a release: its start says that containers start, and not that one could read them."""
    wid = workspace(store, "lab")
    jid, other = reading(store, wid), job(store, wid, 2.0)
    first, second = claim(store)
    assert do(store, job_queue.put_off, first.job, first.attempt, NOW) and row(store, jid, "state", "waiting", "attempts") == ("queued", "workers", 0)
    do(store, job_queue.start, second.job, second.attempt, second.stage, "an old version", NOW, False)
    assert row(store, jid, "waiting") == "workers" and claim(store) == [] and row(store, other, "state") == "running"
