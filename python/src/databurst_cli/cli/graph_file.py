"""
``databurst graph pull``, ``push`` and ``validate``: the business graph's draft as a YAML file.

The file is the draft's document as the server answers it: ``schema_version``, ``revision``, ``nodes`` and
``edges``, every item with its id. A push sends it back as written, so a pull then a push changes nothing.
A key, kind or value this CLI's models do not know (``graph_builder.unknown_constructs``) stops the command and
names its path, on a pull (``response_invalid``) and on a push or validate (``graph_file_invalid``): nothing is
dropped or sent unchecked. Every other problem of the file is the server's ``graph_invalid``, which lists them all.
"""

from __future__ import annotations

import math
import os
import stat
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from databurst_cli.cli.common import call_once, common_options, result_envelope

if TYPE_CHECKING:
    from collections.abc import Iterator

DOCUMENT_KEYS = ("schema_version", "revision", "nodes", "edges")
_PROJECT_HELP = "the project to act in (default: the active project)"
_DATA_HUB_HELP = "the data hub's id; required when the project has several"
#: The only plain values read as something other than text: YAML 1.2's JSON schema. YAML 1.1 would also read
#: ``0042`` as 34, ``10:30`` as 630, ``1_000`` as 1000 and ``yes`` as true, with no error.
_RESOLVED = (
    ("tag:yaml.org,2002:bool", r"^(?:true|false)$", list("tf")),
    ("tag:yaml.org,2002:null", r"^(?:null|~|)$", ["n", "~", ""]),
    ("tag:yaml.org,2002:int", r"^-?(?:0|[1-9][0-9]*)$", list("-0123456789")),
    ("tag:yaml.org,2002:float", r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?$", list("-0123456789")),
)
#: Line breaks a plain or single-quoted scalar folds into a space; a double-quoted one escapes them.
_FOLDED = "\r\x85\u2028\u2029"


def _loader() -> type:
    """A safe loader with only the JSON schema's values, no anchors, aliases or merge keys, and no key given twice."""
    import re  # noqa: PLC0415

    import yaml  # noqa: PLC0415

    def refuse(message: str, mark: Any) -> yaml.YAMLError:  # noqa: ANN401
        return yaml.constructor.ConstructorError(None, None, message, mark)

    class Loader(yaml.SafeLoader):
        yaml_implicit_resolvers: dict[str, list[Any]] = {}  # noqa: RUF012 — PyYAML's own class attribute

        def compose_node(self, parent: Any, index: Any) -> Any:  # noqa: ANN401
            event = self.peek_event()
            if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None:
                raise refuse("a graph file uses no anchors or aliases (& and *)", event.start_mark)
            return super().compose_node(parent, index)

    for tag, regexp, first in _RESOLVED:
        Loader.add_implicit_resolver(tag, re.compile(regexp), first)

    def mapping(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict[Any, Any]:
        result: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            if not isinstance(key_node, yaml.ScalarNode) or (key_node.style is None and key_node.value == "<<"):
                raise refuse("a key is one name: no merge key (<<) or complex key (?)", key_node.start_mark)
            key = loader.construct_object(key_node, deep=True)
            if key in result:
                raise refuse(f"the key {key!r} is given twice", key_node.start_mark)
            result[key] = loader.construct_object(value_node, deep=True)
        return result

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return Loader


def _dumper() -> type:
    """A safe dumper that quotes text either YAML 1.1 or the loader would read as a value, and escapes line breaks."""
    import re  # noqa: PLC0415

    import yaml  # noqa: PLC0415

    class Dumper(yaml.SafeDumper):
        pass

    for tag, regexp, first in _RESOLVED:
        Dumper.add_implicit_resolver(tag, re.compile(regexp), first)

    def text(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
        style = '"' if any(char in value for char in _FOLDED) else None
        return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)

    Dumper.add_representer(str, text)
    return Dumper


def read_file(path: str) -> dict[str, Any]:
    """The document in the YAML file at ``path``; a file that is not one YAML mapping is ``graph_file_invalid``."""
    import yaml  # noqa: PLC0415

    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise _invalid(f"{path}: {exc.strerror}") from None
    try:
        data = yaml.load(text, Loader=_loader())  # noqa: S506 — a SafeLoader subclass
    except yaml.YAMLError as exc:
        raise _invalid(f"{path} is not a graph file's YAML: {exc}") from None
    if not isinstance(data, dict):
        raise _invalid(f"{path} must hold one mapping with {', '.join(DOCUMENT_KEYS)}")
    return data


def write_file(path: Path, document: dict[str, Any]) -> None:
    """Write ``document`` beside ``path``, then move it over ``path``: a failed write leaves ``path`` as it was."""
    import yaml  # noqa: PLC0415

    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            yaml.dump(document, stream, Dumper=_dumper(), sort_keys=False, allow_unicode=True, default_flow_style=False)
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))  # noqa: PTH101 — the temporary file's path is text
        os.replace(temporary, path)  # noqa: PTH105
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def problems(document: dict[str, Any]) -> list[str]:
    """Every key, kind or value of ``document`` this CLI does not know, by its path; empty when it knows all of it."""
    from databurst_cli.graph_builder import unknown_constructs  # noqa: PLC0415

    not_json = list(_not_json(document, ""))
    if not_json:
        return not_json
    return [key for key in document if key not in DOCUMENT_KEYS] + unknown_constructs(document)


