"""``databurst graph lookup``: a term as its argument, its matches, and the vocabulary when nothing is named so."""

from __future__ import annotations

import pytest
from conftest import PROJECT, answer

LOOKUP = f"/api/semantic/projects/{PROJECT}/graph/lookup"
HUB = {
    "warehouse": "hub-1",
    "name": "shop",
    "live_version": 2,
    "reporting_zone": "Europe/Istanbul",
    "hidden_parts": False,
}
REVENUE = {
    "id": "net_revenue",
    "kind": "metric",
    "name": "revenue",
    "description": "Net sales.",
    "words": ["turnover"],
    "state": "bound",
    "statements": [
        {
            "id": "st_gift",
            "relation": "excludes",
            "direction": "in",
            "other_id": "gift_card",
            "other_name": "gift card",
            "note": None,
        },
        {
            "id": None,
            "relation": "requires",
            "direction": "out",
            "other_id": "refund",
            "other_name": "refund",
            "note": None,
        },
    ],
    "statements_truncated": False,
    "metrics": [{"name": "net_revenue", "dimensions": []}],
    "metrics_withheld": False,
    "metrics_not_built": [],
    "proposals": [],
    "warehouse": "hub-1",
}
ENTRY = {
    "id": "net_revenue",
    "kind": "metric",
    "name": "revenue",
    "words": ["müşteri", "turnover"],
    "warehouse": "hub-1",
}


@pytest.fixture(autouse=True)
def _server_with_lookup(server):
    server.client_config["api_version"] = "1.1"


def _answer(**fields: object) -> dict:
    empty = {
        "matches": [],
        "vocabulary": None,
        "vocabulary_total": None,
        "vocabulary_truncated": False,
        "warehouses": [HUB],
    }
    return {**empty, **fields}


def test_the_argument_is_the_term_and_the_project_is_the_active_one(cli, server):
    body = _answer(matches=[REVENUE])
    server.on("GET", LOOKUP, answer(200, body))

    run = cli("graph", "lookup", "net sales", "--warehouse", "hub-1")

    assert run.code == 0, run.stderr
    assert run.json() == {"result": body, "project": PROJECT}
    [sent] = server.calls("GET", LOOKUP)
    assert dict(sent.url.params) == {"term": "net sales", "warehouse": "hub-1"}


def test_csv_reads_each_statement_in_its_own_direction(cli, server):
    server.on("GET", LOOKUP, answer(200, _answer(matches=[REVENUE])))

    run = cli("graph", "lookup", "revenue", "--output", "csv")

    assert run.code == 0, run.stderr
    assert "gift card excludes revenue; revenue requires refund" in run.stdout


def test_a_term_that_names_nothing_lists_the_vocabulary_and_exits_0(cli, server):
    server.on("GET", LOOKUP, answer(200, _answer(vocabulary=[ENTRY], vocabulary_total=1)))

    run = cli("graph", "lookup", "earnings", "--output", "csv")

    assert run.code == 0, run.stderr
    assert "müşteri, turnover" in run.stdout
    [event] = run.events("no_match")
    assert event["term"] == "earnings"


def test_no_term_lists_the_vocabulary_without_a_no_match(cli, server):
    body = _answer(vocabulary=[ENTRY], vocabulary_total=400, vocabulary_truncated=True)
    server.on("GET", LOOKUP, answer(200, body))

    run = cli("graph", "lookup")

    assert run.code == 0, run.stderr
    [sent] = server.calls("GET", LOOKUP)
    assert dict(sent.url.params) == {}
    assert not run.events("no_match")
    [event] = run.events("vocabulary_truncated")
    assert (event["shown"], event["total"]) == (1, 400)


def test_a_project_with_no_live_graph_says_so(cli, server):
    body = _answer(vocabulary=[], vocabulary_total=0, warehouses=[{**HUB, "live_version": None}])
    server.on("GET", LOOKUP, answer(200, body))

    run = cli("graph", "lookup", "revenue")

    assert run.code == 0, run.stderr
    assert run.events("no_live_graph")
    assert not run.events("no_match")


@pytest.mark.parametrize("output", ["table", "csv"])
def test_a_metric_that_is_not_built_is_named_with_its_reason(cli, server, output):
    unbuilt = {"name": "net_revenue", "reason": "reporting_currency_required"}
    server.on("GET", LOOKUP, answer(200, _answer(matches=[{**REVENUE, "metrics": [], "metrics_not_built": [unbuilt]}])))

    run = cli("graph", "lookup", "revenue", "--output", output)

    assert run.code == 0, run.stderr
    assert "net_revenue (reporting_currency_required)" in run.stdout


@pytest.mark.parametrize("term", ["  ", "x" * 101])
def test_a_term_the_server_would_refuse_is_a_usage_error_before_any_request(cli, server, term):
    run = cli("graph", "lookup", term)

    assert run.code == 2
    assert not server.calls("GET", LOOKUP)


def test_a_table_prints_the_definition_whole_and_says_what_was_left_out(cli, server):
    long = "Product lines of real orders. " * 8
    mine = {"id": "gp_1", "state": "sent", "created_at": "2026-12-23T10:00:00Z", "sent_at": "2026-12-23T10:05:00Z"}
    match = {
        **REVENUE,
        "description": long,
        "statements_truncated": True,
        "metrics_withheld": True,
        "proposals": [mine],
    }
    server.on("GET", LOOKUP, answer(200, _answer(matches=[match])))

    run = cli("graph", "lookup", "revenue", "--output", "table")

    assert run.code == 0, run.stderr
    assert long in run.stdout
    assert "gift card excludes revenue" in run.stdout
    assert "your proposals that wait: gp_1 (sent)" in run.stdout
    assert run.events("statements_truncated")
    assert run.events("metrics_withheld")


def test_items_asks_for_every_id_and_answers_only_the_fields_an_item_has(cli, server):
    server.client_config["api_version"] = "1.3"
    path = f"/api/semantic/projects/{PROJECT}/graph/items"
    body = {
        "warehouse": "hub-1",
        "live_version": 2,
        "items": [{"id": "gift_card", "kind": "concept", "name": "gift card", "proposals": []}],
        "statements": [{"id": "st_gift", "subject": "gift_card", "relation": "excludes", "object": "net_revenue"}],
        "missing": ["refund"],
        "truncated": [],
        "hidden_parts": False,
    }
    server.on("GET", path, answer(200, body))

    run = cli("graph", "items", PROJECT, "--id", "gift_card", "--id", "refund")

    assert run.code == 0, run.stderr
    assert run.json()["result"] == body
    [sent] = server.calls("GET", path)
    assert sent.url.params.get_list("id") == ["gift_card", "refund"]
