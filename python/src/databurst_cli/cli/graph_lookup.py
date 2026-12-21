"""``databurst graph lookup``: what a business word means in the project's live graph, or the graph's vocabulary."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import click

from databurst_cli.cli.common import call_once, common_options, result_envelope

if TYPE_CHECKING:
    from databurst_cli.models.graph import GraphLookupMatch

#: The longest term the server takes, once trimmed.
MAX_TERM_CHARS = 100
_VOCABULARY_COLUMNS = ("id", "kind", "name", "words", "data_hub")

LOOKUP_HELP = """Look up what a business word means in the project's business graph.

\b
The answer holds each item named so: its definition, what it excludes or
requires, and the metrics that answer it. A term is matched whole, on an
item's id, name or words; quote one of several words.
\b
With no term, or when nothing is named so, the graph's vocabulary is
listed: pick the item you mean and look up its id.

\b
Examples:
  databurst graph lookup revenue
  databurst graph lookup "net sales"
  databurst graph lookup"""


def _statements(match: GraphLookupMatch) -> str:
    return "; ".join(
        f"{match.name} {each.relation} {each.other_name}"
        if each.direction == "out"
        else f"{each.other_name} {each.relation} {match.name}"
        for each in match.statements
    )


@click.command("lookup", help=LOOKUP_HELP, short_help="Look up what a business word means")
@click.argument("term", metavar="[TERM]", required=False)
@click.option("--data-hub", "data_hub", default=None, help="the data hub's id; without it, every data hub is read")
@click.option("--project", default=None, help="the project to act in (default: the active project)")
@common_options
@click.pass_context
def lookup(
    ctx: click.Context,
    term: str | None,
    data_hub: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.output import emit, emit_grid  # noqa: PLC0415
    from databurst_cli.errors import DataburstUsageError  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_LOOKUP  # noqa: PLC0415

    if term is not None and not 1 <= len(term.strip()) <= MAX_TERM_CHARS:
        raise DataburstUsageError(
            f"the term has {len(term.strip())} characters once trimmed; write 1 to {MAX_TERM_CHARS}"
        )
    query = {name: value for name, value in (("term", term), ("data_hub", data_hub)) if value is not None}
    console, result = call_once(ctx, values, GRAPH_LOOKUP, CallValues(query=query, project_flag=project))
    answer = result.parsed
    if all(hub.live_version is None for hub in answer.hubs):
        console.inform("no_live_graph", {}, "no business graph is live in this project; see `databurst metrics list`")
    elif term is not None and not answer.matches:
        console.inform("no_match", {"term": term}, f"no term matches {term!r}; the graph's vocabulary:")
    if answer.vocabulary_truncated:
        total, shown = answer.vocabulary_total, len(answer.vocabulary or [])
        console.inform(
            "vocabulary_truncated", {"shown": shown, "total": total}, f"{shown} of {total} items; narrow by --data-hub"
        )
    if answer.vocabulary is not None:
        emit(console, result_envelope(result), _VOCABULARY_COLUMNS, "/vocabulary")
        return
    emit_grid(
        console,
        result_envelope(result),
        ["id", "kind", "name", "description", "statements", "metrics", "data_hub"],
        [
            [m.id, m.kind, m.name, m.description, _statements(m), ", ".join(x.name for x in m.metrics), m.data_hub]
            for m in answer.matches
        ],
    )
