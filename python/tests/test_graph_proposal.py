"""``databurst graph-proposal save``, ``count`` and ``publish``, and the SDK's builder of a proposal."""

from __future__ import annotations

import copy
import json
import shlex

import httpx
import pytest
import yaml
from cli_parse import parse
from conftest import PROJECT, SERVER, TOKEN, answer
from graph_proposal_answers import ANSWERS, SAVED

from databurst_cli import Databurst, waits
from databurst_cli.errors import DataburstResponseInvalid, DataburstUsageError
from databurst_cli.graph_builder import GraphBuilder
from databurst_cli.tokens import StaticToken

GRAPH = f"/api/semantic/projects/{PROJECT}/graph"
FILE = f"{GRAPH}/file"
PROPOSALS = f"{GRAPH}/proposals"
COUNT = f"{PROPOSALS}/count"
PUBLISH = f"{PROPOSALS}/publish"
OPEN, SENT, CONFLICTING = ANSWERS["proposal"], ANSWERS["sent"], ANSWERS["conflicting"]
ONE = f"{PROPOSALS}/{OPEN['id']}"
DONE = ANSWERS["count"]
COUNTS = f"{PROPOSALS}/counts/{DONE['id']}"
RUNNING = {**DONE, "status": "running", "complete": False, "finished_at": None, "metrics": [], "records": []}
SOURCE = '{"kind": "person", "words": "We call it turnover"}'
STUDY_OF_THE_HUB = {
    "study": f"gs_{'0' * 32}", "warehouse": "hub-2", "state": "open", "started_at": "2026-12-26T09:00:00Z",
    "ended_at": None, "ended_how": None, "kept_until": None, "parts": [], "part": None, "gone": [], "old_tests": [],
    "counts": {"to_do": 0, "saved": 0, "nothing_to_add": 0, "later": 0}, "tests_not_shown": 0, "new_tables": 0,
    "needs_someone_else": [], "others": [], "member_names": None, "next": "Count it.",
}  # fmt: skip
SAID = ("--title", "Turnover means revenue", "--source", SOURCE)
VERSION = {
    "cause": None,
    "change_kind": "breaking",
    "warehouse": "public",
    "deadline_at": "2026-12-22T15:00:00Z",
    "ended_at": None,
    "failed_items": [],
    "failure_code": None,
    "hidden_parts": False,
    "live_at": None,
    "not_built": [],
    "nothing_left": [],
    "published_at": "2026-12-22T14:20:00Z",
    "published_by": "u-mina",
    "run_id": None,
    "started_by_you": True,
    "state": "applying",
    "unserved_cubes": [],
    "version": 13,
}


@pytest.fixture(autouse=True)
def _proposals(server, monkeypatch):
    """A server that has proposals; a wait's pauses take no time, though its clock still runs."""
    server.client_config["api_version"] = "1.3"
    monkeypatch.setattr(waits.poll, "__kwdefaults__", {**waits.poll.__kwdefaults__, "sleep": lambda _seconds: None})


def _file(profile_env, proposal: str | None = None) -> str:
    held = {
        "version": 12,
        "proposal": proposal,
        "warehouse": "public",
        "schema_version": 1,
        "nodes": [SENT["items"][0]["after"]],
        "edges": [],
        "token": "dG9rZW4=",
    }
    (profile_env["work"] / "graph.yaml").write_text(yaml.safe_dump(held, sort_keys=False), encoding="utf-8")
    return "graph.yaml"


def _sent(server, method: str, path: str) -> dict:
    return json.loads(server.calls(method, path)[-1].content)


def _next_send(said: dict) -> tuple[str, list[dict]]:
    """The count and the proposals of the one send ``next`` names."""
    words = shlex.split(said["next"])
    assert words[:6] == ["databurst", "graph-proposal", "send-together", PROJECT, "--count-id", words[5]]
    parse(said["next"])
    return words[5], json.loads(words[words.index("--proposals") + 1])


def test_a_save_sends_the_file_with_its_source_and_says_what_goes_and_what_comes_next(cli, server, profile_env):
    server.on("POST", PROPOSALS, answer(200, SAVED))

    run = cli("graph-proposal", "save", "--file", _file(profile_env), *SAID, "--note", "Asked by finance")

    assert run.code == 0, run.stderr
    sent = _sent(server, "POST", PROPOSALS)
    assert sent.keys() == {"title", "note", "sources", "file"}
    assert sent["sources"] == [{"items": [], "kind": "person", "words": "We call it turnover"}]
    said = run.json()
    assert said["result"]["dropped"] == SAVED["dropped"]
    assert said["result"]["items"] == [{"item": "revenue", "kind": "metric", "change": "changed"}]
    assert said["result"]["link"] == (
        f"{SERVER}/business-graph/proposals?show=all&proposal=gp_7f3a&hub=public&project={PROJECT}"
    )
    assert said["next"] == f"databurst graph-proposal count gp_7f3a --project {PROJECT} --warehouse public"


