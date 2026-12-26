# The business graph from the command line

A project's business graph says what its data means: the things the business deals with (a person, an
order), where each one is in the landed tables, how the same person is matched across sources, and the
segments, events and metrics built on them. Metrics read the graph's **live** version.

You change it with a **proposal**: a set of edits to the live graph, with where they come from. You save it,
count what it would change on real data, and send it. A publisher publishes it, alone or together with others,
as a new version. Everybody's proposals are apart, so nobody's unfinished work goes live with yours.

Every command acts in the profile's active project (`databurst project use <project_id>`), or in the one
`--project` names. Add `--data-hub <id>` when the project has more than one data hub.

## One change, start to end

Sales says "turnover" for revenue. This makes the graph know the word:

```bash
databurst graph lookup revenue                  # what is there now, and its id
databurst graph pull --file graph.yaml          # the live graph
```

In `graph.yaml`, find the item with `id: revenue` and add the word to its `words`:

```yaml
- id: revenue
  kind: metric
  name: revenue
  words: [sales, turnover]
```

```bash
databurst graph-proposal save --file graph.yaml \
  --title "Turnover means revenue" \
  --source '{"kind": "person", "words": "In sales we call it turnover"}'
databurst graph-proposal count <proposal_id>
databurst graph-proposal send <project_id> <proposal_id> --digest <digest>
```

The answers of the save and the count name the next command in `next`. Before a `send` or a `publish`, ask the person
the change is for. The save's answer holds the proposal's `id`, a `link` to
its page, and `dropped`: everything the change takes away. Read `dropped` back to whoever asked for the
change; when it holds something you did not mean to remove, fix the file before you send.

`--digest` names the proposal as you saw it, from the save's answer or `next`. When it was changed since, the send is
refused with `graph_proposal_changed`: read it again first.

Several proposals that go together are sent in one call, all or none, with the count that counted them all:

```bash
databurst graph-proposal count <proposal_id> <proposal_id>
databurst graph-proposal send-together <project_id> --count-id <count_id> \
  --proposals '[{"id": "<proposal_id>", "digest": "<digest>"}, {"id": "<proposal_id>", "digest": "<digest>"}]'
```

Proposals that change only words have no count: send each with `graph-proposal send`.

Every step answers the proposal in short. `databurst graph-proposal get <project_id> <proposal_id>` prints it whole:
each item before and after, its sources and its count.

A publisher counts what was sent and publishes that count:

```bash
databurst graph-proposal list --view review
databurst graph-proposal count <proposal_id>
databurst graph-proposal publish --count-id <count_id> --wait
```

A connected source brings a proposal of its own, such as "Add Stripe", which only publishers see in the list. Nobody wrote
it, so it has no `author` and is not sent: count and publish it like any other. With nothing live yet, these make the
first graph; name several to one `count` to publish them together. When the list's `sources_unread` is set, the
connected sources could not be read, and their proposals are missing from it. `sources_left_out` names the sources that bring none
yet, and what each waits for.

## Look a word up

```bash
databurst graph lookup revenue
databurst graph lookup "net sales"
databurst graph lookup                 # the graph's vocabulary
```

`lookup` reads the live version. It answers each item whose id, name or words equal the term: its definition,
what it excludes and requires, and the metrics that answer it. A term is matched whole. When nothing is named
so, it lists the graph's vocabulary instead and exits 0: pick the item you mean and look up its id. Without
`--data-hub` it reads every data hub of the project. Each statement comes with its `id`.

## Read an item whole

```bash
databurst graph items <project_id> --id revenue --id person     # by id, an item's or a statement's
databurst graph items <project_id> --table landed:orders        # what is computed from a table
```

`items` answers each live item in full, with every statement about it and the waiting proposals that change it. At most
20 items come at once: `truncated` lists the ids to ask for next, and `missing` the ids that are not live or that you may
not see. When `hidden_parts` is true, an entity may lack mappings you can't see: change it field by field, and never
replace it whole.

## The file

`graph pull` writes the live graph, as you may read it:

```yaml
version: 12          # the live version it holds
proposal: null       # the proposal on it, when pulled with --proposal
data_hub: 7c1e...
schema_version: 1
nodes:               # entities, attributes, relationships, segments, events, metrics, concepts
- id: person
  kind: entity
  name: person
  binding:
    mappings:
    - id: map_users
      table: {kind: landed, name: users}
      key: [id]
edges:               # statements between nodes: subject, relation, object
- id: st_customer_person
  subject: customer
  relation: is_a
  object: person
token: ...              # says what was pulled; leave it as it is
```

Change, add or remove items, and save the file. The server compares it with what the token says you were given,
and keeps only what differs. So a file you pulled last week is safe to save: what others published since is
neither dropped nor undone, and items you were not shown are left alone. A file you did not change is refused:
there is nothing to propose.