def _not_json(value: Any, path: str) -> Iterator[str]:  # noqa: ANN401
    """The paths of the values JSON cannot carry (a set, bytes, a date, NaN) and of keys that are not text."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                yield f"{path or '(the file)'}: the key {key!r} is not text"
                continue
            yield from _not_json(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            label = item["id"] if isinstance(item, dict) and isinstance(item.get("id"), str) else index
            yield from _not_json(item, f"{path}[{label}]")
    elif isinstance(value, float) and not math.isfinite(value):
        yield f"{path}: {value!r} is not a JSON number"
    elif value is not None and not isinstance(value, str | int | float):
        yield f"{path}: a {type(value).__name__} is not a JSON value"


def _invalid(message: str, found: list[str] | None = None) -> Exception:
    from databurst_cli.errors import DataburstError  # noqa: PLC0415

    return DataburstError(message, code="graph_file_invalid", details={"constructs": found} if found else None)


def checked_file(path: str) -> dict[str, Any]:
    document = read_file(path)
    found = problems(document)
    if found:
        raise _invalid(f"{path} holds what this CLI does not know: {', '.join(found)}. Nothing was sent.", found)
    return document


def _query(data_hub: str | None) -> dict[str, Any]:
    return {"data_hub": data_hub} if data_hub is not None else {}


PULL_HELP = """Write the project's draft business graph to a YAML file.

\b
The file holds schema_version, revision, nodes and edges, every item with
its id. Edit it, check it with `graph validate`, then store it with
`graph push`. With no draft yet, the file is the starter. An existing
file is kept unless --replace is given.

\b
Example:
  databurst graph pull --file graph.yaml"""


@click.command("pull", help=PULL_HELP, short_help="Write the draft business graph to a YAML file")
@click.option("--file", "path", required=True, metavar="PATH", help="the YAML file to write")
@click.option("--replace", is_flag=True, default=False, help="overwrite the file when it exists")
@click.option("--data-hub", "data_hub", default=None, help=_DATA_HUB_HELP)
@click.option("--project", default=None, help=_PROJECT_HELP)
@common_options
@click.pass_context
def pull(
    ctx: click.Context,
    path: str,
    replace: bool,
    data_hub: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.output import emit  # noqa: PLC0415
    from databurst_cli.errors import DataburstResponseInvalid, DataburstUsageError  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_PULL  # noqa: PLC0415

    target = Path(path)
    if target.exists() and not replace:
        raise DataburstUsageError(f"{path} exists; pass --replace to overwrite it")
    console, result = call_once(ctx, values, GRAPH_PULL, CallValues(query=_query(data_hub), project_flag=project))
    from databurst_cli.models.graph import GraphDraftRead  # noqa: PLC0415

    read_keys = {field.alias or name for name, field in GraphDraftRead.model_fields.items()}
    document = {key: result.raw[key] for key in DOCUMENT_KEYS}
    found = [key for key in result.raw if key not in read_keys] + problems(document)
    if found:
        raise DataburstResponseInvalid(
            f"The draft holds constructs this CLI does not know: {', '.join(found)}. Nothing was written; "
            "upgrade databurst-cli before pulling this graph.",
            details={"operation": GRAPH_PULL.operation_id, "constructs": found},
        )
    try:
        write_file(target, document)
    except OSError as exc:
        raise DataburstUsageError(f"{path}: {exc.strerror}") from None
    envelope = result_envelope(result)
    envelope["result"] = {
        "file": str(target),
        "revision": document["revision"],
        "starter": result.raw["starter"],
        "nodes": len(document["nodes"]),
        "edges": len(document["edges"]),
    }
    emit(console, envelope, ())


VALIDATE_HELP = """Check a graph file as a push would, storing nothing.

\b
The CLI first checks every field and value against its own models; the
server then answers every problem at once (graph_invalid lists them).

\b
Example:
  databurst graph validate --file graph.yaml"""


@click.command("validate", help=VALIDATE_HELP, short_help="Check a graph file, storing nothing")
@click.option("--file", "path", required=True, metavar="PATH", help="the YAML file to read")
@click.option("--data-hub", "data_hub", default=None, help=_DATA_HUB_HELP)
@click.option("--project", default=None, help=_PROJECT_HELP)
@common_options
@click.pass_context
def validate(
    ctx: click.Context,
    path: str,
    data_hub: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.output import emit  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_VALIDATE  # noqa: PLC0415

    document = checked_file(path)
    call = CallValues(query=_query(data_hub), body=document, has_body=True, project_flag=project)
    console, result = call_once(ctx, values, GRAPH_VALIDATE, call)
    emit(console, result_envelope(result), ())


PUSH_HELP = """Store a graph file as the project's draft, at the revision it was pulled at.

\b
Ids are kept, so a pull then a push changes nothing. When someone wrote
the draft since, the server refuses with draft_changed: pull again and
redo the edit. --force overwrites the draft whatever its revision; it is
never implied. The answer's revision is the one to preview and publish.

\b
Examples:
  databurst graph push --file graph.yaml
  databurst graph push --file graph.yaml --force"""


@click.command("push", help=PUSH_HELP, short_help="Store a graph file as the draft")
@click.option("--file", "path", required=True, metavar="PATH", help="the YAML file to read")
@click.option("--force", is_flag=True, default=False, help="overwrite the draft whatever its revision")
@click.option("--data-hub", "data_hub", default=None, help=_DATA_HUB_HELP)
@click.option("--project", default=None, help=_PROJECT_HELP)
@common_options
@click.pass_context
def push(
    ctx: click.Context,
    path: str,
    force: bool,
    data_hub: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.output import emit  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_PUSH  # noqa: PLC0415

    body = checked_file(path)
    if force:
        body = {**body, "force": True}
    call = CallValues(query=_query(data_hub), body=body, has_body=True, project_flag=project)
    console, result = call_once(ctx, values, GRAPH_PUSH, call, writes=True)
    emit(console, result_envelope(result), ())