def test_a_save_as_a_table_names_everything_it_takes_away_whole(cli, server, profile_env):
    gone = [{"column": "a_column_with_a_long_name", "op": "=", "value": str(n)} for n in range(4)]
    dropped = [
        {"item": "revenue", "path": "binding.filters", "entries": gone},
        {"item": "vip", "path": None, "entries": []},
    ]
    server.on(
        "POST",
        PROPOSALS,
        answer(200, {**SAVED, "conflict_fields": CONFLICTING["conflict_fields"], "dropped": dropped}),
    )

    run = cli("graph-proposal", "save", "--file", _file(profile_env), *SAID, "--output", "table")

    assert run.code == 0, run.stderr
    assert all(json.dumps(entry) in run.stdout for entry in gone)
    assert "vip, the whole item" in run.stdout
    conflict = CONFLICTING["conflict_fields"][1]
    lines = run.stdout.splitlines()
    at = lines.index("  revenue description:")
    assert lines[at + 1 : at + 3] == [
        f"    yours: {json.dumps(conflict['yours'])}",
        f"    live:  {json.dumps(conflict['live'])}",
    ]


def test_saving_over_a_proposal_keeps_what_is_not_passed(cli, server, profile_env):
    figure = {"metric": "revenue", "month": "2026-11", "value": 37000, "words": "Our books", "rounded_to": None}
    shown = {**figure, "said_by": "u-sara", "after_count": False, "name": "Revenue", "currency": "USD"}
    tables = {"kind": "tables", "items": [], "tables": [{"kind": "landed", "name": "orders"}], "connector": "stripe"}
    held = {**OPEN, "note": "From finance", "known_figures": [shown], "sources": [*OPEN["sources"], tables]}
    server.on("GET", ONE, answer(200, held))
    server.on("PUT", ONE, answer(200, SAVED))

    run = cli("graph-proposal", "save", "--file", _file(profile_env, "gp_7f3a"), "--proposal", "gp_7f3a")

    assert run.code == 0, run.stderr
    sent = _sent(server, "PUT", ONE)
    assert (sent["title"], sent["note"], sent["edit_digest"]) == (OPEN["title"], "From finance", OPEN["edit_digest"])
    assert sent["known_figures"] == [figure]
    said = OPEN["sources"][0]
    assert sent["sources"] == [
        {"kind": "person", "items": [], "words": said["words"]},
        {"kind": "tables", "items": [], "tables": [{"kind": "landed", "name": "orders"}]},
    ], "a source of every item is one of whatever changes now, and what the server adds to it is left out"


def test_what_is_passed_replaces_what_the_proposal_held(cli, server, profile_env):
    server.on("GET", ONE, answer(200, OPEN))
    server.on("PUT", ONE, answer(200, SAVED))

    run = cli("graph-proposal", "save", "--file", _file(profile_env, "gp_7f3a"), "--proposal", "gp_7f3a", *SAID)

    assert run.code == 0, run.stderr
    sent = _sent(server, "PUT", ONE)
    assert sent["title"] == "Turnover means revenue"
    assert [each["words"] for each in sent["sources"]] == ["We call it turnover"]


@pytest.mark.parametrize(
    ("args", "says"),
    [
        ((), "--file"),
        (("--note", "Turnover means revenue"), "--title and --source"),
        (("--note", "x", "--title", "x", "--source", "someone said so"), "--source takes a JSON object"),
        (("--note", "x", "--title", "x", "--source", '["x"]'), "--source takes a JSON object"),
    ],
    ids=["nothing to save", "no title or source", "a source in words", "a source that is a list"],
)
def test_an_incomplete_save_is_refused_before_sending(cli, server, args, says):
    run = cli("graph-proposal", "save", *args)

    assert run.code == 2
    assert says in run.error()["message"]
    assert server.requests == []


def test_a_proposal_with_parts_its_author_cannot_see_is_not_saved_over(cli, server, profile_env):
    server.on("GET", ONE, answer(200, {**OPEN, "hidden_parts": True}))

    run = cli("graph-proposal", "save", "--file", _file(profile_env, "gp_7f3a"), "--proposal", "gp_7f3a")

    assert run.code == 1
    assert run.error()["code"] == "graph_proposal_parts_hidden"
    assert server.calls("PUT", ONE) == []


def test_new_words_never_empty_a_proposal_that_edits_items(cli, server):
    server.on("GET", ONE, answer(200, OPEN))

    run = cli("graph-proposal", "save", "--proposal", "gp_7f3a", "--note", "Only in the store")

    assert run.code == 2
    assert "graph pull --file PATH --proposal gp_7f3a" in run.error()["message"]
    assert server.calls("PUT", ONE) == []


