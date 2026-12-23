"""
``databurst graph study``: start the project's business graph study as you, and follow it until it ends or waits.

While the study asks you something and both stdin and stderr are a terminal, the command shows each question with
its evidence and choices and sends your answers, or your skip, through the run's wait routes, then follows on.
Otherwise it ends there, and ``next`` names the command that reads the question.

An ended study is followed until the server recorded what it left (``ended.recorded``): a study can end ``done``
with its save refused, and a failed one names its codes only then.
"""

from __future__ import annotations

import shlex
import sys
import time
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING, Any, TextIO

import click

from databurst_cli.cli.common import common_options, console_for
from databurst_cli.operation import Wait
from databurst_cli.settings import CLI_COMMAND, SETTINGS

if TYPE_CHECKING:
    from collections.abc import Callable

    from databurst_cli.cli.console import Console
    from databurst_cli.errors import DataburstWaitError
    from databurst_cli.invoke import Session
    from databurst_cli.transport import Request
    from databurst_cli.waits import Fetch, Reading, WaitOutcome

    #: Takes the questions of one open wait and answers one answer per question, in the order asked.
    Asker = Callable[[list[dict[str, Any]]], list[dict[str, Any]]]
    #: Records one stderr event: its name and fields.
    Events = Callable[[str, dict[str, Any]], None]

COMMAND = f"{CLI_COMMAND} graph study"
#: The study's phases as the status route answers them.
STUDY_WAIT = Wait(
    status_operation="graph_study_status",
    bind=(("project_id", "path:project_id"), ("start_id", "/start_id")),
    field="/phase",
    pending=("pending", "queued_slot", "running", "queued_capacity", "queued_spend", "waiting", "waiting_answer"),
    success=("done",),
    failure=("skipped", "failed", "cancelled", "ended_by_admin"),
)
#: A wait on you that this command does not answer: the reason the follow ends with.
WAITS_ON_YOU = "waits_on_you"
#: Said once each time the study starts waiting for the agent budget, which can last until the billing cycle ends.
BUDGET_WAIT = (
    "the organization has used half of its agent budget for this billing cycle; the study starts by itself when the "
    "budget renews, or after an admin raises it"
)
#: The phases of a study that stopped before it was done, whose run may have saved something or failed for a reason.
STOPPED = frozenset({"failed", "cancelled", "ended_by_admin"})
#: How long a stopped study is read again for what it left, which the server records after the phase.
STOPPED_END_WAIT_S = 60.0
#: A study's failure codes that have no ``graph_study_<code>`` entry in the server's error registry.
_FAILURE_HINTS = {
    "save_refused": "The save of its proposals was refused. Start the study again to propose them anew.",
    "preview_failed": "The preview of what it drafted failed. Start the study again.",
    "preview_unavailable": "Its preview could not run. Start the study again later.",
    "deadline_reached": "The study ran out of time. Start it again.",
    "table_unreadable": "A table could not be read. Check that you can query the tables, then start it again.",
    "warehouse_unavailable": "The data hub did not answer. Start the study again later.",
    "model_unavailable": "The AI model did not answer. Start the study again later.",
    "executor_unavailable": "The study could not run its checks. Start it again later.",
    "draft_changed": "Somebody changed the same items while the study worked. Start it again.",
    "cancelled": "The study was stopped before it finished.",
    "unanswered": "Its question was not answered. Start the study again and answer it.",
}
_SKIP = {"kind": "skip", "choice": None, "text": None}
#: The longest free answer the server takes (``AgentNodeAnswer.text``'s ``maxLength``).
MAX_ANSWER_CHARS = 2000
#: Starts a free answer that is only digits, which would otherwise pick a choice.
OWN_WORDS = "="

