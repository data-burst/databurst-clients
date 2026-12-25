"""``client.graph.match_test``: sides given as plain dicts, and an answer with no figures when the time ran out."""

from __future__ import annotations

import json

import pytest
from conftest import PROJECT, SERVER, TOKEN, answer

from databurst_cli.sdk import Databurst
from databurst_cli.tokens import StaticToken

PATH = f"/api/semantic/projects/{PROJECT}/graph/match-test"
RULE = {"attribute": "client_no", "normalize": "exact"}
LEFT = {"table": "crm_clients", "key": ["client_no"], "rules": [{**RULE, "column": "client_no"}]}
RIGHT = {"table": "book_accounts", "key": ["id"], "rules": [{**RULE, "column": "client_ref"}]}


@pytest.fixture
def client(server) -> Databurst:
    server.client_config["api_version"] = "1.3"
    return Databurst(SERVER, StaticToken(TOKEN), project=PROJECT, http=server.client())


def test_the_sides_are_sent_as_they_are_written(client, server):
    figures = {"blank": 1, "capped": 0, "matched": 11, "unmatched": 0}
    rule = {**figures, "attribute": "client_no", "column": "client_no", "path": None, "shared": 0}
    side = {**figures, "records": 12, "rules": [rule]}
    right = {**side, "side": 0, "table": "book_accounts", "left_matched": 11}
    server.on("POST", PATH, answer(200, {"left": side, "right": [right], "sides_not_seen": 0, "timed_out": False}))

    told = client.graph.match_test(left=LEFT, right=[RIGHT])

    (sent,) = server.calls("POST", PATH)
    assert json.loads(sent.content) == {"left": LEFT, "right": [RIGHT]}
    assert (told.left.matched, told.right[0].left_matched, told.left.rules[0].blank) == (11, 11, 1)


def test_a_test_that_ran_out_of_time_holds_no_figure(client, server):
    server.on("POST", PATH, answer(200, {"left": None, "right": [], "sides_not_seen": 0, "timed_out": True}))

    told = client.graph.match_test(left=LEFT, right=[RIGHT])

    assert (told.timed_out, told.left, told.right) == (True, None, [])