Every node and statement carries its `id`. Keep the ids: an item whose id changes is removed and added again.
Fields such as `author`, `origin` and `evidence_tables` are kept by the server. `pull` keeps a file that already
exists; pass `--replace` to overwrite it. With nothing live yet, the file holds the bare `person` entity, and
everything you add is new.

### Editing it

Add a segment of people, for example:

```yaml
- id: customer
  kind: segment
  name: customer
  words: [member]
  binding:
    of: person
    mapping: map_stripe
    where:
    - {column: delinquent, op: "=", value: "false"}
```

`databurst graph describe-kind <project_id> --kind segment` shows how to write a kind of item, or `--kind statement`: its
fields, its rules and one example, of a made-up business. It takes up to three kinds. The file reads values as JSON does:
`true`, `false`, `null` and numbers such as `12` or `2.5` are values, and everything else is text, `yes`,
`0042`, `10:30` and `2026-01-01` included. Quote `"false"` or `"12"` when you mean the text, as a filter on a
text column does. A graph file uses no anchors, aliases or merge keys (`&`, `*`, `<<`); the CLI refuses them.

Two bindings read more than one table. An event with no time of its own reads it from a participant's
attribute (`from_role`), and a `sum` or a `count` can cover several events (`parts`). A `sum` over parts also
states the one `currency` its values are in, which must be the organization's reporting currency; a `count`
states none:

```yaml
- id: line_sold
  kind: event
  name: line sold
  binding:
    table: {kind: landed, name: line_items}
    key: [id]
    at: {from_role: {role: sold_in, attribute: placed_at}}
    participants:
    - {role: sold_in, value: {column: order_id}, refers_to: map_orders}
    values:
    - {id: amount, value: {column: line_total}}
- id: net_revenue
  kind: metric
  name: revenue
  binding:
    type: sum
    over_time: flow
    currency: USD
    parts:
    - {of: line_sold, sql: amount}
    - {of: refund_issued, sql: -refund_amount}
```

## Say where a change comes from

A new proposal needs at least one `--source`, as a JSON object. Repeat the flag for more:

| Source | JSON |
|---|---|
| what a person said, in their words | `{"kind": "person", "words": "Gift cards are not revenue"}` |
| tables | `{"kind": "tables", "tables": [{"kind": "landed", "name": "orders"}]}` |
| a document | `{"kind": "document", "title": "Metrics handbook", "url": "https://..."}` |

A source is of every item the file changes, unless it names some: `"items": ["revenue"]`. One that names an item the
file does not change is refused, also when a later save of the proposal no longer changes it: pass `--source` again then. `--note` adds your own
words for the publisher; without a file, a note alone proposes a change in words.

## Change a proposal

Pull it, edit that file and save it over the proposal. Only a file pulled with a proposal can replace it:

```bash
databurst graph pull --file graph.yaml --proposal <proposal_id> --replace
databurst graph-proposal save --file graph.yaml --proposal <proposal_id>
```

The title, note and sources you do not pass stay as they are. A proposal you had sent is yours again until you send
it again. When it was changed since you pulled it, the save is refused with `graph_proposal_changed`: pull it again.

## Read a count

`graph-proposal count` starts the count, or joins the one already running, and waits for it. Several proposals are
counted together, as they would be published. Its `result` holds:

- `metrics`: each metric the change touches, `now` and `after`, for the last full month and the one before;
- `records`: the entities, events and segments whose number changes;
- `not_built` and `warnings`: what would not work once published, and why;
- `left_out` and `records_not_counted`, and a metric's `now_not_counted` or `after_not_counted`: what was not counted, and
  why. Not counted is not "no change";
- `known_figures`: a figure somebody gave, beside what the change gives;
- `complete`: whether everything behind it was read. Only a complete count can be published; a partial one (exit 9) is
  enough to send.

A count changes nothing. When it can be published its answer says so in `hint`, and leaves the decision to a person.

## When somebody changed the same thing

A conflict is a field that was changed since your file was pulled. The save's answer lists each one under
`conflicts`, with `yours` and `live` side by side, and a count is refused with `graph_proposal_conflict`, which lists
them too. A proposal is sent only without a conflict, so its author asks which value is right and settles it in a file:

- **the live one:** pull the proposal again, put the live value in the file, and save it over the proposal;
- **yours:** pull the live graph, make the change again in that file, save it as a new proposal with the same title and
  source, and take the old one back if it is still there (`databurst graph-proposal withdraw <project_id>
  <proposal_id>`).

Whoever publishes the proposal can settle it at the count instead, one `--choice` for each field, and publish that
count. For them the refusal's `details.choices` holds the choices ready to fill in:

```bash
databurst graph-proposal count <proposal_id> \
  --choice '{"proposal": "<proposal_id>", "item": "revenue", "path": "description", "use": "live"}'
```

## Publish

```bash
databurst graph-proposal publish --count-id <count_id> --wait
```

This publishes exactly what was counted. A **breaking** change (a removed table or column, a changed match rule) is
refused with `graph_confirmation_required` until a person has seen the count and agreed; then add
`--confirm-breaking`. When an answer is lost on the way, run the same command again: the same version is answered,
and nothing is published twice.

