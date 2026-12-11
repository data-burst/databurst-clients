"""
The business graph builder: a program writes a project's draft graph with the generated classes.

::

    g = GraphBuilder.pull(client)                    # the draft as you read it, at its revision
    users = g.item("person").mappings["map_users"]
    orders = g.entity("order", name="order").mapping("map_orders", table=GraphTable(kind="landed", name="orders"),
                                                     key=["id"])
    g.relationship("placed_by", name="placed by", of="order", mapping=orders,
                   value=GraphValue(column="user_id", cast="integer"), refers_to=users, cardinality="many_to_one")
    g.validate()                                     # every problem at once, nothing saved
    g.preview(timeout=600)                           # counts the changed items, unsaved; records their checks
    g.save()                                         # writes the draft at the revision read

Each operator takes the fields of the generated class it writes (``databurst_cli.models``), by the same names,
and nothing else; a nested shape (a value, a table, a condition) is passed as its generated class. The builder
asks nothing again on its own: a refusal is raised as the server answered it, with its code, hint and details
(``retry_after_s`` among them when given).
"""

from __future__ import annotations

import dataclasses
import types
import typing
from typing import TYPE_CHECKING, Any, Literal, Protocol, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError

from databurst_cli.errors import DataburstResponseInvalid, DataburstUsageError
from databurst_cli.model_base import OpenStrEnum
from databurst_cli.models.graph import (
    CandidatesPreview,
    GraphDraftPush,
    GraphEntityBindingInput,
    GraphEntityNodeInput,
    GraphLeftOutValueInput,
    GraphRowScopeInput,
)
from databurst_cli.models.shared import (
    GraphAttributeBinding,
    GraphAttributeNode,
    GraphCalendarBinding,
    GraphCalendarNode,
    GraphConceptNode,
    GraphEventBinding,
    GraphEventNode,
    GraphMatchRule,
    GraphMetricBinding,
    GraphMetricNode,
    GraphPreviewOut,
    GraphRelationshipBinding,
    GraphRelationshipNode,
    GraphSegmentBinding,
    GraphSegmentNode,
    GraphSourceLimit,
    GraphStatement,
)
from databurst_cli.operation import Response
from databurst_cli.operations import graph as graph_ops
from databurst_cli.resource import call_values

if TYPE_CHECKING:
    from datetime import date

    from databurst_cli.models.graph import GraphDraftOut, GraphValidationOut
    from databurst_cli.models.shared import (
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
        GraphTable,
        GraphUnnest,
        GraphValue,
        GraphWeekday,
        MeasureFilter,
        MeasureType,
        MetricFormat,
    )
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

# The pull reads the draft as JSON, so a key the generated classes would drop is found before anything parses.
_RAW_PULL = dataclasses.replace(graph_ops.GRAPH_PULL, response=Response(kind="json", model=None, shape="object"))


class HasId(Protocol):
    @property
    def id(self) -> str: ...


def _ref(item: str | HasId | None) -> str | None:
    return item if item is None or isinstance(item, str) else item.id


def _given(**fields: Any) -> dict[str, Any]:  # noqa: ANN401
    """The fields a caller passed: ``None`` is left out, so the generated class records only what was set."""
    return {name: value for name, value in fields.items() if value is not None}


def _put(items: list[Any], item: Any) -> list[Any]:  # noqa: ANN401
    """``items`` with ``item`` in place of the one with its id, or after them."""
    ids = [existing.id for existing in items]
    if item.id in ids:
        return [item if existing.id == item.id else existing for existing in items]
    return [*items, item]


class Mapping:
    """One row scope of an entity: where its records live, and how they match other mappings."""

    def __init__(self, scope: GraphRowScopeInput) -> None:
        self.scope = scope

    @property
    def id(self) -> str:
        return self.scope.id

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
        self.scope.match = _put(self.scope.match or [], rule)
        return rule

    def leave_out(
        self, id: str, *, rule: str | HasId, reason: str, value: str | None = None, hash: str | None = None
    ) -> GraphLeftOutValueInput:
        left_out = GraphLeftOutValueInput(**_given(id=id, rule=_ref(rule), reason=reason, value=value, hash=hash))
        self.scope.left_out = _put(self.scope.left_out or [], left_out)
        return left_out

    def limit(self, id: str, *, rule: str | HasId, records: int, reason: str) -> GraphSourceLimit:
        limit = GraphSourceLimit(id=id, rule=_ref(rule), records=records, reason=reason)
        self.scope.limits = _put(self.scope.limits or [], limit)
        return limit


