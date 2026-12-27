"""
``databurst graph-proposal save``, ``count`` and ``publish``: the steps that take more than one request.

A save sends a pulled file, and for a proposal that exists reads it first, so what the caller does not pass stays. A
count reads each proposal's digest, starts or joins the count and follows it to its end. A publish names exactly the
proposals its count counted. The answers of every step are cut to what the next one needs (``brief``), since a proposal
holds each of its items whole, twice: ``graph-proposal get`` and ``count-get`` print the whole ones.
"""

from __future__ import annotations

import shlex
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

import click

from databurst_cli.cli.common import common_options, console_for
from databurst_cli.settings import CLI_COMMAND, SETTINGS

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from databurst_cli.cli.console import Console
    from databurst_cli.invoke import Session
    from databurst_cli.operation import Operation
    from databurst_cli.waits import Fetch, Reading, WaitOutcome

COUNT_COMMAND = f"{CLI_COMMAND} graph-proposal count"
_PROJECT_HELP = "the project to act in (default: the active project)"
_WAREHOUSE_HELP = "the warehouse's id; required when the project has several"
#: The parts of a count's preview that ask for something before a publish; the rest is every item's own counts.
_PREVIEW_WARNINGS = ("publish_blocked_by", "names_taken", "role_losses", "unreached_cubes")
_CONFLICT_FIELDS = ("item", "path", "yours", "live")
#: The generated commands whose answer is a proposal, printed as ``brief`` cuts it.
BRIEF_OPERATIONS = frozenset(
    {
        "graph_proposal_dismiss",
        "graph_proposal_send_together",
        "graph_proposal_split",
        "graph_proposal_undo",
        "graph_proposal_withdraw",
        "graph_version_go_back",
    }
)
_BRIEF_FIELDS = (
    "id", "state", "title", "digest", "headline", "live_version", "reason", "reverses", "can", "dropped", "problems",
    "study_part", "same_column",
    "also_left_out", "also_hidden", "hidden_parts",
)  # fmt: skip


@dataclass(frozen=True)
class _Acting:
    """One command's session, and the project, warehouse and profile every request and ``next`` command names."""

    console: Console
    state: dict[str, Any]
    session: Session
    server: str
    project: str
    warehouse: str | None
    profile: str | None

    @property
    def query(self) -> dict[str, Any]:
        return {} if self.warehouse is None else {"warehouse": self.warehouse}

    def command(self, *words: str) -> str:
        """``databurst <words>`` for the same warehouse and profile."""
        where = [] if self.warehouse is None else ["--warehouse", self.warehouse]
        where += [] if self.profile is None else ["--profile", self.profile]
        return shlex.join([CLI_COMMAND, *words, *where])

    def send(self, op: Operation, *, path: dict[str, str] | None = None, body: Any = None) -> Any:  # noqa: ANN401
        """``op``'s ``Result``; from the first write on, an interrupt no longer says that nothing changed."""
        from databurst_cli.invoke import CallValues  # noqa: PLC0415

        self.state["sent" if body is not None else "reading"] = True
        call = CallValues(
            path=path or {}, query=self.query, body=body, has_body=body is not None, project_flag=self.project
        )
        return self.session.call(op, call)

    def of_study(self, study: str) -> _Acting:
        """The same in the warehouse ``study`` is of, which a project with several has to be told."""
        from databurst_cli.invoke import CallValues  # noqa: PLC0415
        from databurst_cli.operations.graph import GRAPH_STUDY_PROGRESS  # noqa: PLC0415

        self.state["reading"] = True
        found = self.session.call(GRAPH_STUDY_PROGRESS, CallValues(query={"study": study}, project_flag=self.project))
        return replace(self, warehouse=found.raw["warehouse"])

    def proposal(self, proposal_id: str) -> dict[str, Any]:
        from databurst_cli.operations.graph_proposal import GRAPH_PROPOSAL_GET  # noqa: PLC0415

        return self.send(GRAPH_PROPOSAL_GET, path={"proposal_id": proposal_id}).raw


