"""
The graph's YAML files: ``graph pull`` and what ``graph-proposal save`` sends of one, and the wait for a version
that a publish or a rebuild starts.
"""

from __future__ import annotations

import copy
import errno
import json

import pytest
import yaml
from conftest import PROJECT, SERVER, TOKEN, answer
from graph_proposal_answers import ANSWERS, SAVED

from databurst_cli import waits
from databurst_cli.cli.graph_file import read_file
from databurst_cli.errors import DataburstWaitError
from databurst_cli.invoke import Session
from databurst_cli.operations.graph_proposal import GRAPH_PROPOSAL_PUBLISH
from databurst_cli.operations.graph_version import GRAPH_VERSION_REBUILD
from databurst_cli.tokens import StaticToken
from databurst_cli.transport import Transport

GRAPH = f"/api/semantic/projects/{PROJECT}/graph"
FILE = f"{GRAPH}/file"
PROPOSALS = f"{GRAPH}/proposals"

#: The grammar's canonical example: a person matched across three sources, an order, a segment, an event and
#: a metric described with a gap, and the open layer.
DOCUMENT = {
    "schema_version": 1,
    "revision": 4,
    "nodes": [
        {
            "id": "person",
            "kind": "entity",
            "name": "person",
            "description": "Someone the business sells to, in any source.",
            "words": ["client"],
            "author": "sub-publisher",
            "origin": "cli",
            "state": "bound",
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
        {"id": "gift_card", "kind": "concept", "name": "gift card", "description": None},
    ],
    "edges": [
        {
            "id": "st_gift_card_revenue",
            "subject": "gift_card",
            "relation": "excludes",
            "object": "revenue",
            "note": "A gift card is not a sale.",
            "valid_from": "2026-01-01",
        },
        {"id": "st_revenue_payment", "subject": "revenue", "relation": "measured_by", "object": "payment"},
        {"id": "st_customer_person", "subject": "customer", "relation": "is_a", "object": "person"},
    ],
}


@pytest.fixture(autouse=True)
def _proposals(server):
    server.client_config["api_version"] = "1.2"


def _graph(document: dict | None = None) -> dict:
    """The document of the live graph, which has no revision."""
    return {key: value for key, value in copy.deepcopy(document or DOCUMENT).items() if key != "revision"}


def _pulled(document: dict | None = None, proposal: str | None = None) -> dict:
    """``GET /graph/file``'s answer."""
    return {
        "warehouse": "hub-1",
        "version": 12,
        "proposal": proposal,
        "token": "dG9rZW4=",
        "document": _graph(document),
        "hidden_parts": False,
    }


def _file() -> dict:
    """The live graph's file, as a pull writes it."""
    return {"version": 12, "proposal": None, "warehouse": "hub-1", **_graph(), "token": "dG9rZW4="}


def _write(path, document: dict) -> str:
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return str(path)


#: What ``graph-proposal save`` passes besides the file.
SAID = ("--title", "Turnover means revenue", "--source", '{"kind": "person", "words": "We call it turnover"}')


def test_pull_writes_the_live_graph_as_yaml_with_its_version_and_token(cli, server, profile_env):
    server.on("GET", FILE, answer(200, _pulled()))

    run = cli("graph", "pull", "--file", "graph.yaml")

    assert run.code == 0, run.stderr
    written = yaml.safe_load((profile_env["work"] / "graph.yaml").read_text(encoding="utf-8"))
    assert written == _file()
    assert list(written) == ["version", "proposal", "warehouse", "schema_version", "nodes", "edges", "token"]
    assert run.json()["result"] == {
        "file": "graph.yaml",
        "version": 12,
        "proposal": None,
        "warehouse": "hub-1",
        "nodes": 8,
        "edges": 3,
        "hidden_parts": False,
    }


def test_pull_asks_for_the_proposal_and_the_warehouse_it_names(cli, server):
    server.on("GET", FILE, answer(200, _pulled(proposal="gp_7f3a")))

    assert cli("graph", "pull", "--file", "g.yaml", "--proposal", "gp_7f3a", "--warehouse", "hub-2").code == 0

    assert dict(server.calls("GET", FILE)[0].url.params) == {"warehouse": "hub-2", "proposal": "gp_7f3a"}


def test_a_pulled_file_saved_with_no_edit_sends_the_document_and_the_token_as_they_were_answered(cli, server):
    # An item this client's classes do not know, and texts another YAML reader takes for values.
    document = copy.deepcopy(DOCUMENT)
    document["nodes"][0]["binding"]["mappings"][0]["lookup_table"] = "x"
    document["nodes"].append({"id": "later", "kind": "a_kind_added_later", "ratio": 1.0})
    document["nodes"][-2]["words"] = LOOKALIKES
    server.on("GET", FILE, answer(200, _pulled(document)))
    server.on("POST", PROPOSALS, answer(200, SAVED))

    assert cli("graph", "pull", "--file", "graph.yaml").code == 0
    run = cli("graph-proposal", "save", "--file", "graph.yaml", *SAID)

    assert run.code == 0, run.stderr
    [sent] = server.calls("POST", PROPOSALS)
    assert json.loads(sent.content)["file"] == {"token": "dG9rZW4=", "document": _graph(document)}
    assert sent.url.params["warehouse"] == "hub-1", "the file says which warehouse it is of"


def test_pull_keeps_an_existing_file_unless_replace_is_given(cli, server, profile_env):
    (profile_env["work"] / "graph.yaml").write_text("my edits\n", encoding="utf-8")
    server.on("GET", FILE, answer(200, _pulled()))

    kept = cli("graph", "pull", "--file", "graph.yaml")
    replaced = cli("graph", "pull", "--file", "graph.yaml", "--replace")

    assert kept.code == 2
    assert kept.error()["code"] == "usage_invalid"
    assert replaced.code == 0, replaced.stderr
    assert len(server.calls("GET", FILE)) == 1


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda file: file.pop("token"), "has no token"),
        (lambda file: file.pop("nodes"), "nodes: missing"),
        (lambda file: file.update(revision=4), "revision: unknown key"),
        (lambda file: file["nodes"][0].update(name=float("inf")), "nodes[person].name: inf is not a JSON number"),
    ],
    ids=["no token", "no nodes", "a key no pull writes", "no JSON value"],
)
def test_a_file_that_is_no_pulled_one_is_refused_before_sending(cli, server, profile_env, change, said):
    file = _file()
    change(file)
    _write(profile_env["work"] / "graph.yaml", file)
    if said.endswith("number"):
        text = (profile_env["work"] / "graph.yaml").read_text(encoding="utf-8").replace(".inf", "!!float .inf")
        (profile_env["work"] / "graph.yaml").write_text(text, encoding="utf-8")

    run = cli("graph-proposal", "save", "--file", "graph.yaml", *SAID)

    assert run.code == 2
    assert run.error()["code"] == "graph_file_invalid"
    assert said in run.error()["message"]
    assert server.calls("POST", PROPOSALS) == []


