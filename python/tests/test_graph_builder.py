"""The SDK's graph builder: its operators against the generated classes, and what each server call sends."""

from __future__ import annotations

import copy
import inspect
import json
from typing import get_args

import pytest
from conftest import PROJECT, SERVER, TOKEN, answer
from pydantic import TypeAdapter

from databurst_cli import Databurst
from databurst_cli.error_codes import DraftChangedError, GraphPreviewRunningError, GraphPreviewUnavailableError
from databurst_cli.errors import (
    DataburstResponseInvalid,
    DataburstStateMismatch,
    DataburstUsageError,
    DataburstWaitError,
)
from databurst_cli.graph_builder import Entity, GraphBuilder, Mapping, PreviewRunning
from databurst_cli.graph_document import SERVER_KEPT, document_problems
from databurst_cli.models.graph import (
    GraphDocument,
    GraphEntityBindingInput,
    GraphFromRole,
    GraphGap,
    GraphLeftOutValueInput,
    GraphMatchRule,
    GraphMetricPart,
    GraphOnePer,
    GraphParticipant,
    GraphRowScopeInput,
    GraphSourceLimit,
    GraphStatement,
    GraphStudyPush,
    GraphValue,
    StudyGraphOut,
)
from databurst_cli.models.shared import GraphTable, MeasureFilter
from databurst_cli.tokens import StaticToken

STUDY_GRAPH = f"/api/semantic/projects/{PROJECT}/graph/draft"
VALIDATE = f"{STUDY_GRAPH}/validate"
PREVIEW = f"/api/semantic/projects/{PROJECT}/graph/preview"
PREVIEW_ID = "pv-1"
PREVIEW_GET = f"/api/semantic/projects/{PROJECT}/graph/previews/{PREVIEW_ID}"

#: The grammar reference's canonical example: an example shop's people across its app, its payments and its CRM.
CANONICAL = {
    "schema_version": 1,
    "revision": 0,
    "nodes": [
        {
            "id": "person",
            "kind": "entity",
            "name": "person",
            "description": "Someone the business sells to, in any source.",
            "words": ["client"],
            "binding": {
                "mappings": [
                    {
                        "id": "map_users",
                        "table": {"kind": "landed", "name": "users"},
                        "key": ["id"],
                        "match": [
                            {
                                "id": "rule_users_email",
                                "attribute": "email",
                                "column": "email",
                                "normalize": "lower_trim",
                            }
                        ],
                    },
                    {
                        "id": "map_stripe",
                        "table": {"kind": "landed", "name": "stripe_customers"},
                        "key": ["id"],
                        "one_per": {"order": [{"column": "created", "direction": "desc"}]},
                        "match": [
                            {
                                "id": "rule_stripe_ref",
                                "column": "metadata_user_id",
                                "cast": "integer",
                                "references": "map_users",
                            },
                            {
                                "id": "rule_stripe_email",
                                "attribute": "email",
                                "column": "email",
                                "normalize": "lower_trim",
                            },
                        ],
                    },
                    {
                        "id": "map_hubspot",
                        "table": {"kind": "landed", "name": "hubspot_contacts"},
                        "key": ["id"],
                        "where": [{"column": "archived", "op": "=", "value": "false"}],
                        "match": [
                            {
                                "id": "rule_hubspot_email",
                                "attribute": "email",
                                "column": "email",
                                "normalize": "lower_trim",
                            }
                        ],
                    },
                ]
            },
        },
        {
            "id": "email",
            "kind": "attribute",
            "name": "email",
            "binding": {"of": "person", "mapping": "map_users", "value": {"column": "email"}},
        },
        {
            "id": "lifecycle_stage",
            "kind": "attribute",
            "name": "lifecycle stage",
            "binding": {"of": "person", "mapping": "map_hubspot", "value": {"column": "lifecyclestage"}},
        },
        {
            "id": "order",
            "kind": "entity",
            "name": "order",
            "binding": {
                "mappings": [{"id": "map_orders", "table": {"kind": "landed", "name": "orders"}, "key": ["id"]}]
            },
        },
        {
            "id": "placed_by",
            "kind": "relationship",
            "name": "placed by",
            "binding": {
                "of": "order",
                "mapping": "map_orders",
                "value": {"column": "user_id", "cast": "integer"},
                "refers_to": "map_users",
                "cardinality": "many_to_one",
            },
        },
        {
            "id": "buyer_email",
            "kind": "attribute",
            "name": "buyer's email",
            "binding": {"of": "order", "mapping": "map_users", "value": {"column": "email", "via": "placed_by"}},
        },
        {
            "id": "customer",
            "kind": "segment",
            "name": "customer",
            "words": ["member"],
            "binding": {
                "of": "person",
                "mapping": "map_stripe",
                "where": [{"column": "delinquent", "op": "=", "value": "false"}],
            },
        },
        {
            "id": "payment",
            "kind": "event",
            "name": "payment",
            "description": "A succeeded charge.",
            "gaps": [
                {
                    "sentence": "A payment happens at the charge's created time.",
                    "tag": "other",
                    "evidence": "stripe_charges has created and status columns",
                }
            ],
        },
        {"id": "revenue", "kind": "metric", "name": "revenue"},
        {"id": "gift_card", "kind": "concept", "name": "gift card"},
    ],
    "edges": [
        {
            "id": "st_gift_card_revenue",
            "subject": "gift_card",
            "relation": "excludes",
            "object": "revenue",
            "note": "A gift card is not a sale.",
        },
        {"id": "st_revenue_payment", "subject": "revenue", "relation": "measured_by", "object": "payment"},
        {"id": "st_customer_person", "subject": "customer", "relation": "is_a", "object": "person"},
    ],
}


