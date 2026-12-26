"""
The business graph builder: a program changes a project's business graph with the generated classes.

How a builder is opened says what ``save`` writes. ``GraphBuilder.propose`` opens the live graph, or a proposal on
it, and ``save`` makes a proposal, or replaces that one; nothing goes live until it is published::

    g = GraphBuilder.propose(client)                 # the live graph, as you may read it
    revenue = g.get_node("revenue")
    revenue.words = [*(revenue.words or []), "turnover"]
    saved = g.save(title="Turnover means revenue", sources=[{"kind": "person", "words": "We call it turnover"}])
    client.graph_proposal.count(proposals=[{"id": saved.id, "digest": saved.digest}], wait=True)

A run of the project's study, and nobody else, opens the graph it works on with ``GraphBuilder.pull``: the live one
with the study's waiting proposals on it. Its ``save`` is one proposal, sent to the publishers at once::

    g = GraphBuilder.pull(client)                    # that graph, at the version it was read
    users = g.get_entity("person").mappings["map_users"]
    orders = g.entity("order", name="order").mapping("map_orders", table=GraphTable(kind="landed", name="orders"),
                                                     key=["id"])
    g.relationship("placed_by", name="placed by", of="order", mapping=orders,
                   value=GraphValue(column="user_id", cast="integer"), refers_to=users, cardinality="many_to_one")
    g.validate()                                     # every problem at once, nothing saved
    g.preview(timeout=600)                           # counts the changed items, unsaved; records their checks
                                                     # (or start_preview(), then collect_preview(id) once it ends)
    g.save()                                         # saves what changed since the version read

Each operator adds an item and takes the fields of the generated class it writes (``databurst_cli.models``), by
the same names; a nested shape is passed as its generated class. An item the builder already holds is changed
through ``get_node``, ``get_entity`` or ``get_statement``, by setting the generated class's fields. The builder
asks nothing again on its own: a refusal is raised as the server answered it, with its code, hint and details.
A builder is for one thread. ``state()`` keeps what it holds as JSON, and ``restore`` rebuilds it in a new process.
"""

from __future__ import annotations

import dataclasses
import re
from typing import TYPE_CHECKING, Any, Protocol, get_args

from pydantic import BaseModel, ValidationError

from databurst_cli.errors import (
    DataburstError,
    DataburstResponseInvalid,
    DataburstStateMismatch,
    DataburstUnknownCodeError,
    DataburstUsageError,
    DataburstWaitError,
    api_error,
)
from databurst_cli.graph_document import document_problems
from databurst_cli.graph_proposals import replacement, sourced, without
from databurst_cli.models.graph import (
    CandidatesPreview,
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
    GraphStudyPush,
)
from databurst_cli.models.shared import GraphPreviewOut
from databurst_cli.operation import Response
from databurst_cli.operations import graph as graph_ops
from databurst_cli.operations import graph_preview as graph_preview_ops
from databurst_cli.resource import call_values, wire_value
from databurst_cli.version import CLIENT_VERSION

if TYPE_CHECKING:
    from datetime import date, datetime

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
        GraphValidationOut,
        GraphValue,
        GraphWeekday,
        StudyGraphOut,
    )
    from databurst_cli.models.graph_proposal import GraphProposalSavedOut
    from databurst_cli.models.shared import GraphTable, MeasureFilter, MeasureType, MetricFormat
    from databurst_cli.operation import Operation
    from databurst_cli.resources.graph_preview import GraphPreviewResource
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
_RAW_PULL = dataclasses.replace(graph_ops.GRAPH_STUDY_PULL, response=Response(kind="json", model=None, shape="object"))
_RAW_FILE = dataclasses.replace(graph_ops.GRAPH_PULL, response=Response(kind="json", model=None, shape="object"))


class HasId(Protocol):
    @property
    def id(self) -> str: ...


