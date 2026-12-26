"""What the CLI and the graph builder share when they save a graph as a proposal."""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

from databurst_cli.errors import DataburstError, DataburstUsageError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_SOURCE_FIELDS = ("kind", "items", "words", "tables", "learning_id", "title", "url")
_FIGURE_FIELDS = ("metric", "month", "value", "words", "rounded_to")


def sourced(source: Mapping[str, Any]) -> dict[str, Any]:
    """``source`` as a save takes it; one that names no ``items`` is the source of every item the file changes."""
    return {"items": [], **source}


def without(proposal: Mapping[str, Any], gone: set[str]) -> dict[str, Any]:
    """
    ``proposal`` as it stands once the items ``gone`` are out of its graph: no figure of them stays.

    One that it adds is then no change of it, so a source of those alone goes too. A live one is a change that needs
    its source.
    """
    if not gone:
        return dict(proposal)
    undone = {each["item"] for each in proposal["items"] if each["change"] == "added"} & gone
    sources = [
        {**each, "items": [item for item in each["items"] if item not in undone]} for each in proposal["sources"]
    ]
    return {
        **proposal,
        "items": [each for each in proposal["items"] if each["item"] not in undone],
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


def makes_a_new_one[**P, R](save: Callable[P, R]) -> Callable[P, R]:
    """``graph_proposal.save``, which names the calls that change an open proposal when it is passed one."""

    @functools.wraps(save)
    def checked(*args: P.args, **kwargs: P.kwargs) -> R:
        for name in ("proposal", "proposal_id"):
            if name in kwargs:
                project = f", project={kwargs['project']!r}" if kwargs.get("project") else ""
                proposal = f"{kwargs[name]!r}{project}"
                raise DataburstUsageError(
                    f"save() makes a new proposal and takes no {name}. To change an open one: "
                    f"g = GraphBuilder.propose(client, proposal={proposal}); change g; g.save(). Or, by edits: "
                    f"client.graph_proposal.replace(proposal_id={proposal}, edit_digest=client.graph_proposal.get("
                    f"proposal_id={proposal}).edit_digest, content=[...], live_version=..., title=..., "
                    'sources=[{"kind": "person", "items": [...], "words": "..."}]), where content is all its edits'
                )
        return save(*args, **kwargs)

    return checked