def _study_graph(document: dict, revision: int = 4) -> dict:
    """``graph study-pull`` answering ``document``, read at version ``revision``."""
    return {
        **copy.deepcopy(document),
        "revision": revision,
        "data_hub": "hub-1",
        "hidden_parts": False,
        "left_out": [],
        "starter": False,
    }


def _client(server) -> Databurst:
    return Databurst(SERVER, StaticToken(TOKEN), project=PROJECT, http=server.client())


def _params(function) -> set[str]:
    return {name for name in inspect.signature(function).parameters if name != "self"}


def _fields(model) -> set[str]:
    return {field.alias or name for name, field in model.model_fields.items()}


def _node_variants() -> dict[str, type]:
    """Each node kind the contract's document takes, with its generated class."""
    (union,) = get_args(GraphStudyPush.model_fields["nodes"].annotation)
    members = get_args(get_args(union)[0])
    return {get_args(member.model_fields["kind"].annotation)[0]: member for member in members}


def _binding_model(model) -> type | None:
    """The binding class of a node class, ``None`` for a kind that never takes one."""
    members = [arg for arg in get_args(model.model_fields["binding"].annotation) if arg is not type(None)]
    return members[0] if members else None


def _canonical_with_operators() -> GraphBuilder:
    g = GraphBuilder(None, revision=0)
    person = g.entity(
        "person", name="person", description="Someone the business sells to, in any source.", words=["client"]
    )
    users = person.mapping("map_users", table=GraphTable(kind="landed", name="users"), key=["id"])
    users.match("rule_users_email", attribute="email", column="email", normalize="lower_trim")
    stripe = person.mapping(
        "map_stripe",
        table=GraphTable(kind="landed", name="stripe_customers"),
        key=["id"],
        one_per=GraphOnePer(order=[{"column": "created", "direction": "desc"}]),
    )
    stripe.match("rule_stripe_ref", column="metadata_user_id", cast="integer", references=users)
    stripe.match("rule_stripe_email", attribute="email", column="email", normalize="lower_trim")
    hubspot = person.mapping(
        "map_hubspot",
        table=GraphTable(kind="landed", name="hubspot_contacts"),
        key=["id"],
        where=[MeasureFilter(column="archived", op="=", value="false")],
    )
    hubspot.match("rule_hubspot_email", attribute="email", column="email", normalize="lower_trim")
    g.attribute("email", name="email", of=person, mapping=users, value=GraphValue(column="email"))
    g.attribute(
        "lifecycle_stage", name="lifecycle stage", of=person, mapping=hubspot, value=GraphValue(column="lifecyclestage")
    )
    order = g.entity("order", name="order")
    orders = order.mapping("map_orders", table=GraphTable(kind="landed", name="orders"), key=["id"])
    placed_by = g.relationship(
        "placed_by",
        name="placed by",
        of=order,
        mapping=orders,
        value=GraphValue(column="user_id", cast="integer"),
        refers_to=users,
        cardinality="many_to_one",
    )
    g.attribute(
        "buyer_email",
        name="buyer's email",
        of=order,
        mapping=users,
        value=GraphValue(column="email", via=placed_by.id),
    )
    customer = g.segment(
        "customer",
        name="customer",
        words=["member"],
        of=person,
        mapping=stripe,
        where=[MeasureFilter(column="delinquent", op="=", value="false")],
    )
    payment = g.event(
        "payment",
        name="payment",
        description="A succeeded charge.",
        gaps=[
            GraphGap(
                sentence="A payment happens at the charge's created time.",
                tag="other",
                evidence="stripe_charges has created and status columns",
            )
        ],
    )
    revenue = g.metric("revenue", name="revenue")
    gift_card = g.concept("gift_card", name="gift card")
    g.statement("st_gift_card_revenue", gift_card, "excludes", revenue, note="A gift card is not a sale.")
    g.statement("st_revenue_payment", revenue, "measured_by", payment)
    g.statement("st_customer_person", customer, "is_a", person)
    return g


