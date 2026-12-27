"""``databurst graph lookup``: what a business word means in the project's live graph, or the graph's vocabulary."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import click

from databurst_cli.cli.common import call_once, common_options, result_envelope

if TYPE_CHECKING:
    from databurst_cli.cli.console import Console
    from databurst_cli.models.graph import GraphLookupMatch, GraphLookupOut

#: The longest term the server takes, once trimmed.
MAX_TERM_CHARS = 100
_VOCABULARY_COLUMNS = ("id", "kind", "name", "words", "warehouse")
_MATCH_COLUMNS = (
    "id",
    "kind",
    "name",
    "state",
    "description",
    "statements",
    "metrics",
    "metrics_not_built",
    "warehouse",
)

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


def _statements(match: GraphLookupMatch) -> list[str]:
    return [
        f"{match.name} {each.relation} {each.other_name}"
        if each.direction == "out"
        else f"{each.other_name} {each.relation} {match.name}"
        for each in match.statements
    ]


def _not_built(match: GraphLookupMatch) -> str:
    return ", ".join(f"{metric.name} ({metric.reason})" for metric in match.metrics_not_built)


def _block(match: GraphLookupMatch) -> str:
    """One match as text: a table cell is cut short, and the definition is what the command is for."""
    lines = [f"{match.name} ({match.kind}, {match.state}, id {match.id}, warehouse {match.warehouse})"]
    lines += [f"  {match.description}"] if match.description else []
    lines += [f"  - {statement}" for statement in _statements(match)]
    lines += [f"  metrics: {', '.join(metric.name for metric in match.metrics) or 'none'}"]
    lines += [f"  not built: {_not_built(match)}"] if match.metrics_not_built else []
    waiting = ", ".join(f"{each.id} ({each.state})" for each in match.proposals)
    lines += [f"  your proposals that wait: {waiting}"] if waiting else []
    return "\n".join(lines) + "\n"


def _notices(console: Console, answer: GraphLookupOut, term: str | None, warehouse: str | None) -> None:
    if all(hub.live_version is None for hub in answer.warehouses):
        where = "this project" if warehouse is None else "this warehouse (leave out --warehouse to read them all)"
        console.inform("no_live_graph", {"warehouse": warehouse}, f"no business graph is live in {where}")
    elif term is not None and not answer.matches:
        console.inform("no_match", {"term": term}, f"no term matches {term!r}; the graph's vocabulary:")
    if answer.vocabulary_truncated:
        shown, total = len(answer.vocabulary or []), answer.vocabulary_total
        narrow = "; narrow by --warehouse" if warehouse is None else ""
        console.inform("vocabulary_truncated", {"shown": shown, "total": total}, f"{shown} of {total} items{narrow}")
    for match in answer.matches:
        if match.statements_truncated:
            console.inform("statements_truncated", {"id": match.id}, f"{match.id} has more statements than are shown")
        if match.metrics_withheld:
            console.inform(
                "metrics_withheld", {"id": match.id}, f"{match.id} has metrics that are not in your metrics list"
            )


@click.command("lookup", help=LOOKUP_HELP, short_help="Look up what a business word means")
@click.argument("term", metavar="[TERM]", required=False)
@click.option("--warehouse", "warehouse", default=None, help="the warehouse's id; without it, every warehouse is read")
@click.option("--project", default=None, help="the project to act in (default: the active project)")
@common_options
@click.pass_context
def lookup(
    ctx: click.Context,
    term: str | None,
    warehouse: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.output import emit_grid  # noqa: PLC0415
    from databurst_cli.errors import DataburstUsageError  # noqa: PLC0415
    from databurst_cli.invoke import CallValues  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_LOOKUP  # noqa: PLC0415

    if term is not None and not 1 <= len(term.strip()) <= MAX_TERM_CHARS:
        raise DataburstUsageError(
            f"the term has {len(term.strip())} characters once trimmed; write 1 to {MAX_TERM_CHARS}"
        )
    query = {name: value for name, value in (("term", term), ("warehouse", warehouse)) if value is not None}
    console, result = call_once(ctx, values, GRAPH_LOOKUP, CallValues(query=query, project_flag=project))
    envelope, answer = result_envelope(result), result.parsed
    _notices(console, answer, term, warehouse)
    if answer.vocabulary is not None:
        rows = [[v.id, v.kind, v.name, ", ".join(v.words), v.warehouse] for v in answer.vocabulary]
        emit_grid(console, envelope, list(_VOCABULARY_COLUMNS), rows)
    elif console.output == "table":
        console.stdout.write("\n".join(_block(match) for match in answer.matches))
    else:
        rows = [
            [
                m.id, m.kind, m.name, m.state, m.description, "; ".join(_statements(m)),
                ", ".join(x.name for x in m.metrics), _not_built(m), m.warehouse,
            ]
            for m in answer.matches
        ]  # fmt: skip
        emit_grid(console, envelope, list(_MATCH_COLUMNS), rows)
