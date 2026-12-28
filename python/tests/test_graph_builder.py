"""The SDK's graph builder: its operators against the generated classes, and what each server call sends."""

from __future__ import annotations

import copy
import inspect
import json
from typing import get_args

import pytest
from conftest import PROJECT, SERVER, TOKEN, answer
from graph_proposal_answers import SAVED
from pydantic import TypeAdapter

from databurst_cli import Databurst
from databurst_cli.errors import DataburstResponseInvalid, DataburstUsageError
from databurst_cli.graph_builder import Entity, GraphBuilder, Mapping
from databurst_cli.graph_document import SERVER_KEPT, document_problems
from databurst_cli.models.graph import (
    GraphDocument,
    GraphEntityBindingInput,
    GraphFromRole,
    GraphGap,
    GraphLeftOutValueInput,
    GraphLiveVersion,
    GraphMatchRule,
    GraphMetricPart,
    GraphOnePer,
    GraphParticipant,
    GraphRowScopeInput,
    GraphSourceLimit,
    GraphStatement,
    GraphValue,
)
from databurst_cli.models.shared import GraphTable, MeasureFilter
from databurst_cli.spec import API_VERSION
from databurst_cli.tokens import StaticToken

FILE = f"/api/semantic/projects/{PROJECT}/graph/file"
PROPOSALS = f"/api/semantic/projects/{PROJECT}/graph/proposals"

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


def _file(document: dict) -> dict:
    """``graph pull`` answering ``document``."""
    held = {key: copy.deepcopy(document[key]) for key in ("schema_version", "nodes", "edges")}
    return {"warehouse": "hub-1", "version": 4, "proposal": None, "token": "t", "hidden_parts": False, "document": held}


def _empty() -> GraphBuilder:
    file = _file({"schema_version": 1, "nodes": [], "edges": []})
    return GraphBuilder(None, file=file, project=None)  # type: ignore[arg-type] — nothing is sent


def _client(server) -> Databurst:
    server.client_config["api_version"] = API_VERSION
    return Databurst(SERVER, StaticToken(TOKEN), project=PROJECT, http=server.client())


def _params(function) -> set[str]:
    return {name for name in inspect.signature(function).parameters if name != "self"}


def _fields(model) -> set[str]:
    return {field.alias or name for name, field in model.model_fields.items()}


def _node_variants() -> dict[str, type]:
    """Each node kind the contract's document takes, with its generated class."""
    (union,) = get_args(GraphDocument.model_fields["nodes"].annotation)
    members = get_args(get_args(union)[0])
    return {get_args(member.model_fields["kind"].annotation)[0]: member for member in members}


def _binding_model(model) -> type | None:
    """The binding class of a node class, ``None`` for a kind that never takes one."""
    members = [arg for arg in get_args(model.model_fields["binding"].annotation) if arg is not type(None)]
    return members[0] if members else None


def _canonical_with_operators() -> GraphBuilder:
    g = _empty()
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
        g = _empty()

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

        assert {**document, "revision": 0} == CANONICAL

    def test_a_link_by_another_column_than_the_key_is_written_and_one_by_the_key_names_none(self):
        g = _empty()
        by_key = {"of": "customer", "mapping": "map_customers", "refers_to": "map_users", "cardinality": "many_to_one"}
        value = GraphValue(column="user_ref")
        g.relationship("is_user", name="is user", value=value, to_column="public_id", **by_key)
        g.relationship("referred_by", name="referred by", value=value, **by_key)
        g.event(
            "login",
            name="login",
            table=GraphTable(kind="landed", name="logins"),
            key=["id"],
            at=GraphValue(column="at"),
            participants=[GraphParticipant(role="user", value=value, refers_to="map_users", to_column="public_id")],
        )

        by_column, plain, event = g.document()["nodes"]

        assert (by_column["binding"]["refers_to"], by_column["binding"]["to_column"]) == ("map_users", "public_id")
        assert "to_column" not in plain["binding"], "an older server knows no such field"
        assert event["binding"]["participants"][0]["to_column"] == "public_id"

    def test_a_metric_over_several_events_and_an_event_timed_by_a_participant_are_written_as_the_grammar_has_them(self):
        g = _empty()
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

        event, metric = g.document()["nodes"]

        assert event["binding"]["at"] == {"from_role": {"role": "sold_in", "attribute": "placed_at"}}
        assert metric["binding"] == {
            "type": "sum",
            "over_time": "flow",
            "parts": [{"of": "line_sold", "sql": "amount"}, {"of": "refund_issued", "sql": "-amount"}],
            "currency": "USD",
        }


_READ_NODES = TypeAdapter(GraphLiveVersion.model_fields["nodes"].annotation)
_READ_EDGES = TypeAdapter(GraphLiveVersion.model_fields["edges"].annotation)


