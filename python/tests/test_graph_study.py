"""``databurst graph study`` and ``graph study-end``: a person's own study, opened for them or their coding agent."""

from __future__ import annotations

import io
import json
import sys

import pytest
from cli_parse import parse
from conftest import PROJECT, SERVER, answer

from databurst_cli.cli.console import Console

STUDY = f"gs_{'0' * 32}"
STUDIES = f"/api/semantic/projects/{PROJECT}/graph/studies"
END = f"{STUDIES}/{STUDY}/end"
SKILL = {"name": "study-my-data", "version": "3", "text": "# Study\n\nLook first, then ask."}


def _part(number: int, name: str, state: str, to_settle: list[str]) -> dict:
    return {
        "id": f"src_{number}/1", "name": name, "source_id": f"s-{number}", "source_type": "postgres",
        "known_app": False, "state": state, "table_count": 4, "to_settle": to_settle, "settled": None, "proposals": [],
    }  # fmt: skip


OPEN = {
    "study": STUDY,
    "warehouse": "public",
    "state": "open",
    "started_at": "2026-12-26T09:00:00Z",
    "ended_at": None,
    "ended_how": None,
    "kept_until": None,
    "counts": {"to_do": 1, "saved": 1, "nothing_to_add": 0, "later": 0},
    "parts": [_part(1, "Stripe", "saved", []), _part(2, "PostgreSQL", "to_do", ["tables", "connections"])],
    "part": None,
    "gone": [],
    "old_tests": [],
    "tests_not_shown": 0,
    "new_tables": 0,
    "needs_someone_else": [],
    "others": [],
    "member_names": None,
    "next": "Go on with PostgreSQL (src_2/1).",
}
LOST = {
    "study": STUDY,
    "state": "open",
    "ended": False,
    "unsettled_parts": 1,
    "unsent_proposals": [{"id": "gp_7f3a", "title": "Add the clients", "state": "open", "holds": "client"}],
    "kept_until": None,
    "next": "Tell the user what would be lost, and end the study with `confirm` only when they say so.",
}
ENDED = {**LOST, "state": "ended", "ended": True, "kept_until": "2027-01-02T09:00:00Z"}


@pytest.fixture(autouse=True)
def _studies(server) -> None:
    server.client_config["api_version"] = "1.3"


def _sent(server, path: str) -> list[dict]:
    return [json.loads(each.content) for each in server.calls("POST", path)]


def test_captured_output_holds_the_parts_and_how_to_study_and_asks_nothing(cli, server):
    server.on("POST", STUDIES, answer(200, {**OPEN, "skill": SKILL}))

    run = cli("graph", "study", "--source", "s-1", "--source", "s-2", "--table", "books")

    assert run.code == 0, run.stderr
    assert _sent(server, STUDIES) == [{"sources": ["s-1", "s-2"], "tables": ["books"], "with_skill": True}]
    said = run.json()
    assert said["result"]["skill"] == SKILL
    assert [part["id"] for part in said["result"]["parts"]] == ["src_1/1", "src_2/1"]
    assert said["result"]["link"] == f"{SERVER}/business-graph?hub=public&project={PROJECT}"


def test_a_person_reads_where_their_study_stands_and_who_can_go_on_with_it(cli, server):
    server.on("POST", STUDIES, answer(200, {**OPEN, "skill": None}))

    run = cli("graph", "study", "--output", "table")

    assert run.code == 0, run.stderr
    assert _sent(server, STUDIES) == [{"sources": [], "tables": []}], "an older server refuses a field it does not know"
    assert f"Study {STUDY} is open: 1 of 2 parts done." in run.stdout
    assert "src_2/1  PostgreSQL  to do: tables, connections" in run.stdout
    assert f"{SERVER}/business-graph?hub=public&project={PROJECT}" in run.stdout
    assert "ask your coding agent to continue the study" in run.stdout


def test_a_refused_start_exits_1_with_the_servers_code(cli, server):
    refusal = {"detail": "Everything is settled.", "code": "graph_study_nothing_to_study", "why": "all_settled"}
    server.on("POST", STUDIES, answer(409, refusal))

    run = cli("graph", "study")

    assert run.code == 1
    assert run.stdout == ""
    assert (run.error()["code"], run.error()["details"]["why"]) == ("graph_study_nothing_to_study", "all_settled")


