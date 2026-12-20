"""
``databurst graph study``: start the project's business graph study as you, and follow it until it ends or waits.

While the study asks you something and both stdin and stderr are a terminal, the command shows each question with
its evidence and choices and sends your answers, or your skip, through the run's wait routes, then follows on.
Otherwise it ends there, and ``next`` names the command that reads the question.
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
    pending=("pending", "queued_slot", "running", "queued_capacity", "waiting", "waiting_answer"),
    success=("done",),
    failure=("skipped", "failed", "cancelled", "ended_by_admin"),
)
#: A wait on you that this command does not answer: the reason the follow ends with.
WAITS_ON_YOU = "waits_on_you"
_SKIP = {"kind": "skip", "choice": None, "text": None}
#: The longest free answer the server takes (``AgentNodeAnswer.text``'s ``maxLength``).
MAX_ANSWER_CHARS = 2000
#: Starts a free answer that is only digits, which would otherwise pick a choice.
OWN_WORDS = "="

GRAPH_STUDY_HELP = """Start the project's business graph study as you, and follow it.

\b
The study reads the project's tables and proposes items in the business
graph's draft for your review. While it asks you a question on a terminal,
answer each with a choice's number, your own words (start with = for
words that are only a number, as =42), or s to skip it.
Without a terminal, or when it waits on your approval in the web chat, the
command ends with outcome success, reason waits_on_you, and `next`.
\b
A study that fails, is cancelled or ended exits 5. Running out of time
exits 4, and `next` follows the same study again: its request id answers
the first start and starts nothing new.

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
    """
    from databurst_cli import waits  # noqa: PLC0415
    from databurst_cli.errors import DataburstResponseInvalid  # noqa: PLC0415
    from databurst_cli.invoke import CallValues, build_request  # noqa: PLC0415
    from databurst_cli.operations.graph import GRAPH_STUDY_STATUS  # noqa: PLC0415

    request = build_request(GRAPH_STUDY_STATUS, CallValues(path={"start_id": start_id}), project_id)
    answering_s = 0.0

    def follow_clock() -> float:
        return clock() - answering_s

    def step(fetch: Fetch) -> Reading:
        status = fetch(GRAPH_STUDY_STATUS, request)
        reading = waits.read_status(STUDY_WAIT, status, COMMAND)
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

    return waits.poll(
        session,
        step,
        command=COMMAND,
        status_operation=GRAPH_STUDY_STATUS.operation_id,
        bound={"project_id": project_id, "start_id": start_id},
        limit=timeout_s if timeout_s is not None else session.transport.settings.wait.default_timeout_s,
        on_state=on_state,
        clock=follow_clock,
        sleep=sleep,
    )


def next_step(outcome: WaitOutcome, resume: str, profile_words: list[str]) -> str:
    """After the follow: read the question it could not ask, follow again after an approval, or read the graph."""
    status = outcome.status
    if outcome.reason == WAITS_ON_YOU and status["phase"] == "waiting_answer":
        return shlex.join(
            [CLI_COMMAND, "workflow-run", "wait", status["workflow_id"], status["run_id"], *profile_words]
        )
    if outcome.reason == WAITS_ON_YOU:
        return resume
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
