"""What the CLI and the graph builder share when they save a graph as a proposal."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from databurst_cli.errors import DataburstError

if TYPE_CHECKING:
    from collections.abc import Mapping

_SOURCE_FIELDS = ("kind", "items", "words", "tables", "learning_id", "title", "url")
_FIGURE_FIELDS = ("metric", "month", "value", "words", "rounded_to")


def sourced(source: Mapping[str, Any]) -> dict[str, Any]:
    """``source`` as a save takes it; one that names no ``items`` is the source of every item the file changes."""
    return {"items": [], **source}


def without(proposal: Mapping[str, Any], gone: set[str]) -> dict[str, Any]:
    """``proposal`` with nothing said of the items ``gone``: a source of them alone goes too, as does a figure."""
    if not gone:
        return dict(proposal)
    sources = [{**each, "items": [item for item in each["items"] if item not in gone]} for each in proposal["sources"]]
    return {
        **proposal,
        "items": [each for each in proposal["items"] if each["item"] not in gone],
        "sources": [each for each in sources if each["items"]],
        "known_figures": [each for each in proposal["known_figures"] if each["metric"] not in gone],
    }


def replacement(proposal: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """
    What a replace of ``proposal`` sends: what the caller has ``given``, and the rest as it was read.

    A source of every item is sent as one of whatever the new content changes, so that items added or taken out of
    the change need no new source. The answer leaves out the sources and figures its reader may not see, so sent back
    they would be taken for all of them: with ``hidden_parts`` the caller gives both, or the replace is refused.
    """
    if proposal["hidden_parts"] and not {"sources", "known_figures"} <= given.keys():
        raise DataburstError(
            f"{proposal['id']} holds parts you can't see, and saving over it would drop them. Nothing was sent.",
            code="graph_proposal_parts_hidden",
        )
    items = {item["item"] for item in proposal["items"]}
    sources = [{key: source[key] for key in _SOURCE_FIELDS if key in source} for source in proposal["sources"]]
    return {
        "title": proposal["title"],
        "note": proposal["note"],
        "sources": [each | {"items": []} if set(each["items"]) == items else each for each in sources],
        "known_figures": [{key: figure[key] for key in _FIGURE_FIELDS} for figure in proposal["known_figures"]],
        "edit_digest": proposal["edit_digest"],
        **given,
    }
