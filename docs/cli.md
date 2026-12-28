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

### Upgrading from 0.25

A project is its own environment: it has one warehouse, made with it, and its own sources. The project decides the
warehouse, so nothing picks one any more. On your own server, update the server first: an older one answers `sql` from the
organization's default warehouse when no warehouse is named.

- **Naming a warehouse is gone.** Drop these flags, and pass `--project` to act in another project:

  | Commands | Flag that is gone |
  |---|---|
  | `sql` | `--db` |
  | the `graph`, `graph-version` and `graph-proposal` commands, `metrics query` | `--warehouse` |
  | `dashboards-card create`, `preview` and `update`, `dashboards-dataset list`, `page pin-answer` and `pin-card` | `--warehouse-id` |
  | `elt-model create` and `preview` | `--warehouse-db-uuid` |
  | `warehouse-login create`, `warehouse-service-account-credential create` | `--db-uuid` |
  | `pipe create`, `pipe-destination check` and `preview` | `--sink-db-uuid` (`pipe list` keeps it as a filter) |

  The same fields go from a `--file` body, and `db_uuid` from each rule of `warehouse-access-role set-rules`.
- **SQL names a table plainly** (`orders`) in every project. `public.` names only the General project's tables.
- **Sharing and moving are gone:** `project-share create`, `list` and `revoke`, `resource-home transfer` and `pipe move`.
  Connect the source again in the project that needs it, under a new name, and create its pipes there.
- **Managing a warehouse is gone:** `warehouse create`, `rename` and `delete`, `db delete` and `provision ensure-defaults`.
  Creating a project makes its warehouse, and deleting the project deletes it. `warehouse list`, `get`, `stats`, `retry`
  and `impact` stay.
- **`project delete`** deletes what the project holds for good, its warehouse's data included. `--force` takes
  `--project-name` with `--manifest-version`; `--target-project-id` is refused, because nothing moves to another project.
- **`pipe wait --until data`** answers a `next` with no `--db` and no database before the table's name.
- **SDK:** the methods lose the same arguments, `GraphBuilder.propose()` its `warehouse`, and `client.project_share`,
  `client.resource_home` and `client.provision` are gone, as are the methods of the commands above.
  `models.metrics.MetricQuery` is `MetricQueryBody`, and `WarehouseAcceptedResponse` is in `models.warehouse`.
- **Error codes** of what went are no longer answered: `already_org_shared`, `binding_pending`, `name_reserved`,
  `name_taken`, `not_home`, `pipe_shares_reader`, `share_busy`, `share_in_use`, `share_not_found`, `sink_in_use` and
  `warehouse_required`.

### Upgrading from 0.24 or earlier

The server says warehouse where it said data hub, so a client older than 0.25 fails on most calls. Upgrade, then change
your scripts; no old name is kept:

- **Commands:** `databurst data-hub ...` is `databurst warehouse ...`, and so are the other `data-hub-*` commands.
- **Flags:** `--data-hub`, `--data-hub-id` and `--data-hub-uuid` are `--warehouse`, `--warehouse-id` and
  `--warehouse-db-uuid`.
- **SDK:** `client.data_hub*` is `client.warehouse*`, and the `data_hub*` fields and error codes are `warehouse*`.
- **Graph files:** one pulled before holds the old key. Pull it again.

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

## Querying with SQL

```bash
databurst sql "select count(*) from orders"
databurst sql --include-deleted "select id from orders where __deleted = 'true'"
```

The statement runs on the warehouse of the active project, or of the one `--project` names. A warehouse can be set to leave out the rows deleted in the source, in one table or more; `databurst db list` then shows it
with `live_rows`. `--include-deleted`, or `include_deleted=True` on `client.sql.execute`, reads them too, and a table that
keeps them marks them `__deleted = 'true'`. Elsewhere a query reads them anyway, and the flag changes nothing.

## Writing the business graph with the SDK

`databurst_cli.graph_builder.GraphBuilder` changes a project's business graph from a program. How you open a builder
says what its `save()` writes:

| Opened with | Holds | `save()` writes | and answers |
|---|---|---|---|
| `GraphBuilder.propose(client)` | the live graph | a new proposal | `GraphProposalSavedOut` |
| `GraphBuilder.propose(client, proposal="<id>")` | the live graph with that proposal on it | that proposal again | `GraphProposalSavedOut` |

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
    client.graph_proposal.send_together(proposals=[ref], count_id=counted["id"])  # once the person agrees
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
  is stored.
- `study_part` ties the proposal to a part of your own open study, as `"<study id>/<part id>"`. Left out, a proposal of a
  part stays with it. The study's own calls are `client.graph.study_start`, `study_progress`, `study_test`,
  `study_settle` and `study_end`; see [Study your data](graph.md#study-your-data).
- `remove(id)` takes an item out: `save()` proposes that an item of the live graph goes, with the other changes, and
  leaves out one that only the draft adds. It is refused while other items use it, naming them.
- After `save()` the builder is spent: open it again with the proposal's id to change more.
- `client.graph_proposal` has every other step: `count`, `send_together`, `withdraw`, `dismiss`, `split`,
  `publish`, `undo`, and `save` and `replace` with edits by field in place of a builder. `publish` takes exactly the
  `proposals` a finished count lists, and its `count_id`.

### What every builder does

- Each operator (`entity`, `attribute`, `relationship`, `event`, `segment`, `metric`, `calendar`, `concept`,
  `statement`; an entity's `mapping`; a mapping's `match`, `leave_out` and `limit`) adds one item and takes
  the fields of the generated class it writes, by the same names. A nested shape (a value, a table, a
  condition) is its generated class, from `databurst_cli.models.graph`, or from
  `databurst_cli.models.shared` when other operations use it too (`GraphTable`).
- `relationship` compares its `value` with the key of `refers_to`. When it holds another column of that mapping, one
  whose values never repeat, name it: `to_column="public_id"`. A `GraphParticipant` of an event takes it too.
- An id the builder already holds is refused, since a new item would drop the parts the program did not
  restate (a mapping's match rules and values left out, a node's words and gaps). Change a held item in place:
  `get_node(id)` and `get_statement(id)` answer the generated class, whose fields you set;
  `get_entity(id).mappings[id].update(key=[...])` changes a mapping and keeps its rules. Handles look their
  item up each time they are used.
- Every call names the project the builder was opened on.
- What a builder reads is checked before it parses: an item or a value this client does not know stops it with
  `response_invalid`, listing every problem in `details.problems`. Upgrade the client then.
- The builder asks nothing again on its own. A refusal is raised as the server answered it: its code, its hint and its
  details.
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
