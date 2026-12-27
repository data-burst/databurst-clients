---
name: read-a-dashboard
description: Open and read one of the user's saved Databurst dashboards, with its filters, and explain what it shows. Use when the user asks to see, check or summarize a dashboard, or to change a dashboard's date range or filters for this view.
---

# Read a dashboard

The task tools read dashboards; the dashboard tools (below) change them, and only after the user agrees to it. Each
`find` result carries the dashboard's `url` for editing it in Databurst.

1. Find the dashboard by name with `find` (`kinds: ["dashboard"]`). If several match, list them and ask which one;
   `truncated: true` means more matched than shown, so ask for a narrower name.
2. Run it with `show_dashboard` and the dashboard's id. It runs every card and answers each card's title and rows,
   plus the dashboard's `variables`.
3. To change the view, pass `filters` by variable key, as listed in `variables`:
   - a date range: `{"preset": "last_30_days"}` (also `last_7_days`, `last_90_days`, `last_365_days`, `this_month`,
     `last_month`, `this_quarter`, `last_quarter`, `this_year`, `last_year`) or
     `{"start": "2026-11-01", "end": "2026-11-30"}`;
   - a select: a list of strings;
   - a warehouse: its id.
   A bad value is refused with `invalid_filter_value`, naming the filter: fix that one value and run again.
   These filters change only this run; the saved dashboard keeps its own.

## Reading the answer

- A card that failed carries `error_code`, `hint` and `action`; the rest of the dashboard still answers. Report the
  failed card with its hint instead of dropping it.
- "No data is connected yet": offer to connect an app (the `connect-a-first-app` skill).
- Summarize what changed and what stands out; quote card titles as they are.

## Asked to build a dashboard

1. Answer the question behind it first (the `ask-about-the-business` skill), so each card's query is known to work.
2. Say what you will build, and ask. Then `create_dashboard` with its name and an `idempotency_key`.
3. For each card, try it with `preview_card`, then `add_card` with the card's `warehouse_id`, the new dashboard's id
   as `board_id`, and its own `idempotency_key`; reuse a key only to retry the same call.
4. Run it with `show_dashboard` and check every card's error.

`rename_dashboard`, `pin_to_home` and `remove_card` (which takes a card off one dashboard and keeps the
card) change a dashboard the same way. `delete_dashboard` and `edit_card` (a card keeps no earlier version) cannot be
undone: each first changes nothing and asks you to check with the user, then runs only when called again with
`confirm: true` after they said yes. A `layout_revision_conflict` refusal means someone changed it first: read it
again with `show_dashboard` and retry.
