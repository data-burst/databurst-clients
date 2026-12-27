"""
The business graph as a YAML file: ``databurst graph pull``, and what ``graph-proposal save`` reads of one.

``pull`` writes the live graph, or a proposal on it, as the server answers it, with the ``token`` that says what was
pulled; ``graph-proposal save`` sends it back. An item this client does not know is written and sent as it is: the
server compares the file with what it answered, and says every problem of what changed.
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

#: The keys a pull writes around the graph.
_PULLED_KEYS = ("version", "proposal", "warehouse", "token")
_GRAPH_KEYS = ("schema_version", "nodes", "edges")
_PROJECT_HELP = "the project to act in (default: the active project)"
_WAREHOUSE_HELP = "the warehouse's id; required when the project has several"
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
        raise _invalid(f"{path} must hold one mapping, as `graph pull` writes it")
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

    return DataburstError(message, code="graph_file_invalid", details={"problems": found} if found else None)


def pulled_file(path: str) -> tuple[str, dict[str, Any]]:
    """The warehouse and the ``{"token", "document"}`` of a file ``graph pull`` wrote, changed or not."""
    data = read_file(path)
    if "token" not in data:
        raise _invalid(
            f"{path} has no token, so it cannot be told from what it was changed: write it with `graph pull`, make "
            "the change there and save that file. Nothing was sent."
        )
    known = (*_PULLED_KEYS, *_GRAPH_KEYS)
    found = [f"{key}: missing" for key in known if key not in data]
    found += [f"{key}: unknown key" for key in data if key not in known]
    found += _not_json(data, "")
    if found:
        raise _invalid(f"{path} is not a file `graph pull` wrote: {'; '.join(found)}. Nothing was sent.", found)
    return data["warehouse"], {"token": data["token"], "document": {key: data[key] for key in _GRAPH_KEYS}}


def _query(warehouse: str | None) -> dict[str, Any]:
    return {"warehouse": warehouse} if warehouse is not None else {}


PULL_HELP = """Write the live business graph, or a proposal on it, to a YAML file.

\b
The file holds the graph's nodes and edges, every item with its id, the
version it is of, and the token that says what was pulled. Change the items
and save the file with `graph-proposal save`; leave the token as it is.

\b
With --proposal the file also holds that proposal's changes, and only such a
file can be saved as that proposal again. An existing file is kept unless
--replace is given.

\b
Examples:
  databurst graph pull --file graph.yaml
  databurst graph pull --file graph.yaml --proposal <proposal_id> --replace"""


@click.command("pull", help=PULL_HELP, short_help="Write the live business graph, or a proposal, to a YAML file")
@click.option("--file", "path", required=True, metavar="PATH", help="the YAML file to write")
@click.option("--proposal", default=None, metavar="ID", help="lay this proposal on the live graph")
@click.option("--replace", is_flag=True, default=False, help="overwrite the file when it exists")
@click.option("--warehouse", "warehouse", default=None, help=_WAREHOUSE_HELP)
@click.option("--project", default=None, help=_PROJECT_HELP)
@common_options
@click.pass_context
def pull(
    ctx: click.Context,
    path: str,
    proposal: str | None,
    replace: bool,
    warehouse: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.output import emit  # noqa: PLC0415
    from databurst_cli.errors import DataburstUsageError  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_PULL  # noqa: PLC0415

    target = Path(path)
    if target.exists() and not replace:
        raise DataburstUsageError(f"{path} exists; pass --replace to overwrite it")
    query = _query(warehouse) | ({"proposal": proposal} if proposal is not None else {})
    console, result = call_once(ctx, values, GRAPH_PULL, CallValues(query=query, project_flag=project))
    raw = result.raw
    document = raw["document"]
    # The token is last: it is long, and nobody edits it.
    file = {
        "version": raw["version"],
        "proposal": raw["proposal"],
        "warehouse": raw["warehouse"],
        **{key: document[key] for key in _GRAPH_KEYS},
        "token": raw["token"],
    }
    try:
        write_file(target, file)
    except OSError as exc:
        raise DataburstUsageError(f"{path}: {exc.strerror}") from None
    envelope = result_envelope(result)
    envelope["result"] = {
        "file": str(target),
        "version": raw["version"],
        "proposal": raw["proposal"],
        "warehouse": raw["warehouse"],
        "nodes": len(document["nodes"]),
        "edges": len(document["edges"]),
        "hidden_parts": raw["hidden_parts"],
    }
    emit(console, envelope, ())