def test_a_count_waits_for_its_place_then_for_its_figures(cli, server):
    server.on("GET", ONE, answer(200, OPEN))
    server.on("POST", COUNT, answer(200, ANSWERS["count_elsewhere"]), answer(200, RUNNING))
    preview = {
        "change_kind": "definition", "entities": [], "incomplete": False, "items": [], "match_shares": [],
        "names_taken": [], "outliers": [], "uncounted_sources": 0,
        "publish_blocked_by": [{"mapping": "map_users", "entity": "person", "duplicate_rows": 3}],
    }  # fmt: skip
    server.on("GET", COUNTS, answer(200, RUNNING), answer(200, {**DONE, "preview": preview}))

    run = cli("graph-proposal", "count", "gp_7f3a")

    assert run.code == 0, run.stderr
    assert [event["state"] for event in run.events("wait")] == ["waiting for another count", "running", "done"]
    assert _sent(server, "POST", COUNT) == {
        "proposals": [{"id": "gp_7f3a", "digest": OPEN["digest"]}],
        "choices": [],
    }
    said = run.json()
    assert said["result"]["metrics"] == DONE["metrics"]
    assert "preview" not in said["result"]
    assert said["result"]["warnings"] == {"publish_blocked_by": preview["publish_blocked_by"]}
    counted = next(each["digest"] for each in DONE["proposals"] if each["id"] == "gp_7f3a")
    assert _next_send(said) == ("ct_23", [{"id": "gp_7f3a", "digest": counted}])


def test_a_change_in_words_is_sent_next_as_it_was_saved_under_no_count(cli, server):
    words = {**SAVED, "can": ["send", "edit", "withdraw"], "count": ANSWERS["count_elsewhere"]}
    server.on("POST", PROPOSALS, answer(200, words))
    server.on("POST", f"{PROPOSALS}/send", answer(200, {"proposals": [SENT]}))

    said = cli("graph-proposal", "save", *SAID, "--note", "Turnover means revenue").json()
    assert cli(*shlex.split(said["next"])[1:]).code == 0

    ref = {"id": "gp_7f3a", "digest": SAVED["digest"]}
    assert _sent(server, "POST", f"{PROPOSALS}/send") == {"count_id": None, "proposals": [ref]}


def test_proposals_counted_together_are_sent_next_in_one_call(cli, server):
    other = {**OPEN, "id": "gp_2c55"}
    server.on("GET", ONE, answer(200, OPEN))
    server.on("GET", f"{PROPOSALS}/gp_2c55", answer(200, other), answer(200, other), answer(200, {**other, "can": []}))
    server.on("POST", COUNT, answer(200, DONE))

    count, sent = _next_send(cli("graph-proposal", "count", "gp_7f3a", "gp_2c55").json())
    refused = cli("graph-proposal", "count", "gp_7f3a", "gp_2c55").json()

    assert (count, [each["id"] for each in sent]) == ("ct_23", ["gp_7f3a", "gp_2c55"])
    assert "next" not in refused


@pytest.fixture
def _study_of_the_hub(server) -> None:
    server.on("GET", f"{GRAPH}/studies/own", answer(200, STUDY_OF_THE_HUB))


@pytest.mark.usefixtures("_study_of_the_hub")
def test_a_study_is_counted_by_its_id_and_its_own_proposals_are_sent_next(cli, server):
    study, away = f"gs_{'0' * 32}", {"part": "gs/src_3/1", "name": "Luma", "why": "asked", "needs": []}
    server.on("GET", ONE, answer(200, {**OPEN, "study_part": f"{study}/src_2/1"}))
    for needed in ("gp_2c55", "gp_90be"):
        server.on("GET", f"{PROPOSALS}/{needed}", answer(200, {**OPEN, "id": needed}))
    server.on("POST", COUNT, answer(200, {**RUNNING, "left_out_parts": [away]}))
    server.on("GET", COUNTS, answer(200, DONE))

    said = cli("graph-proposal", "count", "--study", study, "--without", "src_3/1").json()

    assert _sent(server, "POST", COUNT) == {"study": study, "without": ["src_3/1"], "choices": []}
    assert said["result"]["left_out_parts"] == [away]
    assert [each["id"] for each in _next_send(said)[1]] == ["gp_7f3a"]
    (asked,) = server.calls("GET", f"{GRAPH}/studies/own")
    assert dict(asked.url.params) == {"study": study}
    assert dict(server.calls("POST", COUNT)[0].url.params) == {"warehouse": "hub-2"}, "the study says which warehouse"
    assert said["next"].endswith("--warehouse hub-2")


@pytest.mark.usefixtures("_study_of_the_hub")
@pytest.mark.parametrize(
    ("failed", "left_out"),
    [
        ([("src_2/1", "not_built")], []),
        ([], [("src_2/1", "unsettled")]),
        ([], [("src_3/1", "asked"), ("src_2/1", "needs")]),
    ],
    ids=["one that cannot be built", "one not settled", "one that uses a part left out"],
)
def test_a_count_without_a_whole_part_nobody_left_out_names_it_and_no_send(cli, server, failed, left_out):
    study = f"gs_{'0' * 32}"
    lost = [
        {"part": f"{study}/{part}", "name": "Stripe", "why": why, "problems": [], "clashes_with": [], "needed_by": [],
         "leave_out": None}
        for part, why in failed
    ]  # fmt: skip
    away = [{"part": f"{study}/{part}", "name": "Luma", "why": why, "needs": []} for part, why in left_out]
    server.on("GET", ONE, answer(200, {**OPEN, "study_part": f"{study}/src_1/1"}))
    for needed in ("gp_2c55", "gp_90be"):
        server.on("GET", f"{PROPOSALS}/{needed}", answer(200, {**OPEN, "id": needed}))
    server.on("POST", COUNT, answer(200, {**DONE, "failed_parts": lost, "left_out_parts": away}))

    said = cli("graph-proposal", "count", "--study", study).json()

    assert "next" not in said
    assert said["hint"] == (
        "These parts are not whole in this count: src_2/1. Correct and settle them, then count again, or ask the "
        "person whether to go without them and add --without src_2/1."
    )


