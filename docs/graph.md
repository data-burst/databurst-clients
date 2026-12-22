# The business graph from the command line

A project's business graph says what its data means: the things the business deals with (a person, an
order), where each one is in the landed tables, how the same person is matched across sources, and the
segments, events and metrics built on them. The graph has one **draft**, which anyone allowed can edit, and
**versions**: publishing the draft builds it as a new version, which goes live when its tables are built.
Metrics read only the live version.

This walkthrough pulls the draft into a file, edits it, checks it, stores it, publishes it and reverts it.
Every command acts in the profile's active project (`databurst project use <project_id>`), or in the one
`--project` names. Add `--data-hub <id>` to each command when the project has more than one data hub.

## Look a word up

```bash
databurst graph lookup revenue
databurst graph lookup "net sales"
databurst graph lookup                 # the graph's vocabulary
```

`lookup` reads the live version. It answers each item whose id, name or words equal the term: its definition,
what it excludes and requires, and the metrics that answer it. A term is matched whole. When nothing is named
so, it lists the graph's vocabulary instead and exits 0: pick the item you mean and look up its id. Without
`--data-hub` it reads every data hub of the project.

## 1. Pull the draft into a file

```bash
databurst graph pull --file graph.yaml
```

The file holds four keys:

```yaml
schema_version: 1
revision: 4          # the draft revision you pulled; a push names it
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
```

Every node and statement carries its `id`. Keep the ids: a push matches items by id, so an item whose id
changes is removed and added again. A project with no draft yet answers its starter: a `person` entity and
the pieces of the project's connected sources. `pull` keeps a file that already exists; pass `--replace`
to overwrite it.

Fields such as `author`, `origin` and `state` are kept by the server: a value you write there is ignored.

## 2. Edit it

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

Each kind's binding is in the server's business graph reference. The file reads values as JSON does:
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

## 3. Validate it

```bash
databurst graph validate --file graph.yaml
```

This stores nothing. The CLI first checks the file against its own models: a field, a kind or a value it
does not know stops it with `graph_file_invalid` (exit 2) and the path of each one, and nothing is sent.
The server then checks it as a push would and answers every problem at once (`graph_invalid`, with
`errors[]`), or each node's state (`concept`, `described` or `bound`).

## 4. Store it and preview what publishing would do

Push first, so the draft holds your edit, then count it:

```bash
databurst graph push --file graph.yaml
databurst graph preview draft --revision <revision the push answered> --wait
```

`push` answers the new `revision`. If someone wrote the draft since your pull, it is refused with
`draft_changed`, which names the revision, who changed it and when: pull again and redo your edit.
`--force` overwrites the draft whatever its revision, losing their change; it is never the default.

An item you delete from the file is removed from the draft, and if someone else wrote it they are told. A
file cannot carry the reason, so they are told without one.

The preview builds the draft on the side and answers its `preview_id` and `figures`: the change kind
(`additive`, `definition` or `breaking`), how many records each entity has and how they matched, and what
would not be built and why.

## 5. Publish

```bash
databurst graph publish --revision <revision> --preview-id <preview_id> --wait
```

A `breaking` change (a removed table or column, a changed match rule) is refused with
`graph_confirmation_required` until you echo what it changes. That error names the values:

```bash
databurst graph publish --revision <revision> --preview-id <preview_id> \
  --confirmation '{"change_kind": "breaking", "largest_group": <largest_group>, "revision": <revision>}' --wait
```

`--wait` exits 0 once the version is live, and 5 when it ends `failed` or `cancelled` (the error carries
its `failure_code`). Exit 4 means `--timeout` ran out first: run the `next` command it prints, which waits
on the same version.

Live means the version's tables are built. The metric model then takes a few seconds to serve it: a
metric query in those seconds can answer `model_version_unavailable` (exit 6) with `retry_after_s`. Wait
that many seconds and run the same query again; the CLI never asks again on its own:

```bash
databurst metrics query <metric> --grain day --last 30d
```

## 6. Revert

To put back a version that was live before, preview it against the live one, then revert to it:

```bash
databurst graph versions
databurst graph preview version --version 2 --wait
databurst graph revert --version 2 --preview-id <preview_id> --wait
```

A revert publishes that version again as a new version; the draft is not touched. A breaking revert takes
`--confirmation '{"change_kind": "breaking", "largest_group": <largest_group>, "version": 2}'`.
`databurst graph status` shows the live version and the draft's health.

## 7. Let the study propose items

```bash
databurst graph study
databurst graph study --request-id onboarding-1   # sent again, it follows the first start
```

The study reads the project's tables as you and proposes items in the draft for your review. The
command follows it until it ends. When it asks you a question on a terminal, it shows the question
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
| 0 | `done`: its proposals are in the draft | `saved` |
| 0 | `done`: it had nothing to propose | `nothing` |
| 0 | it waits on your answer or approval (`wait.reason` is `waits_on_you`): run `next` | - |
| 4 | `--timeout` ran out first, also while the end is still being recorded: run `next` | `recording` once it ended |
| 5 | `done`: its proposals were declined or dismissed, or nobody answered in time; nothing was saved | `not_approved` |
| 5 | `done`: nothing was saved for its tables; `failures` says why | `not_saved` |
| 5 | `done`: saved in part, or what it saved could not be confirmed; check the draft | `unrecorded` |
| 5 | `failed`, `cancelled`, `skipped` or `ended_by_admin`; check the draft when `recorded` is `saved`, `unrecorded` or `recording` | any |

What a `failed`, `cancelled` or `ended_by_admin` study left is recorded after its phase, so the command reads on for up
to a minute; `recording` then means it is not known yet. A server that does not record the end answers `ended` `null`; `done` is then exit 0. On exit 5 the error's `details`
hold the phase (`state`), `recorded`, and `failures`: each failure code with its hint, such as `save_refused`, and an
empty list when there are none.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | done |
| 1 | the server refused: read `code` and `hint` (`draft_changed`, `graph_invalid`, …) |
| 2 | the command line or the file is wrong (`graph_file_invalid` names each path) |
| 4 | still waiting: run `next` |
| 5 | the version, preview or study ended in failure |
| 6 | transient: wait `retry_after_s` when given, then run it again |
| 8 | the server answered something this CLI does not know: upgrade `databurst-cli` |

Every error is one JSON object on stderr when the output is captured: `{"error": {"code", "message",
"hint", "details", ...}}`.
