"""The SDK's graph builder: its operators against the generated classes, and what each server call sends."""

from __future__ import annotations

import copy
import inspect
import json
from typing import get_args

import pytest
from conftest import PROJECT, SERVER, TOKEN, answer

from databurst_cli import Databurst
from databurst_cli.error_codes import DraftChangedError, GraphPreviewRunningError, GraphPreviewUnavailableError
from databurst_cli.errors import DataburstResponseInvalid, DataburstUsageError
from databurst_cli.graph_builder import Entity, GraphBuilder, Mapping
from databurst_cli.models.graph import (
    GraphDraftPush,
    GraphEntityBindingInput,
    GraphLeftOutValueInput,
    GraphRowScopeInput,
)
from databurst_cli.models.shared import (
    GraphGap,
    GraphMatchRule,
    GraphOnePer,
    GraphSourceLimit,
    GraphStatement,
    GraphTable,
    GraphValue,
    MeasureFilter,
)
from databurst_cli.tokens import StaticToken

DRAFT = f"/api/semantic/projects/{PROJECT}/graph/draft"
VALIDATE = f"{DRAFT}/validate"
PREVIEW = f"/api/semantic/projects/{PROJECT}/graph/preview"
PREVIEW_ID = "pv-1"
PREVIEW_GET = f"/api/semantic/projects/{PROJECT}/graph/previews/{PREVIEW_ID}"

#: Fields the server keeps on every item: a document's values for them are ignored on write.
SERVER_KEPT = {"author", "check_ids", "evidence_tables", "learning_id", "origin", "private_to", "proposed_by", "state"}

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


def _draft(document: dict, revision: int = 4) -> dict:
    """``GET /graph/draft`` answering ``document`` at ``revision``."""
    return {
        **copy.deepcopy(document),
        "revision": revision,
        "data_hub": "hub-1",
        "hidden_parts": False,
        "left_out": [],
        "member_names": None,
        "preview": None,
        "starter": False,
        "updated_at": None,
        "updated_by": None,
    }


def _client(server) -> Databurst:
    return Databurst(SERVER, StaticToken(TOKEN), project=PROJECT, http=server.client())


def _params(function) -> set[str]:
    return {name for name in inspect.signature(function).parameters if name != "self"}


def _fields(model) -> set[str]:
    return {field.alias or name for name, field in model.model_fields.items()}


def _node_variants() -> dict[str, type]:
    """Each node kind the contract's document takes, with its generated class."""
    (union,) = get_args(GraphDraftPush.model_fields["nodes"].annotation)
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

        assert isinstance(document, GraphDraftPush)
        sent = document.model_dump(mode="json", by_alias=True, exclude_unset=True)
        assert sent == CANONICAL


class TestAConstructTheClientDoesNotKnow:
    def _pull_refused(self, server, document) -> DataburstResponseInvalid:
        server.on("GET", DRAFT, answer(200, _draft(document)))
        with _client(server) as client, pytest.raises(DataburstResponseInvalid) as caught:
            GraphBuilder.pull(client)
        return caught.value

    def test_an_unknown_key_in_a_mapping_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(CANONICAL)
        document["nodes"][0]["binding"]["mappings"][0]["sample"] = {"rows": 10}

        refused = self._pull_refused(server, document)

        assert refused.details["constructs"] == ["nodes[person].binding.mappings[map_users].sample"]
        assert "upgrade" in refused.message

    def test_an_unknown_key_in_a_value_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(CANONICAL)
        document["nodes"][1]["binding"]["value"]["tree"] = {"parent": "manager_id"}

        refused = self._pull_refused(server, document)

        assert refused.details["constructs"] == ["nodes[email].binding.value.tree"]

    def test_an_unknown_node_kind_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(CANONICAL)
        document["nodes"].append({"id": "season_pass", "kind": "subscription", "name": "season pass"})

        refused = self._pull_refused(server, document)

        assert refused.details["constructs"] == ["nodes[season_pass].kind = 'subscription'"]

    def test_an_unknown_value_of_a_listed_construct_stops_the_pull_naming_it(self, server):
        document = copy.deepcopy(CANONICAL)
        document["nodes"][0]["binding"]["mappings"][0]["match"][0]["normalize"] = "phonetic"

        refused = self._pull_refused(server, document)

        assert refused.details["constructs"] == [
            "nodes[person].binding.mappings[map_users].match[rule_users_email].normalize = 'phonetic'"
        ]

    def test_a_schema_version_the_client_does_not_know_stops_the_pull(self, server):
        refused = self._pull_refused(server, {**CANONICAL, "schema_version": 2})

        assert refused.details["constructs"] == ["schema_version = 2"]

    def test_a_binding_on_a_kind_that_takes_none_stops_the_pull(self, server):
        document = copy.deepcopy(CANONICAL)
        document["nodes"][-1]["binding"] = {"of": "person"}

        refused = self._pull_refused(server, document)

        assert refused.details["constructs"] == ["nodes[gift_card].binding"]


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
        "failure_code": None,
        "figures": figures,
        "finished_at": None if status == "running" else "2026-12-11T10:05:00Z",
        "hidden_parts": False,
        "of": "candidates",
        "preview_id": PREVIEW_ID,
        "revision": 4,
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
    return {**_draft(body, revision=5), "updated_by": "u-1"}