@pytest.mark.usefixtures("_study_of_the_hub")
def test_a_study_with_a_part_that_cannot_go_with_the_rest_is_not_waited_for(cli, server):
    failed = {
        "part": f"gs_{'0' * 32}/src_2/1", "name": "Stripe", "why": "clash", "problems": [], "clashes_with": [],
        "needed_by": [], "leave_out": None,
    }  # fmt: skip
    server.on("POST", COUNT, answer(200, {**ANSWERS["count_elsewhere"], "failed_parts": [failed]}))

    run = cli("graph-proposal", "count", "--study", f"gs_{'0' * 32}")

    assert run.code == 5
    assert run.json()["result"]["failed_parts"] == [failed]
    assert run.error()["details"]["failed_parts"] == [failed]
    assert run.error()["message"].endswith("cannot go with the rest: src_2/1")
    assert run.error()["hint"].endswith("To leave one out, ask the person, then add `--without src_2/1`.")
    assert len(server.calls("POST", COUNT)) == 1


@pytest.mark.parametrize("args", [(), ("gp_7f3a", "--study", "gs_1"), ("gp_7f3a", "--without", "src_2/1")])
def test_a_count_takes_proposals_or_a_study(cli, server, args):
    assert cli("graph-proposal", "count", *args).code == 2
    assert server.calls("POST", COUNT) == []


def test_edits_by_field_are_read_from_stdin_and_tied_to_a_part_of_the_study(cli, server, monkeypatch):
    server.on("POST", PROPOSALS, answer(200, SAVED))
    grown = {"id": "client", "add": {"binding.mappings": [{"id": "books"}]}}
    edits = {"live_version": None, "content": [grown, {"new": {"id": "plan", "kind": "attribute"}}]}
    part = f"gs_{'0' * 32}/src_2/1"

    args = ("graph-proposal", "save", *SAID, "--edits", "-", "--study-part", part)
    run = cli(*args, stdin=json.dumps(edits), monkeypatch=monkeypatch)

    assert run.code == 0, run.stderr
    sent = _sent(server, "POST", PROPOSALS)
    assert {key: sent[key] for key in ("live_version", "content", "study_part")} == {**edits, "study_part": part}
    assert [each["items"] for each in sent["sources"]] == [["client", "plan"]], "a source of no item is one of all"


def test_edits_without_the_version_they_were_made_on_are_not_sent(cli, server, monkeypatch):
    run = cli("graph-proposal", "save", *SAID, "--edits", "-", stdin='{"content": []}', monkeypatch=monkeypatch)

    assert run.code == 2
    assert "live_version" in run.error()["message"]
    assert server.calls("POST", PROPOSALS) == []


def test_a_publish_is_never_the_next_command_and_a_hint_leaves_it_to_a_person(cli, server):
    server.on("GET", ONE, answer(200, SENT))
    server.on("POST", COUNT, answer(200, DONE))

    said = cli("graph-proposal", "count", "gp_7f3a").json()

    assert "next" not in said
    assert "person decides" in said["hint"]
    assert "--count-id ct_23" in said["hint"]


@pytest.mark.parametrize(
    ("count", "can"),
    [({"complete": False}, ["publish"]), ({}, ["dismiss"])],
    ids=["a partial count", "a reader who cannot publish"],
)
def test_no_hint_offers_a_publish_that_would_be_refused(cli, server, count, can):
    server.on("GET", ONE, answer(200, {**SENT, "can": can}))
    server.on("POST", COUNT, answer(200, {**DONE, **count}))

    assert not {"next", "hint"} & cli("graph-proposal", "count", "gp_7f3a").json().keys()


def test_a_count_made_with_choices_does_not_lead_its_author_to_a_send_that_is_refused(cli, server):
    held = {**CONFLICTING, "id": "gp_7f3a", "state": "open", "can": ["choose", "publish", "edit", "withdraw"]}
    choices = [{"proposal": "gp_7f3a", "item": "revenue", "path": "description", "use": "proposal"}]
    server.on("GET", ONE, answer(200, held))
    server.on("POST", COUNT, answer(200, {**DONE, "choices": choices}))

    said = cli("graph-proposal", "count", "gp_7f3a", "--choice", json.dumps(choices[0])).json()

    assert "next" not in said


def test_a_counts_sentences_are_told_whole_on_a_terminal_and_passed_on_as_json(cli, server):
    summary = ["Revenue changes from 41,200 to 40,150 USD in November.", f"“Shop” and “CRM” match in {'9' * 90}."]
    server.on("GET", ONE, answer(200, OPEN))
    server.on("POST", COUNT, answer(200, {**DONE, "summary": summary}))

    shown = cli("graph-proposal", "count", "gp_7f3a", "--output", "table").stdout

    assert shown.startswith("\n".join(summary) + "\n")
    assert cli("graph-proposal", "count", "gp_7f3a").json()["result"]["summary"] == summary


