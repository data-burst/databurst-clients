# The `databurst` CLI and SDK

`python/` holds one package with the Python SDK and the `databurst` command, generated from the Databurst
client contract in `contract/`.

## Install

The package is **`databurst-cli`**; the command is `databurst`. `databurst` on PyPI is an unrelated project.
Never install it.

`databurst-cli` is not on PyPI yet. Until it is, install it from this repository; uv fetches a
suitable Python:

```bash
uv tool install "git+https://github.com/data-burst/databurst-clients#subdirectory=python"
uv tool upgrade databurst-cli   # later
```

Once it is published, `pip install databurst-cli` installs it and `pip install -U databurst-cli` upgrades it.

## Sign in

```bash
databurst login --server https://<host>            # a browser opens
databurst login --server https://<host> --device   # over SSH or in a container: a link and a code
databurst skill install --target claude            # or codex: lets an agent drive the CLI
databurst status
```

`databurst status` prints the profile, server, product, `api_version`, user and the organization the
token names.

## Organizations

The server stores one active organization per person, and every token names it. A person in several
organizations picks one at sign-in with `--org` (a key or a display name); without it, `databurst login`
asks on a terminal when none is active yet, and stops with `org_choice_required` (still signed in)
when it cannot ask. Later:

```bash
databurst org list                     # every organization you belong to; is_active marks the active one
databurst org switch <organization>    # store it as active, refresh the token, clear the active project
```

A profile whose token comes from `DATABURST_TOKEN` cannot be refreshed by the CLI: the switch is stored,
and the next token you mint names the new organization. An API key belongs to one organization and
cannot switch.

A person's sign-in asks for `offline_access`, so the CLI can renew its session without a new login.
If the server's identity provider does not grant it, `databurst login` stops with
`offline_access_not_granted`: whoever runs the server gives your user that role.

## Sign out

```bash
databurst logout
```

`databurst logout` revokes the profile's session at the identity provider and deletes the stored
credential. When the revocation fails (`revoke_failed`), the local credential is still deleted, and
whoever runs the server can end the session from the identity provider's list of the user's sessions.

## Writing the business graph with the SDK

`databurst_cli.graph_builder.GraphBuilder` changes a project's business graph from a program. How you open a builder
says what its `save()` writes:

| Opened with | Holds | `save()` writes | and answers |
|---|---|---|---|
| `GraphBuilder.propose(client)` | the live graph | a new proposal | `GraphProposalSavedOut` |
| `GraphBuilder.propose(client, proposal="<id>")` | the live graph with that proposal on it | that proposal again | `GraphProposalSavedOut` |
| `GraphBuilder.pull(client)` | the draft | the draft | `GraphDraftOut` |

### A proposal

```python
from databurst_cli import Databurst
from databurst_cli.graph_builder import GraphBuilder
from databurst_cli.models.shared import GraphTable

with Databurst.from_profile() as client:
    g = GraphBuilder.propose(client)
    revenue = g.get_node("revenue")                                      # change an item the graph holds
    revenue.words = [*(revenue.words or []), "turnover"]                 # add to its words; a new list replaces them
    stores = g.entity("store", name="store")                             # add one
    stores.mapping("map_stores", table=GraphTable(kind="landed", name="stores"), key=["id"])
    saved = g.save(title="Turnover, and our stores", sources=[{"kind": "person", "words": "We call it turnover"}])
    print(saved.id, saved.dropped)        # dropped: everything the change takes away

    ref = {"id": saved.id, "digest": saved.digest}
    counted = client.graph_proposal.count(proposals=[ref], wait=True).wait.status
    print(counted["complete"], counted["metrics"])
    client.graph_proposal.send(proposal_id=saved.id, digest=saved.digest)  # once the person agrees
```

- To change an existing graph, open it, set the fields of the items it holds (`get_node`, `get_entity`,
  `get_statement`), add new ones, and save. An item the program leaves alone is sent back as it was read, so only what it
  changed is proposed, and what others published since is neither dropped nor undone.