class TestTheOperatorsAgreeWithTheGeneratedClasses:
    def test_every_node_kind_of_the_contract_has_an_operator_that_writes_it(self):
        g = GraphBuilder(None, revision=0)

        for kind in _node_variants():
            operator = getattr(g, kind, None)
            assert operator is not None, f"the contract has the node kind {kind!r} and the builder no operator for it"
            node = operator(f"a_{kind}", name=kind)
            assert (node.node if isinstance(node, Entity) else node).kind == kind

    @pytest.mark.parametrize("kind", sorted(_node_variants()))
    def test_a_kind_operator_takes_every_field_a_client_writes_and_nothing_else(self, kind):
        model = _node_variants()[kind]
        binding = _binding_model(model)
        expected = _fields(model) - SERVER_KEPT - {"kind", "binding"}
        if binding is GraphEntityBindingInput:
            expected |= _fields(binding) - {"mappings"}
        elif binding is not None:
            expected |= _fields(binding)

        assert _params(getattr(GraphBuilder, kind)) == expected

    def test_an_entity_takes_its_mappings_through_mapping_and_nothing_else(self):
        assert _fields(GraphEntityBindingInput) - _params(GraphBuilder.entity) == {"mappings"}
        assert _params(Entity.mapping) == _fields(GraphRowScopeInput) - {"match", "left_out", "limits"}
        assert _params(Mapping.update) == _fields(GraphRowScopeInput) - {"id", "match", "left_out", "limits"}

    @pytest.mark.parametrize(
        ("operator", "model"),
        [
            (Mapping.match, GraphMatchRule),
            (Mapping.leave_out, GraphLeftOutValueInput),
            (Mapping.limit, GraphSourceLimit),
        ],
    )
    def test_a_mapping_operator_takes_every_field_of_its_item(self, operator, model):
        assert _params(operator) == _fields(model)

    def test_a_statement_takes_every_field_a_client_writes(self):
        assert _params(GraphBuilder.statement) == _fields(GraphStatement) - SERVER_KEPT

    def test_the_operators_write_the_grammar_reference_example_exactly(self):
        document = _canonical_with_operators().document()

        assert isinstance(document, GraphStudyPush)
        sent = document.model_dump(mode="json", by_alias=True, exclude_unset=True)
        assert sent == CANONICAL

    def test_a_metric_over_several_events_and_an_event_timed_by_a_participant_are_written_as_the_grammar_has_them(self):
        g = GraphBuilder(None, revision=0)
        g.event(
            "line_sold",
            name="line sold",
            table=GraphTable(kind="landed", name="line_items"),
            key=["id"],
            at=GraphValue(from_role=GraphFromRole(role="sold_in", attribute="placed_at")),
            participants=[
                GraphParticipant(role="sold_in", value=GraphValue(column="order_id"), refers_to="map_orders")
            ],
        )
        g.metric(
            "net_revenue",
            name="revenue",
            type="sum",
            over_time="flow",
            parts=[GraphMetricPart(of="line_sold", sql="amount"), GraphMetricPart(of="refund_issued", sql="-amount")],
            currency="USD",
        )

        event, metric = g.document().model_dump(mode="json", by_alias=True, exclude_unset=True)["nodes"]

        assert event["binding"]["at"] == {"from_role": {"role": "sold_in", "attribute": "placed_at"}}
        assert metric["binding"] == {
            "type": "sum",
            "over_time": "flow",
            "parts": [{"of": "line_sold", "sql": "amount"}, {"of": "refund_issued", "sql": "-amount"}],
            "currency": "USD",
        }


_READ_NODES = TypeAdapter(StudyGraphOut.model_fields["nodes"].annotation)
_READ_EDGES = TypeAdapter(StudyGraphOut.model_fields["edges"].annotation)


def _as_read(document: dict, kept: dict[str, dict]) -> dict:
    """
    ``document`` as the study's read answers it: every field its generated read classes declare, nulls and defaults
    included, with the server-kept fields ``kept`` gives by item id (an item it does not name gets plain ones).
    """
    nodes = _READ_NODES.dump_python(_READ_NODES.validate_python(document["nodes"]), mode="json")
    edges = _READ_EDGES.dump_python(_READ_EDGES.validate_python(document["edges"]), mode="json")
    for item in nodes + edges:
        plain = {"author": "u-1", "origin": "cli", "check_ids": [], "evidence_tables": [], "learning_id": None}
        plain |= {"private_to": None, "proposed_by": None}
        if "kind" in item:
            plain["state"] = "concept" if item["kind"] == "concept" else "bound" if item["binding"] else "described"
        item.update({key: value for key, value in (plain | kept.get(item["id"], {})).items() if key in item})
    return {**document, "nodes": nodes, "edges": edges}


READ = _as_read(
    CANONICAL,
    {
        "email": {
            "check_ids": ["chk_email"],
            "evidence_tables": [{"kind": "landed", "name": "users", "data_hub": None}],
            "origin": "agent_step",
        },
        "customer": {"proposed_by": "u-2", "private_to": "u-2", "learning_id": "5b0f0c1e-0000-4000-8000-000000000001"},
    },
)
STARTER = _as_read(
    {
        "schema_version": 1,
        "revision": 0,
        "nodes": [
            {
                "id": "person",
                "kind": "entity",
                "name": "person",
                "description": "Someone the business sells to, in any source.",
            }
        ],
        "edges": [],
    },
    {"person": {"author": None, "origin": None}},
)


class TestTheStudysGraphAsTheServerAnswersIt:
    @pytest.mark.parametrize(("read", "starter"), [(READ, False), (STARTER, True)], ids=["live", "starter"])
    def test_a_graph_pulled_and_not_edited_is_sent_back_field_for_field(self, server, read, starter):
        server.on(
            "GET", STUDY_GRAPH, answer(200, {**_study_graph(read, revision=read["revision"]), "starter": starter})
        )
        server.on("POST", VALIDATE, answer(200, {"data_hub": "hub-1", "nodes": {}}))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            document = g.document().model_dump(mode="json", by_alias=True, exclude_unset=True)
            g.validate()

        assert document == {key: read[key] for key in ("schema_version", "revision", "nodes", "edges")}
        sent = json.loads(server.calls("POST", VALIDATE)[0].content)
        assert (sent["nodes"], sent["edges"]) == (read["nodes"], read["edges"])

    def test_the_read_shape_has_the_server_kept_fields_and_the_binding_nulls(self):
        email = next(node for node in READ["nodes"] if node["id"] == "email")

        assert set(email) >= SERVER_KEPT
        assert email["binding"]["value"]["money"] is None
        assert email["binding"]["stages"] is None


