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

`databurst_cli.graph_builder.GraphBuilder` writes a project's draft business graph from a program. It reads
the draft, the program adds or changes items over it by id, and three server calls check and write it:

```python
from databurst_cli import Databurst
from databurst_cli.graph_builder import GraphBuilder
from databurst_cli.models.shared import GraphTable, GraphValue, MeasureFilter

with Databurst.from_profile() as client:
    g = GraphBuilder.pull(client)
    person = g.item("person")  # the starter holds it; g.entity("person", ...) would replace it
    users = person.mapping("map_users", table=GraphTable(kind="landed", name="users"), key=["id"])
    users.match("rule_users_email", attribute="email", column="email", normalize="lower_trim")
    g.attribute("email", name="email", of=person, mapping=users, value=GraphValue(column="email"))
    g.segment("customer", name="customer", of=person, mapping=users,
              where=[MeasureFilter(column="has_paid", op="=", value="true")])
    g.metric("people", name="people", of=person, type="count", over_time="stock")
    g.statement("st_customer_person", "customer", "is_a", person)
    g.validate()            # every problem at once (graph_invalid); saves nothing
    g.preview(timeout=600)  # counts the added and changed items, unsaved, and records a check for each
    g.save()                # writes the whole draft at the revision read; never forced
```

- Each operator (`entity`, `attribute`, `relationship`, `event`, `segment`, `metric`, `calendar`, `concept`,
  `statement`; an entity's `mapping`; a mapping's `match`, `leave_out` and `limit`) takes the fields of the
  generated class it writes, by the same names. A nested shape (a value, a table, a condition) is its
  generated class from `databurst_cli.models`. An operator replaces the item the builder holds under its id;
  `g.item(id)` is that item, an entity as its `Entity` to add mappings to.
- `save()` names each changed item's checks from the last `preview()`, as the server requires of an agent's
  write. A member who cannot publish writes their proposals. In an agent's chat, the write waits for the
  member's approval.
- A pull that holds a kind, a key or a listed value this client does not know stops with `response_invalid`,
  listing each in `details.constructs`, before anything is written back: upgrade the client.
- The builder asks nothing again on its own. A refusal is raised as the server answered it: its code, its hint
  and its details, `retry_after_s` among them when given. A preview already running is `graph_preview_running`.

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
