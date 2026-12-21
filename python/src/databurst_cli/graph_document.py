"""
The check of a business graph document against the generated classes, every problem at once.

A generated class drops a key it does not declare, keeps a listed value it does not know as an open enum, and
coerces ``"3"``, ``3.0`` or ``true`` to ``3``. So a document read from a file or a server is checked as JSON
first: writing back what a class dropped or changed would remove or alter what the server stored.
"""

from __future__ import annotations

import types
import typing
from datetime import date, datetime
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel

from databurst_cli.model_base import OpenStrEnum
from databurst_cli.models.graph import GraphDocument
from databurst_cli.models.shared import GraphStatement

#: The fields the server keeps on every node and statement. A write's values for them are ignored or stored as
#: plain text the server set (``author``, ``proposed_by``, ``private_to``, ``learning_id``, ``check_ids``,
#: ``study_run_id``), so a value or key this client does not know there is written back as it was read, or ignored:
#: only types are checked.
SERVER_KEPT = frozenset(
    {
        "author",
        "check_ids",
        "evidence_tables",
        "learning_id",
        "origin",
        "private_to",
        "proposed_by",
        "state",
        "study_run_id",
    }
)

_ITEM_MODELS = frozenset(
    {*get_args(get_args(get_args(GraphDocument.model_fields["nodes"].annotation)[0])[0]), GraphStatement}
)


def document_problems(document: Any, model: type[BaseModel]) -> list[str]:  # noqa: ANN401 — any JSON value
    """
    Every problem of ``document`` against ``model``, each as ``<path>: <reason>``.

    ``model`` is ``GraphDocument`` for a document as a file or the draft read holds it (``schema_version``,
    ``revision``, ``nodes``, ``edges``), ``GraphDraftPush`` for a write. A path names list items by their ``id``
    (``nodes[person].binding.mappings[map_users].match[rule_email].normalize``), else by their index. The reasons:
    ``unknown key``, ``unknown kind '<kind>'``, ``unknown value <value>``, ``missing``, ``null where a value is
    required``, ``takes no value`` and ``expected <type>, got <type>``. A value of the document is never echoed
    but a listed one (a kind, an enum value, a literal).
    """
    return _problems(document, model, "", lenient=False)


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _label(element: Any, index: int) -> str:  # noqa: ANN401
    return element["id"] if isinstance(element, dict) and isinstance(element.get("id"), str) else str(index)


def _json_type(value: Any) -> str:  # noqa: ANN401
    names = {bool: "boolean", int: "integer", float: "number", str: "string", list: "array", dict: "object"}
    return names.get(type(value), "date" if isinstance(value, date) else type(value).__name__)


