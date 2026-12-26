"""
The business graph builder: a program changes a project's business graph with the generated classes.

``GraphBuilder.propose`` opens the live graph, or a proposal on it, and ``save`` makes a proposal, or replaces that
one; nothing goes live until it is published::

    g = GraphBuilder.propose(client)                 # the live graph, as you may read it
    revenue = g.get_node("revenue")
    revenue.words = [*(revenue.words or []), "turnover"]
    users = g.get_entity("person").mappings["map_users"]
    orders = g.entity("order", name="order").mapping("map_orders", table=GraphTable(kind="landed", name="orders"),
                                                     key=["id"])
    g.relationship("placed_by", name="placed by", of="order", mapping=orders,
                   value=GraphValue(column="user_id", cast="integer"), refers_to=users, cardinality="many_to_one")
    saved = g.save(title="Turnover, and orders", sources=[{"kind": "person", "words": "We call it turnover"}])
    client.graph_proposal.count(proposals=[{"id": saved.id, "digest": saved.digest}], wait=True)

Each operator adds an item and takes the fields of the generated class it writes (``databurst_cli.models``), by
the same names; a nested shape is passed as its generated class. An item the builder already holds is changed
through ``get_node``, ``get_entity`` or ``get_statement``, by setting the generated class's fields. The builder
asks nothing again on its own: a refusal is raised as the server answered it, with its code, hint and details.
A builder is for one thread.
"""

from __future__ import annotations

import dataclasses
import re
from typing import TYPE_CHECKING, Any, Protocol, get_args

from pydantic import BaseModel, ValidationError

from databurst_cli.errors import DataburstResponseInvalid, DataburstUsageError
from databurst_cli.graph_document import document_problems
from databurst_cli.graph_proposals import replacement, sourced, without
from databurst_cli.models.graph import (
    GraphAttributeBinding,
    GraphAttributeNode,
    GraphCalendarBinding,
    GraphCalendarNode,
    GraphConceptNode,
    GraphDocument,
    GraphEntityBindingInput,
    GraphEntityNodeInput,
    GraphEventBinding,
    GraphEventNode,
    GraphLeftOutValueInput,
    GraphMatchRule,
    GraphMetricBinding,
    GraphMetricNode,
    GraphMetricPart,
    GraphRelationshipBinding,
    GraphRelationshipNode,
    GraphRowScopeInput,
    GraphSegmentBinding,
    GraphSegmentNode,
    GraphSourceLimit,
    GraphStatement,
)
from databurst_cli.operation import Response
from databurst_cli.operations import graph as graph_ops
from databurst_cli.resource import call_values, wire_value

if TYPE_CHECKING:
    from datetime import date

    from databurst_cli.models.graph import (
        GraphCardinality,
        GraphCast,
        GraphEventCondition,
        GraphEventFact,
        GraphEventValue,
        GraphGap,
        GraphNormalization,
        GraphOnePer,
        GraphOverTime,
        GraphParticipant,
        GraphRefresh,
        GraphSeason,
        GraphStableNames,
        GraphStages,
        GraphUnnest,
        GraphValue,
        GraphWeekday,
    )
    from databurst_cli.models.graph_proposal import GraphProposalSavedOut
    from databurst_cli.models.shared import GraphTable, MeasureFilter, MeasureType, MetricFormat
    from databurst_cli.sdk import Databurst

SCHEMA_VERSION = 1

Node = (
    GraphEntityNodeInput
    | GraphAttributeNode
    | GraphRelationshipNode
    | GraphEventNode
    | GraphSegmentNode
    | GraphMetricNode
    | GraphCalendarNode
    | GraphConceptNode
)

# A read is taken as JSON, so what the generated classes would drop or coerce is found before it parses.
_RAW_FILE = dataclasses.replace(graph_ops.GRAPH_PULL, response=Response(kind="json", model=None, shape="object"))


class HasId(Protocol):
    @property
    def id(self) -> str: ...


def _ref(item: str | HasId | None) -> str | None:
    return item if item is None or isinstance(item, str) else item.id


