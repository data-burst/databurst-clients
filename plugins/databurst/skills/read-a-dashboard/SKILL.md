---
name: read-a-dashboard
description: Open and read one of the user's saved Databurst dashboards, with its filters, and explain what it shows. Use when the user asks to see, check or summarize a dashboard, or to change a dashboard's date range or filters for this view.
---

# Read a dashboard

Guided tools for building and editing dashboards in the chat are coming. Today the task tools read dashboards; a
change goes through the generic operations (below), and only after the user agrees to it. Each `find` result carries
the dashboard's `url` for editing it in Databurst.

1. Find the dashboard by name with `find` (`kinds: ["dashboard"]`). If several match, list them and ask which one;
   `truncated: true` means more matched than shown, so ask for a narrower name.
2. Run it with `show_dashboard` and the dashboard's id. It runs every card and answers each card's title and rows,
   plus the dashboard's `variables`.
3. To change the view, pass `filters` by variable key, as listed in `variables`:
   - a date range: `{"preset": "last_30_days"}` (also `last_7_days`, `last_90_days`, `last_365_days`, `this_month`,
     `last_month`, `this_quarter`, `last_quarter`, `this_year`, `last_year`) or
     `{"start": "2026-11-01", "end": "2026-11-30"}`;
   - a select: a list of strings;
   - a data hub: its id.
   A bad value is refused with `invalid_filter_value`, naming the filter: fix that one value and run again.
   These filters change only this run; the saved dashboard keeps its own.

## Reading the answer

- A card that failed carries `error_code`, `hint` and `action`; the rest of the dashboard still answers. Report the
  failed card with its hint instead of dropping it.
- "No data is connected yet": offer to connect an app (the `connect-a-first-app` skill).
- Summarize what changed and what stands out; quote card titles as they are.

## Asked to build a dashboard

Say that guided dashboard building in the chat is coming, and answer the question behind it now (the
`ask-about-the-business` skill). To build it today, offer two ways: in Databurst, or through the generic operations
(`find_operations` with `noun: "dashboards"`, `describe_operation`, then `run_write_operation`). Describe the change
first and call `run_write_operation` only after the user agrees to it.
