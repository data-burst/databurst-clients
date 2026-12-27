# The business graph from the command line

A project's business graph says what its data means: the things the business deals with (a person, an
order), where each one is in the landed tables, how the same person is matched across sources, and the
segments, events and metrics built on them. Metrics read the graph's **live** version.

You change it with a **proposal**: a set of edits to the live graph, with where they come from. You save it,
count what it would change on real data, and send it. A publisher publishes it, alone or together with others,
as a new version. Everybody's proposals are apart, so nobody's unfinished work goes live with yours.

Every command acts in the profile's active project (`databurst project use <project_id>`), or in the one
`--project` names. Add `--warehouse <id>` when the project has more than one warehouse.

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
databurst graph-proposal send-together <project_id> --count-id <count_id> \
  --proposals '[{"id": "<proposal_id>", "digest": "<digest>"}]'
```

The answers of the save and the count name the next command in `next`. Before a `send` or a `publish`, ask the person
the change is for. The save's answer holds the proposal's `id`, a `link` to
its page, and `dropped`: everything the change takes away. Read `dropped` back to whoever asked for the
change; when it holds something you did not mean to remove, fix the file before you send.

The count's `next` is the whole command. `digest` names the proposal as you saw it. When it was changed since, the send is
refused with `graph_proposal_changed`: read it again first.

Several proposals that go together are named to one `count` and sent in one call, all or none. Proposals that change only
words have no count: send them with `--count-id null`.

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
`--warehouse` it reads every warehouse of the project. Each statement comes with its `id`.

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
warehouse: 7c1e...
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

`--edits PATH` takes edits by field in place of a whole file, as JSON (`-` reads stdin): `content`, the list of edits,
and `live_version`, the version you read them at, null when none was live. An edit may name an item that only another
proposal of yours adds. With `--proposal`, `content` is the whole new content: send every edit the proposal should hold,
not only the new ones.

```bash
databurst graph-proposal save --title "Add the books" --edits - \
  --source '{"kind": "tables", "tables": [{"kind": "landed", "name": "book_accounts"}]}' <<'JSON'
{"live_version": 12, "content": [{"id": "client", "add": {"binding.mappings": [
  {"id": "books", "table": {"kind": "landed", "name": "book_accounts"}, "key": ["id"],
   "match": [{"id": "books_email", "attribute": "email", "column": "email", "normalize": "lower_trim"}]}]}}]}
JSON
```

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

- `summary`: what the count says, in sentences: what changes, what each link matched and who is left over. A terminal prints
  them first;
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

## Study your data

```bash
databurst graph study                            # your study: its parts, and where to go on with it
databurst graph study --source <source_id>       # study a source, or add it to the study you have open
databurst graph study --output json              # the same for a coding agent, with how to study in `result.skill`
```

A study works out what your tables mean and how your sources fit together, part by part, and ends in proposals. You do it
with an agent that asks you what the data cannot say: the one in your web chat, or a coding agent that runs these
commands. It is yours alone, and one is open for each warehouse, so either agent goes on where the other stopped. Tell the
agent "continue my study". An API key has no study (`graph_study_needs_person`).

With JSON output the command never asks anything. An agent then does the work with these:

| Command | What it does |
|---|---|
| `graph study-progress <project_id> [--part src_2/1]` | where the study stands; a part's tables, columns and tests |
| `graph study-test <project_id> <study_id> --file test.json` | counts how a table of a part matches other sources |
| `graph-proposal save ... --study-part <study_id>/src_2/1` | saves the proposal of a part |
| `graph study-test-missing <project_id> <study_id> --part src_2/1` | makes every test a part's proposals still miss, and answers the settle filled in |
| `graph study-settle <project_id> <study_id> --file settle.json` | settles a part; a refusal hands back the next call |
| `graph-proposal count --study <study_id> [--without src_2/1]` | counts the proposals of all settled parts together; `next` sends them |
| `graph study-end <project_id> <study_id>` | says what would be lost and exits 2; `--yes` ends the study |

`--file -` reads the JSON from stdin.

`study-test` and `study-progress` answer `found`: what the study's current tests show, a sentence each, such as how many
records of one table match another. `graph study` prints them on a terminal. That no sentence names two tables does
not mean they were not compared: their test may be running, out of time, older than the rows, or without a value to compare.
`study-progress` with `--part` lists the tests.

A part is rarely settled at the first try, and a refused settle prepares the next one. The `details` of its JSON error
hold `answer`, the whole next call; `open`, each place of it to fill in, with the way there (`at`), the fields to choose
from (`fill`) and what is asked (`why`); `errors`, what the proposal must correct first; and `tests`, the tests to make
first. A place's `example` shows the whole entry filled in, with `...` where your words go. A place with `changes` asks for one of them before anything is filled in, each with `what` it does and its `call`. Make the tests, write `answer` to a file, fill in the open places (text, but true or false for `holds_people` and
`holds_money`) and settle with that file. On a terminal the error lists the tests and the places in short.

A count of a study names in `left_out_parts` each part it did not count, and in
`failed_parts` each one that cannot go with the rest. While one of them is there that nobody asked to leave out, `hint`
names it and there is no `next`. When a part does not fit at all, nothing is counted and the command exits 5.

An ended study is kept for a while with its unsent proposals (`kept_until`), and `databurst graph study` before then opens it
as it was. `databurst graph studied <project_id>` reads what people's studies left out or found nothing to add from, by
source: who said so, when and why.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | done |
| 1 | the server refused, and nothing was stored: read `code` and `hint` (`graph_invalid` lists every problem) |
| 2 | the command line or the file is wrong (`graph_file_invalid` names each path), or `study-end` waits for `--yes` |
| 4 | still waiting: run `next` |
| 5 | the count, version or preview ended in failure |
| 6 | transient: wait `retry_after_s` when given, then run it again |
| 8 | the server answered something this CLI does not know: upgrade `databurst-cli` |
| 9 | counted, but only on the data you may read (`details.reach`): enough to send, not to publish |

Every error is one JSON object on stderr when the output is captured: `{"error": {"code", "message",
"hint", "details", ...}}`.