def test_a_key_given_twice_is_refused_not_overwritten(cli, server, tmp_path):
    text = yaml.safe_dump(_file(), sort_keys=False) + "version: 9\n"
    (tmp_path / "graph.yaml").write_text(text, encoding="utf-8")

    run = cli("graph-proposal", "save", "--file", str(tmp_path / "graph.yaml"), *SAID)

    assert run.code == 2
    assert run.error()["code"] == "graph_file_invalid"
    assert server.calls("POST", PROPOSALS) == []


def test_a_date_typed_without_quotes_is_sent_as_written(cli, server, tmp_path):
    text = yaml.safe_dump(_file(), sort_keys=False).replace("valid_from: '2026-01-01'", "valid_from: 2026-01-01")
    assert "valid_from: 2026-01-01" in text
    (tmp_path / "graph.yaml").write_text(text, encoding="utf-8")
    server.on("POST", PROPOSALS, answer(200, SAVED))

    run = cli("graph-proposal", "save", "--file", str(tmp_path / "graph.yaml"), *SAID)

    assert run.code == 0, run.stderr
    assert (
        json.loads(server.calls("POST", PROPOSALS)[0].content)["file"]["document"]["edges"][0]["valid_from"]
        == "2026-01-01"
    )


VERSION = {
    "cause": None,
    "change_kind": "additive",
    "warehouse": "hub-1",
    "deadline_at": "2026-11-30T12:00:00Z",
    "started_by_you": True,
    "ended_at": None,
    "failed_items": [],
    "failure_code": None,
    "hidden_parts": False,
    "live_at": None,
    "not_built": [],
    "nothing_left": [],
    "published_at": "2026-11-30T11:00:00Z",
    "published_by": "sub-publisher",
    "run_id": None,
    "state": "applying",
    "unserved_cubes": [],
    "version": 3,
}
#: What starts a version and waits for it: the command, and the path it posts to.
STARTS = {
    "publish": (("graph-proposal", "publish", "--count-id", ANSWERS["count"]["id"]), f"{PROPOSALS}/publish"),
    "rebuild": (("graph-version", "rebuild", PROJECT, "2", "--preview-id", "pv-1"), f"{GRAPH}/versions/2/rebuild"),
}