def test_a_column_that_two_attributes_read_is_told_by_the_save_and_the_count(cli, server):
    twice = {"entity": "company", "mapping": "map_crm", "table": "crm", "column": "name", "path": None,
             "items": ["company_name", "country"]}  # fmt: skip
    server.on("POST", PROPOSALS, answer(200, {**SAVED, "same_column": [twice]}))
    server.on("GET", ONE, answer(200, OPEN))
    server.on("POST", COUNT, answer(200, {**DONE, "same_column": [twice]}))
    words = ("graph-proposal", "save", *SAID, "--note", "Companies")

    assert cli(*words).json()["result"]["same_column"] == [twice]
    assert "company_name, country read one column: name of crm" in cli(*words, "--output", "table").stdout
    assert cli("graph-proposal", "count", "gp_7f3a").json()["result"]["same_column"] == [twice]


def test_a_count_that_did_not_read_every_source_prints_its_figures_and_exits_9(cli, server):
    server.on("GET", ONE, answer(200, OPEN))
    server.on("POST", COUNT, answer(200, {**DONE, "complete": False, "reach": {"counted": 3, "total": 5}}))

    run = cli("graph-proposal", "count", "gp_7f3a")

    assert run.code == 9
    assert run.json()["result"]["metrics"] == DONE["metrics"]
    error = run.error()
    assert (error["code"], error["details"]["reach"]) == ("not_ready", {"counted": 3, "total": 5})
    assert "3 of 5 sources" in error["message"]


def test_a_count_of_part_of_every_source_does_not_say_it_read_them_all(cli, server):
    server.on("GET", ONE, answer(200, OPEN))
    server.on("POST", COUNT, answer(200, {**DONE, "complete": False, "reach": {"counted": 5, "total": 5}}))

    run = cli("graph-proposal", "count", "gp_7f3a")

    assert run.code == 9
    assert "5 of 5" not in run.error()["message"]


def test_a_failed_count_exits_5_with_its_cause_and_its_codes_hint(cli, server):
    failure = {
        "code": "elt_unavailable", "cause": "timeout", "action": "retry", "side_effects": "none", "max_retries": 3,
        "trace_id": "ab12",
    }  # fmt: skip
    server.on("GET", ONE, answer(200, OPEN))
    server.on("POST", COUNT, answer(200, RUNNING))
    server.on("GET", COUNTS, answer(200, {**RUNNING, "status": "failed", "failure": failure}))

    run = cli("graph-proposal", "count", "gp_7f3a")

    assert run.code == 5
    error = run.error()
    assert (error["code"], error["details"]["failure"]) == ("wait_failed", failure)
    from databurst_cli.error_codes import REGISTRY

    assert error["hint"] == REGISTRY["elt_unavailable"].hint


def test_a_count_out_of_time_exits_4_and_next_joins_the_same_count(cli, server):
    choice = '{"proposal": "gp_7f3a", "item": "revenue", "path": "description", "use": "live"}'
    server.on("GET", ONE, answer(200, OPEN))
    server.on("POST", COUNT, answer(200, RUNNING))
    server.on("GET", COUNTS, answer(200, RUNNING))

    run = cli("graph-proposal", "count", "gp_7f3a", "--choice", choice, "--timeout", "0.001")

    assert run.code == 4
    assert shlex.split(run.json()["next"]) == [
        "databurst", "graph-proposal", "count", "gp_7f3a", "--choice", choice, "--project", PROJECT,
    ]  # fmt: skip
    assert _sent(server, "POST", COUNT)["choices"] == [json.loads(choice)]


def _refused(server, held: dict, *others: str) -> list[dict]:
    """Answer a count of ``held`` with its conflicts, and one in each of the ``others`` it needs."""
    fields = [{key: each[key] for key in ("item", "path", "yours", "live")} for each in CONFLICTING["conflict_fields"]]
    conflicts = [{**each, "proposal": held["id"]} for each in fields]
    conflicts += [{**fields[0], "proposal": each} for each in others]
    refusal = {"detail": "choose which value is right", "code": "graph_proposal_conflict", "conflicts": conflicts}
    server.on("GET", ONE, answer(200, held))
    server.on("POST", COUNT, answer(409, refusal))
    return conflicts


def test_whoever_publishes_is_given_a_choice_for_each_conflict_a_needed_proposals_included(cli, server):
    held = {**CONFLICTING, "id": "gp_7f3a", "can": ["choose", "dismiss"]}
    conflicts = _refused(server, held, "gp_needed")

    run = cli("graph-proposal", "count", "gp_7f3a")

    assert run.code == 1
    error = run.error()
    assert error["details"]["conflicts"] == conflicts
    assert [(each["proposal"], each["path"]) for each in error["details"]["choices"]] == [
        ("gp_7f3a", "binding.filters"),
        ("gp_7f3a", "description"),
        ("gp_needed", "binding.filters"),
    ]
    assert "--choice" in error["hint"]
    assert "graph pull" not in error["hint"]


