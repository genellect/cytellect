"""Statistics results as the screen reads them: without their observations (`observations.py`), and those on their own."""
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .observations import SUMMARY, plotted, without_observations
from .storage import read_json

# What a run's mark in a figure names of its observations.
RUN_KEYS = ("condition", "sample", "experimental_unit")


class ObservationRows(BaseModel):
    """Observations of a saved result, in its order."""
    total: int = Field(description="The rows that match, of which `rows` are a part")
    rows: list[dict[str, Any]]


def register_job_result_routes(api, store, owner, job_record):
    Owner = Annotated[str, Depends(owner)]

    def saved(jid, who, *names):
        """The first of these files the job has."""
        job = job_record(jid, who)
        if job["state"] != "succeeded" or not job["result_dir"]:
            raise HTTPException(409, "job_not_ready")
        name = next((name for name in names if store.files.has(job["result_dir"], name)), None)
        return name, read_json(store.files.get(job["result_dir"], name)) if name else {"files": ["analysis.zip"]}

    @api.get("/v1/jobs/{jid}/result")
    def job_result(jid: str, who: Owner, observations: bool = True):
        """The saved result. `observations=false`: without the rows of single regions (`observations` of the answer says
        how many there are; `/observations` returns them)."""
        name, result = saved(jid, who, *(() if observations else (SUMMARY,)), "result.json")
        # Sent as it is: it was written as plain JSON, and FastAPI's own walk over it takes longer than reading it.
        return JSONResponse(result if observations or name != "result.json" else without_observations(result))

    @api.get("/v1/jobs/{jid}/observations", response_model=ObservationRows)
    def job_observations(jid: str, who: Owner, offset: Annotated[int, Query(ge=0)] = 0,
                         limit: Annotated[int, Query(ge=1, le=5000)] = 1000, condition: str | None = None,
                         sample: str | None = None, experimental_unit: str | None = None):
        """The rows a saved figure is drawn from, all or those of one run (`RUN_KEYS`)."""
        asked = {key: value for key, value in zip(RUN_KEYS, (condition, sample, experimental_unit)) if value is not None}
        _, result = saved(jid, who, "result.json")
        rows = [row for row in plotted(result) if all(row.get(key) == value for key, value in asked.items())]
        return JSONResponse({"total": len(rows), "rows": rows[offset:offset + limit]})