@pytest.mark.parametrize("start", ["publish", "rebuild"])
@pytest.mark.parametrize(("state", "code"), [("failed", 5), ("cancelled", 5), ("live", 0)])
def test_publish_and_rebuild_wait_for_the_version_only(cli, server, start, state, code):
    command, path = STARTS[start]
    failure = "graph_build_failed" if state == "failed" else None
    ended = {**VERSION, "member_names": None, "state": state, "failure_code": failure}
    server.on("GET", f"{PROPOSALS}/counts/{ANSWERS['count']['id']}", answer(200, ANSWERS["count"]))
    server.on("POST", path, answer(202, VERSION))
    server.on("GET", f"{GRAPH}/versions/3", answer(200, ended))

    run = cli(*command, "--wait")

    assert run.code == code, run.stderr
    assert run.json()["wait"]["state"] == state
    assert [r.url.path for r in server.requests if "/metrics" in r.url.path] == []


def test_a_metric_answering_model_version_unavailable_is_not_asked_again(cli, server):
    path = f"/api/semantic/projects/{PROJECT}/metrics/query"
    refusal = {"detail": "the model is compiling", "code": "model_version_unavailable", "retry_after_s": 20}
    server.on("POST", path, answer(503, refusal, headers={"Retry-After": "20"}))

    run = cli("metrics", "query", "revenue", "--grain", "day", "--last", "7d")

    assert run.code == 6
    error = run.error()
    assert error["code"] == "model_version_unavailable"
    assert error["hint"]
    assert error["details"]["retry_after_s"] == 20
    [sent] = server.calls("POST", path)
    assert "idempotency-key" not in sent.headers


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("0042", "0042"),
        ("10:30", "10:30"),
        ("1_000", "1_000"),
        ("yes", "yes"),
        ("no", "no"),
        ("on", "on"),
        ("True", "True"),
        ("2026-01-01", "2026-01-01"),
        (".nan", ".nan"),
        ("0x1F", "0x1F"),
        ("12", 12),
        ("-3", -3),
        ("2.5", 2.5),
        ("1e3", 1000.0),
        ("true", True),
        ("false", False),
        ("null", None),
        ("~", None),
        ("", None),
    ],
)
def test_a_plain_value_reads_as_json_would_read_it(tmp_path, written, read):
    (tmp_path / "graph.yaml").write_text(f"value: {written}\n", encoding="utf-8")

    assert read_file(str(tmp_path / "graph.yaml")) == {"value": read}


