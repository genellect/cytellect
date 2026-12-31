"""Back to a colour of the nuclei, or to earlier settings, the outlines that were last in use with them are the candidate, with the
corrections by hand. They come from what each run says was in use when it began (`selection_snapshot`)."""
import numpy as np
import pytest
from cytellect_analysis.compartment_engine import derive_compartment_masks
from cytellect_api.db import jobs, revisions, workspace_analysis_runs
from cytellect_api.workspace_runs import advance_workspace_runs
from cytellect_worker import regions
from sqlalchemy import event, update
from test_api_worker import HEADERS
from test_region_cohorts import finish_analysis
from test_workspace_runs import Growing

ADDED = [[9, 2], [12, 2], [12, 6], [9, 6]], [[9, 8], [12, 8], [12, 11], [9, 11]]


class Corrected(Growing):
    def used(self, width, target="nuclei"):
        return next((entry.get("target_revisions") or {}).get(target) for entry in self.ask("GET", "selection")["entries"] if entry["field_id"] == self.fields[width])

    def use(self, width, revision):
        """Another result is chosen, as an undo does."""
        selection = self.ask("GET", "selection")
        next(entry for entry in selection["entries"] if entry["field_id"] == self.fields[width]).update(revision_id=revision, target_revisions={"nuclei": revision})
        self.ask("POST", "selection", selection)

    def correct(self, width, operation="add", polygon=ADDED[0], ids=()):
        before = self.used(width)
        self.ask("POST", "current", {"revision_id": before})
        sent = self.client.post(f"/v1/revisions/{before}/region-edits", params={"adopt": True}, headers=HEADERS, json={
            "field_id": self.fields[width], "region_set_id": "nuclei", "operation": operation, "ids": [*ids], "polygon": polygon})
        assert sent.status_code == 202, sent.text
        self.finish()
        assert self.used(width) != before
        return self.used(width)

    def found(self, *widths, use=False, **conditions):
        """A run on these images: each step's state, result and number of corrections."""
        run = self.start(*widths, **conditions)
        self.finish()
        steps = {step["field_id"]: step for step in self.ask("GET", f"runs/{run}")["steps"]}
        if use:
            self.ask("POST", f"runs/{run}/accept")
        return [(steps[self.fields[width]]["state"], steps[self.fields[width]]["revision_id"], steps[self.fields[width]].get("corrections")) for width in widths]


@pytest.fixture
def growing(tmp_path, monkeypatch):
    return Corrected(tmp_path, monkeypatch)


def test_the_corrections_come_back_with_their_colour_and_undone_ones_do_not(growing):
    growing.add(6)
    growing.found(6, use=True)
    one = growing.correct(6)
    growing.correct(6, polygon=ADDED[1])
    growing.use(6, one)
    growing.name(6, nuclei=1)
    [(_, other, _)] = growing.found(6, use=True)
    assert growing.used(6) == other != one
    growing.name(6)
    detected, made = [*growing.detected], len(growing.app.state.store.rows(jobs))
    assert growing.found(6) == [("reused", one, 1)]
    # It is offered, also after the analysis was opened again, and nothing was detected or measured for it.
    assert growing.used(6) == other and growing.detected == detected and len(growing.app.state.store.rows(jobs)) == made
    for run in (growing.ask("GET", "runs/current"), *growing.ask("GET", "runs/waiting")):
        assert [(step["revision_id"], step["corrections"]) for step in run["steps"]] == [(one, 1)]
    growing.ask("POST", f"runs/{run['id']}/accept")
    assert growing.used(6) == one
    # The other colour has no correction, and says none.
    growing.name(6, nuclei=1)
    assert growing.found(6) == [("reused", other, None)]


def test_the_number_is_that_of_the_outlines_that_were_changed(growing):
    """As the column of 統計 adds up: each region that was deleted, added, drawn again, split or merged."""
    growing.add(4)
    growing.found(4, use=True)
    growing.correct(4)
    growing.correct(4, "replace", [[9, 2], [12, 2], [12, 5], [9, 5]], [2])
    growing.correct(4, polygon=ADDED[1])
    last = growing.correct(4, "delete", [], [1, 2])
    growing.name(4, nuclei=1)
    growing.found(4, use=True)
    growing.name(4)
    assert growing.found(4) == [("reused", last, 5)]


def test_what_is_in_use_says_how_much_of_it_was_changed_by_hand_also_under_another_colour(growing):
    def said():
        return {result["revision_id"]: result["corrections"] for result in growing.ask("GET", "adopted-results")}
    growing.add(6, 7)
    [(_, one, _), (_, other, _)] = growing.found(6, 7, use=True)
    assert said() == {one: 0, other: 0}
    growing.correct(6)
    two = growing.correct(6, "delete", [], [1])
    assert said() == {two: 2, other: 0}
    growing.name(6, nuclei=1)
    growing.found(6)
    assert said() == {two: 2, other: 0}


