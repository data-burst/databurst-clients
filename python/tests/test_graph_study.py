"""``databurst graph study``: start the business graph study, follow it, and answer its question in the terminal."""

from __future__ import annotations

import io
import json

import pytest
from cli_parse import parse
from conftest import PROJECT, SERVER, TOKEN, answer

from databurst_cli.cli.console import Console
from databurst_cli.cli.graph_study import follow, terminal_asker
from databurst_cli.error_codes import REGISTRY
from databurst_cli.errors import DataburstResponseInvalid, DataburstUsageError, DataburstWaitError
from databurst_cli.invoke import Session
from databurst_cli.tokens import StaticToken
from databurst_cli.transport import Transport

START = f"/api/semantic/projects/{PROJECT}/graph/study"
STATUS = f"{START}/s-1"
WAIT = "/api/workflows/w-1/runs/r-1/wait"
QUESTION = {
    "text": "Are HubSpot contacts your app's users?",
    "evidence": ["check c-1"],
    "choices": ["Yes", "No"],
    "suggested": 0,
}


def _status(phase: str, *, waits_on_member: bool = False, **extra: object):
    return answer(
        200,
        {
            "ended": None,
            "joined_tables": [],
            "left_for_background": False,
            "phase": phase,
            "progress": None,
            "proposals": [],
            "run_id": "r-1",
            "slot_holders": [],
            "started_at": None,
            "waits_on_member": waits_on_member,
            "workflow_id": "w-1",
            **extra,
        },
    )


@pytest.fixture(autouse=True)
def _api_1_1(server) -> None:
    server.client_config["api_version"] = "1.1"


def _started(server) -> None:
    server.on("POST", START, answer(202, {"start_id": "s-1", "phase": "pending", "run_id": None, "workflow_id": "w-1"}))


def _open_wait(server) -> None:
    wait = {
        "attempt_id": "a-1",
        "node_id": "study",
        "generation": 2,
        "state": "open",
        "addressed": "starter",
        "may_answer": True,
        "may_skip": True,
        "questions": [QUESTION],
        "answers": None,
        "answered_by": None,
        "answered_at": None,
        "asked_at": "2026-12-19T09:00:00Z",
    }
    server.on(
        "GET",
        WAIT,
        answer(200, {"run_id": "r-1", "waits": [wait], "ended_by": None, "end_reason": None, "system_workflow": True}),
    )


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _follow(server, asker, *, clock: Clock | None = None, events: list | None = None, timeout_s: float = 60):
    clock = clock or Clock()
    transport = Transport(server=SERVER, tokens=StaticToken(TOKEN), client_kind="sdk", http=server.client())
    return follow(
        Session(transport),
        PROJECT,
        "s-1",
        asker=asker,
        timeout_s=timeout_s,
        events=lambda name, fields: (events if events is not None else []).append((name, fields)),
        clock=clock,
        sleep=clock.sleep,
    )


def test_a_study_is_started_in_the_active_project_and_followed_until_it_ends(cli, server):
    _started(server)
    server.on("GET", STATUS, _status("done"))

    run = cli("graph", "study", "--request-id", "onboarding-1")

    assert run.code == 0, run.stderr
    (sent,) = server.calls("POST", START)
    assert json.loads(sent.content) == {"request_id": "onboarding-1"}
    printed = run.json()
    assert printed["result"]["phase"] == "done"
    assert printed["wait"]["outcome"] == "success"
    assert printed["next"] == f"databurst graph status --project {PROJECT}"
    assert printed["follow"] == f"databurst graph study --request-id onboarding-1 --project {PROJECT}"
    assert run.events("study_started") == [{"event": "study_started", "start_id": "s-1", "request_id": "onboarding-1"}]


def test_a_study_that_saved_a_proposal_names_the_command_that_reads_it(cli, server):
    _started(server)
    saved = {"recorded": "saved", "failure_codes": []}
    proposals = [{"id": "gp_1", "data_hub": "hub-1"}, {"id": "gp_2", "data_hub": "hub-1"}]
    server.on("GET", STATUS, _status("done", ended=saved, proposals=proposals))

    printed = cli("graph", "study").json()

    assert printed["result"]["proposals"] == proposals
    assert printed["next"] == f"databurst graph-proposal get {PROJECT} gp_1 --data-hub hub-1"
    parse(printed["next"])


