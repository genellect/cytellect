"""The body of a request is checked up to its first error: the answer is one code, whatever else is wrong with it.

`Checked[Model]` is `Model` for the endpoint, its description (packages/contracts) and mypy. Every endpoint with a JSON body
names it (tests/test_request_body.py).
"""
from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Annotated, Any, TypeVar

from pydantic import TypeAdapter
from pydantic_core import PydanticKnownError, SchemaValidator, core_schema

T = TypeVar("T")
_MANY = ("list", "tuple", "set", "frozenset", "dict")


def _known_keys(fields: int, data: Any) -> Any:
    """A record with more keys than it has fields holds an unknown one, which is said once and not for each."""
    if isinstance(data, dict) and len(data) > fields:
        raise PydanticKnownError("extra_forbidden")
    return data


def _to_first_error(node: Any, forbids: bool = False) -> Any:
    """The same schema, in which a list, a dictionary and a record with unknown keys end at their first error."""
    if isinstance(node, (list, tuple)):
        return type(node)(_to_first_error(item, forbids) for item in node)
    if not isinstance(node, dict):
        return node
    kind = node.get("type")  # Of the record of a model's fields: the field of that name.
    if kind == "model":
        forbids = node.get("config", {}).get("extra_fields_behavior") == "forbid"
    copy = {key: _to_first_error(value, forbids) for key, value in node.items()}
    if kind in _MANY:
        copy["fail_fast"] = True
    if kind == "model-fields" and forbids:
        return core_schema.no_info_before_validator_function(partial(_known_keys, len(node["fields"])), copy)
    return copy


class _FirstError:
    def __init__(self, kind: Any):
        self.kind = kind
        self.validator: SchemaValidator | None = None

    def check(self, value: Any, _whole: Any) -> Any:
        if self.validator is None:
            # Without `_use_prebuilt=False` a model is checked by the validator its class was given, which goes on.
            self.validator = SchemaValidator(_to_first_error(TypeAdapter(self.kind).core_schema), _use_prebuilt=False)
        return self.validator.validate_python(value)

    def __get_pydantic_core_schema__(self, source: Any, handler: Any) -> core_schema.CoreSchema:
        return core_schema.no_info_wrap_validator_function(self.check, handler(source))


if TYPE_CHECKING:
    Checked = Annotated[T, "up to its first error"]
else:
    class Checked:
        def __class_getitem__(cls, kind):
            return Annotated[kind, _FirstError(kind)]
