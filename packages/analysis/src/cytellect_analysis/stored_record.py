"""How a record that Cytellect itself wrote is read by a version that is older than the one that wrote it.

A new version may write a fact that this one does not know. It is left out, and the rest is read: one new fact must neither close a
workspace after a return to the version before, nor stop an analysis computer that has not been replaced yet. This holds for what is
saved, or passes between the API and the worker. What comes from outside (a request, an answer of an AI, an uploaded file) is read as
strictly as ever (RegionModel). A new value of a fact that is there already is no new fact, and is refused: write a fact of its own.
"""
from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from types import UnionType
from typing import Annotated, Any, Union, get_args, get_origin

from pydantic import BaseModel


@lru_cache(maxsize=1024)
def _parts(kind: Any) -> tuple[dict[str, Any], tuple[Any, ...], tuple[Any, ...]]:
    """What an annotation can hold: the fields of its models, what its lists hold, and what its mappings do."""
    if get_origin(kind) is Annotated:
        return _parts(get_args(kind)[0])
    if get_origin(kind) in (Union, UnionType):
        every = [_parts(one) for one in get_args(kind)]
        return ({name: field for models, _, _ in every for name, field in models.items()},
                tuple(one for _, own, _ in every for one in own), tuple(one for _, _, own in every for one in own))
    if isinstance(kind, type) and issubclass(kind, BaseModel):
        return {name: field.annotation for name, field in kind.model_fields.items()}, (), ()
    return {}, get_args(kind)[:1] if get_origin(kind) is list else (), get_args(kind)[1:] if get_origin(kind) is dict else ()


def known_facts(kind: Any, value: Any) -> Any:
    """A saved value without the facts that its model does not have, at any depth."""
    models, inner, mapped = _parts(kind)
    if isinstance(value, Mapping):
        if models:
            return {name: known_facts(models[name], own) for name, own in value.items() if name in models}
        return {name: known_facts(mapped[0], own) for name, own in value.items()} if mapped else value
    return [known_facts(inner[0], own) for own in value] if inner and isinstance(value, list) else value
