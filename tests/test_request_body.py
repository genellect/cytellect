"""The body of a request is checked up to its first error (request_body.py), by every endpoint that takes one."""
import inspect
from typing import Annotated, Literal

import pytest
from cytellect_api.config import Settings
from cytellect_api.local import create_local_app
from cytellect_api.request_body import Checked, _FirstError
from fastapi import params
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator
from test_api_worker import HEADERS, authenticated

MANY = 40
WRONG = {f"k{index}": 0 for index in range(MANY)}
SPEC = {"channel_assignment_version": 0, "target": "nuclei"}


def test_every_endpoint_checks_its_body_up_to_the_first_error(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", app_origin="http://127.0.0.1:8765", secure_cookies=False)
    (tmp_path / "web").mkdir()
    (tmp_path / "web/index.html").write_text("<h1>web</h1>", encoding="utf-8")
    # The PC edition has every endpoint of the API, and its own.
    app = create_local_app(settings, tmp_path / "web", 8765)
    bodies = [(route, field) for route in app.routes if isinstance(route, APIRoute)
              for field in route.dependant.body_params if type(field.field_info) is params.Body]
    paths = {route.path for route, _ in bodies}
    assert len(paths) > 30 and {"/v1/account/code", "/v1/account/verify", "/v1/workspaces/{wid}/selection"} <= paths
    unmarked = [f"{sorted(route.methods)} {route.path}" for route, field in bodies
                if not any(isinstance(mark, _FirstError) for mark in getattr(
                    inspect.signature(route.endpoint, eval_str=True).parameters[field.name].annotation, "__metadata__", ()))]
    assert not unmarked, "write the body as Checked[...] (request_body.py)"


@pytest.mark.parametrize(("method", "path", "body"), [
    pytest.param("POST", "/v1/workspaces/{wid}/selection", {"version": 0, "entries": [0] * MANY}, id="list"),
    pytest.param("PUT", "/v1/workspaces/{wid}/analysis-spec",
                 {"version": 0, "spec": {**SPEC, "statistics": {"field_metadata": WRONG}}}, id="dictionary"),
    pytest.param("PUT", "/v1/workspaces/{wid}/analysis-spec",
                 {"version": 0, "spec": {**SPEC, "backgrounds": {key: WRONG for key in WRONG}}}, id="dictionary in a dictionary"),
    pytest.param("POST", "/v1/workspaces", {"title": "x", **WRONG}, id="unknown keys"),
    pytest.param("POST", "/v1/workspaces/{wid}/selection", {"version": 0, "entries": [WRONG] * MANY}, id="unknown keys of an item"),
])
def test_a_body_that_is_wrong_in_many_places_is_refused_at_the_first(tmp_path, method, path, body):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "x"}).json()["id"]
    found, answer = [], app.exception_handlers[RequestValidationError]

    async def counted(request, error):
        found.append(len(error.errors()))
        return await answer(request, error)

    app.exception_handlers[RequestValidationError] = counted
    app.middleware_stack = None  # Made again, with this handler, for the next request.
    refused = client.request(method, path.format(wid=wid), headers=HEADERS, json=body)
    assert (refused.status_code, refused.json()) == (422, {"detail": "invalid_request_parameters"})
    assert found == [1]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Dots(Strict):
    type: Literal["dots"]
    colors: dict[str, int] = Field(default_factory=dict)


class Bars(Strict):
    type: Literal["bars"]
    order: list[int] = Field(default_factory=list, max_length=3)


class Figure(Strict):
    """Fields named as the words of a schema (`type`, `metadata`, `fields`), a union, and a key of an earlier version."""
    metadata: dict[str, Dots] = Field(default_factory=dict)
    fields: list[Annotated[Dots | Bars, Field(discriminator="type")]] = Field(default_factory=list)
    pair: tuple[int, int] | None = None
    size: int = Field(default=1, validation_alias="figure_size")

    @model_validator(mode="before")
    @classmethod
    def earlier(cls, data):
        return {key: value for key, value in data.items() if key != "retired"} if isinstance(data, dict) else data

    @model_validator(mode="after")
    def one_kind(self):
        if len({item.type for item in self.fields}) > 1:
            raise ValueError("figure_kinds_mixed")
        return self


DOTS = {"type": "dots", "colors": {"a": 1, "b": 2}}


@pytest.mark.parametrize("body", [
    {}, {"metadata": {"a": DOTS, "b": DOTS}, "fields": [DOTS, DOTS], "pair": [1, 2], "figure_size": 3}, {"fields": [{"type": "bars", "order": [1, 2, 3]}]},
    {"metadata": {}, "fields": [], "pair": None, "figure_size": 2, "retired": True},
])
def test_what_is_right_is_read_as_before(body):
    read = TypeAdapter(Checked[Figure]).validate_python(body)
    assert type(read) is Figure and read == Figure.model_validate(body)
    assert read.model_fields_set == Figure.model_validate(body).model_fields_set


@pytest.mark.parametrize(("body", "error"), [
    ({"metadata": {"a": DOTS, "b": 0, "c": 0}}, "model_type"), ({"fields": [DOTS, {"type": "dots", "colors": {"a": "x", "b": "y"}}]}, "int_parsing"),
    ({"fields": [{"type": "bars", "order": [1, 2, 3, 4]}]}, "too_long"), ({"fields": [{"type": "lines"}, {"type": "lines"}]}, "union_tag_invalid"),
    ({"fields": [DOTS, {"type": "bars"}]}, "value_error"), ({"pair": ["x", "y"]}, "int_parsing"), ({"size": 1}, "extra_forbidden"),
    ({"a": 1, "b": 1, "c": 1, "d": 1, "e": 1, "f": 1}, "extra_forbidden"), ([], "model_type"), (0, "model_type"), (None, "model_type"),
])
def test_what_is_wrong_is_refused_as_before_with_one_error(body, error):
    with pytest.raises(ValidationError):
        Figure.model_validate(body)
    with pytest.raises(ValidationError) as refused:
        TypeAdapter(Checked[Figure]).validate_python(body)
    assert [found["type"] for found in refused.value.errors()] == [error]


def test_the_description_of_a_body_is_unchanged():
    assert TypeAdapter(Checked[Figure]).json_schema() == TypeAdapter(Figure).json_schema()
