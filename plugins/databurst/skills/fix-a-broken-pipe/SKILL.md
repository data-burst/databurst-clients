---
name: fix-a-broken-pipe
description: Find out why data stopped syncing into Databurst (stale numbers, a failed sync, an app that needs signing in again) and tell the user exactly what to do. Use when data looks missing or old, a sync failed, or the user asks whether their data is up to date.
---

# Fix a broken data sync

A pipe copies one table from a source (an app or a database) into a warehouse. The task tools diagnose pipes. Most
fixes (signing in to an app again, finishing setup) happen in Databurst, so this skill ends with the user on the right
screen.

1. Call `data_status` (optionally with `project`). It answers:
   - `status_counts`: pipes by status;
   - `broken`: each failed pipe, or running but landing nothing, with its `table`, `source`, `destination`,
     `error_code` and `health_detail`;
   - `sources`: each source's `status`, `needs_action`, `blocking_requirements` and freshness (`worst_freshness`,
     `max_lag_seconds`);
   - `schema_changes_waiting`: column changes in a source waiting for someone to decide.
2. If the user asks where data flows, or which source feeds a warehouse, call `show_pipelines`: its nodes are sources
   and warehouses, its edges which feeds which, and `url` opens the map in Databurst.

## Telling the user

- A source with `needs_action: true`: name the source and what it needs (`blocking_requirements`: sign in again, fix
  an error, finish setup). The fix is in Databurst, on the source.
- A broken pipe: name its table and source, and say what `health_detail` says in plain words. Do not show raw error
  codes unless the user asks.
- Schema changes waiting: say which columns changed and that someone must apply or ignore them in Databurst.
- Nothing broken but the data still looks old: compare `max_lag_seconds` with what the user expects; a source that
  syncs on a schedule may simply not have run yet.
- Always end with the link to the screen where the fix happens (`show_pipelines`' `url`, or the source's `url` from
  `find` with `kinds: ["source"]`).

`retry_sync` restarts a failed pipe once its cause is fixed, `pause_sync` and `resume_sync` stop and start one,
`sync_app_now` syncs a connected app now and `recheck_source` checks a source again after the user fixed it. Say what
the change does and call it only after the user agrees; `retry_sync` and `pause_sync` first answer what they would do
and run only when called again with `confirm: true`. When an answer names a wait, call `wait_for_operation` with it.
Any other change, such as reloading a table, is made in Databurst.