def test_a_start_without_a_request_id_sends_a_new_one_that_the_resume_repeats(cli, server):
    _started(server)
    server.on("GET", STATUS, _status("waiting", waits_on_member=True))

    run = cli("graph", "study")

    sent_id = json.loads(server.calls("POST", START)[0].content)["request_id"]
    assert sent_id.startswith("cli-")
    assert run.json()["next"] == f"databurst graph study --request-id {sent_id} --project {PROJECT}"


def test_without_a_terminal_a_question_ends_the_follow_and_next_reads_it(cli, server):
    _started(server)
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True))

    run = cli("graph", "study")

    assert run.code == 0, run.stderr
    printed = run.json()
    assert (printed["wait"]["outcome"], printed["wait"]["reason"]) == ("success", "waits_on_you")
    assert printed["next"] == "databurst workflow-run wait w-1 r-1"
    assert server.calls("GET", WAIT) == []


def test_a_refused_start_shows_its_code_and_hint_and_follows_nothing(cli, server):
    refusal = {"detail": "study definition 1 cannot be started by a member", "code": "graph_study_not_ready"}
    server.on("POST", START, answer(409, refusal))

    run = cli("graph", "study")

    assert run.code == 1
    error = run.error()
    assert error["code"] == "graph_study_not_ready"
    assert error["hint"]
    assert server.calls("GET", STATUS) == []


@pytest.mark.parametrize("phase", ["failed", "cancelled", "ended_by_admin", "skipped"])
def test_a_study_that_does_not_finish_exits_5_with_its_phase(cli, server, phase):
    _started(server)
    server.on("GET", STATUS, _status(phase))

    run = cli("graph", "study")

    assert run.code == 5
    assert run.error()["details"] == {"state": phase, "error": None, "recorded": None, "failures": []}


def _ended(phase: str, recorded: str, *codes: str):
    return _status(phase, ended={"recorded": recorded, "failure_codes": list(codes)})


def test_a_done_study_that_saved_nothing_exits_5_and_says_why(cli, server):
    _started(server)
    server.on("GET", STATUS, _ended("done", "not_saved", "save_refused"))

    run = cli("graph", "study")

    assert run.code == 5
    error = run.error()
    assert (error["code"], error["next"]) == ("wait_failed", None)
    assert error["message"].endswith("ended without saving its proposals: save_refused")
    assert "declined" not in error["hint"]
    assert error["details"] == {
        "state": "done",
        "error": "save_refused",
        "recorded": "not_saved",
        "failures": [{"code": "save_refused", "hint": error["hint"]}],
    }
    printed = run.json()
    assert printed["wait"]["outcome"] == "failure"
    assert printed["result"]["ended"]["recorded"] == "not_saved"


@pytest.mark.parametrize("recorded", ["saved", "nothing"])
def test_a_study_that_saved_or_had_nothing_to_propose_is_a_success(cli, server, recorded):
    _started(server)
    server.on("GET", STATUS, _ended("done", recorded))

    run = cli("graph", "study")

    assert run.code == 0, run.stderr
    printed = run.json()
    assert (printed["wait"]["outcome"], printed["wait"]["state"]) == ("success", "done")
    assert printed["result"]["ended"]["recorded"] == recorded


@pytest.mark.parametrize(
    ("last", "succeeds"), [(("done", "saved"), True), (("done", "not_saved", "preview_failed"), False)]
)
def test_a_done_study_is_followed_until_what_it_saved_is_recorded(server, last, succeeds):
    server.on("GET", STATUS, _ended("done", "recording"), _ended("done", "recording"), _ended(*last))

    if succeeds:
        assert _follow(server, None).state == "done"
    else:
        with pytest.raises(DataburstWaitError, match="preview_failed"):
            _follow(server, None)

    assert len(server.calls("GET", STATUS)) == 3