class TestTheDocumentCheck:
    def _pull_refused(self, server, document) -> DataburstResponseInvalid:
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(document)))
        with _client(server) as client, pytest.raises(DataburstResponseInvalid) as caught:
            GraphBuilder.pull(client)
        return caught.value

    def test_an_unknown_key_in_a_mapping_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(READ)
        document["nodes"][0]["binding"]["mappings"][0]["sample"] = {"rows": 10}

        refused = self._pull_refused(server, document)

        assert refused.details["problems"] == ["nodes[person].binding.mappings[map_users].sample: unknown key"]
        assert "upgrade" in refused.message

    def test_an_unknown_key_in_a_value_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(READ)
        document["nodes"][1]["binding"]["value"]["tree"] = {"parent": "manager_id"}

        refused = self._pull_refused(server, document)

        assert refused.details["problems"] == ["nodes[email].binding.value.tree: unknown key"]

    def test_an_unknown_node_kind_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(READ)
        document["nodes"].append({"id": "season_pass", "kind": "subscription", "name": "season pass"})

        refused = self._pull_refused(server, document)

        assert refused.details["problems"] == ["nodes[season_pass].kind: unknown kind 'subscription'"]

    def test_an_unknown_value_of_a_listed_construct_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(READ)
        document["nodes"][0]["binding"]["mappings"][0]["match"][0]["normalize"] = "phonetic"

        refused = self._pull_refused(server, document)

        assert refused.details["problems"] == [
            "nodes[person].binding.mappings[map_users].match[rule_users_email].normalize: unknown value 'phonetic'"
        ]

    def test_a_schema_version_the_client_does_not_know_stops_the_pull(self, server):
        refused = self._pull_refused(server, {**READ, "schema_version": 2})

        assert refused.details["problems"] == ["schema_version: unknown value 2"]

    def test_a_binding_on_a_kind_that_takes_none_stops_the_pull(self, server):
        document = copy.deepcopy(READ)
        document["nodes"][-1]["binding"] = {"of": "person"}

        refused = self._pull_refused(server, document)

        assert refused.details["problems"] == ["nodes[gift_card].binding: takes no value"]

    def test_a_value_the_server_keeps_is_read_back_whatever_this_client_knows_of_it(self, server):
        document = copy.deepcopy(READ)
        email = document["nodes"][1]
        email["origin"] = "import"
        email["state"] = "archived"
        email["evidence_tables"] = [{"kind": "federated", "name": "users", "data_hub": None, "region": "eu"}]
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(document)))

        with _client(server) as client:
            g = GraphBuilder.pull(client)

        sent = g.document().model_dump(mode="json", by_alias=True, exclude_unset=True)
        assert (sent["nodes"][1]["origin"], sent["nodes"][1]["state"]) == ("import", "archived")

    def test_every_problem_of_a_file_is_named_at_once(self):
        document = copy.deepcopy(CANONICAL)
        document["revision"] = "3"
        document["force"] = True
        document["nodes"][0]["binding"]["mappings"][0]["match"][0]["normalize"] = "phonetic"
        document["nodes"][1]["name"] = None
        del document["nodes"][2]["name"]
        document["nodes"][3]["binding"]["mappings"][0]["key"] = "id"
        document["edges"][0]["valid_from"] = "last june"
        document["nodes"][1]["origin"] = 7

        assert document_problems(document, GraphDocument) == [
            "force: unknown key",
            "edges[st_gift_card_revenue].valid_from: expected date, got string",
            "nodes[person].binding.mappings[map_users].match[rule_users_email].normalize: unknown value 'phonetic'",
            "nodes[email].name: null where a value is required",
            "nodes[email].origin: expected string, got integer",
            "nodes[lifecycle_stage].name: missing",
            "nodes[order].binding.mappings[map_orders].key: expected array, got string",
            "revision: expected integer, got string",
        ]

    @pytest.mark.parametrize(("revision", "sent_as"), [("3", "string"), (3.0, "number"), (True, "boolean")])
    def test_a_revision_is_never_coerced(self, revision, sent_as):
        problems = document_problems({**CANONICAL, "revision": revision}, GraphDocument)

        assert problems == [f"revision: expected integer, got {sent_as}"]

    def test_a_write_is_checked_against_its_own_shape(self):
        assert document_problems({**CANONICAL, "force": False}, GraphStudyPush) == []
        assert document_problems({**CANONICAL, "force": False}, GraphDocument) == ["force: unknown key"]


def _figures(items: list[dict]) -> dict:
    return {
        "change_kind": "additive",
        "entities": [],
        "incomplete": False,
        "items": items,
        "match_shares": [],
        "names_taken": [],
        "outliers": [],
        "publish_blocked_by": [],
        "uncounted_sources": 0,
    }