`--wait` exits 0 once the version is live, and 5 when it ends `failed` or `cancelled` (the error carries its
`failure_code`); the proposals are then as they were. Exit 4 means `--timeout` ran out first: run `next`.

Live means the version's tables are built. The metric model then takes a few seconds to serve it: a metric query in
those seconds can answer `model_version_unavailable` (exit 6) with `retry_after_s`. Wait that many seconds and run the
same query again; the CLI never asks again on its own:

```bash
databurst metrics query <metric> --grain day --last 30d
```

A publisher can also turn a proposal down, or part of it:

```bash
databurst graph-proposal dismiss <project_id> <proposal_id> --reason "We say gift card"
databurst graph-proposal dismiss <project_id> <proposal_id> --reason "Not yet" --items gift_card
databurst graph-proposal split <project_id> <proposal_id> --items revenue
```

## Undo, and the history

```bash
databurst graph history
databurst graph item-history <project_id> revenue
databurst graph-proposal undo <project_id> <proposal_id>
databurst graph-version go-back <project_id> 9
```

`undo` takes back one published proposal, and `go-back` the whole graph to an earlier version. Both answer a new
proposal: count it and publish it like any other. The history keeps everything, so an undo can be undone.

## Let the study propose items

```bash
databurst graph study
databurst graph study --request-id onboarding-1   # sent again, it follows the first start
```

The study reads the project's tables as you. What it finds is saved, once you approve it, as a proposal of yours, sent to
the publishers at once: it is counted and published like any other. `result.proposals` names it, or its parts once a
publisher split it. The command follows it until it ends. When it asks you a question on a terminal, it shows the question
with its evidence and choices (the study's suggestion is marked, none is chosen for you): type a
choice's number, your own words (start with `=` for words that are only a number, as `=42`; at most 2000
characters), or `s` to skip. Time spent answering does not count against `--timeout`; a reply that fails in
transit is sent again, and one someone else settled first is said and the command follows on. Without a terminal, or while it waits on your
approval in the web chat, it ends with reason `waits_on_you` and `next`: the
`databurst workflow-run wait <workflow_id> <run_id>` that reads the question, or the same study command
to follow on after you approved. The JSON answer's `follow` always holds that command, with the start's request
id; a start that fails in transit or is interrupted names it as `next` too.

A study waiting for the organization's agent budget to renew is followed like any other, and a `study_held`
event on stderr says why it waits. An ended study is followed until the server recorded what it left
(`result.ended.recorded`):

| Exit | How it ended | `result.ended.recorded` |
|---|---|---|
| 0 | `done`: its proposal is saved; `next` reads it | `saved` |
| 0 | `done`: it had nothing to propose | `nothing` |
| 0 | it waits on your answer or approval (`wait.reason` is `waits_on_you`): run `next` | - |
| 4 | `--timeout` ran out first, also while the end is still being recorded: run `next` | `recording` once it ended |
| 5 | `done`: its proposals were declined or dismissed, or nobody answered in time; nothing was saved | `not_approved` |
| 5 | `done`: nothing was saved for its tables; `failures` says why | `not_saved` |
| 5 | `done`: saved in part, or what it saved could not be confirmed; look at the graph's proposals | `unrecorded` |
| 5 | `failed`, `cancelled`, `skipped` or `ended_by_admin`; look at the graph's proposals when `recorded` is `saved`, `unrecorded` or `recording` | any |

What a `failed`, `cancelled` or `ended_by_admin` study left is recorded after its phase, so the command reads on for up
to a minute; `recording` then means it is not known yet. A server that does not record the end answers `ended` `null`; `done` is then exit 0. On exit 5 the error's `details`
hold the phase (`state`), `recorded`, and `failures`: each failure code with its hint, such as `save_refused`, and an
empty list when there are none.

### A person's own study

In the web app's chat a person goes through their own sources with the agent, part by part. That study is theirs alone.
Its commands (`graph study-start`, `study-progress`, `study-test`, `study-settle`, `study-end`) are refused with
`graph_study_not_ready` outside the web app for now, and with `graph_study_needs_person` for an API key. `databurst graph studied <project_id>` reads what such studies left
out or found nothing to add from, by source: who said so, when and why.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | done |
| 1 | the server refused, and nothing was stored: read `code` and `hint` (`graph_invalid` lists every problem) |
| 2 | the command line or the file is wrong (`graph_file_invalid` names each path) |
| 4 | still waiting: run `next` |
| 5 | the count, version, preview or study ended in failure |
| 6 | transient: wait `retry_after_s` when given, then run it again |
| 8 | the server answered something this CLI does not know: upgrade `databurst-cli` |
| 9 | counted, but only on the data you may read (`details.reach`): enough to send, not to publish |

Every error is one JSON object on stderr when the output is captured: `{"error": {"code", "message",
"hint", "details", ...}}`.