def _given(**fields: Any) -> dict[str, Any]:  # noqa: ANN401
    """The fields a caller passed: ``None`` is left out, so the generated class records only what was set."""
    return {name: value for name, value in fields.items() if value is not None}


def _add(items: list[Any] | None, item: Any, where: str) -> list[Any]:  # noqa: ANN401
    """``items`` with ``item`` after them; an id already there is refused, since replacing it drops its parts."""
    if any(existing.id == item.id for existing in items or []):
        raise DataburstUsageError(f"{where} already holds {item.id!r}: change that one's fields instead")
    return [*(items or []), item]


class Mapping:
    """One row scope of an entity, found through its builder each time it is used."""

    def __init__(self, builder: GraphBuilder, entity: str, id: str) -> None:
        self._builder = builder
        self._entity = entity
        self.id = id

    @property
    def scope(self) -> GraphRowScopeInput:
        """The generated row scope; its match rules, values left out and limits are changed through it."""
        binding = self._builder.get_entity(self._entity).node.binding
        for scope in binding.mappings if binding else []:
            if scope.id == self.id:
                return scope
        raise DataburstUsageError(f"entity {self._entity!r} no longer holds mapping {self.id!r}")

    def update(
        self,
        *,
        table: GraphTable | None = None,
        key: list[str] | None = None,
        where: list[MeasureFilter] | None = None,
        one_per: GraphOnePer | None = None,
        unnest: GraphUnnest | None = None,
    ) -> Mapping:
        """Set the fields given and keep the rest, match rules, values left out and limits included."""
        self._builder.writable()
        scope = self.scope
        for name, value in _given(table=table, key=key, where=where, one_per=one_per, unnest=unnest).items():
            # Built through the generated class, so a dict given for a nested shape becomes that shape.
            setattr(scope, name, getattr(GraphRowScopeInput(id=scope.id, **{name: value}), name))
        return self

    def match(
        self,
        id: str,
        *,
        column: str,
        attribute: str | None = None,
        normalize: GraphNormalization | str | None = None,
        references: str | HasId | None = None,
        cast: GraphCast | str | None = None,
        path: str | None = None,
    ) -> GraphMatchRule:
        self._builder.writable()
        rule = GraphMatchRule(
            **_given(
                id=id,
                column=column,
                attribute=attribute,
                normalize=normalize,
                references=_ref(references),
                cast=cast,
                path=path,
            )
        )
        scope = self.scope
        scope.match = _add(scope.match, rule, f"mapping {self.id!r}")
        return rule

    def leave_out(
        self, id: str, *, rule: str | HasId, reason: str, value: str | None = None, hash: str | None = None
    ) -> GraphLeftOutValueInput:
        self._builder.writable()
        left_out = GraphLeftOutValueInput(**_given(id=id, rule=_ref(rule), reason=reason, value=value, hash=hash))
        scope = self.scope
        scope.left_out = _add(scope.left_out, left_out, f"mapping {self.id!r}")
        return left_out

    def limit(self, id: str, *, rule: str | HasId, records: int, reason: str) -> GraphSourceLimit:
        self._builder.writable()
        limit = GraphSourceLimit(id=id, rule=_ref(rule), records=records, reason=reason)
        scope = self.scope
        scope.limits = _add(scope.limits, limit, f"mapping {self.id!r}")
        return limit


class Entity:
    """An entity node and its mappings, found through its builder each time it is used."""

    def __init__(self, builder: GraphBuilder, id: str) -> None:
        self._builder = builder
        self.id = id

    @property
    def node(self) -> GraphEntityNodeInput:
        node = self._builder.get_node(self.id)
        if not isinstance(node, GraphEntityNodeInput):
            raise DataburstUsageError(f"node {self.id!r} is a {node.kind}, not an entity: read it with get_node")
        return node

    @property
    def mappings(self) -> dict[str, Mapping]:
        binding = self.node.binding
        return {scope.id: Mapping(self._builder, self.id, scope.id) for scope in (binding.mappings if binding else [])}

    def mapping(
        self,
        id: str,
        *,
        table: GraphTable,
        key: list[str] | None = None,
        where: list[MeasureFilter] | None = None,
        one_per: GraphOnePer | None = None,
        unnest: GraphUnnest | None = None,
    ) -> Mapping:
        """Add a mapping; one the entity holds is changed with ``entity.mappings[id].update(...)``."""
        self._builder.writable()
        node = self.node
        if node.binding is not None and any(scope.id == id for scope in node.binding.mappings):
            raise DataburstUsageError(
                f"entity {self.id!r} already holds mapping {id!r}: change it with "
                f".mappings[{id!r}].update(...), which keeps its match rules, values left out and limits"
            )
        scope = GraphRowScopeInput(**_given(id=id, table=table, key=key, where=where, one_per=one_per, unnest=unnest))
        if node.binding is None:
            node.binding = GraphEntityBindingInput(mappings=[])
        node.binding.mappings = [*node.binding.mappings, scope]
        return Mapping(self._builder, self.id, id)