def _preview(status: str, figures: dict | None = None) -> dict:
    return {
        "cause": None,
        "deadline_at": "2026-12-11T10:15:00Z",
        "started_by_you": True,
        "failure_code": None,
        "figures": figures,
        "finished_at": None if status == "running" else "2026-12-11T10:05:00Z",
        "hidden_parts": False,
        "of": "candidates",
        "preview_id": PREVIEW_ID,
        "started_at": "2026-12-11T10:00:00Z",
        "status": status,
        "version": None,
    }


def _counted(item: str, node: str, check_id: str) -> dict:
    return {
        "built": True,
        "change": "additive",
        "check_id": check_id,
        "counted": True,
        "counts": {"rows": 120},
        "detail": None,
        "item": item,
        "node": node,
        "reason": None,
    }


def _saved(body: dict) -> dict:
    return _study_graph(body, revision=5)


def _add_orders_and_a_buyer_segment(g: GraphBuilder) -> None:
    """A program's turn: a mapping on the pulled ``order`` entity and a new segment of buyers."""
    order = g.get_entity("order")
    order.mapping("map_shop_orders", table=GraphTable(kind="landed", name="shop_orders"), key=["order_id"])
    g.segment(
        "buyer",
        name="buyer",
        of="person",
        mapping="map_stripe",
        where=[MeasureFilter(column="delinquent", op="=", value="false")],
    )


class TestTheServerCalls:
    def test_validate_sends_the_whole_document_at_the_revision_it_read(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(CANONICAL)))
        server.on("POST", VALIDATE, answer(200, {"data_hub": "hub-1", "nodes": {"buyer": "bound"}}))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            checked = g.validate()

        assert checked.nodes["buyer"] == "bound"
        sent = json.loads(server.calls("POST", VALIDATE)[0].content)
        assert (sent["revision"], sent["schema_version"]) == (4, 1)
        assert [node["id"] for node in sent["nodes"]] == [node["id"] for node in CANONICAL["nodes"]] + ["buyer"]
        assert sent["edges"] == CANONICAL["edges"]

    def test_preview_sends_only_the_changed_items_as_candidates_and_waits_for_the_figures(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(CANONICAL)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("map_shop_orders", "order", "chk_orders"), _counted("buyer", "buyer", "chk_buyer")]
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", _figures(counted))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            preview = g.preview(timeout=60)

        assert (preview.answer.status, preview.incomplete, preview.uncounted) == ("done", False, [])
        assert [item.check_id for item in preview.answer.figures.items] == ["chk_orders", "chk_buyer"]
        sent = json.loads(server.calls("POST", PREVIEW)[0].content)
        assert (sent["of"], sent["revision"], sent["edges"]) == ("candidates", 4, [])
        assert [node["id"] for node in sent["nodes"]] == ["order", "buyer"]
        assert [m["id"] for m in sent["nodes"][0]["binding"]["mappings"]] == ["map_orders", "map_shop_orders"]

    def test_save_writes_the_whole_graph_with_the_previews_checks_on_the_changed_items_only(self, server):
        pulled = copy.deepcopy(CANONICAL)
        pulled["nodes"][1]["check_ids"] = ["chk_email_old"]
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(pulled)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("map_shop_orders", "order", "chk_orders"), _counted("buyer", "buyer", "chk_buyer")]
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", _figures(counted))))
        server.on("PUT", STUDY_GRAPH, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            g.preview(timeout=60)
            saved = g.save()

        assert saved.revision == 5
        (put,) = server.calls("PUT", STUDY_GRAPH)
        sent = json.loads(put.content)
        assert (sent["revision"], sent["schema_version"]) == (4, 1)
        assert "force" not in sent
        nodes = {node["id"]: node for node in sent["nodes"]}
        assert list(nodes) == [node["id"] for node in CANONICAL["nodes"]] + ["buyer"]
        assert nodes["order"]["check_ids"] == ["chk_orders"]
        assert nodes["buyer"]["check_ids"] == ["chk_buyer"]
        assert nodes["email"]["check_ids"] == ["chk_email_old"]
        assert "check_ids" not in nodes["person"]
        assert sent["edges"] == CANONICAL["edges"]

    def test_save_without_a_preview_sends_no_check_ids(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(CANONICAL)))
        server.on("PUT", STUDY_GRAPH, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            g.concept("loyalty", name="loyalty")
            g.save()

        sent = json.loads(server.calls("PUT", STUDY_GRAPH)[0].content)
        assert all("check_ids" not in node for node in sent["nodes"])
        assert sent["nodes"][-1] == {"id": "loyalty", "kind": "concept", "name": "loyalty"}

    def test_preview_with_nothing_changed_is_refused_before_anything_is_sent(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(CANONICAL)))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            with pytest.raises(DataburstUsageError, match="nothing to preview"):
                g.preview()

        assert server.calls("POST", PREVIEW) == []


