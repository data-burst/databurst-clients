---
name: ask-about-the-business
description: Answer a question about the user's business (sales, orders, ad spend, traffic, customers) from the data their connected apps sync into Databurst. Use when the user asks for a number, a trend, a comparison or a breakdown from their own data.
---

# Ask about the business

The user's apps (store, ads, analytics, databases) sync into a Databurst data hub. Answer from that data, as the user:
every tool sees only what their role allows.

1. Call `whoami` once to learn the user and their projects. Without `project`, tools read the General project; pass a
   project's id or exact name only when the user names one.
2. Prefer a defined metric: `find_operations` with `noun: "metrics"`, then `run_read_operation` with
   `noun: "metrics", verb: "list"` to see what is defined. Before reading one, call `describe_operation` with
   `noun: "metrics", verb: "query"` for its body, then `run_read_operation` with `verb: "query"`. A metric is the
   number the business already agreed on; say which metric you used.
3. With no metric for the question, write one read-only SQL query and run it with `run_sql`. Find tables and columns
   first (`run_sql` on `information_schema.columns`, filtered to the likely table names) rather than guessing them.
   One query per question; aggregate in SQL, not in the chat.
4. If the user names a dashboard, page, source or data hub, look it up with `find` and use its id.

## Reading the answer

- `truncated: true` means the rows were cut to the connector's cap. Say so, and narrow the query (a shorter date
  range, a `GROUP BY`, a `LIMIT`) instead of asking for more pages.
- "No data is connected yet": the org has no source. Offer to connect one (see the `connect-a-first-app` skill).
- A refusal carries `code`, `hint` and `action`. Follow `action`: `retry` up to `max_retries`, `fix_and_retry` after
  changing the call, `do_first` after the step the hint names, and never retry `ask_human`: tell the user the hint.
- When the numbers look stale or empty, check `data_status` before blaming the query.

## Answer style

Lead with the number and the period it covers, then one line on how it was computed (metric name or the table you
queried). Use the user's currency and dates as the data has them. Do not invent numbers the query did not return.