class GraphBuilder:
    """
    The live graph, or a proposal on it, held in memory: ``save`` makes a proposal, or replaces the one it opened.

    ``propose`` opens one. Nothing leaves the program before ``save``, and then the builder is spent. An item the
    program did not change is sent back as it was read, so only what it changed is proposed; what somebody published
    since is neither undone nor dropped.
    """

    def __init__(
        self,
        client: Databurst,
        *,
        file: dict[str, Any],
        project: str | None,
        opened: dict[str, Any] | None = None,
    ) -> None:
        document = file["document"]
        read = _parsed(document, document_problems(document | {"revision": 0}, GraphDocument))
        self._client = client
        self.project = project
        self.data_hub: str | None = file["data_hub"]
        #: The live version it was read at; ``None`` when none is live.
        self.version: int | None = file["version"]
        #: The proposal it was opened on; ``None`` for the live graph alone.
        self.proposal: str | None = file["proposal"]
        self._token: str = file["token"]
        #: The proposal's title, sources and digest as they were read with the file.
        self._opened = opened
        self._nodes: dict[str, Node] = {node.id: node for node in read.nodes}
        self._edges: dict[str, GraphStatement] = {edge.id: edge for edge in read.edges}
        self._read = {item.id: _dump(item) for item in [*self._nodes.values(), *self._edges.values()]}
        self._as_read = {item["id"]: item for item in [*document["nodes"], *document["edges"]]}
        self._saved = False

    @classmethod
    def propose(
        cls,
        client: Databurst,
        *,
        proposal: str | None = None,
        project: str | None = None,
        data_hub: str | None = None,
    ) -> GraphBuilder:
        """The live graph as the caller reads it, or with ``proposal`` on it; ``save`` makes or replaces a proposal."""
        # Before the file: a change between the two reads makes the digest old, and the save is refused.
        opened = None
        if proposal is not None:
            where = {} if data_hub is None else {"data_hub": data_hub}
            opened = wire_value(client.graph_proposal.get(proposal_id=proposal, project=project, **where))
        arguments = {"proposal": proposal, "data_hub": data_hub}
        values = call_values(_RAW_FILE, arguments, project=project, idempotency_key=None)
        result = client.graph._session.call(_RAW_FILE, values)  # noqa: SLF001 — the file's JSON, before it parses
        return cls(client, file=result.raw, project=result.project, opened=opened)

    def get_node(self, id: str) -> Node:
        """The node held under ``id``, as its generated class: set its fields to change it."""
        if id not in self._nodes:
            raise self._not_here(id)
        return self._nodes[id]

    def get_entity(self, id: str) -> Entity:
        """The entity held under ``id``, to add or change its mappings."""
        entity = Entity(self, id)
        entity.node  # noqa: B018 — refuses a missing node or another kind now, not at first use
        return entity

    def get_statement(self, id: str) -> GraphStatement:
        if id not in self._edges:
            raise self._not_here(id, is_statement=True)
        return self._edges[id]

    def _not_here(self, id: str, *, is_statement: bool = False) -> DataburstUsageError:
        where = "" if self.project is None else f", project={self.project!r}"
        told = (
            f"this copy of the graph has no item {id!r}. If an open proposal of your study adds it, open that one: "
            f'GraphBuilder.propose(client, proposal="gp_..."{where}). client.graph.study_progress({where[2:]}) '
            "names each part's proposals and what each holds. "
        )
        if not is_statement:
            told += (
                "To add only a table to an entity that another part's proposal adds, save an edit: "
                f'client.graph_proposal.save(content=[{{"id": "{id}", "add": {{"binding.mappings": [...]}}}}], '
                f"live_version=..., study_part=..., title=..., sources=...{where}). "
            )
        return DataburstUsageError(told + "If nothing adds it yet, add it as new.")

    def remove(self, id: str) -> None:
        """
        Take an item out that this program added, or that the proposal the builder was opened on adds.

        It is refused while another item held here uses it; take that one out first.
        """
        self.writable()
        item = self._nodes.get(id) or self._edges.get(id)
        if item is None:
            raise DataburstUsageError(f"the graph holds no item {id!r}")
        if not self._adds(id):
            raise DataburstUsageError(
                f"{id!r} is in the live graph, and remove() takes out only what this draft adds. To propose that it "
                f'goes, save a proposal whose content holds {{"id": "{id}", "delete": true}}'
            )
        if users := self._users(item):
            raise DataburstUsageError(f"{id!r} is used by {', '.join(users)}: change or remove those first")
        self._nodes.pop(id, None)
        self._edges.pop(id, None)

    def _adds(self, id: str) -> bool:
        items = self._opened["items"] if self._opened is not None else []
        return id not in self._read or any(each["item"] == id and each["change"] == "added" for each in items)

    def _users(self, item: Node | GraphStatement) -> list[str]:
        """The other items that name ``item``, or a mapping of it."""
        held = _dump(item)
        mappings = ((held.get("binding") or {}).get("mappings") or []) if held.get("kind") == "entity" else []
        names = {item.id, *(each["id"] for each in mappings)}
        events = {node.id for node in self._nodes.values() if node.kind == "event"}
        others = [each for each in [*self._nodes.values(), *self._edges.values()] if each.id != item.id]
        return [each.id for each in others if names & _named(_dump(each), events)]

    def entity(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
        names: GraphStableNames | None = None,
        refresh: GraphRefresh | str | None = None,
    ) -> Entity:
        binding = _given(names=names, refresh=refresh)
        node = GraphEntityNodeInput(
            **_given(
                id=id,
                kind="entity",
                name=name,
                description=description,
                words=words,
                gaps=gaps,
                binding=GraphEntityBindingInput(mappings=[], **binding) if binding else None,
            )
        )
        self._put_node(node)
        return Entity(self, id)

    def attribute(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
        of: str | HasId | None = None,
        mapping: str | HasId | None = None,
        value: GraphValue | None = None,
        stages: GraphStages | None = None,
        from_event: GraphEventFact | None = None,
    ) -> GraphAttributeNode:
        binding = _given(of=_ref(of), mapping=_ref(mapping), value=value, stages=stages, from_event=from_event)
        return self._node(GraphAttributeNode, GraphAttributeBinding, binding, id, name, description, words, gaps)

    def relationship(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
        of: str | HasId | None = None,
        mapping: str | HasId | None = None,
        value: GraphValue | None = None,
        refers_to: str | HasId | None = None,
        cardinality: GraphCardinality | str | None = None,
    ) -> GraphRelationshipNode:
        binding = _given(
            of=_ref(of), mapping=_ref(mapping), value=value, refers_to=_ref(refers_to), cardinality=cardinality
        )
        return self._node(GraphRelationshipNode, GraphRelationshipBinding, binding, id, name, description, words, gaps)

    def event(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
        table: GraphTable | None = None,
        key: list[str] | None = None,
        at: GraphValue | None = None,
        participants: list[GraphParticipant] | None = None,
        values: list[GraphEventValue] | None = None,
        where: list[MeasureFilter] | None = None,
        overwritten: bool | None = None,
        refresh: GraphRefresh | str | None = None,
    ) -> GraphEventNode:
        binding = _given(
            table=table,
            key=key,
            at=at,
            participants=participants,
            values=values,
            where=where,
            overwritten=overwritten,
            refresh=refresh,
        )
        return self._node(GraphEventNode, GraphEventBinding, binding, id, name, description, words, gaps)

    def segment(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
        of: str | HasId | None = None,
        mapping: str | HasId | None = None,
        where: list[MeasureFilter] | None = None,
        happened: list[GraphEventCondition] | None = None,
    ) -> GraphSegmentNode:
        binding = _given(of=_ref(of), mapping=_ref(mapping), where=where, happened=happened)
        return self._node(GraphSegmentNode, GraphSegmentBinding, binding, id, name, description, words, gaps)

    def metric(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
        of: str | HasId | None = None,
        type: MeasureType | str | None = None,
        sql: str | None = None,
        filters: list[MeasureFilter] | None = None,
        format: MetricFormat | str | None = None,
        over_time: GraphOverTime | str | None = None,
        parts: list[GraphMetricPart] | None = None,
        currency: str | None = None,
    ) -> GraphMetricNode:
        """A metric of one entity or event (``of``), or of several events (``parts``, a sum's in one ``currency``)."""
        binding = _given(
            of=_ref(of),
            type=type,
            sql=sql,
            filters=filters,
            format=format,
            over_time=over_time,
            parts=parts,
            currency=currency,
        )
        return self._node(GraphMetricNode, GraphMetricBinding, binding, id, name, description, words, gaps)

    def calendar(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
        reporting_zone: str | None = None,
        week_start: GraphWeekday | str | None = None,
        fiscal_year_start: int | None = None,
        seasons: list[GraphSeason] | None = None,
    ) -> GraphCalendarNode:
        binding = _given(
            reporting_zone=reporting_zone, week_start=week_start, fiscal_year_start=fiscal_year_start, seasons=seasons
        )
        return self._node(GraphCalendarNode, GraphCalendarBinding, binding, id, name, description, words, gaps)

    def concept(
        self,
        id: str,
        *,
        name: str,
        description: str | None = None,
        words: list[str] | None = None,
        gaps: list[GraphGap] | None = None,
    ) -> GraphConceptNode:
        return self._node(GraphConceptNode, None, {}, id, name, description, words, gaps)

    def statement(
        self,
        id: str,
        subject: str | HasId,
        relation: str,
        object: str | HasId,
        *,
        note: str | None = None,
        valid_from: date | None = None,
        valid_to: date | None = None,
    ) -> GraphStatement:
        self.writable()
        if id in self._edges:
            raise DataburstUsageError(f"the graph already holds statement {id!r}: change it through get_statement")
        edge = GraphStatement(
            **_given(
                id=id,
                subject=_ref(subject),
                relation=relation,
                object=_ref(object),
                note=note,
                valid_from=valid_from,
                valid_to=valid_to,
            )
        )
        self._edges[id] = edge
        return edge

    def document(self) -> dict[str, Any]:
        """The whole graph as a save sends it: the items as they were read, with the program's changes."""
        return {
            "schema_version": SCHEMA_VERSION,
            "nodes": [self._sent(node) for node in self._nodes.values()],
            "edges": [self._sent(edge) for edge in self._edges.values()],
        }

    def _sent(self, item: Node | GraphStatement) -> dict[str, Any]:
        now = _dump(item)
        return self._as_read[item.id] if self._read.get(item.id) == now else now

    def save(
        self,
        *,
        title: str | None = None,
        sources: list[Any] | None = None,
        note: str | None = None,
        known_figures: list[Any] | None = None,
        study_part: str | None = None,
    ) -> GraphProposalSavedOut:
        """
        Save what the program changed as a proposal, open until it is sent; ``graph_invalid`` lists every problem.

        A new one needs its ``title`` and ``sources``: a source without ``items`` is the source of every changed item.
        On a builder opened on a proposal the save replaces its content, and what is not passed stays as it is.
        ``study_part`` ties it to a part of the caller's open study: the study's id, a slash and the part's.
        """
        self.writable()
        given = _given(title=title, sources=sources and [sourced(wire_value(each)) for each in sources], note=note)
        given |= _given(known_figures=known_figures, study_part=study_part)
        proposals = self._client.graph_proposal
        where = {"project": self.project, "data_hub": self.data_hub}
        file = {"token": self._token, "document": self.document()}
        if self._opened is None:
            if not title or not sources:
                raise DataburstUsageError("a new proposal needs a title and sources: say what changes, and who said so")
            saved = proposals.save(file=file, **given, **where)
        else:
            stays = without(self._opened, {*self._read} - {*self._nodes, *self._edges})
            saved = proposals.replace(proposal_id=stays["id"], file=file, **replacement(stays, given), **where)
        self._saved = True
        self.proposal = saved.id
        return saved

    def writable(self) -> None:
        if self._saved:
            raise DataburstUsageError(
                f"this builder saved proposal {self.proposal}: to change it, open it with "
                f"GraphBuilder.propose(client, proposal={self.proposal!r})"
            )

    def _put_node(self, node: Node) -> None:
        self.writable()
        if node.id in self._nodes:
            held = self._nodes[node.id]
            told = f"this copy of the graph already has {node.id!r}"
            if held.kind != "entity":
                raise DataburstUsageError(f'{told}. Change it: graph.get_node("{node.id}")')
            if held.binding is None or not held.binding.mappings:
                told += ", with no table yet"
            add = f'graph.get_entity("{node.id}").mapping(id, table=..., key=[...])'
            raise DataburstUsageError(f"{told}. Add to it: {add}")
        self._nodes[node.id] = node

    def _node(
        self,
        model: type[Any],
        binding_model: type[BaseModel] | None,
        binding: dict[str, Any],
        id: str,
        name: str,
        description: str | None,
        words: list[str] | None,
        gaps: list[GraphGap] | None,
    ) -> Any:  # noqa: ANN401 — the node class it was given
        node = model(
            **_given(
                id=id,
                kind=get_args(model.model_fields["kind"].annotation)[0],
                name=name,
                description=description,
                words=words,
                gaps=gaps,
                binding=binding_model(**binding) if binding_model is not None and binding else None,
            )
        )
        self._put_node(node)
        return node