@dataclasses.dataclass(frozen=True, slots=True)
class Previewed:
    """A finished preview: the server's answer, and the candidates it did not count."""

    answer: GraphPreviewOut
    #: The preview could not count every source the caller reads around; a publish needs a complete one.
    incomplete: bool
    #: Candidate items (nodes and mappings) the preview did not count, so they carry no check.
    uncounted: list[str]


@dataclasses.dataclass(frozen=True, slots=True)
class PreviewRunning:
    """A preview that has not ended: collect it again once it has."""

    preview_id: str
    started_at: datetime
    #: When the server gives up on it.
    deadline_at: datetime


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
    The graph a study works on, held in memory: the items read, and the ones the program added or changed.

    ``validate``, ``preview`` and ``save`` are the server's; the rest never leaves the program. Once ``save``
    succeeds the builder is spent: pull again to write more.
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
        #: By node: the node as the last preview counted it (without check ids), and the checks it answered.
        self._previewed: dict[str, tuple[dict[str, Any], list[str]]] = {}
        #: The preview this builder started and has not collected, and each candidate node as it counts it.
        self._started: tuple[str, dict[str, dict[str, Any]]] | None = None
        self._saved = False

    @classmethod
    def pull(cls, client: Databurst, *, project: str | None = None, data_hub: str | None = None) -> GraphBuilder:
        """The graph a run of the study works on, or the starter; later calls name its project and hub."""
        values = call_values(
            _RAW_PULL, {"project_id": project, "data_hub": data_hub}, project=project, idempotency_key=None
        )
        result = client.graph._session.call(_RAW_PULL, values)  # noqa: SLF001 — the pull's JSON, before it parses
        raw = result.raw
        document = {key: raw[key] for key in GraphDocument.model_fields if key in raw}
        problems = document_problems(document, GraphDocument)
        if not isinstance(raw.get("data_hub"), str):
            problems.append("data_hub: missing")
        parsed = _parsed(document, problems, _RAW_PULL, "The graph")
        return cls(
            client,
            revision=parsed.revision,
            project=result.project,
            data_hub=raw["data_hub"],
            nodes=parsed.nodes,
            edges=parsed.edges,
        )

    @staticmethod
    def propose(
        client: Databurst, *, proposal: str | None = None, project: str | None = None, data_hub: str | None = None
    ) -> ProposalBuilder:
        """The live graph as the caller reads it, or with ``proposal`` on it; ``save`` makes or replaces a proposal."""
        return ProposalBuilder.open(client, proposal=proposal, project=project, data_hub=data_hub)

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
        self._previewed.pop(id, None)

    def _adds(self, id: str) -> bool:
        return id not in self._read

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

    def document(self) -> GraphStudyPush:
        """The whole graph as a write sends it: the items read, with the program's over them."""
        return GraphStudyPush(
            schema_version=SCHEMA_VERSION,
            revision=self.revision,
            nodes=list(self._nodes.values()),
            edges=list(self._edges.values()),
        )

    def validate(self) -> GraphValidationOut:
        """Check the whole graph against the grammar, and save nothing; ``graph_invalid`` lists every problem."""
        document = self._checked_document()
        return self._call(
            "validate",
            nodes=document.nodes,
            edges=document.edges,
            revision=self.revision,
            schema_version=SCHEMA_VERSION,
        )

    def preview(self, *, timeout: float | None = None) -> Previewed:
        """
        Count the items the program added or changed, as candidates over the live graph, and wait for the figures.

        Each counted node's checks are kept for ``save``, with the node as counted; a preview that fails keeps
        none. A preview already running is ``graph_preview_running``: the builder does not wait for it.
        """
        started = self._start()
        try:
            waited = self._previews().get(
                preview_id=started.preview_id, project=self.project, wait=True, timeout=timeout
            )
        except DataburstError as exc:
            # The preview did start: the caller keeps its answer to collect or report it.
            exc.result = started
            raise
        return self._record(GraphPreviewOut.model_validate(waited.wait.status), self._collected())

    def start_preview(self) -> str:
        """Start counting the added and changed items as ``preview`` does, and answer the preview's id at once."""
        return self._start().preview_id

    def _start(self) -> GraphPreviewOut:
        self._checked_document()
        nodes, edges = self._changed()
        if not nodes and not edges:
            raise DataburstUsageError("nothing to preview: no item was added or changed since the graph was read")
        self._previewed = {}
        self._started = None
        started = self._call(
            "preview", body=CandidatesPreview(of="candidates", revision=self.revision, nodes=nodes, edges=edges)
        )
        self._started = (started.preview_id, {node.id: _rule(node) for node in nodes})
        return started

    def collect_preview(self, preview_id: str) -> Previewed | PreviewRunning:
        """
        Read the preview ``start_preview`` started, once, without waiting: its figures and checks, as ``preview``.

        A preview still running answers ``PreviewRunning``; one that failed raises the error its ``failure_code``
        names, with its ``cause``.
        """
        self.writable()
        if self._started is None or self._started[0] != preview_id:
            raise DataburstUsageError(
                f"this builder did not start preview {preview_id!r}, or already collected it: start_preview() first"
            )
        answer = self._previews().get(preview_id=preview_id, project=self.project)
        if answer.status == "running":
            return PreviewRunning(preview_id, answer.started_at, answer.deadline_at)
        if answer.status not in {"done", "failed"}:
            raise DataburstWaitError(
                f"{graph_preview_ops.GRAPH_PREVIEW_GET.command}: status is {str(answer.status)!r}, "
                "a state this CLI does not know",
                code="unexpected_wait_state",
                details={"state": str(answer.status)},
            )
        counted_as = self._collected()
        if answer.status == "failed":
            details = {"preview_id": preview_id, "cause": answer.cause}
            message = f"preview {preview_id} failed" + (f": {answer.cause}" if answer.cause else "")
            if answer.failure_code is None:
                raise DataburstResponseInvalid(f"{message}, with no failure_code", details=details)
            from databurst_cli.error_codes import EXCEPTIONS  # noqa: PLC0415 — loaded only on an error

            if answer.failure_code not in EXCEPTIONS:
                raise DataburstUnknownCodeError(f"{message} with {answer.failure_code}", details=details)
            raise api_error(answer.failure_code, message, details=details)
        return self._record(answer, counted_as)

    def state(self) -> dict[str, Any]:
        """
        What the builder holds, as JSON: the graph read, the program's items over it, and each previewed node's checks.

        ``restore`` rebuilds it only under the same clients and graph schema versions. A preview started and not
        collected is not kept: start it again after a restore.
        """
        self.writable()
        return {
            "clients_version": CLIENT_VERSION,
            "schema_version": SCHEMA_VERSION,
            "document": {
                **_dump(self.document()),
                "project": self.project,
                "data_hub": self.data_hub,
                "read": self._read,
            },
            "checks": {node: {"rule": rule, "check_ids": ids} for node, (rule, ids) in self._previewed.items()},
        }

    @classmethod
    def restore(cls, state: dict[str, Any], client: Databurst | None) -> GraphBuilder:
        """The builder ``state()`` kept; a damaged state, or one from another clients or schema version, is refused."""
        versions = {"clients_version": CLIENT_VERSION, "schema_version": SCHEMA_VERSION}
        if any(state.get(key) != value for key, value in versions.items()):
            raise DataburstStateMismatch(
                f"the builder state was saved by clients {state.get('clients_version')} with graph schema "
                f"{state.get('schema_version')}; this is clients {CLIENT_VERSION} with schema {SCHEMA_VERSION}",
                details={key: state.get(key) for key in versions} | {f"expected_{k}": v for k, v in versions.items()},
            )
        try:
            document = state["document"]
            parsed = GraphStudyPush.model_validate({key: document[key] for key in GraphDocument.model_fields})
            builder = cls(
                client,
                revision=parsed.revision,
                project=document["project"],
                data_hub=document["data_hub"],
                nodes=parsed.nodes,
                edges=parsed.edges,
            )
            builder._read = dict(document["read"])
            builder._previewed = {node: (kept["rule"], kept["check_ids"]) for node, kept in state["checks"].items()}
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise DataburstStateMismatch(
                f"the builder state is damaged ({type(exc).__name__}: {exc})", details={"error": type(exc).__name__}
            ) from None
        return builder

    def _collected(self) -> dict[str, dict[str, Any]]:
        """The started preview's candidate nodes as it counts them; the preview is no longer waiting."""
        assert self._started is not None
        counted_as = self._started[1]
        self._started = None
        return counted_as

    def _record(self, answer: GraphPreviewOut, counted_as: dict[str, dict[str, Any]]) -> Previewed:
        """Keep a finished preview's checks for ``save``, by node, with the node as the preview counted it."""
        items = answer.figures.items if answer.figures else []
        checks: dict[str, list[str]] = {}
        for counted in items:
            if counted.check_id is not None and counted.node in counted_as:
                checks.setdefault(counted.node, []).append(counted.check_id)
        self._previewed = {node: (counted_as[node], ids) for node, ids in checks.items()}
        seen = {counted.node for counted in items}
        uncounted = [counted.item for counted in items if counted.node in counted_as and not counted.counted]
        uncounted += [node for node in counted_as if node not in seen]
        incomplete = answer.figures.incomplete if answer.figures else True
        return Previewed(answer=answer, incomplete=incomplete, uncounted=uncounted)

    def save(self) -> StudyGraphOut:
        """
        Save the whole graph at the version read, never forced; each changed node names its last preview's checks.

        A node changed since the preview counted it is refused before anything is sent: preview again. A member
        who cannot publish writes their proposals; in an agent's chat the write is held for the member's approval.
        """
        document = self._checked_document()
        nodes, _ = self._changed()
        stale = [n.id for n in nodes if n.id in self._previewed and _rule(n) != self._previewed[n.id][0]]
        if stale:
            raise DataburstUsageError(
                f"changed since the preview counted them: {', '.join(stale)}; preview again, then save",
                details={"items": stale},
            )
        for node in nodes:
            if node.id in self._previewed:
                node.check_ids = self._previewed[node.id][1]
        saved = self._call(
            "push", nodes=document.nodes, edges=document.edges, revision=self.revision, schema_version=SCHEMA_VERSION
        )
        self._saved = True
        return saved

    def writable(self) -> None:
        """Raise when the builder already saved: what it holds is behind what it saved."""
        if self._saved:
            raise DataburstUsageError(
                f"this builder saved the graph read at version {self.revision}; pull again to write more"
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

    def _checked_document(self) -> GraphStudyPush:
        self.writable()
        document = self.document()
        problems = document_problems(_dump(document), GraphStudyPush)
        if problems:
            raise DataburstUsageError(
                f"the graph does not fit the contract: {'; '.join(problems)}", details={"problems": problems}
            )
        return document

    def _changed(self) -> tuple[list[Node], list[GraphStatement]]:
        nodes = [node for node in self._nodes.values() if self._read.get(node.id) != _dump(node)]
        edges = [edge for edge in self._edges.values() if self._read.get(edge.id) != _dump(edge)]
        return nodes, edges

    def _call(self, verb: str, **arguments: Any) -> Any:  # noqa: ANN401 — the generated method's answer
        """``client.graph.<verb>``, naming the project and data hub the pull resolved."""
        method = getattr(self._client_or_refuse().graph, verb)
        return method(**arguments, project=self.project, **_given(data_hub=self.data_hub))

    def _previews(self) -> GraphPreviewResource:
        return self._client_or_refuse().graph_preview

    def _client_or_refuse(self) -> Databurst:
        if self._client is None:
            raise DataburstUsageError("this builder has no client: build it with GraphBuilder.pull(client)")
        return self._client


def _study_only(method: str) -> Any:  # noqa: ANN401 — stands in for a method of any signature
    def refuse(*_: Any, **__: Any) -> None:  # noqa: ANN401
        raise DataburstUsageError(
            f"{method}() is for the project's study (GraphBuilder.pull). A proposal is checked whole by save(), "
            "and counted once it is saved: client.graph_proposal.count(proposals=[...], wait=True)"
        )

    return refuse


class ProposalBuilder(GraphBuilder):
    """
    The live graph, or a proposal on it, held in memory: ``save`` makes a proposal, or replaces the one it opened.

    It has the operators of ``GraphBuilder``. An item the program did not change is sent back as it was read, so only
    what it changed is proposed; what somebody published since is neither undone nor dropped.
    """

    def __init__(
        self,
        client: Databurst | None,
        *,
        file: dict[str, Any],
        project: str | None,
        opened: dict[str, Any] | None = None,
    ) -> None:
        document = file["document"]
        read = _parsed(document, document_problems(document | {"revision": 0}, GraphDocument), _RAW_FILE, "The graph")
        super().__init__(
            client, revision=0, project=project, data_hub=file["data_hub"], nodes=read.nodes, edges=read.edges
        )
        #: The live version it was read at; ``None`` when none is live.
        self.version: int | None = file["version"]
        #: The proposal it was opened on; ``None`` for the live graph alone.
        self.proposal: str | None = file["proposal"]
        self._token: str = file["token"]
        #: The proposal's title, sources and digest as they were read with the file.
        self._opened = opened
        self._as_read = {item["id"]: item for item in [*document["nodes"], *document["edges"]]}

    @classmethod
    def open(
        cls, client: Databurst, *, proposal: str | None, project: str | None, data_hub: str | None
    ) -> ProposalBuilder:
        # Before the file: a change between the two reads makes the digest old, and the save is refused.
        opened = None
        if proposal is not None:
            where = {} if data_hub is None else {"data_hub": data_hub}
            opened = wire_value(client.graph_proposal.get(proposal_id=proposal, project=project, **where))
        arguments = {"proposal": proposal, "data_hub": data_hub}
        values = call_values(_RAW_FILE, arguments, project=project, idempotency_key=None)
        result = client.graph._session.call(_RAW_FILE, values)  # noqa: SLF001 — the file's JSON, before it parses
        return cls(client, file=result.raw, project=result.project, opened=opened)

    def _adds(self, id: str) -> bool:
        items = self._opened["items"] if self._opened is not None else []
        return super()._adds(id) or any(each["item"] == id and each["change"] == "added" for each in items)

    def document(self) -> dict[str, Any]:  # type: ignore[override]
        """The whole graph as a save sends it: the items as they were read, with the program's changes."""
        return {
            "schema_version": SCHEMA_VERSION,
            "nodes": [self._sent(node) for node in self._nodes.values()],
            "edges": [self._sent(edge) for edge in self._edges.values()],
        }

    def _sent(self, item: Node | GraphStatement) -> dict[str, Any]:
        now = _dump(item)
        return self._as_read[item.id] if self._read.get(item.id) == now else now

    def save(  # type: ignore[override]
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
        proposals = self._client_or_refuse().graph_proposal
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

    validate = _study_only("validate")
    preview = _study_only("preview")
    start_preview = _study_only("start_preview")
    collect_preview = _study_only("collect_preview")
    state = _study_only("state")
    restore = _study_only("restore")


def _parsed(document: dict[str, Any], problems: list[str], op: Operation, what: str) -> GraphDocument:
    """``document`` as the generated classes, or ``response_invalid`` naming what they do not know."""
    if problems:
        raise DataburstResponseInvalid(
            f"{what} holds what this client does not know: {'; '.join(problems)}. Nothing was changed; "
            "upgrade databurst-cli before writing this graph.",
            details={"operation": op.operation_id, "problems": problems},
        )
    try:
        return GraphDocument.model_validate({"revision": 0, **document})
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        raise DataburstResponseInvalid(
            f"{what} does not fit this client's graph classes at {where} ({first['type']})",
            details={"operation": op.operation_id, "field": where, "error": first["type"]},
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


def _rule(node: BaseModel) -> dict[str, Any]:
    """A node as a preview counts it: without the check ids a save attaches."""
    return {key: value for key, value in _dump(node).items() if key != "check_ids"}