#: Text a YAML reader could take for a number, a boolean, null or a date, or whose line breaks it could fold.
LOOKALIKES = [
    "0042", "10:30", "1_000", "yes", "no", "on", "off", "y", "True", "1e3", "12", "-3", "2.5", "true", "null", "~", "",
    "2026-01-01", ".nan", "-.inf", "0x1F", "a\nb", "a\x85b", "a\u2028b", "a\u2029b", "a\rb", "a\r\nb", " lead",
    "trail ", "#hash", "key: value", "- item", "'single'", '"double"', "tab\there", "Café", "<<", "&anchor", "*alias",
]  # fmt: skip


def test_a_failed_write_leaves_the_file_as_it_was(cli, server, profile_env, monkeypatch):
    target = profile_env["work"] / "graph.yaml"
    target.write_text("revision: 1\n", encoding="utf-8")

    def full_disk(_data, stream, **_options):
        stream.write("schema_version: 1\nrevision: 4\nnodes: []\n")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(yaml, "dump", full_disk)
    server.on("GET", FILE, answer(200, _pulled()))

    run = cli("graph", "pull", "--file", "graph.yaml", "--replace")

    assert run.code == 2
    assert "No space left on device" in run.error()["message"]
    assert target.read_text(encoding="utf-8") == "revision: 1\n"
    assert [path.name for path in profile_env["work"].iterdir()] == ["graph.yaml"]


def test_a_replaced_file_keeps_its_permissions(cli, server, profile_env):
    target = profile_env["work"] / "graph.yaml"
    target.write_text("revision: 1\n", encoding="utf-8")
    target.chmod(0o640)
    server.on("GET", FILE, answer(200, _pulled()))

    assert cli("graph", "pull", "--file", "graph.yaml", "--replace").code == 0

    assert target.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize(
    ("written", "path"),
    [
        ("!!set {a: null, b: null}", "edges[st_gift_card_revenue].note: a set"),
        ("!!binary aGk=", "edges[st_gift_card_revenue].note: a bytes"),
        ("!!timestamp 2026-01-01", "edges[st_gift_card_revenue].note: a date"),
        ("!!float .nan", "edges[st_gift_card_revenue].note: nan"),
    ],
    ids=["set", "binary", "timestamp", "nan"],
)
def test_a_value_json_cannot_carry_is_refused_before_sending(cli, server, tmp_path, written, path):
    text = yaml.safe_dump(_file(), sort_keys=False).replace("note: A gift card is not a sale.", f"note: {written}")
    assert written in text
    (tmp_path / "graph.yaml").write_text(text, encoding="utf-8")

    run = cli("graph-proposal", "save", "--file", str(tmp_path / "graph.yaml"), *SAID)

    assert run.code == 2
    error = run.error()
    assert error["code"] == "graph_file_invalid"
    assert any(problem.startswith(path) for problem in error["details"]["problems"]), error
    assert server.calls("POST", PROPOSALS) == []


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("relation: excludes", "relation: &r excludes"),
        ("relation: measured_by", "relation: *r"),
        ("schema_version: 1", "schema_version: 1\n<<: {extra: 1}"),
        ("schema_version: 1", "schema_version: 1\n? [a, b]\n: x"),
        ("schema_version: 1", "schema_version: 1\n1: x"),
    ],
    ids=["anchor", "alias", "merge key", "complex key", "key not text"],
)
def test_a_file_using_yaml_beyond_json_is_refused_by_name(cli, server, tmp_path, before, after):
    text = yaml.safe_dump(_file(), sort_keys=False).replace(before, after, 1)
    assert after in text
    (tmp_path / "graph.yaml").write_text(text, encoding="utf-8")

    run = cli("graph-proposal", "save", "--file", str(tmp_path / "graph.yaml"), *SAID)

    assert run.code == 2
    assert run.error()["code"] == "graph_file_invalid"
    assert server.calls("POST", PROPOSALS) == []