@contextmanager
def _acting(
    ctx: click.Context, values: dict[str, Any], op: Operation, project: str | None, warehouse: str | None
) -> Iterator[_Acting]:
    from databurst_cli.cli.runner import open_session  # noqa: PLC0415
    from databurst_cli.invoke import CallValues, resolve_project  # noqa: PLC0415

    console, state = console_for(ctx, values)
    session, profile = open_session(values, console, state)
    try:
        project_id = resolve_project(op, CallValues(project_flag=project), session.active_project)
        assert project_id is not None
        state["context"] = {
            "server": profile.server,
            "profile": profile.name,
            "project": project_id,
            "request_id": session.transport.request_id,
        }
        session.ensure_compatible(op)
        yield _Acting(console, state, session, profile.server, project_id, warehouse, values.get("profile"))
    finally:
        session.transport.close()


def _json_objects(flag: str, texts: tuple[str, ...]) -> list[dict[str, Any]]:
    import json  # noqa: PLC0415

    from databurst_cli.errors import DataburstUsageError  # noqa: PLC0415

    found = []
    for text in texts:
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise DataburstUsageError(f"{flag} takes a JSON object: {exc}") from None
        if not isinstance(value, dict):
            raise DataburstUsageError(f"{flag} takes a JSON object, not {text}")
        found.append(value)
    return found


def brief(answer: dict[str, Any]) -> dict[str, Any]:
    """A proposal as a step answered it, without its items' contents; a split's answer holds two, a send's a list."""
    if "proposals" in answer:
        return {**answer, "proposals": [brief(each) for each in answer["proposals"]]}
    if "moved" in answer:
        return {**answer, "kept": brief(answer["kept"]), "moved": brief(answer["moved"])}
    return {
        **{key: answer[key] for key in _BRIEF_FIELDS if key in answer},
        "items": [{key: item[key] for key in ("item", "kind", "change")} for item in answer["items"]],
        "conflicts": [{key: each[key] for key in _CONFLICT_FIELDS} for each in answer["conflict_fields"]],
        "needs": [{key: need[key] for key in ("id", "title", "state", "changed")} for need in answer["needs"]],
    }


SAVE_HELP = """Save a changed graph file as a proposal.

\b
Nothing goes live: a proposal is yours until you send it, and a publisher
publishes it. The server compares the file with what its token says was
pulled, and keeps what differs. Every problem is answered at once, and then
nothing is stored. The answer's `dropped` is what the change takes away:
read it back to the person before you send the proposal.

\b
Say where the change comes from with --source, one JSON object each:
  {"kind": "person", "words": "Turnover means revenue here"}
  {"kind": "tables", "tables": [{"kind": "landed", "name": "orders"}]}
  {"kind": "document", "title": "Metrics", "url": "https://..."}
Add "items": ["revenue"] to one that is the source of some items only. A
source that names an item the file does not change is refused.

\b
To change a proposal, pull it, edit the file and save it with --proposal:
the title, note and sources you do not pass stay as they are. Without a
file, --note proposes a change in your own words.

\b
--edits takes edits by field in place of a whole file, such as a table for an
entity that another proposal of yours adds: a JSON file, or - for stdin, with
`content`, the list of edits, and `live_version`, the version you read:
  {"live_version": 12, "content": [{"id": "revenue", "add":
    {"words": ["turnover"]}}]}
With --proposal, `content` is the whole new content: send every edit the
proposal should hold, not only the new ones. Content of nothing but
{"id": "...", "delete": true} takes items the proposal adds out of it.
--study-part ties the proposal to a part of your open study.

\b
Examples:
  databurst graph-proposal save --file graph.yaml \\
    --title "Turnover means revenue" \\
    --source '{"kind": "person", "words": "We call it turnover"}'
  databurst graph-proposal save --file graph.yaml --proposal <proposal_id>
  databurst graph-proposal save --file graph.yaml --title "Add the books" \\
    --source '{"kind": "tables", "tables": [{"kind": "landed", "name": "books"}]}' \\
    --study-part <study_id>/src_2/1"""