class TestARefusalSurfacesAsTheServerAnsweredIt:
    def test_a_running_preview_is_raised_after_one_request_with_its_code_hint_and_details(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(CANONICAL)))
        server.on(
            "POST",
            PREVIEW,
            answer(
                409,
                {
                    "detail": "A preview of this project is running.",
                    "code": "graph_preview_running",
                    "preview_id": "pv-0",
                    "started_at": "2026-12-11T09:58:00Z",
                },
            ),
        )

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            g.concept("loyalty", name="loyalty")
            with pytest.raises(GraphPreviewRunningError) as caught:
                g.preview()

        assert len(server.calls("POST", PREVIEW)) == 1
        assert caught.value.hint == "Wait for the running preview to finish, then start yours."
        assert caught.value.details == {"preview_id": "pv-0", "started_at": "2026-12-11T09:58:00Z"}

    def test_a_refusal_with_retry_after_s_is_raised_after_one_request_carrying_it(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(CANONICAL)))
        server.on(
            "POST",
            PREVIEW,
            answer(
                503,
                {
                    "detail": "The preview could not read what it counts.",
                    "code": "graph_preview_unavailable",
                    "cause": "elt_unavailable",
                    "retry_after_s": 30,
                },
            ),
        )

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            g.concept("loyalty", name="loyalty")
            with pytest.raises(GraphPreviewUnavailableError) as caught:
                g.preview()

        assert len(server.calls("POST", PREVIEW)) == 1
        assert caught.value.details["retry_after_s"] == 30
        assert caught.value.recovery.max_retries == 1

    def test_a_graph_that_moved_is_raised_after_one_write(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(CANONICAL)))
        server.on(
            "PUT",
            STUDY_GRAPH,
            answer(
                409,
                {
                    "detail": "The draft changed since you read it.",
                    "code": "draft_changed",
                    "revision": 6,
                    "changed_by": "u-2",
                    "changed_at": "2026-12-11T10:01:00Z",
                },
            ),
        )

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            g.concept("loyalty", name="loyalty")
            with pytest.raises(DraftChangedError) as caught:
                g.save()

        assert len(server.calls("PUT", STUDY_GRAPH)) == 1
        assert caught.value.details["revision"] == 6


def _uncounted(item: str, node: str) -> dict:
    return {**_counted(item, node, "unused"), "check_id": None, "counted": False, "counts": {}}


class TestAnItemIsAddedOnceAndChangedInPlace:
    @pytest.mark.parametrize(
        "write",
        [
            lambda g: g.concept("email", name="email"),
            lambda g: g.entity("person", name="person"),
            lambda g: g.statement("st_customer_person", "customer", "is_a", "person"),
            lambda g: g.get_entity("person").mapping("map_users", table=GraphTable(kind="landed", name="users")),
            lambda g: g.get_entity("person").mappings["map_users"].match("rule_users_email", column="email"),
        ],
        ids=["node", "entity", "statement", "mapping", "match rule"],
    )
    def test_an_operator_refuses_an_id_the_builder_holds_and_changes_nothing(self, server, write):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        with _client(server) as client:
            g = GraphBuilder.pull(client)
            before = g.document().model_dump(mode="json", exclude_unset=True)

            with pytest.raises(DataburstUsageError, match=r"already (has|holds)"):
                write(g)

        assert g.document().model_dump(mode="json", exclude_unset=True) == before

    def test_update_changes_a_mapping_and_keeps_its_rules_and_values_left_out(self, server):
        read = copy.deepcopy(READ)
        users = read["nodes"][0]["binding"]["mappings"][0]
        users["left_out"] = [{"id": "lo_shared_inbox", "rule": "rule_users_email", "reason": "shared", "hash": "ab12"}]
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(read)))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            g.get_entity("person").mappings["map_users"].update(key=["user_id"], one_per={"order": []})

        sent = g.document().model_dump(mode="json", exclude_unset=True)["nodes"][0]["binding"]["mappings"][0]
        assert {**sent, "key": users["key"], "one_per": users["one_per"]} == users
        assert (sent["key"], sent["one_per"]) == (["user_id"], {"order": []})

    def test_an_item_the_graph_does_not_hold_is_a_named_error(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        with _client(server) as client:
            g = GraphBuilder.pull(client)

        for read in (g.get_node, g.get_entity):
            with pytest.raises(DataburstUsageError, match="has no item 'nobody'") as missing:
                read("nobody")
            assert f"GraphBuilder.propose(client, proposal=\"gp_...\", project='{PROJECT}')" in str(missing.value)
            assert f"client.graph.study_progress(project='{PROJECT}')" in str(missing.value)
            assert 'content=[{"id": "nobody", "add": {"binding.mappings": [...]}}]' in str(missing.value)
            assert str(missing.value).endswith("If nothing adds it yet, add it as new.")
        with pytest.raises(DataburstUsageError, match="'email' is a attribute, not an entity"):
            g.get_entity("email")
        with pytest.raises(DataburstUsageError, match="has no item 'st_nobody'") as missing:
            g.get_statement("st_nobody")
        assert "mappings" not in str(missing.value), "a statement has no tables"

    def test_an_item_that_is_there_already_is_named_with_the_call_that_goes_on_with_it(self, server):
        read = copy.deepcopy(READ)
        read["nodes"].append({"id": "company", "kind": "entity", "name": "company"})
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(read)))
        with _client(server) as client:
            g = GraphBuilder.pull(client)

        add = r"has 'person'\. Add to it: graph\.get_entity\(\"person\"\)\.mapping"
        with pytest.raises(DataburstUsageError, match=add):
            g.entity("person", name="person")
        with pytest.raises(DataburstUsageError, match="has 'company', with no table yet"):
            g.entity("company", name="company")
        with pytest.raises(DataburstUsageError, match=r"has 'email'\. Change it: graph\.get_node\(\"email\"\)"):
            g.concept("email", name="email")
        g.get_entity("company").mapping("map_companies", table=GraphTable(kind="landed", name="companies"), key=["id"])