def test_many_images_with_many_corrections_ask_for_them_together(growing):
    """The other writers of the service wait meanwhile: one question, however many images have corrections and however many, and none
    where the corrected outlines are in use, for nobody reads the number then."""
    def taken(widths, corrections):
        growing.add(*widths)
        growing.found(*widths, use=True)
        for width in widths:
            for left in range(corrections):
                growing.correct(width, polygon=[[13, 1 + left], [14, 1 + left], [14, 2 + left], [13, 2 + left]])
        counted = []
        for colour in (None, 1, 0):  # in use, then the other colour, then back
            for width in widths if colour is not None else ():
                growing.name(width, nuclei=colour)
            run, asked = growing.start(*widths), []
            event.listen(growing.app.state.store.engine, "before_cursor_execute", note := lambda _c, _cursor, statement, *_, asked=asked: asked.append(statement) if statement.startswith("SELECT") else None)
            advance_workspace_runs(growing.app.state.store, growing.settings)
            event.remove(growing.app.state.store.engine, "before_cursor_execute", note)
            growing.finish()
            assert {step.get("corrections") for step in growing.ask("GET", f"runs/{run}")["steps"]} == {corrections if colour == 0 else None}
            growing.ask("POST", f"runs/{run}/accept")
            counted.append(len(asked))
        return counted[0], counted[2]

    # One image more takes the same few more, whether it was corrected often or once.
    (one, _), (two, back_two), (often, back_often), (more, back_more) = taken([3], 1), taken([4, 5], 1), taken([6, 7], 6), taken([8, 9, 10], 6)
    assert often == two and more - often == two - one
    assert back_often == back_two and back_more - back_often <= two - one + 1


def test_an_undo_that_no_run_has_seen_is_seen_before_the_other_colour_is_used(growing):
    growing.add(6)
    growing.found(6, use=True)
    one = growing.correct(6)
    two = growing.correct(6, polygon=ADDED[1])
    growing.name(6, nuclei=1)
    waiting = growing.start(6)
    growing.finish()
    growing.name(6)
    assert growing.used(6) == two
    growing.use(6, one)
    growing.name(6, nuclei=1)
    # What was found before the undo does not take the place of what is in use now: it is found once more.
    assert growing.ask("POST", f"runs/{waiting}/accept")["kept"] and growing.used(6) == one
    growing.found(6, use=True)
    growing.name(6)
    assert growing.found(6) == [("reused", one, 1)]


def test_other_settings_find_the_nuclei_anew_and_the_earlier_ones_bring_the_corrections_back(growing):
    growing.add(6)
    growing.found(6, use=True)
    one = growing.correct(6)
    [(state, other, corrections)] = growing.found(6, use=True, probability=.7)
    assert (state, corrections) == ("succeeded", None) and other != one
    assert growing.found(6, probability=.6)[0][0] == "succeeded"
    assert growing.found(6) == [("reused", one, 1)]


def test_every_image_has_its_own_corrections_also_where_one_was_used_alone(growing):
    growing.add(3, 4, 5)
    growing.found(3, 4, 5, use=True)
    three, five, four = growing.correct(3), growing.correct(5), growing.used(4)
    five = growing.correct(5, polygon=ADDED[1])
    for width in (3, 4, 5):
        growing.name(width, nuclei=1)
    run = growing.start(3, 4, 5)
    growing.finish()
    growing.ask("POST", f"runs/{run}/accept", {"field_ids": [growing.fields[5]]})
    growing.ask("POST", f"runs/{run}/accept")
    for width in (3, 4, 5):
        growing.name(width)
    detected = [*growing.detected]
    # An image that came since has nothing that was in use.
    growing.add(6)
    assert growing.found(3, 4, 5, 6)[:3] == [("reused", three, 1), ("reused", four, None), ("reused", five, 2)] and growing.detected == [*detected, 6]


def test_a_stain_that_is_called_otherwise_since_is_measured_again_in_the_same_outlines(growing):
    growing.add(6)
    growing.found(6, use=True)
    one = growing.correct(6)
    growing.name(6, nuclei=1)
    growing.found(6, use=True)
    growing.name(6, dapi="Hoechst")
    detected = [*growing.detected]
    [(state, again, corrections)] = growing.found(6)
    assert (state, corrections) == ("succeeded", 1) and again != one and growing.detected == detected

    def regions(revision):
        return growing.client.get(f"/v1/revisions/{revision}/region-result", params={"field_id": growing.fields[6]}).json()["masks"]["regions"]
    assert regions(again) == regions(one)


