"""
``databurst graph study`` and ``graph study-end``: a person's own study of their data, opened and ended here.

The work is done by the person's agent: the one in their web chat, or a coding agent on this command line, which gets
how to study (``skill``) with the worklist when the output is JSON. A study is the person's, so an agent never ends one
on its own: ``study-end`` first says what would be lost.
"""

from __future__ import annotations

import shlex
import sys
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

import click

from databurst_cli.cli.common import call_once, common_options, result_envelope
from databurst_cli.settings import CLI_COMMAND

if TYPE_CHECKING:
    from databurst_cli.cli.console import Console
    from databurst_cli.invoke import Result

STUDY_HELP = """Open your study of your data, or start one.

\b
A study works out what your tables mean and how your sources fit together,
part by part, and ends in proposals to the business graph. You do it with an
agent: in your web chat, or with a coding agent on this command line. You
have one open study for each warehouse, so this is safe to repeat; --source
and --table add to it. Nothing in the graph changes.

\b
As JSON (--output json, or captured output) the answer holds the parts, what
is left to settle, and `skill`: how to study, for the agent that does it. It
never asks anything.

\b
Examples:
  databurst graph study
  databurst graph study --source <source_id>
  databurst graph study --output json"""

_PART_COLUMNS = ("id", "name", "state", "table_count", "to_settle")
_STATES = {"to_do": "to do", "saved": "saved", "nothing_to_add": "nothing to add", "later": "put off"}


def _study_lines(study: dict[str, Any]) -> list[str]:
    parts, counts = study["parts"], study["counts"]
    done = counts["saved"] + counts["nothing_to_add"]
    lines = [f"Study {study['study']} is open: {done} of {len(parts)} parts done."]
    for part in parts:
        left = f": {', '.join(part['to_settle'])}" if part["to_settle"] else ""
        lines.append(f"  {part['id']}  {part['name']}  {_STATES.get(part['state'], part['state'])}{left}")
        lines += [f"    {p['id']} ({p['state']}): {p.get('holds', p['title'])}" for p in part["proposals"]]
    if found := study.get("found"):
        lines += ["What the tests show so far:", *(f"  {sentence}" for sentence in found)]
    lines.append(f"Continue in your chat: {study['link']}")
    lines.append(f"Or ask your coding agent to continue the study; it runs `{CLI_COMMAND} graph study --output json`.")
    return lines


@click.command("study", help=STUDY_HELP, short_help="Open your study of your data, or start one")
@click.option("--source", "sources", multiple=True, metavar="ID", help="a source to study; repeat for more")
@click.option("--table", "tables", multiple=True, metavar="NAME", help="a landed table to study; repeat for more")
@click.option(
    "--warehouse", "warehouse", default=None, help="the warehouse's id; required when the project has several"
)
@click.option("--project", default=None, help="the project to act in (default: the active project)")
@common_options
@click.pass_context
def study(
    ctx: click.Context,
    sources: tuple[str, ...],
    tables: tuple[str, ...],
    warehouse: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.console import output_format  # noqa: PLC0415
    from databurst_cli.cli.output import emit  # noqa: PLC0415
    from databurst_cli.errors import DataburstError  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_STUDY_START  # noqa: PLC0415

    is_for_agent = output_format(values.get("output"), sys.stdout) == "json"
    body: dict[str, Any] = {"sources": list(sources), "tables": list(tables)}
    if is_for_agent:
        body["with_skill"] = True
    query = {} if warehouse is None else {"warehouse": warehouse}
    call = CallValues(query=query, body=body, has_body=True, project_flag=project)
    try:
        console, result = call_once(ctx, values, GRAPH_STUDY_START, call, writes=True)
    except DataburstError as exc:
        if exc.code == "request_invalid" and "with_skill" in str(exc.details):
            raise DataburstError(
                "This server does not answer how to study yet; upgrade the server", code="server_too_old"
            ) from None
        raise
    where = {"hub": result.raw["warehouse"], "project": result.project}
    server = ctx.obj["context"]["server"]
    envelope = result_envelope(result)
    envelope["result"] = {**result.raw, "link": f"{server}/business-graph?{urlencode(where)}"}
    if console.output == "table":
        console.stdout.write("\n".join(_study_lines(envelope["result"])) + "\n")
        return
    emit(console, envelope, _PART_COLUMNS, "/parts")


END_HELP = """End your study.

\b
Without --yes nothing ends: the answer says what would be lost, and a
terminal then asks. The study is kept with its unsent proposals until
`kept_until`, and `databurst graph study` before then opens it as it was.
What you sent stays with the publishers.

\b
Examples:
  databurst graph study-end <project_id> <study_id>
  databurst graph study-end <project_id> <study_id> --yes"""


def _would_lose(told: dict[str, Any]) -> str:
    unsettled = told["unsettled_parts"]
    lines = [f"Study {told['study']}: {unsettled} {'part is' if unsettled == 1 else 'parts are'} not settled."]
    if told["unsent_proposals"]:
        lines.append("Proposals that were not sent:")
        lines += [f"  {each['id']}  {each['title']}" for each in told["unsent_proposals"]]
    return "\n".join(lines) + "\n"


@click.command("study-end", help=END_HELP, short_help="End your study")
@click.argument("project_id", metavar="PROJECT_ID")
@click.argument("study_id", metavar="STUDY_ID")
@click.option("--yes", is_flag=True, default=False, help="confirm: end it, once the person agreed")
@common_options
@click.pass_context
def study_end(
    ctx: click.Context,
    project_id: str,
    study_id: str,
    yes: bool,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.output import emit  # noqa: PLC0415
    from databurst_cli.errors import DataburstCancelled, DataburstUsageError  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_STUDY_END  # noqa: PLC0415

    def end(*, confirm: bool) -> tuple[Console, Result]:
        call = CallValues(
            path={"study_id": study_id}, body={"confirm": confirm}, has_body=True, project_explicit=project_id
        )
        return call_once(ctx, values, GRAPH_STUDY_END, call, writes=confirm)

    console, result = end(confirm=yes)
    if yes or result.raw["state"] != "open":
        emit(console, result_envelope(result), ())
        return
    if not (sys.stdin.isatty() and console.stdout.isatty()):
        ending = shlex.join([CLI_COMMAND, "graph", "study-end", project_id, study_id, "--yes"])
        envelope = result_envelope(result)
        said = f"Tell the user what would be lost, and run `{ending}` only when they say so."
        envelope["result"] = {**result.raw, "next": said}
        emit(console, envelope, ())
        raise DataburstUsageError(
            f"`{CLI_COMMAND} graph study-end` ended nothing: tell the person what would be lost, and pass --yes once "
            "they agree",
            code="confirmation_required",
        )
    console.stderr.write(_would_lose(result.raw))
    if click.prompt("End it? [y/N]", default="", show_default=False, err=True).strip().lower() not in {"y", "yes"}:
        raise DataburstCancelled("the study was not ended")
    console, result = end(confirm=True)
    emit(console, result_envelope(result), ())