class TestTheChecksASaveNames:
    def test_a_node_changed_after_the_preview_counted_it_is_refused_before_the_write(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("map_shop_orders", "order", "chk_orders"), _counted("buyer", "buyer", "chk_buyer")]
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", _figures(counted))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            g.preview(timeout=60)
            g.get_node("buyer").binding.where = [MeasureFilter(column="delinquent", op="=", value="true")]
            with pytest.raises(DataburstUsageError, match="changed since the preview counted them: buyer") as caught:
                g.save()

        assert caught.value.details == {"items": ["buyer"]}
        assert server.calls("PUT", STUDY_GRAPH) == []

    def test_a_failed_preview_leaves_no_checks_of_an_earlier_one(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        refused = {"detail": "A preview of this project is running.", "code": "graph_preview_running"}
        server.on("POST", PREVIEW, answer(202, _preview("running")), answer(409, refused))
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", _figures([_counted("buyer", "buyer", "chk_1")]))))
        server.on("PUT", STUDY_GRAPH, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            g.preview(timeout=60)
            g.get_node("buyer").description = "Pays on time."
            with pytest.raises(GraphPreviewRunningError):
                g.preview(timeout=60)
            g.save()

        nodes = {node["id"]: node for node in json.loads(server.calls("PUT", STUDY_GRAPH)[0].content)["nodes"]}
        assert "check_ids" not in nodes["buyer"]

    def test_an_incomplete_preview_names_the_candidates_it_did_not_count(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        figures = {
            **_figures([_counted("map_shop_orders", "order", "chk_orders"), _uncounted("buyer", "buyer")]),
            "incomplete": True,
            "uncounted_sources": 1,
        }
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", figures)))
        server.on("PUT", STUDY_GRAPH, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            preview = g.preview(timeout=60)
            g.save()

        assert (preview.incomplete, preview.uncounted) == (True, ["buyer"])
        nodes = {node["id"]: node for node in json.loads(server.calls("PUT", STUDY_GRAPH)[0].content)["nodes"]}
        assert (nodes["order"]["check_ids"], "check_ids" in nodes["buyer"]) == (["chk_orders"], False)


class TestTheBuilderAfterItsPull:
    def test_later_calls_name_the_project_and_data_hub_the_pull_resolved(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", VALIDATE, answer(200, {"data_hub": "hub-1", "nodes": {}}))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            g.validate()

        (pull,) = server.calls("GET", STUDY_GRAPH)
        (validate,) = server.calls("POST", VALIDATE)
        assert "data_hub" not in pull.url.params
        assert validate.url.params["data_hub"] == "hub-1"
        assert (g.project, g.data_hub) == (PROJECT, "hub-1")

    def test_a_saved_builder_refuses_every_further_call_and_write(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("PUT", STUDY_GRAPH, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            person = g.get_entity("person")
            g.concept("loyalty", name="loyalty")
            g.save()
            writes = [
                g.validate,
                g.preview,
                g.save,
                lambda: g.concept("tier", name="tier"),
                lambda: person.mapping("map_more", table=GraphTable(kind="landed", name="more")),
                lambda: person.mappings["map_users"].update(key=["user_id"]),
            ]
            for write in writes:
                with pytest.raises(DataburstUsageError, match="saved the graph read at version 4; pull again"):
                    write()

        assert len(server.calls("PUT", STUDY_GRAPH)) == 1

    def test_a_value_the_contract_does_not_list_is_refused_before_anything_is_sent(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            users = g.get_entity("person").mappings["map_users"]
            users.match("rule_users_phone", attribute="phone", column="phone", normalize="phonetic")
            with pytest.raises(DataburstUsageError) as caught:
                g.validate()

        assert caught.value.details["problems"] == [
            "nodes[person].binding.mappings[map_users].match[rule_users_phone].normalize: unknown value 'phonetic'"
        ]
        assert server.calls("POST", VALIDATE) == []


class TestAPreviewInSteps:
    def test_start_answers_the_preview_id_after_one_request_without_waiting(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            preview_id = g.start_preview()

        assert preview_id == PREVIEW_ID
        assert (len(server.calls("POST", PREVIEW)), server.calls("GET", PREVIEW_GET)) == (1, [])

    def test_collect_before_the_preview_ends_answers_not_finished_after_one_read(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        server.on("GET", PREVIEW_GET, answer(200, _preview("running")))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            collected = g.collect_preview(g.start_preview())

        assert isinstance(collected, PreviewRunning)
        assert (collected.preview_id, collected.started_at.isoformat()) == (PREVIEW_ID, "2026-12-11T10:00:00+00:00")
        assert len(server.calls("GET", PREVIEW_GET)) == 1

    def test_collect_records_each_items_check_ids_for_the_save(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("map_shop_orders", "order", "chk_orders"), _counted("buyer", "buyer", "chk_buyer")]
        server.on(
            "GET", PREVIEW_GET, answer(200, _preview("running")), answer(200, _preview("done", _figures(counted)))
        )
        server.on("PUT", STUDY_GRAPH, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            preview_id = g.start_preview()
            assert isinstance(g.collect_preview(preview_id), PreviewRunning)
            collected = g.collect_preview(preview_id)
            g.save()

        assert (collected.answer.status, collected.incomplete, collected.uncounted) == ("done", False, [])
        nodes = {node["id"]: node for node in json.loads(server.calls("PUT", STUDY_GRAPH)[0].content)["nodes"]}
        assert (nodes["order"]["check_ids"], nodes["buyer"]["check_ids"]) == (["chk_orders"], ["chk_buyer"])

    def test_a_failed_preview_raises_its_failure_code_and_keeps_no_checks(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        failed = {**_preview("failed"), "failure_code": "graph_preview_unavailable", "cause": "warehouse_timeout"}
        server.on("GET", PREVIEW_GET, answer(200, failed))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            preview_id = g.start_preview()
            with pytest.raises(GraphPreviewUnavailableError) as caught:
                g.collect_preview(preview_id)

        assert caught.value.code == "graph_preview_unavailable"
        assert caught.value.details == {"preview_id": PREVIEW_ID, "cause": "warehouse_timeout"}
        assert g.state()["checks"] == {}

    def test_a_status_this_client_does_not_know_is_refused_and_the_preview_stays_collectable(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("buyer", "buyer", "chk_buyer")]
        server.on("GET", PREVIEW_GET, answer(200, _preview("queued")), answer(200, _preview("done", _figures(counted))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            preview_id = g.start_preview()
            with pytest.raises(DataburstWaitError) as caught:
                g.collect_preview(preview_id)
            collected = g.collect_preview(preview_id)

        assert (caught.value.code, caught.value.details) == ("unexpected_wait_state", {"state": "queued"})
        assert g.state()["checks"]["buyer"]["check_ids"] == ["chk_buyer"]
        assert collected.answer.status == "done"

    def test_a_preview_that_does_not_end_in_time_keeps_the_started_preview_on_its_error(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        server.on("GET", PREVIEW_GET, answer(200, _preview("running")))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            with pytest.raises(DataburstWaitError) as caught:
                g.preview(timeout=0)

        assert (caught.value.code, caught.value.result.preview_id) == ("wait_pending", PREVIEW_ID)

    def test_collect_of_a_preview_this_builder_did_not_start_is_refused_before_anything_is_sent(self, server):
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            with pytest.raises(DataburstUsageError, match="did not start preview 'pv-0'"):
                g.collect_preview("pv-0")

        assert server.calls("GET", f"/api/semantic/projects/{PROJECT}/graph/previews/pv-0") == []


class TestTheBuildersState:
    def _previewed(self, server, client) -> GraphBuilder:
        server.on("GET", STUDY_GRAPH, answer(200, _study_graph(READ)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("map_shop_orders", "order", "chk_orders"), _counted("buyer", "buyer", "chk_buyer")]
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", _figures(counted))))
        g = GraphBuilder.pull(client)
        _add_orders_and_a_buyer_segment(g)
        g.preview(timeout=60)
        return g

    def test_a_restored_builder_saves_what_the_first_would_have_with_its_checks(self, server):
        server.on("PUT", STUDY_GRAPH, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = self._previewed(server, client)
            state = json.loads(json.dumps(g.state()))
            g.save()
            restored = GraphBuilder.restore(state, client)
            restored.save()

        first, second = (json.loads(call.content) for call in server.calls("PUT", STUDY_GRAPH))
        assert second == first
        assert set(state) == {"clients_version", "schema_version", "document", "checks"}
        assert state["checks"]["buyer"]["check_ids"] == ["chk_buyer"]

    def test_a_restored_builder_still_refuses_a_node_changed_since_its_preview(self, server):
        with _client(server) as client:
            g = self._previewed(server, client)
            restored = GraphBuilder.restore(g.state(), client)
            restored.get_node("buyer").description = "Pays on time."
            with pytest.raises(DataburstUsageError, match="changed since the preview counted them: buyer"):
                restored.save()

        assert server.calls("PUT", STUDY_GRAPH) == []

    @pytest.mark.parametrize(
        "damage",
        [
            lambda state: state.pop("document"),
            lambda state: state["document"].pop("read"),
            lambda state: state["document"]["nodes"].append({"id": "x", "kind": "not_a_kind"}),
            lambda state: state.update(checks=["buyer"]),
        ],
    )
    def test_a_damaged_state_is_refused_with_its_code(self, server, damage):
        with _client(server) as client:
            state = json.loads(json.dumps(self._previewed(server, client).state()))
            damage(state)
            with pytest.raises(DataburstStateMismatch, match="damaged"):
                GraphBuilder.restore(state, client)

    @pytest.mark.parametrize(("key", "value"), [("clients_version", "0.0.1"), ("schema_version", 2)])
    def test_a_state_from_another_version_is_refused(self, server, key, value):
        with _client(server) as client:
            state = {**self._previewed(server, client).state(), key: value}
            with pytest.raises(DataburstStateMismatch) as caught:
                GraphBuilder.restore(state, client)

        assert caught.value.code == "graph_state_mismatch"
        assert caught.value.details[key] == value