def test_an_author_is_told_to_settle_a_conflict_in_a_file_not_with_a_choice(cli, server):
    _refused(server, {**CONFLICTING, "id": "gp_7f3a", "state": "open", "can": ["edit", "withdraw"]})

    error = cli("graph-proposal", "count", "gp_7f3a").error()

    assert "--choice" not in error["hint"]
    assert "choices" not in error["details"]
    commands = [part for part in error["hint"].split("`") if part.startswith("databurst")]
    assert [parse(command).params["proposal"] for command in commands] == ["gp_7f3a", None]


def test_a_save_with_a_conflict_says_how_to_settle_it_and_names_no_next_command(cli, server, profile_env):
    server.on("POST", PROPOSALS, answer(200, {**SAVED, "conflict_fields": CONFLICTING["conflict_fields"]}))

    said = cli("graph-proposal", "save", "--file", _file(profile_env), *SAID).json()

    assert "next" not in said
    assert "--proposal gp_7f3a" in said["hint"]


def test_every_step_on_a_proposal_prints_it_without_its_items_contents(cli, server):
    split = {"kept": SENT, "moved": CONFLICTING, "also_moved": ["vip"], "also_hidden": True}
    server.on("POST", f"{PROPOSALS}/send", answer(200, {"proposals": [SENT]}))
    server.on("POST", f"{ONE}/split", answer(200, split))

    refs = json.dumps([{"id": "gp_7f3a", "digest": OPEN["digest"]}])
    together = cli("graph-proposal", "send-together", PROJECT, "--count-id", "ct_23", "--proposals", refs)
    (sent,) = together.json()["result"]["proposals"]
    parts = cli("graph-proposal", "split", PROJECT, "gp_7f3a", "--items", "revenue").json()["result"]

    assert (sent["state"], sent["items"]) == ("sent", [{"item": "revenue", "kind": "metric", "change": "changed"}])
    assert "content" not in sent
    assert "count" not in sent
    assert (parts["also_moved"], parts["also_hidden"], len(parts["moved"]["conflicts"])) == (["vip"], True, 2)
    assert "after" not in json.dumps([parts["kept"]["items"], parts["moved"]["items"]])


def test_a_publish_names_exactly_what_was_counted_and_waits_for_the_version(cli, server):
    live = {**VERSION, "state": "live", "member_names": None}
    server.on("GET", COUNTS, answer(200, DONE))
    server.on("POST", PUBLISH, answer(202, VERSION))
    server.on("GET", f"{GRAPH}/versions/13", answer(200, live))

    run = cli("graph-proposal", "publish", "--count-id", "ct_23", "--wait")

    assert run.code == 0, run.stderr
    assert _sent(server, "POST", PUBLISH) == {"proposals": DONE["proposals"], "count_id": "ct_23"}
    assert run.json()["wait"]["state"] == "live"


def test_a_breaking_publish_is_confirmed_with_the_counts_own_figures_and_only_when_asked(cli, server):
    refusal = {
        "detail": "confirm it",
        "code": "graph_confirmation_required",
        "change_kind": "breaking",
        "largest_group": 7,
        "live_version": 12,
    }
    server.on("GET", COUNTS, answer(200, {**DONE, "change_kind": "breaking", "largest_group": 7}))
    server.on("POST", PUBLISH, answer(409, refusal), answer(202, VERSION))

    unasked = cli("graph-proposal", "publish", "--count-id", "ct_23")
    confirmed = cli("graph-proposal", "publish", "--count-id", "ct_23", "--confirm-breaking")

    assert unasked.code == 1
    assert "--confirm-breaking" in unasked.error()["hint"]
    assert unasked.error()["next"] is None, "a person agrees first"
    assert confirmed.code == 0, confirmed.stderr
    first, second = (json.loads(call.content) for call in server.calls("POST", PUBLISH))
    assert "confirmation" not in first
    assert second["confirmation"] == {"change_kind": "breaking", "largest_group": 7, "live_version": 12}


def test_a_publish_whose_answer_was_lost_names_the_same_command_again(cli, server):
    def lost(_request):
        raise httpx.ReadError("connection reset")

    server.on("GET", COUNTS, answer(200, DONE))
    server.on("POST", PUBLISH, lost)

    run = cli("graph-proposal", "publish", "--count-id", "ct_23", "--wait")

    assert run.code == 6
    assert run.error()["next"] == f"databurst graph-proposal publish --count-id ct_23 --wait --project {PROJECT}"


def _pulled(proposal: str | None = None) -> dict:
    revenue = copy.deepcopy(SENT["items"][0]["now"]) | {"author": "u-sara", "origin": "cli"}
    vip = {"id": "vip", "kind": "concept", "name": "VIP", "origin": "piece"}
    link = {"id": "st_vip", "subject": "vip", "relation": "relates_to", "object": "revenue", "valid_from": "2026-01-01"}
    return {
        "warehouse": "public",
        "version": 12,
        "proposal": proposal,
        "token": "dG9rZW4=",
        "document": {"schema_version": 1, "nodes": [revenue, vip], "edges": [link]},
        "hidden_parts": False,
    }


