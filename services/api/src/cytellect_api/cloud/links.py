"""How a browser saves a ZIP of the Web service. It may hold the originals of an experiment, so it comes from the storage itself: neither
the memory of the API nor the way out of its region carries it (docs/drafts/cloud-migration/units-worker.md, K5-2)."""

from typing import Annotated

from fastapi import Depends, HTTPException

from ..views import FileLink
from .outputs import is_zip


def register_link_routes(api, store, owner, job_artifact):
    Owner = Annotated[str, Depends(owner)]

    @api.get("/v1/jobs/{jid}/files/{name}/link", response_model=FileLink)
    def job_file_link(jid: str, name: str, who: Owner):
        """Checked as `job_file` checks it. Every other file comes through that."""
        if not is_zip(name):
            raise HTTPException(404, "artifact_not_found")
        job, _ = job_artifact(jid, name, who)
        return store.files.link(job["result_dir"], name)