class Entity:
    """An entity node and its mappings."""

    def __init__(self, node: GraphEntityNodeInput) -> None:
        self.node = node

    @property
    def id(self) -> str:
        return self.node.id

    @property
    def mappings(self) -> dict[str, Mapping]:
        return {scope.id: Mapping(scope) for scope in (self.node.binding.mappings if self.node.binding else [])}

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
        scope = GraphRowScopeInput(**_given(id=id, table=table, key=key, where=where, one_per=one_per, unnest=unnest))
        if self.node.binding is None:
            self.node.binding = GraphEntityBindingInput(mappings=[])
        self.node.binding.mappings = _put(self.node.binding.mappings, scope)
        return Mapping(scope)


class GraphBuilder:
    """
    A draft graph held in memory: the items read, and the ones the program wrote over them by id.

    An operator writes the item under its id, replacing one the builder holds. ``validate``, ``preview`` and
    ``save`` are the server's; the rest never leaves the program.
    """

    def __init__(
        self,
        client: Databurst | None,
        *,
        revision: int,
        project: str | None = None,
        data_hub: str | None = None,
        nodes: list[Node] | None = None,
        edges: list[GraphStatement] | None = None,
    ) -> None:
        self._client = client
        self.revision = revision
        self.project = project
        self.data_hub = data_hub
        self._nodes: dict[str, Node] = {node.id: node for node in nodes or []}
        self._edges: dict[str, GraphStatement] = {edge.id: edge for edge in edges or []}
        self._read = {item.id: _dump(item) for item in [*self._nodes.values(), *self._edges.values()]}
        #: Check ids by node, from the last preview's counted items.
        self._checks: dict[str, list[str]] = {}

    @classmethod
    def pull(cls, client: Databurst, *, project: str | None = None, data_hub: str | None = None) -> GraphBuilder:
        """The draft as the caller reads it; the starter when the project has none."""
        values = call_values(
            _RAW_PULL, {"project_id": project, "data_hub": data_hub}, project=project, idempotency_key=None
        )
        raw = client.graph._session.call(_RAW_PULL, values).raw  # noqa: SLF001 — the pull's JSON, before it parses
        document = {key: raw.get(key) for key in ("schema_version", "revision", "nodes", "edges")}
        unknown = unknown_constructs(document)
        if unknown:
            raise DataburstResponseInvalid(
                f"The draft holds constructs this client does not know: {', '.join(unknown)}. Nothing was changed; "
                "upgrade databurst-cli before writing this graph.",
                details={"operation": _RAW_PULL.operation_id, "constructs": unknown},
            )
        try:
            parsed = GraphDraftPush.model_validate(document)
        except ValidationError as exc:
            first = exc.errors(include_input=False, include_url=False)[0]
            where = ".".join(str(part) for part in first["loc"])
            raise DataburstResponseInvalid(
                f"The draft does not fit this client's graph classes at {where} ({first['type']})",
                details={"operation": _RAW_PULL.operation_id, "field": where, "error": first["type"]},
            ) from None
        return cls(
            client,
            revision=parsed.revision,
            project=project,
            data_hub=data_hub,
            nodes=parsed.nodes,
            edges=parsed.edges,
        )

    def item(self, id: str) -> Entity | Node | GraphStatement:
        """The item the builder holds under ``id``; an entity comes as its ``Entity``, to add mappings to."""
        if id in self._nodes:
            node = self._nodes[id]
            return Entity(node) if isinstance(node, GraphEntityNodeInput) else node
        if id in self._edges:
            return self._edges[id]
        raise KeyError(f"no item {id!r} in the graph; pull again if another writer added it")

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
        self._nodes[id] = node
        return Entity(node)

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
    ) -> GraphMetricNode:
        binding = _given(of=_ref(of), type=type, sql=sql, filters=filters, format=format, over_time=over_time)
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

    def document(self) -> GraphDraftPush:
        """The whole draft as a write sends it: the items read, with the program's over them."""
        return GraphDraftPush(
            schema_version=SCHEMA_VERSION,
            revision=self.revision,
            nodes=list(self._nodes.values()),
            edges=list(self._edges.values()),
        )

    def validate(self) -> GraphValidationOut:
        """Check the whole draft as a save would, and save nothing; ``graph_invalid`` lists every problem."""
        document = self.document()
        return self._graph().validate(
            nodes=document.nodes,
            edges=document.edges,
            revision=self.revision,
            schema_version=SCHEMA_VERSION,
            project=self.project,
            **_given(data_hub=self.data_hub),
        )

    def preview(self, *, timeout: float | None = None) -> GraphPreviewOut:
        """
        Count the items the program added or changed, as candidates over the draft, and wait for the figures.

        Each counted item's check id is kept for ``save``. A preview already running is ``graph_preview_running``;
        the builder does not wait for it.
        """
        nodes, edges = self._changed()
        if not nodes and not edges:
            raise DataburstUsageError("nothing to preview: no item was added or changed since the draft was read")
        waited = self._graph().preview(
            body=CandidatesPreview(of="candidates", revision=self.revision, nodes=nodes, edges=edges),
            project=self.project,
            wait=True,
            timeout=timeout,
            **_given(data_hub=self.data_hub),
        )
        preview = GraphPreviewOut.model_validate(waited.wait.status)
        self._checks = {}
        for counted in preview.figures.items if preview.figures else []:
            if counted.check_id is not None:
                self._checks.setdefault(counted.node, []).append(counted.check_id)
        return preview

    def save(self) -> GraphDraftOut:
        """
        Write the whole draft at the revision read, never forced; each changed node names its last preview's checks.

        A member who cannot publish writes their proposals. In an agent's chat the write is held for the member's
        approval. The builder keeps the revision it read: pull again to write more.
        """
        nodes, _ = self._changed()
        for node in nodes:
            if node.id in self._checks:
                node.check_ids = self._checks[node.id]
        document = self.document()
        return self._graph().push(
            nodes=document.nodes,
            edges=document.edges,
            revision=self.revision,
            schema_version=SCHEMA_VERSION,
            project=self.project,
            **_given(data_hub=self.data_hub),
        )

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
        self._nodes[id] = node
        return node

    def _changed(self) -> tuple[list[Node], list[GraphStatement]]:
        nodes = [node for node in self._nodes.values() if self._read.get(node.id) != _dump(node)]
        edges = [edge for edge in self._edges.values() if self._read.get(edge.id) != _dump(edge)]
        return nodes, edges

    def _graph(self) -> Any:  # noqa: ANN401 — the generated GraphResource
        if self._client is None:
            raise DataburstUsageError("this builder has no client: build it with GraphBuilder.pull(client)")
        return self._client.graph