GRAPH_STUDY_HELP = """Start the project's business graph study as you, and follow it.

\b
The study reads the project's tables. What it finds is saved, once you
approve it, as a proposal of yours, sent to the publishers at once. While
it asks you a question on a terminal, answer each with a choice's number,
your own words (start with = for words that are only a number, as =42), or
s to skip it.
Without a terminal, or when it waits on your approval in the web chat, the
command ends with outcome success, reason waits_on_you, and `next`.
\b
Exit 0 with wait.state done: its proposal is saved, and `next` reads it, or
it had nothing to propose. Exit 5: it failed, was cancelled or ended, its
proposals were not approved or not saved, or they may be saved in part;
the error says which, and names its failure codes. Running out
of time exits 4, and `next` follows the same study again: its request id
answers the first start and starts nothing new.

\b
Examples:
  databurst graph study
  databurst graph study --request-id onboarding-1"""


def _read_answer(console: Console, stdin: TextIO, choices: int) -> dict[str, Any]:
    from databurst_cli.errors import DataburstUsageError  # noqa: PLC0415

    while True:
        console.stderr.write(f"answer (a choice's number, your own words ({OWN_WORDS}42 for a number), or s to skip): ")
        console.stderr.flush()
        line = stdin.readline()
        if not line:
            raise DataburstUsageError(f"{COMMAND}: stdin ended before the study's question was answered")
        text = line.strip()
        if text.lower() == "s":
            return dict(_SKIP)
        if text.isdigit():
            if 1 <= int(text) <= choices:
                return {"kind": "choice", "choice": int(text) - 1, "text": None}
            continue
        own = text.removeprefix(OWN_WORDS).strip()
        if len(own) > MAX_ANSWER_CHARS:
            console.stderr.write(f"that answer has {len(own)} characters; the most is {MAX_ANSWER_CHARS}\n")
            continue
        if own:
            return {"kind": "free_text", "choice": None, "text": own}