- A new graph is the same: with nothing live the builder holds the bare `person` entity, and the program adds the rest.
- A new proposal needs a `title` and `sources`. A source without `items` is the source of every changed item; one that
  names an item the save does not change is refused.
- Opened on a proposal, `save()` replaces it: a `title`, `note`, `sources` or `known_figures` that is not passed stays
  as it is. It is refused with `graph_proposal_changed` when the proposal changed since it was opened, and with
  `graph_proposal_parts_hidden` when it holds parts you can't see and you pass no `sources` and `known_figures`.
- `save()` checks the whole graph on the server: `graph_invalid` lists every problem in `details["errors"]`, and nothing
  is stored. `validate`, `preview`, `state` and `restore` are the draft's, and are refused here by name.
- After `save()` the builder is spent: open it again with the proposal's id to change more.
- `client.graph_proposal` has every other step: `count`, `send`, `withdraw`, `dismiss`, `split`, `publish`, `undo`, and
  `save` and `replace` with edits by field in place of a builder. `publish` takes exactly the `proposals` a finished
  count lists, and its `count_id`.

### The draft

A builder opened with `GraphBuilder.pull` reads the draft, the program adds items and changes the ones it holds, and
three server calls check and write it:

```python
from databurst_cli import Databurst
from databurst_cli.graph_builder import GraphBuilder
from databurst_cli.models.shared import GraphTable, GraphValue, MeasureFilter

with Databurst.from_profile() as client:
    g = GraphBuilder.pull(client)
    person = g.get_entity("person")  # the starter holds it
    users = person.mapping("map_app_users", table=GraphTable(kind="landed", name="users"), key=["id"])
    users.match("rule_app_users_email", attribute="email", column="email", normalize="lower_trim")
    g.attribute("email", name="email", of=person, mapping=users, value=GraphValue(column="email"))
    g.segment("customer", name="customer", of=person, mapping=users,
              where=[MeasureFilter(column="has_paid", op="=", value="true")])
    g.metric("people", name="people", of=person, type="count", over_time="stock")
    g.statement("st_customer_person", "customer", "is_a", person)
    g.validate()                          # every problem at once (graph_invalid); saves nothing
    preview = g.preview(timeout=600)      # counts the added and changed items, unsaved
    print(preview.incomplete, preview.uncounted)
    g.save()                              # writes the whole draft at the revision read; never forced
```

- Each operator (`entity`, `attribute`, `relationship`, `event`, `segment`, `metric`, `calendar`, `concept`,
  `statement`; an entity's `mapping`; a mapping's `match`, `leave_out` and `limit`) adds one item and takes
  the fields of the generated class it writes, by the same names. A nested shape (a value, a table, a
  condition) is its generated class from `databurst_cli.models`.
- An id the builder already holds is refused, since a new item would drop the parts the program did not
  restate (a mapping's match rules and values left out, a node's words and gaps). Change a held item in place:
  `get_node(id)` and `get_statement(id)` answer the generated class, whose fields you set;
  `get_entity(id).mappings[id].update(key=[...])` changes a mapping and keeps its rules. Handles look their
  item up each time they are used.
- `preview()` answers the server's preview, whether it is `incomplete` (a publish needs a complete one) and
  the candidates it did not count. `save()` names each changed node's checks from the last preview, as the
  server requires of an agent's write, and refuses a node changed since that preview counted it; a preview
  that fails keeps no checks. A member who cannot publish writes their proposals; in an agent's chat, the
  write waits for the member's approval.
- `start_preview()` starts the same preview and answers its `preview_id` at once; `collect_preview(preview_id)`
  reads it once without waiting. A preview still running answers `PreviewRunning` (its `started_at` and
  `deadline_at`): wait, then collect again. A finished one answers what `preview()` does and keeps its checks the
  same way; a failed one raises the error its `failure_code` names, with its `cause` in `details`. `preview()` is
  `start_preview()`, a wait, and the collect.