def test_a_done_study_still_recorded_at_the_timeout_can_be_followed_on(server):
    server.on("GET", STATUS, _ended("done", "recording"))

    with pytest.raises(DataburstWaitError) as stopped:
        _follow(server, None)

    assert (stopped.value.code, stopped.value.exit_code) == ("wait_pending", 4)
    assert stopped.value.details["state"] == "done (recorded=recording)"


def test_a_done_study_whose_proposals_were_not_approved_exits_5_and_never_says_it_found_nothing(cli, server):
    _started(server)
    server.on("GET", STATUS, _ended("done", "not_approved"))

    run = cli("graph", "study")

    assert run.code == 5
    error = run.error()
    assert error["code"] == "wait_failed"
    assert error["message"].endswith("its proposals were not approved, so nothing was saved")
    assert "declined or dismissed" in error["hint"]
    assert error["details"] == {"state": "done", "error": None, "recorded": "not_approved", "failures": []}
    assert run.json()["wait"]["outcome"] == "failure"


def test_a_done_study_saved_in_part_or_not_confirmed_is_no_success_and_points_at_the_proposals(cli, server):
    _started(server)
    server.on("GET", STATUS, _ended("done", "unrecorded"))

    run = cli("graph", "study")

    assert run.code == 5
    error = run.error()
    assert "may be saved in part" in error["message"]
    assert "Look at the graph's proposals" in error["hint"]
    assert error["details"] == {"state": "done", "error": None, "recorded": "unrecorded", "failures": []}


@pytest.mark.parametrize("phase", ["failed", "cancelled", "ended_by_admin"])
@pytest.mark.parametrize("recorded", ["saved", "unrecorded"])
def test_a_study_stopped_after_its_changes_were_approved_says_to_look_at_the_proposals(cli, server, phase, recorded):
    _started(server)
    server.on("GET", STATUS, _ended(phase, recorded))

    run = cli("graph", "study")

    assert run.code == 5
    error = run.error()
    assert f"ended {phase}" in error["message"]
    assert "Look at the graph's proposals" in error["hint"]
    assert (error["details"]["state"], error["details"]["failures"]) == (phase, [])


def test_a_recorded_end_this_cli_does_not_know_is_not_guessed(cli, server):
    _started(server)
    server.on("GET", STATUS, _ended("done", "half_saved"))

    run = cli("graph", "study")

    assert (run.code, run.error()["code"]) == (5, "unexpected_wait_state")
    assert run.error()["details"]["failures"] == []
    assert "half_saved" in run.error()["message"]


def test_a_phase_this_cli_does_not_know_has_the_same_details_as_any_other_end(cli, server):
    _started(server)
    server.on("GET", STATUS, _status("rebooting"))

    run = cli("graph", "study")

    assert (run.code, run.error()["code"]) == (5, "unexpected_wait_state")
    assert run.error()["details"] == {"state": "rebooting", "error": None, "recorded": None, "failures": []}


def test_a_study_waiting_for_the_agent_budget_is_followed_and_says_why_once(server):
    held = _status("queued_spend")
    server.on("GET", STATUS, _status("running"), held, held, _status("running"), _status("done"))
    events: list = []

    outcome = _follow(server, None, events=events)

    assert outcome.state == "done"
    [(name, fields)] = events
    assert (name, fields["phase"]) == ("study_held", "queued_spend")
    assert "budget" in fields["why"]


def test_a_failed_study_names_its_codes_with_the_registrys_hint_or_its_own(cli, server):
    _started(server)
    server.on("GET", STATUS, _ended("failed", "not_saved", "no_report", "preview_failed", "too_new"))

    run = cli("graph", "study")

    assert run.code == 5
    error = run.error()
    assert error["message"].endswith("ended failed: no_report, preview_failed, too_new")
    failures = {failure["code"]: failure["hint"] for failure in error["details"]["failures"]}
    assert failures["no_report"] == REGISTRY["graph_study_no_report"].hint
    assert "preview" in failures["preview_failed"]
    assert "does not know" in failures["too_new"]
    assert error["hint"] == " ".join(f"{code}: {hint}" for code, hint in failures.items())
    assert error["details"]["state"] == "failed"


STOPPED = ["failed", "cancelled", "ended_by_admin"]


