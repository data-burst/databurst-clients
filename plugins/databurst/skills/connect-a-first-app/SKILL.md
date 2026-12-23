---
name: connect-a-first-app
description: Help the user connect an app (Google Ads, GA4, Instagram, LinkedIn pages, X and others) to Databurst from the chat, so its data starts syncing and can be asked about. Use when the org has no data yet, or the user asks to connect, add or link an app or account.
---

# Connect a first app

Databurst needs no warehouse to set up: connecting an app is the only step before asking questions. The connector
makes a one-time link; the user opens it and signs in to the app themselves. The chat never sees their app password.

1. Ask which app, if the user has not said. `connect_source`'s `kind` takes the app's key: `google_ads`, `ga4`,
   `instagram`, `linkedin_pages`, `x`, and so on.
2. Call `connect_source` with `kind` (and `project` only if the user named one). It answers a `link` and the link's `id`.
3. Give the user the link and say what happens next: they open it while signed in to Databurst, confirm, and sign in
   to the app. Nothing connects until they finish.
4. Check progress with `connect_source`, passing that `id` as `link_id` (never `kind` and `link_id` together). `state` is:
   - `pending` (`stage` is `waiting` or `signing_in`): not done yet. Check again only when the user says they finished,
     and never after `expires_at`;
   - `connected`: done; `source_id` is the new source;
   - `failed`: `failure_code` says why; tell the user in plain words and offer a new link;
   - `expired`: offer a new link.
5. Once connected, the first data takes a few minutes to arrive. `data_status` shows the new source and its pipes;
   then the user can ask about the data (the `ask-about-the-business` skill).

## Notes

- Only `google_ads`, `meta_ads`, `ga4`, `instagram`, `linkedin_pages`, `x` and `tiktok_ads` get a one-time link. Any
  other app (such as `stripe` or `hubspot`), a database (`postgres`, `mysql`, `mssql`, `mongodb`, `clickhouse`) or a
  file (`file_upload`, `google_sheets`) is added in the Databurst web app: `connect_source` with that `kind` answers a
  `link` to its setup there, with no `id`. Give the user
  the link (they enter the details or upload the file there, never in the chat), then check with `data_status`.
- A refusal that names a plan limit (`quota_reached`, `feature_not_in_plan`) is not something to retry: tell the user
  its hint.
- Connecting an app reaches the vendor's sign-in and creates a source in the user's organization, so make the link
  only when the user asked for it.
