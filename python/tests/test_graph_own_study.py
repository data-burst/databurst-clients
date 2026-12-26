"""The calls a person's own study is made of, as our chat writes them: what is empty or null is sent, not dropped."""

from __future__ import annotations

import json

import pytest
from conftest import PROJECT, SERVER, TOKEN, answer
from graph_proposal_answers import ANSWERS

from databurst_cli.sdk import Databurst
from databurst_cli.tokens import StaticToken

GRAPH = f"/api/semantic/projects/{PROJECT}/graph"
STUDY = f"gs_{'0' * 32}"


@pytest.fixture
def client(server) -> Databurst:
    server.client_config["api_version"] = "1.3"
    return Databurst(SERVER, StaticToken(TOKEN), project=PROJECT, http=server.client())


def _body(server, path: str) -> dict:
    (sent,) = server.calls("POST", path)
    return json.loads(sent.content)


def test_a_part_is_settled_with_nothing_assumed_said_as_an_empty_list(client, server):
    path = f"{GRAPH}/studies/{STUDY}/settle"
    settled = {
        "study": STUDY, "part": "src_2/1", "state": "saved", "connections": [], "also_settled": [], "left": 0,
        "unsent": 1, "next": "Count it.",
    }  # fmt: skip
    server.on("POST", path, answer(200, settled))

    told = client.graph.study_settle(study_id=STUDY, part="src_2/1", outcome="proposed", assumed=[])

    assert _body(server, path) == {"part": "src_2/1", "outcome": "proposed", "assumed": []}
    assert (told.state, told.left) == ("saved", 0)


def test_a_study_is_counted_by_its_id_alone_and_what_it_counted_is_sent_in_one_call(client, server):
    server.on("POST", f"{GRAPH}/proposals/count", answer(200, ANSWERS["count"]))
    server.on("POST", f"{GRAPH}/proposals/send", answer(200, {"proposals": [ANSWERS["sent"]]}))

    count = client.graph_proposal.count(study=STUDY)
    client.graph_proposal.send_together(proposals=count.proposals, count_id=count.id)

    assert _body(server, f"{GRAPH}/proposals/count") == {"study": STUDY}
    held = ANSWERS["count"]
    assert _body(server, f"{GRAPH}/proposals/send") == {"proposals": held["proposals"], "count_id": held["id"]}


def test_proposals_of_words_only_are_sent_with_a_null_count(client, server):
    server.on("POST", f"{GRAPH}/proposals/send", answer(200, {"proposals": [ANSWERS["sent"]]}))
    words = {"id": "gp_7f3a", "digest": ANSWERS["sent"]["digest"]}

    client.graph_proposal.send_together(proposals=[words], count_id=None)

    assert _body(server, f"{GRAPH}/proposals/send") == {"proposals": [words], "count_id": None}