def test_a_server_that_does_not_answer_how_to_study_is_told_as_too_old(cli, server):
    unknown = [{"type": "extra_forbidden", "loc": ["body", "with_skill"], "msg": "Extra inputs are not permitted"}]
    server.on("POST", STUDIES, answer(422, {"detail": unknown, "code": "request_invalid"}))

    run = cli("graph", "study")

    assert run.code == 7
    assert run.error()["code"] == "server_too_old"
    assert "does not answer how to study yet; upgrade the server" in run.error()["message"]


def test_a_start_with_a_flag_of_the_old_command_is_not_sent(cli, server):
    assert cli("graph", "study", "--request-id", "onboarding-1").code == 2
    assert server.requests == []


def test_a_test_and_a_settle_take_their_nested_input_from_stdin(cli, server, monkeypatch):
    side = {"table": "books", "key": ["id"], "rules": [{"attribute": "email", "column": "email"}]}
    bodies = {
        "study-test": ("tests", {"part": "src_2/1", "value": side, "shared": "email"}),
        "study-settle": ("settle", {"part": "src_2/1", "outcome": "proposed", "assumed": [], "explained": []}),
    }
    ended = {"detail": "It ended.", "code": "graph_study_ended"}
    for verb, (route, body) in bodies.items():
        server.on("POST", f"{STUDIES}/{STUDY}/{route}", answer(409, ended))
        args = ("graph", verb, PROJECT, STUDY, "--file", "-")

        assert cli(*args, stdin=json.dumps(body), monkeypatch=monkeypatch).error()["code"] == "graph_study_ended"
        assert _sent(server, f"{STUDIES}/{STUDY}/{route}") == [body]


MISSING = {
    "detail": "Fill it in.",
    "code": "graph_study_leftovers_unexplained",
    "answer": {"part": "src_2/1", "outcome": "proposed", "assumed": [], "explained": [{"match": "gt_1", "said": None}]},
    "open": [{"at": ["explained", 0], "fill": ["gap", "expected", "said"], "why": "80 records of books match nothing"}],
    "errors": [{"item": "country", "path": None, "reason": "crm has no column land", "fix": "read country"}],
    "connections": [{"item": "pays", "mapping": "map_pays", "table": "pays", "why": "form", "detail": "Count it"}],
    "also_settles": [{"part": "src_3/1", "name": "Books"}],
    "tests": [{"part": "src_2/1", "shared": "email", "value": {"table": "books", "rules": []}}],
    "wrong": [{"argument": "overlaps.0.with", "reason": "no source of this study", "shape": ["src-a"]}],
}


def test_a_refused_settle_hands_its_answer_back_whole(cli, server, monkeypatch):
    server.on("POST", f"{STUDIES}/{STUDY}/settle", answer(409, MISSING))
    body = json.dumps({"part": "src_2/1", "outcome": "proposed", "assumed": []})

    run = cli("graph", "study-settle", PROJECT, STUDY, "--file", "-", stdin=body, monkeypatch=monkeypatch)

    assert run.code == 1
    details = run.error()["details"]
    assert details == {key: said for key, said in MISSING.items() if key not in {"detail", "code"}}


@pytest.mark.parametrize(
    ("changes", "fill", "said"),
    [
        (
            [{"what": "Take crm out of client", "call": "replace(...)"}, {"what": "Point it at code", "call": None}],
            ["gap"],
            [
                "  make one of these changes first, for explained.0: Take crm out of client",
                "  make one of these changes first, for explained.0: Point it at code",
                "  fill in explained.0: gap (it joins nobody)",
            ],
        ),
        (
            [{"what": "Take crm out of client", "call": "replace(...)"}],
            [],
            ["  change first, for explained.0: Take crm out of client", "  open: explained.0 (it joins nobody)"],
        ),
    ],
)
def test_a_terminal_reads_the_changes_a_settle_asks_for_before_what_is_filled_in(changes, fill, said):
    stderr = io.StringIO()
    stderr.isatty = lambda: True  # type: ignore[method-assign]
    place = {"at": ["explained", 0], "fill": fill, "why": "it joins nobody", "changes": changes}

    Console(output="table", stderr=stderr).error({"code": "c", "message": "m", "details": {"open": [place]}})

    lines = stderr.getvalue().splitlines()
    assert [line for line in lines if "explained.0" in line] == said


