"""
``databurst graph pull``, ``push`` and ``validate``: the business graph's draft as a YAML file.

The file is the draft's document as the server answers it: ``schema_version``, ``revision``, ``nodes`` and
``edges``, every item with its id. A push sends it back as written, so a pull then a push changes nothing.
A key, kind or value this CLI's models do not know (``graph_builder.unknown_constructs``) stops the command and
names its path, on a pull (``response_invalid``) and on a push or validate (``graph_file_invalid``): nothing is
dropped or sent unchecked. Every other problem of the file is the server's ``graph_invalid``, which lists them all.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from databurst_cli.cli.common import call_once, common_options, result_envelope

DOCUMENT_KEYS = ("schema_version", "revision", "nodes", "edges")
_PROJECT_HELP = "the project to act in (default: the active project)"
_DATA_HUB_HELP = "the data hub's id; required when the project has several"


def _loader() -> type:
    """``yaml.SafeLoader`` that keeps dates as text, as the server reads them, and refuses a key given twice."""
    import yaml  # noqa: PLC0415

    class Loader(yaml.SafeLoader):
        pass

    Loader.yaml_implicit_resolvers = {
        first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def mapping(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict[Any, Any]:
        loader.flatten_mapping(node)
        result: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=True)
            if key in result:
                raise yaml.constructor.ConstructorError(
                    None, None, f"the key {key!r} is given twice", key_node.start_mark
                )
            result[key] = loader.construct_object(value_node, deep=True)
        return result

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return Loader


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
        raise _invalid(f"{path} is not valid YAML: {exc}") from None
    if not isinstance(data, dict):
        raise _invalid(f"{path} must hold one mapping with {', '.join(DOCUMENT_KEYS)}")
    return data


def write_file(path: Path, document: dict[str, Any]) -> None:
    import yaml  # noqa: PLC0415

    path.write_text(
        yaml.safe_dump(document, sort_keys=False, allow_unicode=True, default_flow_style=False), encoding="utf-8"
    )


def problems(document: dict[str, Any]) -> list[str]:
    """Every key, kind or value of ``document`` this CLI does not know, by its path; empty when it knows all of it."""
    from databurst_cli.graph_builder import unknown_constructs  # noqa: PLC0415

    return [key for key in document if key not in DOCUMENT_KEYS] + unknown_constructs(document)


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
    document = {key: result.raw[key] for key in DOCUMENT_KEYS}
    found = problems(document)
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