@pytest.mark.parametrize("phase", STOPPED)
def test_a_stopped_study_is_read_again_until_what_it_left_is_recorded(server, phase):
    server.on("GET", STATUS, _ended(phase, "recording"), _ended(phase, "not_saved", "deadline_reached"))

    with pytest.raises(DataburstWaitError, match=f"ended {phase}: deadline_reached"):
        _follow(server, None)

    assert len(server.calls("GET", STATUS)) == 2


def test_a_study_cancelled_while_its_save_ran_is_sent_to_the_proposals_once_that_is_recorded(server):
    server.on("GET", STATUS, _ended("cancelled", "recording"), _ended("cancelled", "unrecorded"))

    with pytest.raises(DataburstWaitError) as stopped:
        _follow(server, None)

    assert "Look at the graph's proposals" in stopped.value.hint
    assert stopped.value.details["recorded"] == "unrecorded"


@pytest.mark.parametrize("phase", STOPPED)
@pytest.mark.parametrize("timeout_s", [5, 600])
def test_a_stopped_study_whose_end_is_never_recorded_says_it_is_not_known_and_to_look_at_the_proposals(
    server, phase, timeout_s
):
    server.on("GET", STATUS, _ended(phase, "recording"))
    clock = Clock()

    with pytest.raises(DataburstWaitError) as stopped:
        _follow(server, None, clock=clock, timeout_s=timeout_s)

    error = stopped.value
    assert (error.code, error.exit_code) == ("wait_failed", 5)
    assert error.message.endswith(f"ended {phase}, and what it left is not known yet")
    assert "Look at the graph's proposals" in error.hint
    assert error.details == {"state": phase, "error": None, "recorded": "recording", "failures": []}
    assert (error.outcome.outcome, error.outcome.state) == ("failure", phase)
    assert clock.now <= 90


@pytest.mark.parametrize("phase", STOPPED)
def test_a_stopped_study_the_server_stops_answering_for_still_ended_so(server, phase):
    server.on("GET", STATUS, _ended(phase, "recording"), answer(503, {"detail": "busy"}))

    with pytest.raises(DataburstWaitError, match=f"ended {phase}") as stopped:
        _follow(server, None)

    assert stopped.value.code == "wait_failed"


def test_an_answer_typed_in_the_terminal_is_sent_and_the_study_followed_on(server):
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True), _status("done"))
    _open_wait(server)
    server.on("POST", f"{WAIT}/answer", answer(204))
    choice = {"kind": "choice", "choice": 1, "text": None}

    outcome = _follow(server, lambda questions: [choice] * len(questions))

    assert outcome.state == "done"
    (sent,) = server.calls("POST", f"{WAIT}/answer")
    assert json.loads(sent.content) == {"attempt_id": "a-1", "generation": 2, "answers": [choice]}
    assert server.calls("POST", f"{WAIT}/skip") == []


def test_skipping_every_question_skips_the_wait(server):
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True), _status("running"), _status("done"))
    _open_wait(server)
    server.on("POST", f"{WAIT}/skip", answer(204))

    _follow(server, lambda questions: [{"kind": "skip", "choice": None, "text": None}] * len(questions))

    (sent,) = server.calls("POST", f"{WAIT}/skip")
    assert json.loads(sent.content) == {"attempt_id": "a-1", "generation": 2}
    assert server.calls("POST", f"{WAIT}/answer") == []


def test_a_question_someone_settled_first_is_not_asked(server):
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True), _status("done"))
    server.on(
        "GET",
        WAIT,
        answer(200, {"run_id": "r-1", "waits": [], "ended_by": None, "end_reason": None, "system_workflow": True}),
    )

    def never(_questions):
        raise AssertionError

    assert _follow(server, never).state == "done"