def terminal_asker(console: Console, stdin: TextIO) -> Asker:
    """Ask each question on the terminal: its text, evidence and numbered choices, the agent's suggestion marked."""

    def ask(questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        answers = []
        for number, question in enumerate(questions, 1):
            lines = [f"question {number} of {len(questions)}: {question['text']}"]
            lines += [f"  evidence: {evidence}" for evidence in question["evidence"]]
            lines += [
                f"  {index}. {choice}" + (" (suggested)" if index - 1 == question["suggested"] else "")
                for index, choice in enumerate(question["choices"], 1)
            ]
            console.inform("study_question", {"number": number}, "\n".join(lines))
            answers.append(_read_answer(console, stdin, len(question["choices"])))
        return answers

    return ask


def _send_reply(session: Session, request: Request, events: Events, sleep: Callable[[float], None]) -> None:
    """
    Send an answer or skip once the person gave it, retrying the same one after a transient failure.

    A resend is safe: the wait's attempt and generation settle it once, and a later send is ``workflow_wait_closed``,
    which says only that the question is settled (perhaps by an earlier send), so the follow goes on.
    """
    from databurst_cli.errors import DataburstNetworkError  # noqa: PLC0415
    from databurst_cli.transport import error_from, is_transient  # noqa: PLC0415

    policy = session.transport.settings.retry
    for attempt in range(policy.max_retries + 1):
        last = attempt == policy.max_retries
        try:
            answer = session.transport.exchange(request, retries=False)
        except DataburstNetworkError:
            if last:
                raise
            sleep(policy.backoff_s[min(attempt, len(policy.backoff_s) - 1)])
            continue
        if is_transient(answer.status) and not last:
            sleep(policy.backoff_s[min(attempt, len(policy.backoff_s) - 1)])
            continue
        if answer.status < 400:  # noqa: PLR2004
            return
        refused = error_from(answer, request)
        if refused.code != "workflow_wait_closed":
            raise refused
        events("study_question_settled", {"path": request.path})
        return


def _answer(
    fetch: Fetch, session: Session, status: dict[str, Any], asker: Asker, events: Events, sleep: Callable[[float], None]
) -> None:
    """Answer the run's open question that reaches you; one someone settled first is left for the next tick."""
    from databurst_cli.invoke import CallValues, build_request  # noqa: PLC0415
    from databurst_cli.operations.workflow_run import (  # noqa: PLC0415
        WORKFLOW_RUN_ANSWER,
        WORKFLOW_RUN_SKIP,
        WORKFLOW_RUN_WAIT,
    )

    path = {"workflow_id": status["workflow_id"], "run_id": status["run_id"]}
    listed = fetch(WORKFLOW_RUN_WAIT, build_request(WORKFLOW_RUN_WAIT, CallValues(path=path), None))
    found = [wait for wait in listed["waits"] if wait["state"] == "open" and wait["may_answer"]]
    if not found:
        return
    wait = found[0]
    answers = asker(wait["questions"])
    key = {"attempt_id": wait["attempt_id"], "generation": wait["generation"]}
    if all(answer == _SKIP for answer in answers):
        request = build_request(WORKFLOW_RUN_SKIP, CallValues(path=path, body=key, has_body=True), None)
    else:
        body = {**key, "answers": answers}
        request = build_request(WORKFLOW_RUN_ANSWER, CallValues(path=path, body=body, has_body=True), None)
    _send_reply(session, request, events, sleep)


def _failure_hint(code: str) -> str:
    from databurst_cli.error_codes import REGISTRY  # noqa: PLC0415 — loaded only on a failure

    if (info := REGISTRY.get(f"graph_study_{code}")) is not None:
        return info.hint
    return _FAILURE_HINTS.get(code, "This CLI does not know this code. Upgrade it, or ask whoever runs the server.")


def _not_a_success(status: dict[str, Any], said: str, hint: str | None = None) -> DataburstWaitError:
    """The failure of an ended study: ``said``, and each recorded failure code with its hint, then ``hint``."""
    from databurst_cli.errors import DataburstWaitError  # noqa: PLC0415

    ended = status.get("ended") or {"recorded": None, "failure_codes": []}
    failures = [{"code": code, "hint": _failure_hint(code)} for code in ended["failure_codes"]]
    codes = ", ".join(ended["failure_codes"]) or None
    hints = [failure["hint"] if len(failures) == 1 else f"{failure['code']}: {failure['hint']}" for failure in failures]
    return DataburstWaitError(
        f"{COMMAND}: {said}" + (f": {codes}" if codes else ""),
        hint=" ".join([*hints, hint] if hint else hints) or None,
        details={"state": status["phase"], "error": codes, "recorded": ended["recorded"], "failures": failures},
    )


#: What a study may have saved before it stopped, or saved in part: only the proposals say.
_CHECK_THE_PROPOSALS = (
    "Look at the graph's proposals for what it saved, then start the study again if something is missing."
)
#: A ``done`` study that is no success, by ``ended.recorded``: what is said, and the hint without failure codes.
_DONE_NOT_SAVED = {
    "not_saved": ("the study ended without saving its proposals", None),
    "not_approved": (
        "the study ended and its proposals were not approved, so nothing was saved",
        "They were declined or dismissed, or nobody answered in time. Start the study again to see new proposals.",
    ),
    "unrecorded": (
        "the study ended, but its proposals may be saved in part, or what it saved could not be confirmed",
        _CHECK_THE_PROPOSALS,
    ),
}


def _read_end(reading: Reading) -> Reading:
    """Read an ended study's phase with what the server recorded that it left."""
    from databurst_cli.errors import DataburstWaitError  # noqa: PLC0415

    status = reading.status
    phase, ended = status["phase"], status.get("ended")
    recorded = None if ended is None else ended["recorded"]
    state = f"{phase} (recorded={recorded})"
    if recorded == "recording" and phase in {"done", *STOPPED}:
        return replace(reading, outcome="pending", state=state, stop=None)
    if phase in STUDY_WAIT.failure:
        hint = _CHECK_THE_PROPOSALS if recorded in {"saved", "unrecorded"} else None
        return replace(reading, stop=_not_a_success(status, f"ended {phase}", hint))
    if reading.stop is not None:
        # A phase this CLI does not know: its error has the same fields as any other end.
        reading.stop.details = {**reading.stop.details, "error": None, "recorded": recorded, "failures": []}
        return reading
    # A null ``ended`` is a study with no record of its end, such as one an older server ran: its phase is all there is.
    if phase != "done" or recorded in {None, "saved", "nothing"}:
        return reading
    if recorded in _DONE_NOT_SAVED:
        return replace(reading, outcome="failure", state=state, stop=_not_a_success(status, *_DONE_NOT_SAVED[recorded]))
    stop = DataburstWaitError(
        f"{COMMAND}: ended.recorded is {recorded!r}, a value this CLI does not know",
        code="unexpected_wait_state",
        details={"state": state, "error": None, "recorded": recorded, "failures": []},
    )
    return replace(reading, outcome="failure", state=state, stop=stop)


def follow(
    session: Session,
    project_id: str,
    start_id: str,
    *,
    asker: Asker | None,
    timeout_s: float | None,
    events: Events,
    on_state: Callable[[WaitOutcome], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> WaitOutcome:
    """
    Poll the start until the study ends or waits on you; ``asker`` answers its questions, or ``None`` stops there.

    The time a person spends answering is left out of ``timeout_s``, and the reply is sent outside the poll's tick,
    so a slow answer is never dropped at the deadline.

    A study that failed, was cancelled or was ended by an admin ends the follow so even when what it left does not
    come: not within ``STOPPED_END_WAIT_S`` or ``timeout_s``, or because a later read fails.
    """
    from databurst_cli import waits  # noqa: PLC0415
    from databurst_cli.errors import DataburstError, DataburstResponseInvalid  # noqa: PLC0415
    from databurst_cli.invoke import CallValues, build_request  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_STUDY_STATUS  # noqa: PLC0415

    request = build_request(GRAPH_STUDY_STATUS, CallValues(path={"start_id": start_id}), project_id)
    bound = {"project_id": project_id, "start_id": start_id}
    answering_s = 0.0
    phase: str | None = None
    stopped: Reading | None = None
    started_at = stopped_at = clock()

    def follow_clock() -> float:
        return clock() - answering_s

    def step(fetch: Fetch) -> Reading:
        status = fetch(GRAPH_STUDY_STATUS, request)
        nonlocal phase, stopped, stopped_at
        if status.get("phase") == "queued_spend" and phase != "queued_spend":
            events("study_held", {"phase": "queued_spend", "why": BUDGET_WAIT})
        phase = status.get("phase")
        reading = _read_end(waits.read_status(STUDY_WAIT, status, COMMAND))
        if phase in STOPPED and reading.outcome == "pending":
            if stopped is None:
                stop = _not_a_success(status, f"ended {phase}, and what it left is not known yet", _CHECK_THE_PROPOSALS)
                stopped, stopped_at = replace(reading, outcome="failure", state=phase, stop=stop), clock()
            return stopped if clock() - stopped_at >= STOPPED_END_WAIT_S else reading
        if reading.outcome != "pending" or not status["waits_on_member"]:
            return reading
        if status.get("workflow_id") is None:
            raise DataburstResponseInvalid(
                f"{COMMAND}: the study waits on you, but the server names no workflow_id; upgrade the server",
                details={"field": "workflow_id"},
            )
        if status["phase"] == "waiting_answer" and asker is not None:
            nonlocal answering_s
            asked_at = clock()
            _answer(fetch, session, status, asker, events, sleep)
            answering_s += clock() - asked_at
            return reading
        return replace(reading, outcome="success", reason=WAITS_ON_YOU)

    try:
        return waits.poll(
            session,
            step,
            command=COMMAND,
            status_operation=GRAPH_STUDY_STATUS.operation_id,
            bound=bound,
            limit=timeout_s if timeout_s is not None else session.transport.settings.wait.default_timeout_s,
            on_state=on_state,
            clock=follow_clock,
            sleep=sleep,
        )
    except DataburstError as exc:
        if stopped is None or stopped.stop is None or exc.code == "wait_failed":
            raise
        stopped.stop.outcome = waits.WaitOutcome(
            "failure", stopped.state, stopped.status, clock() - started_at, bound, stopped.status_operation
        )
        raise stopped.stop from None


def next_step(outcome: WaitOutcome, resume: str, profile_words: list[str]) -> str:
    """After the follow: read the question it could not ask, follow on after an approval, or read its proposal."""
    status = outcome.status
    if outcome.reason == WAITS_ON_YOU and status["phase"] == "waiting_answer":
        return shlex.join(
            [CLI_COMMAND, "workflow-run", "wait", status["workflow_id"], status["run_id"], *profile_words]
        )
    if outcome.reason == WAITS_ON_YOU:
        return resume
    if status["proposals"]:
        saved = status["proposals"][0]
        words = ["graph-proposal", "get", outcome.bound["project_id"], saved["id"], "--data-hub", saved["data_hub"]]
        return shlex.join([CLI_COMMAND, *words, *profile_words])
    return shlex.join([CLI_COMMAND, "graph", "status", "--project", outcome.bound["project_id"], *profile_words])


@click.command("study", help=GRAPH_STUDY_HELP, short_help="Start the business graph study and follow it")
@click.option(
    "--request-id",
    "request_id",
    default=None,
    metavar="ID",
    help="your id for this start; sent again, it starts nothing and follows the first start (default: a new one)",
)
@click.option(
    "--timeout",
    "timeout",
    type=click.FloatRange(min=0, min_open=True),
    default=None,
    metavar="S",
    help=f"seconds to follow before exit 4, resumable (default: {SETTINGS.wait.default_timeout_s:g})",
)
@click.option("--project", default=None, help="the project to act in (default: the active project)")
@common_options
@click.pass_context
def study(
    ctx: click.Context,
    request_id: str | None,
    timeout: float | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.runner import open_session, report_wait  # noqa: PLC0415
    from databurst_cli.errors import DataburstError  # noqa: PLC0415
    from databurst_cli.invoke import CallValues, resolve_project  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_STUDY, GRAPH_STUDY_STATUS  # noqa: PLC0415

    console, state = console_for(ctx, values)
    session, profile = open_session(values, console, state)
    request_id = request_id or f"cli-{uuid.uuid4().hex}"
    call = CallValues(body={"request_id": request_id}, has_body=True, project_flag=project)
    try:
        project_id = resolve_project(GRAPH_STUDY, call, session.active_project)
        assert project_id is not None
        explicit = values.get("profile")
        profile_words = ["--profile", explicit] if explicit is not None else []
        resume = shlex.join(
            [CLI_COMMAND, "graph", "study", "--request-id", request_id, "--project", project_id, *profile_words]
        )
        state["context"] = {
            "server": profile.server,
            "profile": profile.name,
            "project": project_id,
            "request_id": session.transport.request_id,
        }
        # From here the start may be out: an interrupt or a failure names the same start's retry.
        state["idempotency_key"] = request_id
        state["next"] = resume
        session.ensure_compatible(GRAPH_STUDY)
        session.ensure_compatible(GRAPH_STUDY_STATUS)
        state["sent"] = True
        try:
            started = session.call(GRAPH_STUDY, call)
        except DataburstError as exc:
            if exc.recovery.action == "retry" and exc.next_command is None:
                exc.next_command = resume
            raise
        start_id = started.raw["start_id"]
        console.event("study_started", {"start_id": start_id, "request_id": request_id})
        asker = terminal_asker(console, sys.stdin) if sys.stdin.isatty() and console.stderr_tty else None

        def run(on_state: Callable[[WaitOutcome], None]) -> WaitOutcome:
            return follow(
                session,
                project_id,
                start_id,
                asker=asker,
                timeout_s=timeout,
                events=console.event,
                on_state=on_state,
            )

        report_wait(
            run,
            console,
            {"result": None, "project": project_id, "follow": resume},
            (),
            None,
            resume,
            state,
            from_status=True,
            then=lambda outcome: next_step(outcome, resume, profile_words),
        )
    finally:
        session.transport.close()