@pytest.fixture
def client(server) -> Databurst:
    return Databurst(SERVER, StaticToken(TOKEN), project=PROJECT, http=server.client())


def test_a_builder_of_the_live_graph_saves_a_proposal_and_never_asks_for_the_studys_graph(client, server):
    server.on("GET", FILE, answer(200, _pulled()))
    server.on("POST", PROPOSALS, answer(200, SAVED))

    g = GraphBuilder.propose(client)
    g.get_node("revenue").words = ["sales", "turnover"]
    g.concept("gift_card", name="gift card")
    saved = g.save(title="Turnover", sources=[{"kind": "person", "words": "We call it turnover"}])

    assert (saved.id, saved.state) == ("gp_7f3a", "open")
    sent = _sent(server, "POST", PROPOSALS)
    revenue, vip, added = sent["file"]["document"]["nodes"]
    was = _pulled()["document"]
    assert revenue == was["nodes"][0] | {"words": ["sales", "turnover"]}
    assert (vip, sent["file"]["document"]["edges"]) == (was["nodes"][1], was["edges"]), "sent back as they were read"
    assert added == {"id": "gift_card", "kind": "concept", "name": "gift card"}
    assert sent["file"]["token"] == "dG9rZW4="
    assert sent["sources"] == [{"items": [], "kind": "person", "words": "We call it turnover"}]
    assert [request.url.path for request in server.requests if "/draft" in request.url.path] == []


def test_a_builder_opened_on_a_proposal_replaces_it_and_is_then_spent(client, server):
    server.on("GET", FILE, answer(200, _pulled("gp_7f3a")))
    server.on("GET", ONE, answer(200, OPEN))
    server.on("PUT", ONE, answer(200, SAVED))

    g = GraphBuilder.propose(client, proposal="gp_7f3a")
    server.on("GET", ONE, answer(200, {**OPEN, "edit_digest": "0" * 64, "title": "Changed meanwhile"}))
    g.get_node("revenue").name = "Turnover"
    g.save(note="After the call")

    sent = _sent(server, "PUT", ONE)
    assert (sent["title"], sent["note"], sent["edit_digest"]) == (OPEN["title"], "After the call", OPEN["edit_digest"])
    assert len(server.calls("GET", ONE)) == 1, "it says what it read when it was opened"
    assert server.calls("GET", FILE)[0].url.params["proposal"] == "gp_7f3a"
    with pytest.raises(DataburstUsageError, match="proposal='gp_7f3a'"):
        g.concept("late", name="late")


def test_a_builder_ties_its_proposal_to_a_part_of_a_study_and_a_later_save_leaves_the_tie_alone(client, server):
    part = f"gs_{'0' * 32}/src_2/1"
    server.on("POST", PROPOSALS, answer(200, SAVED))
    server.on("PUT", ONE, answer(200, SAVED))
    server.on("GET", ONE, answer(200, {**OPEN, "study_part": part}))

    def save(proposal: str | None = None, **given) -> dict:
        server.on("GET", FILE, answer(200, _pulled(proposal)))
        g = GraphBuilder.propose(client, proposal=proposal)
        g.get_node("revenue").name = "Turnover"
        g.save(**given)
        return _sent(server, "PUT" if proposal else "POST", ONE if proposal else PROPOSALS)

    source = {"kind": "person", "words": "We call it turnover"}
    assert save(title="Turnover", sources=[source], study_part=part)["study_part"] == part
    assert save("gp_7f3a", study_part=part)["study_part"] == part
    assert "study_part" not in save("gp_7f3a", note="After the call"), "left out, the server keeps the tie"


def _clients(proposal: str | None) -> dict:
    """The graph with a proposal on it that adds clients, their plan and how many are on it."""
    file = _pulled(proposal)
    mapping = {"id": "map_clients", "table": {"kind": "landed", "name": "clients"}, "key": ["id"]}
    file["document"]["nodes"] += [
        {"id": "client", "kind": "entity", "name": "client", "binding": {"mappings": [mapping]}},
        {"id": "plan", "kind": "attribute", "name": "plan",
         "binding": {"of": "client", "mapping": "map_clients", "value": {"column": "plan"}}},
        {"id": "plans", "kind": "metric", "name": "plans",
         "binding": {"of": "client", "type": "count_distinct", "sql": "plan"}},
    ]  # fmt: skip
    return file


ADDED = {
    **OPEN,
    "items": [
        {**OPEN["items"][0], "item": item, "kind": kind, "change": "added", "now": None, "fields": []}
        for item, kind in (("client", "entity"), ("plan", "attribute"), ("plans", "metric"))
    ],
    "sources": [
        {"kind": "person", "items": ["client", "plans"], "words": "Clients pay us", "said_by": "u-sara"},
        {"kind": "person", "items": ["plan"], "words": "They choose a plan", "said_by": "u-sara"},
    ],
    "known_figures": [{**OPEN["known_figures"][0], "metric": "plans"}],
}