def test_a_server_that_names_no_workflow_is_a_response_error_not_a_guess(server):
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True, workflow_id=None))

    with pytest.raises(DataburstResponseInvalid, match="workflow_id"):
        _follow(server, lambda _questions: [])


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_the_terminal_shows_each_question_and_reads_a_choice_or_the_members_own_words():
    stderr = Terminal()
    asker = terminal_asker(Console(stderr=stderr), io.StringIO("9\n\n2\nOnly paying ones\n"))

    answers = asker([QUESTION, {**QUESTION, "text": "Which contacts?", "suggested": 1}])

    assert answers == [
        {"kind": "choice", "choice": 1, "text": None},
        {"kind": "free_text", "choice": None, "text": "Only paying ones"},
    ]
    shown = stderr.getvalue()
    assert shown.count("answer (") == 4
    assert "question 1 of 2: Are HubSpot contacts your app's users?\n  evidence: check c-1\n" in shown
    assert "  1. Yes (suggested)\n  2. No\n" in shown
    assert "  1. Yes\n  2. No (suggested)\n" in shown


def test_s_skips_a_question_and_a_closed_stdin_is_an_error():
    asker = terminal_asker(Console(stderr=io.StringIO()), io.StringIO("s\n"))

    assert asker([QUESTION]) == [{"kind": "skip", "choice": None, "text": None}]
    with pytest.raises(DataburstUsageError, match="stdin ended"):
        asker([QUESTION])


def test_the_time_spent_at_the_prompt_does_not_count_against_the_follow(server):
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True), _status("done"))
    _open_wait(server)
    server.on("POST", f"{WAIT}/answer", answer(204))
    clock = Clock()

    def slow(questions):
        clock.now += 10_000
        return [{"kind": "choice", "choice": 0, "text": None}] * len(questions)

    outcome = _follow(server, slow, clock=clock)

    assert outcome.state == "done"
    assert len(server.calls("POST", f"{WAIT}/answer")) == 1


def test_a_question_settled_elsewhere_while_answering_is_said_and_the_follow_goes_on(server):
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True), _status("done"))
    _open_wait(server)
    closed = {"detail": "the run no longer waits on this question", "code": "workflow_wait_closed"}
    server.on("POST", f"{WAIT}/answer", answer(409, closed))
    events: list = []

    outcome = _follow(server, lambda qs: [{"kind": "choice", "choice": 0, "text": None}] * len(qs), events=events)

    assert outcome.state == "done"
    assert [name for name, _ in events] == ["study_question_settled"]


def test_a_failed_send_of_an_answer_sends_the_same_answer_again_without_asking_again(server):
    server.on("GET", STATUS, _status("waiting_answer", waits_on_member=True), _status("done"))
    _open_wait(server)
    server.on("POST", f"{WAIT}/answer", answer(503, {"detail": "busy", "code": "workflows_unavailable"}), answer(204))
    asked = []

    def once(questions):
        asked.append(questions)
        return [{"kind": "choice", "choice": 1, "text": None}] * len(questions)

    _follow(server, once)

    sent = [json.loads(request.content) for request in server.calls("POST", f"{WAIT}/answer")]
    assert len(asked) == 1
    assert len(sent) == 2
    assert sent[0] == sent[1]


def test_a_start_that_fails_in_transit_names_the_same_request_id_retry(cli, server):
    server.on("POST", START, answer(503, {"detail": "busy", "code": "workflows_unavailable"}))

    run = cli("graph", "study", "--request-id", "onboarding-1", "--no-retry")

    assert run.error()["next"] == f"databurst graph study --request-id onboarding-1 --project {PROJECT}"


def test_an_interrupt_after_the_start_was_sent_names_its_request_id_and_the_retry(cli, server):
    def interrupted(_request):
        raise KeyboardInterrupt

    server.on("POST", START, interrupted)

    run = cli("graph", "study", "--request-id", "onboarding-1")

    error = run.error()
    assert error["code"] == "interrupted"
    assert error["details"]["idempotency_key"] == "onboarding-1"
    assert error["next"] == f"databurst graph study --request-id onboarding-1 --project {PROJECT}"


def test_a_number_after_an_equals_sign_is_the_members_own_words_and_a_long_answer_is_asked_again():
    stderr = Terminal()
    asker = terminal_asker(Console(stderr=stderr), io.StringIO("x" * 2001 + "\n=42\n"))

    assert asker([QUESTION]) == [{"kind": "free_text", "choice": None, "text": "42"}]
    assert "2000" in stderr.getvalue()
    assert "=" in stderr.getvalue().split("answer (", 1)[1].split(")", 1)[0]