@click.command("save", help=SAVE_HELP, short_help="Save a changed graph file as a proposal")
@click.option("--file", "path", default=None, metavar="PATH", help="a file `graph pull` wrote, changed")
@click.option("--edits", default=None, metavar="PATH", help="edits by field as JSON, in place of --file; - is stdin")
@click.option("--proposal", default=None, metavar="ID", help="save over this proposal, which the file was pulled with")
@click.option("--title", default=None, help="one line that says what changes; required for a new proposal")
@click.option("--note", default=None, help="your own words, for a publisher; required without a file")
@click.option("--source", "sources", multiple=True, metavar="JSON", help="where it comes from; required for a new one")
@click.option("--study-part", "study_part", default=None, metavar="STUDY/PART", help="the part of your study it is for")
@click.option("--warehouse", "warehouse", default=None, help="the warehouse's id (default: the file's)")
@click.option("--project", default=None, help=_PROJECT_HELP)
@common_options
@click.pass_context
def save(
    ctx: click.Context,
    path: str | None,
    edits: str | None,
    proposal: str | None,
    title: str | None,
    note: str | None,
    sources: tuple[str, ...],
    study_part: str | None,
    warehouse: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.graph_file import pulled_file  # noqa: PLC0415
    from databurst_cli.errors import DataburstUsageError  # noqa: PLC0415
    from databurst_cli.graph_proposals import replacement, sourced  # noqa: PLC0415
    from databurst_cli.operations.graph_proposal import GRAPH_PROPOSAL_REPLACE, GRAPH_PROPOSAL_SAVE  # noqa: PLC0415

    given: dict[str, Any] = {"title": title, "note": note, "study_part": study_part}
    given["sources"] = [sourced(each) for each in _json_objects("--source", sources)] or None
    if path is not None and edits is not None:
        raise DataburstUsageError("pass --file or --edits, not both")
    if path is None and edits is None and note is None:
        raise DataburstUsageError(
            "pass --file with a changed graph file, --edits with edits by field, or --note to say the change in words"
        )
    if proposal is None:
        missing = [flag for flag, value in (("--title", title), ("--source", given["sources"])) if value is None]
        if missing:
            raise DataburstUsageError(f"a new proposal needs {' and '.join(missing)}")
    if path is not None:
        file_hub, given["file"] = pulled_file(path)
        warehouse = warehouse if warehouse is not None else file_hub
    body = {key: value for key, value in given.items() if value is not None}
    if edits is not None:
        body |= _edits(edits)
    op = GRAPH_PROPOSAL_SAVE if proposal is None else GRAPH_PROPOSAL_REPLACE
    with _acting(ctx, values, op, project, warehouse) as acting:
        where = {}
        if proposal is not None:
            held = acting.proposal(proposal)
            if path is None and edits is None and held["item_count"]:
                raise DataburstUsageError(
                    f"{proposal} changes {held['item_count']} items, and a save replaces all of it: pull it with "
                    f"`{CLI_COMMAND} graph pull --file PATH --proposal {proposal}` and pass that file"
                )
            where, body = {"proposal_id": proposal}, replacement(held, body)
        if edits is not None:
            _name_every_edit(body)
        result = acting.send(op, path=where, body=body)
        acting.state["context"]["request_id"] = result.request_id
        _print_saved(acting, result.raw)


def _edits(path: str) -> dict[str, Any]:
    """The edits by field ``--edits`` names, with the live version they were made on, which may be null."""
    from databurst_cli.cli.runner import Stdin, body_file  # noqa: PLC0415
    from databurst_cli.errors import DataburstUsageError  # noqa: PLC0415

    held = body_file("--edits", path, Stdin())
    is_whole = isinstance(held, dict) and held.keys() == {"content", "live_version"}
    if not is_whole or not isinstance(held["content"], list) or not all(isinstance(e, dict) for e in held["content"]):
        raise DataburstUsageError(
            "--edits takes a JSON object with exactly `content`, the list of edits, and `live_version`, the live "
            "version they were made on (null when none was live)"
        )
    return held


def _name_every_edit(body: dict[str, Any]) -> None:
    """Make a source that names no items one of every item edited: the server fills that in for a file only."""
    added = [edit["new"] if isinstance(edit.get("new"), dict) else edit for edit in body["content"]]
    items = [each["id"] for each in added if "id" in each]
    body["sources"] = [each if each["items"] else {**each, "items": items} for each in body["sources"]]


def _print_saved(acting: _Acting, raw: dict[str, Any]) -> None:
    from databurst_cli.cli.output import emit  # noqa: PLC0415

    proposal_id = raw["id"]
    link = {"show": "all", "proposal": proposal_id, "hub": raw["warehouse"], "project": acting.project}
    saved = {**brief(raw), "link": f"{acting.server}/business-graph/proposals?{urlencode(link)}"}
    envelope: dict[str, Any] = {"result": saved, "project": acting.project}
    if saved["conflicts"]:
        envelope["hint"] = _settle_in_file(acting, proposal_id)
    elif "count" in raw["can"]:
        envelope["next"] = acting.command("graph-proposal", "count", proposal_id, "--project", acting.project)
    elif "send" in raw["can"]:
        envelope["next"] = _send_command(acting, [{"id": proposal_id, "digest": raw["digest"]}], raw["count"]["id"])
    if acting.console.output != "table":
        emit(acting.console, envelope, ())
        return
    acting.console.stdout.write("\n".join(_saved_lines(saved)) + "\n")
    for name in ("hint", "next"):
        if name in envelope:
            acting.console.notice(name, envelope[name], only_on_terminal=False)


def _send_command(acting: _Acting, proposals: list[dict[str, str]], count_id: str | None) -> str:
    """The send of the proposals as their author was shown them, all or none: one that changed since is refused."""
    import json  # noqa: PLC0415

    counted = ["--count-id", count_id or "null", "--proposals", json.dumps(proposals)]
    return acting.command("graph-proposal", "send-together", acting.project, *counted)


def _settle_in_file(acting: _Acting, proposal_id: str) -> str:
    """How an author settles a conflict: a proposal is sent only once it has none."""
    held = acting.command(
        "graph", "pull", "--file", f"{proposal_id}.yaml", "--proposal", proposal_id, "--project", acting.project
    )
    live = acting.command("graph", "pull", "--file", "live.yaml", "--project", acting.project)
    return (
        "Somebody changed the same thing since: ask which value is right. To take the live value, run "
        f"`{held}`, put that value in the file and save it with --proposal {proposal_id}. To keep yours, run "
        f"`{live}`, make the change again and save it as a new proposal, with the same title and sources."
    )


def _saved_lines(saved: dict[str, Any]) -> list[str]:
    """A saved proposal as text: a table would cut what it takes away."""
    import json  # noqa: PLC0415

    from databurst_cli.cli.console import conflict_lines  # noqa: PLC0415

    lines = [f"saved {saved['id']} ({saved['state']}): {saved['title']}"]
    lines += [f"  {item['item']} ({item['kind']}) {item['change']}" for item in saved["items"]]
    if saved["dropped"]:
        lines.append("takes away:")
        for each in saved["dropped"]:
            where = f"{each['item']} {each['path']}" if each["path"] else f"{each['item']}, the whole item"
            lines.append(f"  {where}: {', '.join(json.dumps(entry, ensure_ascii=False) for entry in each['entries'])}")
    if saved["conflicts"]:
        lines.append("changed by somebody else since:")
        lines += [f"  {line}" for each in saved["conflicts"] for line in conflict_lines(each)]
    lines += [
        f"{', '.join(each['items'])} read one column: {each['column']} of {each['table']}; is each one right?"
        for each in saved.get("same_column") or []
    ]
    lines += [f"no longer fits: {each['item'] or ''} {each['reason']}" for each in saved["problems"]]
    lines += [f"needs {need['id']} ({need['state']}): {need['title']}" for need in saved["needs"]]
    return [*lines, f"link: {saved['link']}"]


COUNT_HELP = f"""Count what proposals would change on real data, and wait for the figures.

\b
Several proposals are counted together, as they would be published. The
answer holds `summary`, what it says in sentences, each metric now and
after, the records that change, what would not be built, and `complete`:
whether every source was read. Only a complete count can be published. While
another count holds the project's one place, this one waits for it within
--timeout.

\b
Exit codes: 0 counted; 9 counted, but only on the data you may read; 5 the
count failed; 4 out of time: run `next`, which joins the same count.

\b
--study counts the proposals of every settled part of your study.
`left_out_parts` names each part that was not counted, and `failed_parts`
each one that cannot go with the rest: correct it, settle it and count again,
or leave it out with --without.

\b
A figure with a reason in `now_not_counted` or `after_not_counted`, and a name
in `left_out` or `records_not_counted`, was not counted: it may change.

\b
When a proposal changes something that was changed since, whoever publishes
it chooses for each field with --choice, "live" to keep what is live or
"proposal" to use the proposal's. Its author settles it in a file instead,
since a proposal with a conflict is not sent.

\b
Examples:
  {COUNT_COMMAND} <proposal_id>
  {COUNT_COMMAND} <proposal_id> <proposal_id> --timeout 540
  {COUNT_COMMAND} --study <study_id> --without src_2/1
  {COUNT_COMMAND} <proposal_id> --choice \\
    '{{"proposal": "<proposal_id>", "item": "revenue", "path": "name", "use": "live"}}'"""


@click.command("count", help=COUNT_HELP, short_help="Count what proposals would change")
@click.argument("proposals", metavar="[PROPOSAL_ID...]", nargs=-1)
@click.option("--study", default=None, metavar="ID", help="count your study's settled parts, in place of proposals")
@click.option("--without", multiple=True, metavar="PART", help="with --study: a part to leave out; repeat for each")
@click.option("--choice", "choices", multiple=True, metavar="JSON", help="which value a conflict uses; repeat for each")
@click.option(
    "--timeout",
    type=click.FloatRange(min=0, min_open=True),
    default=None,
    metavar="S",
    help=f"seconds to wait before exit 4, resumable (default: {SETTINGS.wait.default_timeout_s:g})",
)
@click.option("--warehouse", "warehouse", default=None, help=_WAREHOUSE_HELP)
@click.option("--project", default=None, help=_PROJECT_HELP)
@common_options
@click.pass_context
def count(
    ctx: click.Context,
    proposals: tuple[str, ...],
    study: str | None,
    without: tuple[str, ...],
    choices: tuple[str, ...],
    timeout: float | None,
    warehouse: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.runner import report_wait  # noqa: PLC0415
    from databurst_cli.errors import DataburstError, DataburstNotReady, DataburstUsageError  # noqa: PLC0415
    from databurst_cli.operations.graph_proposal import GRAPH_PROPOSAL_COUNT  # noqa: PLC0415

    if bool(proposals) == (study is not None):
        raise DataburstUsageError("pass the proposals to count, or --study to count your study's")
    if without and study is None:
        raise DataburstUsageError("--without leaves out parts of a study: pass --study")
    chosen = _json_objects("--choice", choices)
    with _acting(ctx, values, GRAPH_PROPOSAL_COUNT, project, warehouse) as acting:
        if study is not None and warehouse is None:
            acting = acting.of_study(study)  # noqa: PLW2901 — the same session
        held = [acting.proposal(each) for each in proposals]
        body: dict[str, Any] = {"choices": chosen}
        if study is None:
            body["proposals"] = [{"id": each["id"], "digest": each["digest"]} for each in held]
        else:
            body |= {"study": study, "without": list(without)}
        words = [*proposals, *(() if study is None else ("--study", study))]
        words += [word for each in without for word in ("--without", each)]
        words += [word for each in choices for word in ("--choice", each)]
        resume = acting.command("graph-proposal", "count", *words, "--project", acting.project)
        try:
            started = acting.send(GRAPH_PROPOSAL_COUNT, body=body).raw
        except DataburstError as exc:
            if exc.code == "graph_proposal_conflict":
                _say_how_to_settle(acting, exc, held, resume)
            raise
        envelope: dict[str, Any] = {"result": None, "project": acting.project}

        def run(on_state: Callable[[WaitOutcome], None]) -> WaitOutcome:
            return _follow_count(acting, body, started, timeout, on_state)

        # A count stores nothing of the proposal, so stopping it changes nothing.
        acting.state["sent"] = False
        report_wait(
            run,
            acting.console,
            envelope,
            (),
            None,
            resume,
            acting.state,
            from_status=True,
            then=lambda outcome: _after_count(acting, proposals, study, outcome.status, envelope),
        )
        if envelope["result"]["complete"]:
            return
        reach = envelope["result"]["reach"]
        is_partial = reach is not None and reach["counted"] < reach["total"]
        read = (
            f"{reach['counted']} of {reach['total']} sources"
            if is_partial
            else "only the part of the data you may read"
        )
        raise DataburstNotReady(
            f"{COUNT_COMMAND}: it is counted, but on {read}",
            hint="It is enough to send the proposal. The count a publish needs is made by somebody who may read all of "
            "the data behind it.",
            result=envelope["result"],
            details={"reach": reach},
        )


def _say_how_to_settle(acting: _Acting, exc: Any, held: list[dict[str, Any]], resume: str) -> None:  # noqa: ANN401 — a DataburstError
    """Name on a conflict's error what its reader can do: choose for the publish, or settle their own in a file."""
    from databurst_cli.errors import DataburstError  # noqa: PLC0415

    can = {each["id"]: each["can"] for each in held}
    conflicts = exc.details["conflicts"]
    # A proposal that one of the named ones needs is counted with it.
    for needed in {each["proposal"] for each in conflicts} - can.keys():
        try:
            can[needed] = acting.proposal(needed)["can"]
        except DataburstError:
            can[needed] = []  # The conflict is what the caller has to see, not why this read failed.
    said = []
    if any("choose" in can[each["proposal"]] for each in conflicts):
        choices = [{key: each[key] for key in ("proposal", "item", "path")} for each in conflicts]
        exc.details = {**exc.details, "choices": [{**each, "use": "live or proposal"} for each in choices]}
        said.append(
            "To publish it yourself, ask which value is right for each field, then count again with one --choice for "
            f"each entry of `details.choices`, its `use` set to live or proposal: {resume} --choice '<entry>'."
        )
    own = dict.fromkeys(each["proposal"] for each in conflicts if "edit" in can[each["proposal"]])
    said += [f"To send {each}, it must have no conflict. {_settle_in_file(acting, each)}" for each in own]
    if said:
        exc._hint = " ".join(said)  # noqa: SLF001 — it names this command's flag


def _shown_count(raw: dict[str, Any]) -> dict[str, Any]:
    """A count without every item's own counts, which only ``count-get`` prints; what blocks a publish stays."""
    preview = raw["preview"] or {}
    warnings = {key: preview[key] for key in _PREVIEW_WARNINGS if preview.get(key)}
    return {**{key: value for key, value in raw.items() if key != "preview"}, "warnings": warnings}


def _part(named: dict[str, Any]) -> str:
    """A part's id as --without takes it: an answer names it with its study before it."""
    return named["part"].partition("/")[2]


def _read_count(raw: dict[str, Any], *, of_study: bool) -> Reading:
    from databurst_cli.error_codes import REGISTRY  # noqa: PLC0415
    from databurst_cli.errors import DataburstWaitError  # noqa: PLC0415
    from databurst_cli.waits import Reading  # noqa: PLC0415

    status, shown = raw["status"], _shown_count(raw)
    if status == "needed" and raw["failed_parts"]:
        names = [_part(each) for each in raw["failed_parts"]]
        stop = DataburstWaitError(
            f"{COUNT_COMMAND}: nothing was counted, these parts of the study cannot go with the rest: "
            + ", ".join(names),
            hint="Correct each part as its `problems` say, settle it and count again. To leave one out, ask the "
            + (f"person, then add `--without {names[0]}`." if of_study else "person, then count without its proposal."),
            details={"state": status, "error": None, "failed_parts": raw["failed_parts"]},
        )
        return Reading("failure", status, shown, "graph_proposal_count_get", stop)
    if status in {"needed", "running"}:
        state = "waiting for another count" if raw["slot_taken_since"] is not None else status
        return Reading("pending", state, shown, "graph_proposal_count_get")
    if status == "done":
        return Reading("success", status, shown, "graph_proposal_count_get")
    if status != "failed":
        stop = DataburstWaitError(
            f"{COUNT_COMMAND}: status is {status!r}, a state this CLI does not know",
            code="unexpected_wait_state",
            details={"state": status},
        )
        return Reading("failure", status, shown, "graph_proposal_count_get", stop)
    failure = raw["failure"] or {}
    code, info = failure.get("code"), REGISTRY.get(failure.get("code"))
    stop = DataburstWaitError(
        f"{COUNT_COMMAND}: the count failed" + (f": {code}" if code else ""),
        hint=info.hint if info is not None else None,
        details={"state": status, "error": code, "failure": raw["failure"]},
    )
    return Reading("failure", status, shown, "graph_proposal_count_get", stop)


def _follow_count(
    acting: _Acting,
    body: dict[str, Any],
    started: dict[str, Any],
    timeout: float | None,
    on_state: Callable[[WaitOutcome], None],
) -> WaitOutcome:
    """Poll the count; while none is started, because another holds the project's one place, ask for it again."""
    from databurst_cli import waits  # noqa: PLC0415
    from databurst_cli.invoke import CallValues, build_request  # noqa: PLC0415
    from databurst_cli.operations.graph_proposal import (  # noqa: PLC0415
        GRAPH_PROPOSAL_COUNT,
        GRAPH_PROPOSAL_COUNT_GET,
    )

    start = build_request(
        GRAPH_PROPOSAL_COUNT, CallValues(query=acting.query, body=body, has_body=True), acting.project
    )
    latest: dict[str, Any] | None = None

    def step(fetch: Fetch) -> Reading:
        nonlocal latest
        if latest is None:
            latest = started
        elif latest["status"] == "running":
            read = CallValues(path={"count_id": latest["id"]}, query=acting.query)
            read_again = fetch(GRAPH_PROPOSAL_COUNT_GET, build_request(GRAPH_PROPOSAL_COUNT_GET, read, acting.project))
            # Only the answer to the count itself says which parts it left out.
            latest = {**read_again, "left_out_parts": latest.get("left_out_parts", [])}
        else:
            latest = fetch(GRAPH_PROPOSAL_COUNT, start)
        return _read_count(latest, of_study="study" in body)

    return waits.poll(
        acting.session,
        step,
        command=COUNT_COMMAND,
        status_operation=GRAPH_PROPOSAL_COUNT_GET.operation_id,
        bound={"project_id": acting.project},
        limit=timeout if timeout is not None else SETTINGS.wait.default_timeout_s,
        on_state=on_state,
    )


def _after_count(
    acting: _Acting, named: tuple[str, ...], study: str | None, counted: dict[str, Any], envelope: dict[str, Any]
) -> str | None:
    """
    The one send of the proposals, those of ``study`` or the ``named`` ones, when all of them can be sent.

    None while a part is not whole in the count and nobody asked to leave it out: its author would send less than they
    think.

    A publish changes what everybody reads, so it is never ``next``: ``hint`` says that it can be, and that a person
    decides.
    """
    from databurst_cli.errors import DataburstError  # noqa: PLC0415

    if acting.console.output == "table":
        acting.console.stdout.write("".join(f"{each}\n" for each in counted.get("summary", [])))
    lost = [*counted["failed_parts"], *(p for p in counted.get("left_out_parts", []) if p["why"] != "asked")]
    if lost:
        names = list(dict.fromkeys(_part(each) for each in lost))
        without = " ".join(f"--without {each}" for each in names)
        envelope["hint"] = (
            f"These parts are not whole in this count: {', '.join(names)}. Correct and settle them, then count again, "
            "or ask the person whether to go without them and "
            + (f"add {without}." if study is not None else "count without their proposals.")
        )
        return None
    digests = {each["id"]: each["digest"] for each in counted["proposals"]}
    try:
        held = [acting.proposal(each) for each in (named if study is None else digests)]
    except DataburstError as exc:
        # The count is done and its figures are printed; only what comes next is not known.
        acting.console.event("next_unknown", {"code": exc.code, "message": exc.message})
        return None
    if counted["complete"] and all("publish" in each["can"] for each in held):
        envelope["hint"] = (
            "It can be published. A person decides that: show them the figures and ask. Once they say yes, run "
            f"`{CLI_COMMAND} graph-proposal publish` with --count-id {counted['id']}."
        )
    # One of the study's may need a proposal that is no part of it, which goes along by itself.
    going = [each for each in held if study is None or (each["study_part"] or "").startswith(f"{study}/")]
    unsent = [each for each in going if each["state"] != "sent"]
    is_one_author = len({each["author"] for each in going}) == 1
    if not unsent or not is_one_author or not all("send" in each["can"] for each in unsent):
        return None
    return _send_command(acting, [{"id": each["id"], "digest": digests[each["id"]]} for each in going], counted["id"])


PUBLISH_HELP = """Publish the proposals of a finished, complete count as one new version.

\b
Exactly what was counted goes live, with the choices the count was made
with. Safe to repeat after a lost answer: the same version is answered, and
nothing is published twice.

\b
A breaking change is refused until --confirm-breaking accepts the count's
figures. Pass it only once a person has seen them and agreed.

\b
With --wait: exit 0 once the version is live, 5 when it failed or was
cancelled, which leaves the proposals as they were, and 4 when --timeout ran
out: run `next`, which waits on the same version.

\b
Examples:
  databurst graph-proposal publish --count-id <count_id> --wait
  databurst graph-proposal publish --count-id <count_id> --confirm-breaking"""


@click.command("publish", help=PUBLISH_HELP, short_help="Publish the proposals of a finished count")
@click.option("--count-id", "count_id", required=True, metavar="ID", help="the count `graph-proposal count` answered")
@click.option(
    "--confirm-breaking", is_flag=True, default=False, help="accept the breaking change the count shows, once agreed"
)
@click.option("--wait", is_flag=True, default=False, help="wait until the version is live, polling its status")
@click.option("--timeout", type=float, default=None, metavar="S", help="seconds --wait may take before exit 4")
@click.option("--warehouse", "warehouse", default=None, help=_WAREHOUSE_HELP)
@click.option("--project", default=None, help=_PROJECT_HELP)
@common_options
@click.pass_context
def publish(
    ctx: click.Context,
    count_id: str,
    confirm_breaking: bool,
    wait: bool,
    timeout: float | None,
    warehouse: str | None,
    project: str | None,
    **values: Any,  # noqa: ANN401
) -> None:
    from databurst_cli.cli.common import result_envelope  # noqa: PLC0415
    from databurst_cli.cli.runner import answer_or_wait  # noqa: PLC0415
    from databurst_cli.errors import DataburstError, DataburstUsageError  # noqa: PLC0415
    from databurst_cli.operations.graph_proposal import (  # noqa: PLC0415
        GRAPH_PROPOSAL_COUNT_GET,
        GRAPH_PROPOSAL_PUBLISH,
    )

    if timeout is not None and not wait:
        raise DataburstUsageError("--timeout applies to --wait only")
    with _acting(ctx, values, GRAPH_PROPOSAL_PUBLISH, project, warehouse) as acting:
        counted = acting.send(GRAPH_PROPOSAL_COUNT_GET, path={"count_id": count_id}).raw
        body: dict[str, Any] = {"proposals": counted["proposals"], "count_id": count_id}
        # Without a group to echo the server says itself what the count lacks.
        if confirm_breaking and counted["change_kind"] == "breaking" and counted["largest_group"] is not None:
            body["confirmation"] = {key: counted[key] for key in ("change_kind", "largest_group", "live_version")}
        try:
            result = acting.send(GRAPH_PROPOSAL_PUBLISH, body=body)
        except DataburstError as exc:
            if exc.code == "graph_confirmation_required":
                exc._hint = (  # noqa: SLF001 — it names this command's flag
                    "Show the person what breaks: `details` and the count's figures. Once they agree, run the same "
                    "command with --confirm-breaking."
                )
            elif exc.recovery.action == "retry":
                again = ["--confirm-breaking"] if confirm_breaking else []
                again += ["--wait"] if wait else []
                exc.next_command = acting.command(
                    "graph-proposal", "publish", "--count-id", count_id, *again, "--project", acting.project
                )
            raise
        acting.state["context"]["request_id"] = result.request_id
        answer_or_wait(
            GRAPH_PROPOSAL_PUBLISH,
            result,
            result_envelope(result),
            acting.session,
            acting.console,
            {**values, "wait": wait, "timeout": timeout},
            acting.state,
        )