def test_an_item_taken_out_of_a_proposal_goes_from_it_with_its_sources_and_figures(client, server):
    server.on("GET", ONE, answer(200, ADDED))
    server.on("GET", FILE, answer(200, _clients("gp_7f3a")))
    server.on("PUT", ONE, answer(200, SAVED))

    g = GraphBuilder.propose(client, proposal="gp_7f3a")
    g.remove("plans")
    g.remove("plan")
    g.save()

    sent = _sent(server, "PUT", ONE)
    assert [node["id"] for node in sent["file"]["document"]["nodes"]] == ["revenue", "vip", "client"]
    said = [(each["items"], each["words"]) for each in sent["sources"]]
    assert said == [([], "Clients pay us")], "the plan's own goes, and one of all that is left is one of every item"
    assert sent["known_figures"] == []


def test_an_item_that_others_use_is_not_taken_out_and_they_are_named(client, server):
    server.on("GET", ONE, answer(200, ADDED))
    server.on("GET", FILE, answer(200, _clients("gp_7f3a")))
    g = GraphBuilder.propose(client, proposal="gp_7f3a")
    g.statement("st_plan", subject="plan", relation="relates_to", object="vip")

    with pytest.raises(DataburstUsageError, match="'client' is used by plan, plans"):
        g.remove("client")
    with pytest.raises(DataburstUsageError, match="'plan' is used by plans, st_plan"):
        g.remove("plan")
    assert g.get_node("plan").name == "plan"

    g.remove("st_plan")
    g.remove("plans")
    g.remove("plan")
    g.remove("client")


def test_an_item_added_in_the_draft_is_taken_out_and_one_of_the_live_graph_goes_with_the_save(client, server):
    server.on("GET", FILE, answer(200, _pulled()))
    server.on("POST", PROPOSALS, answer(200, SAVED))
    g = GraphBuilder.propose(client)
    g.concept("gift_card", name="gift card")
    g.concept("wrong", name="wrong")

    g.remove("wrong")
    with pytest.raises(DataburstUsageError, match="'revenue' is used by st_vip"):
        g.remove("revenue")
    g.remove("st_vip")
    g.remove("revenue")
    with pytest.raises(DataburstUsageError, match="holds no item 'wrong'"):
        g.remove("wrong")
    g.save(title="Gift cards", sources=[{"kind": "person", "words": "We sell them"}])

    nodes = _sent(server, "POST", PROPOSALS)["file"]["document"]["nodes"]
    assert [node["id"] for node in nodes] == ["vip", "gift_card"]


def test_a_live_item_taken_out_of_a_proposal_that_changes_it_keeps_its_source_and_no_figure(client, server):
    own = [
        {"kind": "person", "items": ["revenue", "st_vip"], "words": "Nobody uses it", "said_by": "u-sara"},
        ADDED["sources"][1],
    ]
    changed = OPEN["items"][0]
    figures = [{**OPEN["known_figures"][0], "metric": "revenue"}]
    held = {**ADDED, "items": [changed, *ADDED["items"]], "sources": own, "known_figures": figures}
    server.on("GET", ONE, answer(200, held))
    server.on("GET", FILE, answer(200, _clients("gp_7f3a")))
    server.on("PUT", ONE, answer(200, SAVED))

    g = GraphBuilder.propose(client, proposal="gp_7f3a")
    g.remove("st_vip")
    g.remove("revenue")
    g.save()

    sent = _sent(server, "PUT", ONE)
    assert "revenue" not in [node["id"] for node in sent["file"]["document"]["nodes"]]
    assert [(each["items"], each["words"]) for each in sent["sources"]] == [
        (["revenue", "st_vip"], "Nobody uses it"),
        (["plan"], "They choose a plan"),
    ]
    assert sent["known_figures"] == []


@pytest.mark.parametrize("name", ["proposal", "proposal_id"])
def test_a_save_that_names_an_open_proposal_is_told_how_to_change_it(client, server, name):
    with pytest.raises(DataburstUsageError) as refused:
        client.graph_proposal.save(**{name: "gp_7f3a"}, title="Turnover", sources=[], project=PROJECT)

    told = str(refused.value)
    assert f"GraphBuilder.propose(client, proposal='gp_7f3a', project='{PROJECT}')" in told
    assert f"client.graph_proposal.replace(proposal_id='gp_7f3a', project='{PROJECT}'" in told
    assert server.calls("POST", PROPOSALS) == []


def test_a_new_proposal_without_a_title_or_a_source_is_not_sent(client, server):
    server.on("GET", FILE, answer(200, _pulled()))
    g = GraphBuilder.propose(client)

    with pytest.raises(DataburstUsageError, match="a title and sources"):
        g.save(title="Turnover")

    assert server.calls("POST", PROPOSALS) == []


def test_a_live_graph_this_client_does_not_know_is_not_opened(client, server):
    file = _pulled()
    file["document"]["nodes"][0]["binding"]["lookup_table"] = "x"
    server.on("GET", FILE, answer(200, file))

    with pytest.raises(DataburstResponseInvalid) as caught:
        GraphBuilder.propose(client)

    assert caught.value.details["problems"] == ["nodes[revenue].binding.lookup_table: unknown key"]