def _dump(item: BaseModel) -> dict[str, Any]:
    return item.model_dump(mode="json", by_alias=True, exclude_unset=True)


def unknown_constructs(document: dict[str, Any]) -> list[str]:
    """
    Every key, kind or listed value of a graph document that the generated classes do not know, by its path.

    Read from the JSON, since a generated class drops a key it does not declare: writing such a document back
    would remove what the newer server stored there.
    """
    found: list[str] = []
    for name in ("schema_version", "nodes", "edges"):
        field = GraphDraftPush.model_fields[name]
        found += _unknown(document.get(name), field.annotation, name)
    return found


def _unknown(value: Any, annotation: Any, path: str) -> list[str]:  # noqa: ANN401, PLR0911
    if value is None:
        return []
    if annotation is type(None):
        return [path]
    origin = get_origin(annotation)
    if origin is typing.Annotated:
        inner, *metadata = get_args(annotation)
        discriminator = next((m.discriminator for m in metadata if getattr(m, "discriminator", None)), None)
        if discriminator is None:
            return _unknown(value, inner, path)
        return _variant(value, get_args(inner), discriminator, path)
    if origin in (Union, types.UnionType):
        return _member(value, [arg for arg in get_args(annotation) if arg is not type(None)], path)
    if origin is list:
        (item,) = get_args(annotation)
        return [
            problem
            for index, element in enumerate(value)
            for problem in _unknown(element, item, f"{path}[{_label(element, index)}]")
        ]
    if origin is dict:
        _, item = get_args(annotation)
        return [problem for key, element in value.items() for problem in _unknown(element, item, f"{path}.{key}")]
    if origin is Literal:
        return [] if value in get_args(annotation) else [f"{path} = {value!r}"]
    if isinstance(annotation, type) and issubclass(annotation, OpenStrEnum):
        return [] if value in {member.value for member in annotation} else [f"{path} = {value!r}"]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel) and isinstance(value, dict):
        fields = {field.alias or name: field for name, field in annotation.model_fields.items()}
        found = [f"{path}.{key}" for key in value if key not in fields]
        for key, field in fields.items():
            found += _unknown(value.get(key), field.annotation, f"{path}.{key}")
        return found
    return []


def _member(value: Any, members: list[Any], path: str) -> list[str]:  # noqa: ANN401
    """The problems of ``value`` read as the one member of a plain union its JSON type picks."""
    for member in members:
        origin = get_origin(member) or member
        if isinstance(value, dict) and isinstance(origin, type) and issubclass(origin, BaseModel | dict):
            return _unknown(value, member, path)
        if isinstance(value, list) and origin is list:
            return _unknown(value, member, path)
        if isinstance(value, str) and isinstance(origin, type) and issubclass(origin, OpenStrEnum):
            return _unknown(value, member, path)
    return []


def _variant(value: Any, members: tuple[Any, ...], discriminator: str, path: str) -> list[str]:  # noqa: ANN401
    tag = value.get(discriminator) if isinstance(value, dict) else None
    for member in members:
        if tag in get_args(member.model_fields[discriminator].annotation):
            return _unknown(value, member, path)
    return [f"{path}.{discriminator} = {tag!r}"]


def _label(element: Any, index: int) -> str:  # noqa: ANN401
    return element["id"] if isinstance(element, dict) and isinstance(element.get("id"), str) else str(index)