def _parsed(document: dict[str, Any], problems: list[str]) -> GraphDocument:
    """``document`` as the generated classes, or ``response_invalid`` naming what they do not know."""
    if problems:
        raise DataburstResponseInvalid(
            f"The graph holds what this client does not know: {'; '.join(problems)}. Nothing was changed; "
            "upgrade databurst-cli before writing this graph.",
            details={"operation": _RAW_FILE.operation_id, "problems": problems},
        )
    try:
        return GraphDocument.model_validate({"revision": 0, **document})
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        raise DataburstResponseInvalid(
            f"The graph does not fit this client's graph classes at {where} ({first['type']})",
            details={"operation": _RAW_FILE.operation_id, "field": where, "error": first["type"]},
        ) from None


def _dump(item: BaseModel) -> dict[str, Any]:
    return item.model_dump(mode="json", by_alias=True, exclude_unset=True)


#: The binding keys that name another node or a mapping.
_REFERENCES = frozenset({"of", "mapping", "refers_to", "via", "references", "event", "attribute"})


def _named(item: dict[str, Any], events: set[str]) -> set[str]:
    """What an item names: a statement its two ends, a node what its binding points at and what its formula reads."""
    if "subject" in item:
        return {item["subject"], item["object"]}
    binding = item.get("binding") or {}
    if item["kind"] == "entity":
        # A match rule's ``attribute`` is a name of its own, and no item.
        rules = [rule for mapping in binding.get("mappings") or [] for rule in mapping.get("match") or []]
        return {rule["references"] for rule in rules if rule.get("references")}
    named = _referred(binding)
    if item["kind"] == "metric" and (binding.get("of") not in events or binding.get("type") == "number"):
        # Text in quotes is a value.
        named |= set(re.findall(r"[a-z_]\w*", re.sub(r"'[^']*'", " ", binding.get("sql") or "")))
        named |= {each["column"] for each in binding.get("filters") or []}
    return named


def _referred(value: Any) -> set[str]:  # noqa: ANN401 — any JSON value
    if isinstance(value, list):
        return set().union(*(_referred(each) for each in value))
    if not isinstance(value, dict):
        return set()
    here = {each for key, each in value.items() if key in _REFERENCES and isinstance(each, str)}
    return here.union(*(_referred(each) for each in value.values()))