def _as_read(document: dict, kept: dict[str, dict]) -> dict:
    """
    ``document`` as a read of the graph answers it: every field its generated read classes declare, nulls and defaults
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
            "evidence_tables": [{"kind": "landed", "name": "users", "warehouse": None}],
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


class TestTheGraphAsTheServerAnswersIt:
    @pytest.mark.parametrize("read", [READ, STARTER], ids=["live", "starter"])
    def test_a_graph_opened_and_not_edited_is_sent_back_field_for_field(self, server, read):
        server.on("GET", FILE, answer(200, _file(read)))
        server.on("POST", PROPOSALS, answer(200, SAVED))

        with _client(server) as client:
            g = GraphBuilder.propose(client)
            g.save(title="Nothing", sources=[{"kind": "person", "words": "As it is"}])

        (sent,) = server.calls("POST", PROPOSALS)
        assert json.loads(sent.content)["file"]["document"] == _file(read)["document"]
        assert dict(sent.url.params) == {}, "the project decides the warehouse, not the file"

    def test_a_saved_builder_refuses_every_further_write(self, server):
        server.on("GET", FILE, answer(200, _file(READ)))
        server.on("POST", PROPOSALS, answer(200, SAVED))
        said = {"title": "Loyalty", "sources": [{"kind": "person", "words": "We have tiers"}]}

        with _client(server) as client:
            g = GraphBuilder.propose(client)
            person = g.get_entity("person")
            g.concept("loyalty", name="loyalty")
            g.save(**said)
            writes = [
                lambda: g.save(**said),
                lambda: g.concept("tier", name="tier"),
                lambda: g.remove("loyalty"),
                lambda: person.mapping("map_more", table=GraphTable(kind="landed", name="more")),
                lambda: person.mappings["map_users"].update(key=["user_id"]),
            ]
            for write in writes:
                with pytest.raises(DataburstUsageError, match=f"saved proposal {SAVED['id']}: to change it, open it"):
                    write()

        assert len(server.calls("POST", PROPOSALS)) == 1

    def test_the_read_shape_has_the_server_kept_fields_and_the_binding_nulls(self):
        email = next(node for node in READ["nodes"] if node["id"] == "email")

        assert set(email) >= SERVER_KEPT
        assert email["binding"]["value"]["money"] is None
        assert email["binding"]["stages"] is None


class TestTheDocumentCheck:
    def _pull_refused(self, server, document) -> DataburstResponseInvalid:
        server.on("GET", FILE, answer(200, _file(document)))
        with _client(server) as client, pytest.raises(DataburstResponseInvalid) as caught:
            GraphBuilder.propose(client)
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
        email["evidence_tables"] = [{"kind": "federated", "name": "users", "warehouse": None, "region": "eu"}]
        server.on("GET", FILE, answer(200, _file(document)))

        with _client(server) as client:
            g = GraphBuilder.propose(client)

        sent = g.document()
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
        server.on("GET", FILE, answer(200, _file(READ)))
        with _client(server) as client:
            g = GraphBuilder.propose(client)
            before = g.document()

            with pytest.raises(DataburstUsageError, match=r"already (has|holds)"):
                write(g)

        assert g.document() == before

    def test_update_changes_a_mapping_and_keeps_its_rules_and_values_left_out(self, server):
        read = copy.deepcopy(READ)
        users = read["nodes"][0]["binding"]["mappings"][0]
        users["left_out"] = [{"id": "lo_shared_inbox", "rule": "rule_users_email", "reason": "shared", "hash": "ab12"}]
        server.on("GET", FILE, answer(200, _file(read)))

        with _client(server) as client:
            g = GraphBuilder.propose(client)
            g.get_entity("person").mappings["map_users"].update(key=["user_id"], one_per={"order": []})

        sent = g.document()["nodes"][0]["binding"]["mappings"][0]
        assert {**sent, "key": users["key"], "one_per": users["one_per"]} == users
        assert (sent["key"], sent["one_per"]) == (["user_id"], {"order": []})

    def test_an_item_the_graph_does_not_hold_is_a_named_error(self, server):
        server.on("GET", FILE, answer(200, _file(READ)))
        with _client(server) as client:
            g = GraphBuilder.propose(client)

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
        server.on("GET", FILE, answer(200, _file(read)))
        with _client(server) as client:
            g = GraphBuilder.propose(client)

        add = r"has 'person'\. Add to it: graph\.get_entity\(\"person\"\)\.mapping"
        with pytest.raises(DataburstUsageError, match=add):
            g.entity("person", name="person")
        with pytest.raises(DataburstUsageError, match="has 'company', with no table yet"):
            g.entity("company", name="company")
        with pytest.raises(DataburstUsageError, match=r"has 'email'\. Change it: graph\.get_node\(\"email\"\)"):
            g.concept("email", name="email")
        g.get_entity("company").mapping("map_companies", table=GraphTable(kind="landed", name="companies"), key=["id"])