def _add_orders_and_a_buyer_segment(g: GraphBuilder) -> None:
    """A program's turn: a mapping on the pulled ``order`` entity and a new segment of buyers."""
    order = g.item("order")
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
        server.on("GET", DRAFT, answer(200, _draft(CANONICAL)))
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
        server.on("GET", DRAFT, answer(200, _draft(CANONICAL)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("map_shop_orders", "order", "chk_orders"), _counted("buyer", "buyer", "chk_buyer")]
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", _figures(counted))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            preview = g.preview(timeout=60)

        assert preview.status == "done"
        assert [item.check_id for item in preview.figures.items] == ["chk_orders", "chk_buyer"]
        sent = json.loads(server.calls("POST", PREVIEW)[0].content)
        assert (sent["of"], sent["revision"], sent["edges"]) == ("candidates", 4, [])
        assert [node["id"] for node in sent["nodes"]] == ["order", "buyer"]
        assert [m["id"] for m in sent["nodes"][0]["binding"]["mappings"]] == ["map_orders", "map_shop_orders"]

    def test_save_writes_the_whole_draft_with_the_previews_checks_on_the_changed_items_only(self, server):
        pulled = copy.deepcopy(CANONICAL)
        pulled["nodes"][1]["check_ids"] = ["chk_email_old"]
        server.on("GET", DRAFT, answer(200, _draft(pulled)))
        server.on("POST", PREVIEW, answer(202, _preview("running")))
        counted = [_counted("map_shop_orders", "order", "chk_orders"), _counted("buyer", "buyer", "chk_buyer")]
        server.on("GET", PREVIEW_GET, answer(200, _preview("done", _figures(counted))))
        server.on("PUT", DRAFT, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            _add_orders_and_a_buyer_segment(g)
            g.preview(timeout=60)
            saved = g.save()

        assert saved.revision == 5
        (put,) = server.calls("PUT", DRAFT)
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
        server.on("GET", DRAFT, answer(200, _draft(CANONICAL)))
        server.on("PUT", DRAFT, lambda request: answer(200, _saved(json.loads(request.content))))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            g.concept("loyalty", name="loyalty")
            g.save()

        sent = json.loads(server.calls("PUT", DRAFT)[0].content)
        assert all("check_ids" not in node for node in sent["nodes"])
        assert sent["nodes"][-1] == {"id": "loyalty", "kind": "concept", "name": "loyalty"}

    def test_preview_with_nothing_changed_is_refused_before_anything_is_sent(self, server):
        server.on("GET", DRAFT, answer(200, _draft(CANONICAL)))

        with _client(server) as client:
            g = GraphBuilder.pull(client)
            with pytest.raises(DataburstUsageError, match="nothing to preview"):
                g.preview()

        assert server.calls("POST", PREVIEW) == []


class TestARefusalSurfacesAsTheServerAnsweredIt:
    def test_a_running_preview_is_raised_after_one_request_with_its_code_hint_and_details(self, server):
        server.on("GET", DRAFT, answer(200, _draft(CANONICAL)))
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
        server.on("GET", DRAFT, answer(200, _draft(CANONICAL)))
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

    def test_a_draft_that_moved_is_raised_after_one_write(self, server):
        server.on("GET", DRAFT, answer(200, _draft(CANONICAL)))
        server.on(
            "PUT",
            DRAFT,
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

        assert len(server.calls("PUT", DRAFT)) == 1
        assert caught.value.details["revision"] == 6