def test_an_interrupted_save_says_the_proposal_may_have_been_saved(cli, server, tmp_path):
    def interrupt(_request):
        raise KeyboardInterrupt

    server.on("POST", PROPOSALS, interrupt)

    run = cli("graph-proposal", "save", "--file", _write(tmp_path / "graph.yaml", _file()), *SAID)

    assert run.code == 1
    assert run.error()["code"] == "interrupted"


def test_a_save_interrupted_before_sending_is_cancelled(cli, server, tmp_path):
    def interrupt(_request):
        raise KeyboardInterrupt

    server.on("GET", "/api/auth/client-config", interrupt)

    run = cli("graph-proposal", "save", "--file", _write(tmp_path / "graph.yaml", _file()), *SAID)

    assert run.code == 1
    assert run.error()["code"] == "cancelled"
    assert server.calls("POST", PROPOSALS) == []


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _version(state: str) -> object:
    failure = "graph_build_failed" if state == "failed" else None
    return answer(200, {**VERSION, "member_names": None, "state": state, "failure_code": failure})


def _wait(server, op, timeout: float | None = None) -> tuple[waits.WaitOutcome, Clock]:
    clock = Clock()
    transport = Transport(server=SERVER, tokens=StaticToken(TOKEN), client_kind="sdk", http=server.client())
    bound = {"project_id": PROJECT, "version": "3", "warehouse": "hub-1"}
    outcome = waits.run(
        Session(transport), op.wait, bound, timeout_s=timeout, project=PROJECT, clock=clock, sleep=clock.sleep
    )
    return outcome, clock


@pytest.mark.parametrize("op", [GRAPH_PROPOSAL_PUBLISH, GRAPH_VERSION_REBUILD], ids=["publish", "rebuild"])
@pytest.mark.parametrize("final", ["live", "superseded"])
def test_the_version_wait_polls_through_applying_and_building_to_success(server, op, final):
    server.on("GET", f"{GRAPH}/versions/3", _version("applying"), _version("building"), _version(final))

    outcome, clock = _wait(server, op)

    assert (outcome.outcome, outcome.state) == ("success", final)
    assert len(clock.sleeps) == 2
    assert [r.url.path for r in server.requests if "/metrics" in r.url.path] == []


@pytest.mark.parametrize("op", [GRAPH_PROPOSAL_PUBLISH, GRAPH_VERSION_REBUILD], ids=["publish", "rebuild"])
@pytest.mark.parametrize("final", ["failed", "cancelled"])
def test_the_version_wait_stops_on_a_failed_or_cancelled_version_after_building(server, op, final):
    server.on("GET", f"{GRAPH}/versions/3", _version("building"), _version(final))

    with pytest.raises(DataburstWaitError) as caught:
        _wait(server, op)

    assert caught.value.exit_code == 5
    assert caught.value.outcome.state == final


@pytest.mark.parametrize("start", ["publish", "rebuild"])
def test_a_version_wait_out_of_time_exits_4_and_names_the_wait_to_resume(cli, server, start):
    command, path = STARTS[start]
    server.on("GET", f"{PROPOSALS}/counts/{ANSWERS['count']['id']}", answer(200, ANSWERS["count"]))
    server.on("POST", path, answer(202, VERSION))
    server.on("GET", f"{GRAPH}/versions/3", _version("building"))

    run = cli(*command, "--wait", "--timeout", "0.001")

    assert run.code == 4
    assert run.error()["code"] == "wait_pending"
    assert run.json()["wait"]["state"] == "building"
    resume = f"databurst graph-version get {PROJECT} 3 --warehouse hub-1 --wait --timeout 0.001 --project {PROJECT}"
    assert run.json()["next"] == resume

    server.on("GET", f"{GRAPH}/versions/3", _version("live"))
    resumed = cli(*resume.split()[1:])
    assert (resumed.code, resumed.json()["wait"]["state"]) == (0, "live"), resumed.stderr