def _expected(annotation: Any) -> str:  # noqa: ANN401
    origin = get_origin(annotation)
    if origin is Literal:
        return " or ".join(repr(arg) for arg in get_args(annotation))
    if origin is list:
        return "array"
    if origin in (dict, typing.Annotated) or (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
        return "object"
    names = {bool: "boolean", int: "integer", float: "number", date: "date", datetime: "datetime"}
    if annotation in names:
        return names[annotation]
    return "string" if isinstance(annotation, type) and issubclass(annotation, str) else str(annotation)


def _nullable(annotation: Any) -> bool:  # noqa: ANN401
    if annotation is type(None) or annotation is Any:
        return True
    origin = get_origin(annotation)
    if origin is typing.Annotated:
        return _nullable(get_args(annotation)[0])
    return origin in (Union, types.UnionType) and type(None) in get_args(annotation)


def _literal_holds(value: Any, options: tuple[Any, ...]) -> bool:  # noqa: ANN401
    # ``True == 1`` and ``1.0 == 1``: a literal matches only a value of its own type.
    return any(type(value) is type(option) and value == option for option in options)


def _problems(value: Any, annotation: Any, path: str, *, lenient: bool) -> list[str]:  # noqa: ANN401, PLR0911
    where = path or "(document)"
    if annotation is Any:
        return []
    if value is None:
        return [] if _nullable(annotation) else [f"{where}: null where a value is required"]
    if annotation is type(None):
        return [f"{where}: takes no value"]
    origin = get_origin(annotation)
    if origin is typing.Annotated:
        inner, *metadata = get_args(annotation)
        discriminator = next((m.discriminator for m in metadata if getattr(m, "discriminator", None)), None)
        if discriminator is None:
            return _problems(value, inner, path, lenient=lenient)
        return _variant(value, get_args(inner), discriminator, path, lenient=lenient)
    if origin in (Union, types.UnionType):
        return _union(value, [arg for arg in get_args(annotation) if arg is not type(None)], path, lenient=lenient)
    if origin is list:
        if not isinstance(value, list):
            return [f"{where}: expected array, got {_json_type(value)}"]
        (item,) = get_args(annotation)
        return [
            problem
            for index, element in enumerate(value)
            for problem in _problems(element, item, f"{path}[{_label(element, index)}]", lenient=lenient)
        ]
    if origin is dict:
        if not isinstance(value, dict):
            return [f"{where}: expected object, got {_json_type(value)}"]
        _, item = get_args(annotation)
        return [
            p for key, element in value.items() for p in _problems(element, item, _join(path, key), lenient=lenient)
        ]
    if origin is Literal:
        return [] if _literal_holds(value, get_args(annotation)) else [f"{where}: unknown value {value!r}"]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _model(value, annotation, path, lenient=lenient)
    return _scalar(value, annotation, where, lenient=lenient)


def _scalar(value: Any, annotation: Any, where: str, *, lenient: bool) -> list[str]:  # noqa: ANN401, PLR0911
    wrong = [f"{where}: expected {_expected(annotation)}, got {_json_type(value)}"]
    if isinstance(annotation, type) and issubclass(annotation, OpenStrEnum):
        if not isinstance(value, str):
            return wrong
        return [] if lenient or value in {m.value for m in annotation} else [f"{where}: unknown value {value!r}"]
    if annotation is bool or annotation is str:
        return [] if type(value) is annotation else wrong
    if annotation is int:
        return [] if type(value) is int else wrong
    if annotation is float:
        return [] if type(value) in (int, float) else wrong
    if annotation in (date, datetime):
        return [] if _is_time(value, annotation) else wrong
    return [f"{where}: a type this client cannot check ({annotation})"]


def _is_time(value: Any, annotation: type) -> bool:  # noqa: ANN401
    if annotation is date and isinstance(value, date) and not isinstance(value, datetime):
        return True
    if annotation is datetime and isinstance(value, datetime):
        return True
    if not isinstance(value, str):
        return False
    try:
        annotation.fromisoformat(value)
    except ValueError:
        return False
    return True


def _union(value: Any, members: list[Any], path: str, *, lenient: bool) -> list[str]:  # noqa: ANN401
    results = [_problems(value, member, path, lenient=lenient) for member in members]
    if any(not result for result in results):
        return []
    for member, result in zip(members, results, strict=True):
        if _expected(member) == _json_type(value) or (_expected(member) == "number" and type(value) is int):
            return result
    expected = " or ".join(dict.fromkeys(_expected(member) for member in members))
    return [f"{path or '(document)'}: expected {expected}, got {_json_type(value)}"]


def _model(value: Any, model: type[BaseModel], path: str, *, lenient: bool) -> list[str]:  # noqa: ANN401
    if not isinstance(value, dict):
        return [f"{path or '(document)'}: expected object, got {_json_type(value)}"]
    fields = {field.alias or name: field for name, field in model.model_fields.items()}
    found = [] if lenient else [f"{_join(path, key)}: unknown key" for key in value if key not in fields]
    for key, field in fields.items():
        if key not in value:
            if field.is_required():
                found.append(f"{_join(path, key)}: missing")
            continue
        kept = model in _ITEM_MODELS and key in SERVER_KEPT
        found += _problems(value[key], field.annotation, _join(path, key), lenient=lenient or kept)
    return found


def _variant(value: Any, members: tuple[Any, ...], discriminator: str, path: str, *, lenient: bool) -> list[str]:  # noqa: ANN401
    if not isinstance(value, dict):
        return [f"{path}: expected object, got {_json_type(value)}"]
    if discriminator not in value:
        return [f"{_join(path, discriminator)}: missing"]
    tag = value[discriminator]
    for member in members:
        if _literal_holds(tag, get_args(member.model_fields[discriminator].annotation)):
            return _model(value, member, path, lenient=lenient)
    return [f"{_join(path, discriminator)}: unknown kind {tag!r}"]