def test_a_terminal_shows_the_example_of_a_place_to_fill_in():
    stderr = io.StringIO()
    stderr.isatty = lambda: True  # type: ignore[method-assign]
    example = {"match": "gt_1", "gap": "…clients: ..."}
    place = {"at": ["explained", 0], "fill": ["gap"], "why": "80 match nothing", "example": example}

    Console(output="table", stderr=stderr).error({"code": "c", "message": "m", "details": {"open": [place]}})

    assert stderr.getvalue().splitlines()[1:] == [
        "  fill in explained.0: gap (80 match nothing)",
        '  for example: {"match": "gt_1", "gap": "…clients: ..."}',
    ]


def test_a_terminal_reads_a_refused_settle_in_short():
    stderr = io.StringIO()
    stderr.isatty = lambda: True  # type: ignore[method-assign]

    body = {"code": MISSING["code"], "message": "Fill it in.", "details": MISSING}
    Console(output="table", stderr=stderr).error(body)

    assert stderr.getvalue().splitlines()[1:] == [
        "  country: crm has no column land (read country)",
        "  test first: books",
        "  overlaps.0.with: no source of this study",
        "  pays on pays: Count it",
        "  also settles src_3/1 (“Books”)",
        "  fill in explained.0: gap, expected, said (80 records of books match nothing)",
        "  the next call is in `answer` of the JSON error, which captured output prints",
    ]


def test_a_terminal_names_what_each_proposal_of_the_study_holds(cli, server):
    held = {"id": "gp_1", "title": "Add clients", "state": "open", "holds": "client, plan"}
    part = {**OPEN["parts"][0], "proposals": [held]}
    server.on("POST", STUDIES, answer(200, {**OPEN, "parts": [part], "skill": None}))

    assert "    gp_1 (open): client, plan" in cli("graph", "study", "--output", "table").stdout


def test_a_terminal_reads_what_the_tests_show_and_nothing_of_an_answer_without_it(cli, server):
    found = ["books has 12 records.", "7 of 12 records of books match clients by email; 5 do not."]
    server.on("POST", STUDIES, answer(200, {**OPEN, "found": found, "skill": None}))
    said = cli("graph", "study", "--output", "table").stdout
    server.on("POST", STUDIES, answer(200, {**OPEN, "skill": None}))
    older = cli("graph", "study", "--output", "table").stdout

    assert "\n".join(["What the tests show so far:", *(f"  {each}" for each in found)]) in said
    assert "What the tests show" not in older


def test_ending_without_yes_ends_nothing_says_what_would_be_lost_and_exits_2(cli, server):
    server.on("POST", END, answer(200, LOST))

    run = cli("graph", "study-end", PROJECT, STUDY)

    assert run.code == 2
    assert _sent(server, END) == [{"confirm": False}]
    said = run.json()["result"]
    assert said["unsent_proposals"] == LOST["unsent_proposals"]
    assert f"`databurst graph study-end {PROJECT} {STUDY} --yes`" in said["next"]
    assert "confirm" not in said["next"]
    assert run.error()["code"] == "confirmation_required"


def test_yes_ends_the_study(cli, server):
    server.on("POST", END, answer(200, ENDED))

    run = cli("graph", "study-end", PROJECT, STUDY, "--yes")

    assert run.code == 0, run.stderr
    assert _sent(server, END) == [{"confirm": True}]
    assert run.json()["result"]["ended"] is True


def test_a_study_that_ended_already_needs_no_yes(cli, server):
    server.on("POST", END, answer(200, {**ENDED, "ended": False}))

    assert cli("graph", "study-end", PROJECT, STUDY).code == 0


@pytest.mark.parametrize(("typed", "code", "sent"), [("y", 0, [False, True]), ("n", 1, [False])])
def test_a_terminal_shows_what_would_be_lost_and_asks(cli, server, monkeypatch, typed, code, sent):
    server.on("POST", END, answer(200, LOST), answer(200, ENDED))
    stdin = io.StringIO(f"{typed}\n")
    stdin.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setenv("DATABURST_NO_UPDATE_CHECK", "1")
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    run = cli("graph", "study-end", PROJECT, STUDY)

    assert run.code == code
    assert f"Study {STUDY}: 1 part is not settled." in run.stderr
    assert "gp_7f3a  Add the clients" in run.stderr
    assert [body["confirm"] for body in _sent(server, END)] == sent


@pytest.mark.parametrize(
    "line",
    [
        f"databurst graph study-end {PROJECT} {STUDY} --yes",
        f"databurst graph-proposal count --study {STUDY} --without src_2/1",
        f"databurst graph-proposal save --edits - --study-part {STUDY}/src_2/1",
    ],
)
def test_the_commands_an_agent_studies_with_parse(line):
    parse(line)
