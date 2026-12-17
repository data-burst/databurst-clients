---
name: draw-databurst-charts
description: Draw a chart of a Databurst answer in Databurst's colours. Use when showing the rows that run_sql or show_dashboard answered as a chart or a visual, or when the user asks to chart, plot or visualize Databurst data.
---

# Draw a Databurst chart

`run_sql` and `show_dashboard` answer rows and say how to draw them. `run_sql` has one `chart`; `show_dashboard` has a
`chart` on each card that ran. Both answers carry `palette`.

## When there is a chart

`chart` is `{type, x, y, series}`, and on a dashboard card also `stacked`, `format` and `colors`:

- `type`: `bar`, `line`, `area`, `pie`, `scatter`, `funnel` or `kpi` (one big number, no axes).
- `x`: the column along the bottom (for a pie, the slice names). `null` for a `kpi`.
- `y`: the number columns. Without `series`, each is its own series.
- `series`: when set, the one `y` column is split into one series per value of this column.
- `stacked`: when true, stack the bars or areas instead of placing them side by side.
- `format`: per column, how to write its numbers: `number`, `currency` (a money amount, in the currency the
  user's data is in), `percent` or `duration`. A column it does not name is a plain number.
- `colors`: per series (a `y` column, a `series` value, or on a one-measure bar chart a bar's `x` value), the
  colour picked for it, `{light, dark}`.

Draw that chart type from those columns, and only from the rows in the answer:

1. Colour a series named in `colors` with its own colour, and the others with `palette` in order. Use the `light`
   colours, or the `dark` ones when the chat is in dark mode. Start again from the first colour after the last one.
2. Title it with the user's question, the answer's `title` (`run_sql`) or the card's `title` (`show_dashboard`).
3. Put the answer's `url` under the chart as a link named "Open in Databurst".
4. When `truncated` is true, say under the chart that it shows only the first rows.

## When there is no chart

`chart` is `null` when the rows do not fit one: show a table instead, with the same title and link.

## Never

- Never invent, round off or fill in numbers: every point comes from a row.
- Never change the chart type to one the hint does not name, unless the user asks for another.
- A card with `error_code` has no rows: say why it failed with its `hint`, and draw the other cards.