- `state()` answers what the builder holds as JSON: `clients_version`, `schema_version`, the `document` (the
  draft read and the program's items over it) and the `checks` of each previewed node, with the node as the
  preview counted it. `GraphBuilder.restore(state, client)` rebuilds it, in another process too; a state from
  another clients or graph schema version, or a damaged one, is refused with `graph_state_mismatch`, and the
  program pulls again.
  A preview started and not collected is not kept: start it again after a restore.
- Every call names the project and data hub the pull resolved. Once `save()` succeeds the builder is spent:
  every further call or write is refused, and the program pulls again.
- A pull is checked as JSON before it parses (`databurst_cli.graph_document.document_problems`): a kind, key
  or listed value this client does not know, a missing or null field, or a value of the wrong type (no
  `"3"`, `3.0` or `true` for a number) stops it with `response_invalid`, listing every problem in
  `details.problems`. Fields only the server sets (`origin`, `state`, `evidence_tables`, ...) are read back
  as they came. The builder checks what it sends the same way, before sending.
- The builder asks nothing again on its own. A refusal is raised as the server answered it: its code, its hint
  and its details, `retry_after_s` among them when given. A preview already running is `graph_preview_running`.
- A builder is for one thread.

## Versions

Two versions, which move separately:

- **The package version**, in `python/pyproject.toml`. `src/databurst_cli/version.py` is generated
  from it. Tags and the changelog use this one.
- **`api_version`** (`1.0`), in `contract/api_version.json`. The server reports it from
  `GET /api/auth/client-config`. A client refuses a server on another major (`server_version_mismatch`)
  and a command whose `since` is newer than the server (`server_too_old`).

Each operation records the API version it first appeared in, its `since`. The generator takes it from
the released contract's `contract/core.released.meta.json`, and an operation that release did not hold
gets the current `api_version`.

## The contract

`contract/` is a copy of the server's client contract. It changes only through the server team's sync,
which opens one PR holding the new contract and the client regenerated from it. `contract/SOURCE`
records the server commit it was copied from and a sha256 of each file. See `CONTRIBUTING.md`.

## Releasing

Publishing is not reversible: PyPI never lets a version be used twice. Releases are automatic: each push
to `main` runs `.github/workflows/release-databurst-cli.yaml`, and
[python-semantic-release](https://python-semantic-release.readthedocs.io/) (configured under
`[tool.semantic_release]` in `python/pyproject.toml`) picks the next version
from the conventional commits since the last `python/v*` tag: `feat` is a minor release, `fix` and `perf`
a patch, a `!` after the type a major one, and anything else no release.

### What a push to main runs

1. **Versions**, when there is a `feat`, `fix` or `perf` commit since the last tag: semantic-release runs
   `release_client.py stamp <version>` (the version in `pyproject.toml` and `uv.lock`, then the
   regenerated client), adds the version's section to `python/CHANGELOG.md`, commits that to `main` as
   `chore(release): databurst-cli v<version> [skip ci]`, tags it `python/v<version>` and opens a GitHub
   release. The bot that pushes needs leave to push to `main`.
2. **Refuses** a tagged commit that is not on `main`, then runs `release_client.py check --tag <tag>`:
   it refuses a tag that differs from the `pyproject.toml` version, a `contract/` whose files differ from
   the digests in `contract/SOURCE`, a stale generated client, and a version with no dated changelog section.
3. **Builds** the sdist and the wheel.
4. **Tests** the tagged commit: ruff, the client's tests and the regeneration check, through `tests.yaml`.
5. **Smoke-tests** the wheel in a fresh venv on Python 3.12 and 3.13 (`python/tools/smoke_client_wheel.sh`):
   the skill and license files are in it, `databurst --help` and `--version` work, and `databurst skill
   install` writes the skill to a temporary folder.
6. **Publishes** with PyPI trusted publishing from the `pypi` environment, once the tests and the smoke
   tests have passed and its required reviewer approves. This job alone holds `id-token: write`, and no
   PyPI token is stored anywhere.

If publishing fails after the tag exists, run the workflow by hand (**Run workflow**) with that tag,
like `python/v0.2.0`: it skips versioning and builds, tests and publishes the tag again.

Every action in the workflows is pinned to a commit, and uv to a fixed version.