def test_a_result_that_is_not_this_image_s_own_is_passed_over(growing):
    growing.add(5, 6)
    growing.found(5, 6, use=True)
    foreign = growing.correct(5)
    growing.correct(6)
    growing.name(6, nuclei=1)
    growing.found(6, use=True)
    growing.name(6)
    store = growing.app.state.store
    # As if the record named the other image's outlines, and what was in use before them is gone.
    with store.transaction() as conn:
        for run in store.rows(workspace_analysis_runs, workspace_id=growing.wid):
            entries = [{**entry, "revision_id": foreign, "target_revisions": {"nuclei": foreign}} if entry["field_id"] == growing.fields[6] else entry
                       for entry in run["selection_snapshot"]["entries"]]
            conn.execute(update(workspace_analysis_runs).where(workspace_analysis_runs.c.id == run["id"]).values(
                selection_snapshot={**run["selection_snapshot"], "entries": entries}, updated=run["updated"] + 1))
    [(state, found, corrections)] = growing.found(6)
    assert (state, corrections) == ("succeeded", None) and found != foreign


def test_nucleoli_of_these_nuclei_come_back_without_being_looked_for(growing, monkeypatch):
    looked = []

    def compartments(**given):
        looked.append(1)
        nuclei = given["nuclei"]
        nucleoli, names = np.zeros_like(nuclei), [int(name) for name in np.unique(nuclei)[1:]]
        for name in names:  # a point in each
            nucleoli[tuple(np.argwhere(nuclei == name)[0])] = name
        return derive_compartment_masks(nuclei, nucleoli, dict.fromkeys(names, "candidate"))

    monkeypatch.setattr("cytellect_worker.regions.detect_compartments", compartments)
    growing.add(6)
    growing.found(6, use=True)
    one = growing.correct(6)

    def nucleoli(name):
        version = growing.save_conditions(target="nucleoli")
        run = growing.ask("POST", "runs", {"request_id": name, "spec_version": version, "target": "nucleoli", "field_ids": [growing.fields[6]]}, status=202)["id"]
        growing.finish()
        assert not (failed := [step["error"] for step in growing.ask("GET", f"runs/{run}")["steps"] if step["error"]]), failed
        growing.ask("POST", f"runs/{run}/accept")
        return [(step["target"], step["state"], step["revision_id"]) for step in growing.ask("GET", f"runs/{run}")["steps"]]

    [_, (_, _, small)] = nucleoli("first")
    growing.name(6, nuclei=1)
    nucleoli("other")
    growing.name(6)
    asked, detected = len(looked), [*growing.detected]
    assert nucleoli("back") == [("nuclei", "reused", one), ("nucleoli", "reused", small)] and len(looked) == asked and growing.detected == detected
    assert (growing.used(6), growing.used(6, "nucleoli")) == (one, small)


def test_a_result_that_was_deleted_since_is_found_anew(growing):
    growing.add(6)
    growing.found(6, use=True)
    one = growing.correct(6)
    growing.name(6, nuclei=1)
    growing.found(6, use=True)
    growing.name(6)
    with growing.app.state.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == one).values(state="failed"))
    [(_, found, corrections)] = growing.found(6)
    assert found != one and corrections is None


@pytest.mark.parametrize("end", ["failed", "cancelled", "running"])
def test_what_a_run_found_does_not_stand_over_a_correction_used_since_however_the_run_goes(growing, monkeypatch, end):
    growing.add(4, 5, 6)
    growing.found(4, 5, 6, use=True)
    before = growing.used(4)
    corrected = growing.correct(4)
    growing.use(4, before)
    detect = regions.detect_nuclei

    def once(image, *args, **kwargs):
        if end == "failed" and int(image[0, 0]) == 6:
            raise ValueError("nuclear_detection_failed")
        return detect(image, *args, **kwargs)

    monkeypatch.setattr(regions, "detect_nuclei", once)
    run = growing.start(4, 5, 6, probability=.7)
    if end == "failed":
        growing.finish()
    else:
        for _ in range(2):  # Two images are found, and the third is still to come.
            advance_workspace_runs(growing.app.state.store, growing.settings)
            finish_analysis(growing.app, growing.settings)
            advance_workspace_runs(growing.app.state.store, growing.settings)
        if end == "cancelled":
            growing.ask("POST", f"runs/{run}/cancel")
    names = {fid: width for width, fid in growing.fields.items()}

    def shown():
        view = growing.ask("GET", "runs/current")
        assert (view["id"], view["state"]) == (run, end)
        return {names[step["field_id"]]: step["state"] in ("succeeded", "reused") for step in view["steps"]}

    assert shown() == {4: True, 5: True, 6: False}
    # In another tab, the correction is made anew. The others say what was found of them, and that the last one was not.
    growing.use(4, corrected)
    assert shown() == {5: True, 6: False}
