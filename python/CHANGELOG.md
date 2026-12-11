# Changelog

`databurst-cli`: the Databurst SDK and the `databurst` command. semantic-release writes each version's section from
the conventional commits since the one before (see `docs/cli.md`). This package's version is separate from
`api_version`, the version of the API a client speaks.

## Unreleased

### Renamed

- The package is `databurst-cli` (was `databay-cli`), the command `databurst` (was `databay`) and the
  import `databurst_cli` (was `databay`). The SDK class is `Databurst` and every `Databay*` exception is
  `Databurst*`. There is no alias for any old name.
- The config and state folders are `databurst`, the keyring service is `databurst-cli`, the environment
  variables are `DATABURST_*` (`DATABURST_TOKEN`, `DATABURST_OUTPUT`, `DATABURST_CONFIG_DIR`,
  `DATABURST_STATE_DIR`, `DATABURST_NO_UPDATE_CHECK`), and the agent skill is `databurst`, installed
  to `.claude/skills/databurst` or `.agents/skills/databurst`.
- Nothing carries over from the `databay` CLI: sign in again with `databurst login`, and run
  `databurst skill install` again. The old `databay` skill folder is not removed.

<!-- version list -->

## v0.3.0 (2026-12-11)

### Bug Fixes

- **sdk**: Add graph items once, check documents strictly, guard stale checks
  ([`d4a2ad1`](https://github.com/data-burst/databurst-clients/commit/d4a2ad1bf248dbb7e92e1e799bc492fd238022d3))

### Features

- **sdk**: Write the business graph with GraphBuilder
  ([`b52e165`](https://github.com/data-burst/databurst-clients/commit/b52e165b78d7a2c99a66d339bdb6ba1d6975a536))


## v0.2.0 (2026-12-11)

### Features

- **contract**: Sync the contract from databay 04002a7dbe19
  ([`67cdbd9`](https://github.com/data-burst/databurst-clients/commit/67cdbd9da263e5e33c2e73cf0580f3e5621eb1cf))

### Testing

- Expect the suspended organization's hint
  ([`b9e7ff7`](https://github.com/data-burst/databurst-clients/commit/b9e7ff7250ca529df888b166e3a3effc57720fcc))


## v0.1.3 (2026-12-11)

### Bug Fixes

- **sdk**: Show org_disabled when a suspended org is refused as org_required
  ([`3a7af5c`](https://github.com/data-burst/databurst-clients/commit/3a7af5cfa152c4119d478c31cff5dc562426f966))

### Chores

- **cli**: Rename the hand-written warehouse words to data hub
  ([`e193917`](https://github.com/data-burst/databurst-clients/commit/e19391782354d8c11766ea8353360ceb05846af5))

- **contract**: Sync the contract from databay 05b43eab5a72
  ([`d1d4114`](https://github.com/data-burst/databurst-clients/commit/d1d411407250f19c863cb0f278055fadba0861ab))

- **contract**: Sync the contract from databay 0b970abf23db
  ([`25207a4`](https://github.com/data-burst/databurst-clients/commit/25207a4b5a9c7f41bd76bfd16d1bc9ab3a74b735))

- **contract**: Sync the contract from databay 0c227e895990
  ([`0f2ef42`](https://github.com/data-burst/databurst-clients/commit/0f2ef4203a9f2446916d89f7426ed23ba2ac5094))

- **contract**: Sync the contract from databay 4c6e18ae8d85
  ([`e1f2bbd`](https://github.com/data-burst/databurst-clients/commit/e1f2bbd428042ae137b5c19513edfb3638073ce7))

- **contract**: Sync the contract from databay 785ec89055b2
  ([`1eedef9`](https://github.com/data-burst/databurst-clients/commit/1eedef9905a1eea988e68d810cd4d32f2a6cd17c))

- **contract**: Sync the contract from databay 7cdeaf1be144
  ([`3027d4f`](https://github.com/data-burst/databurst-clients/commit/3027d4f2fb90fdb4ec88e2f0b7cd4bb28d3d1f06))

- **rename**: Ship the client as databurst-cli with the databurst command
  ([`86f2fb2`](https://github.com/data-burst/databurst-clients/commit/86f2fb20c37f391ae74f02d7452df09e421a3755))

### Testing

- Answer read_mode and grain_dimensions in the fixtures, and create a ClickHouse source
  ([`316efb3`](https://github.com/data-burst/databurst-clients/commit/316efb35fff79917e04ea01b10353fa0c0000edd))

- Cover the new source types and drop the removed db create
  ([`1bbd492`](https://github.com/data-burst/databurst-clients/commit/1bbd492d511da9e133bfc650528fd4635a8dd24c))


## v0.1.2 (2026-11-14)

### Bug Fixes

- **tests**: Compare against the package version, not 0.1.0
  ([`2f62c27`](https://github.com/data-burst/databay-clients/commit/2f62c271f2a7cecf17183561ff7c199290531ef9))

### Continuous Integration

- **release**: Stage the stamped files instead of listing them as assets
  ([`cf690a9`](https://github.com/data-burst/databay-clients/commit/cf690a914430b8ea0ab0445aca273b6b22c6a0e6))


## v0.1.1 (2026-11-14)

### Bug Fixes

- **readme**: Install databay-cli from PyPI
  ([`2f1bdd9`](https://github.com/data-burst/databay-clients/commit/2f1bdd972036d2930a434dba1cfccf96f5d69f0f))

### Continuous Integration

- **release**: Attach no files to the GitHub release
  ([`6b0d8b4`](https://github.com/data-burst/databay-clients/commit/6b0d8b4d0596642a7c767ef1b02a61c6ab667d07))


## v0.1.0 (2026-11-13)

- Initial Release

## What the first release holds

### Added

- First release of the SDK and the `databay` command: sign in, projects, sources, pipes, warehouses,
  SQL queries and dashboards, generated from the Databay client contract.
- The agent skill, installed with `databay skill install`.
- `databay org list` and `databay org switch <organization>`: choose the active organization, which the
  server stores and every token names; switching refreshes the token and clears the active project.
- `databay login --org <organization>`; without it, a person in several organizations with none active
  is asked on a terminal, and gets `org_choice_required` when the CLI cannot ask.
- `databay status` reports `needs_org_choice`.
- `databay schema-change state [--pipe-uuid] [--state]`: each pipe with an unfinished schema change,
  worst first; `databay schema-change pending --status` picks the event statuses to list.
- `databay metrics list`, `databay metrics describe <metric>` and `databay metrics query <metric>` with
  `--by`, `--grain`, `--last` or `--from`/`--to`, `--where member=value` (also `!=`, `>`, `>=`, `<`, `<=`),
  `--order member[:desc]`, `--limit`, `--warehouse`, `--model-version`, `--explain` and `--dry-run`; a query sends
  `X-Databay-Caller: cli`, or `agent` with `--caller agent`, which the agent skill passes on every query.
  `databay warehouse-access-role get-metrics|set-metrics` read and set a role's
  metric grants. The agent skill teaches list, describe, query and explain, and labels a `databay sql`
  fallback `answer_path: raw_sql`.
- `databay metric-models push|validate|publish|show-draft|show-published|list|import-dbt`: a project's own
  metric model, which the agent skill teaches (validate, push, publish, import from dbt).
  `databay project-privilege list|grant|revoke`: a member's privileges in a project.
- `databay metric-models metric-list|metric-add|metric-update|metric-remove|set-breakdowns|changes`: edit one
  metric or one table's breakdowns on the draft's `--revision` (`draft_changed` when it moved), and see what a
  publish changes; `publish --revision` publishes the draft that was checked. `databay project my-access` shows
  the caller's role and privileges. Dashboard cards take metric specs (`spec_version` 2).
- `databay api-key-project bi-connection <key_id> <project_id>`: where a BI tool signs in with an API key.
- The agent skill teaches the metric form commands, metric cards and connecting a BI tool.
- On a terminal, an error answered with a 5xx prints its `trace_id`.
- Dashboards follow the server's cards model: a card belongs to the project (`dashboards-card`), is put
  on dashboards with `dashboards-placement`, and a dashboard takes `--refresh-interval-s`;
  `dashboards-home` reads or sets the project's Overview dashboard and pins cards to it.
