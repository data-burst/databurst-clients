# Databurst

Connect your apps and ask, with no warehouse to set up. Databurst syncs your business apps (Google Ads, GA4,
Instagram, LinkedIn pages, X and more) and your databases into a warehouse it runs for you, so you can ask about
sales, ad spend, traffic and customers in plain words and get answers from your own data.

What you can do:
- Ask a business question and get the number, the period it covers and how it was worked out, from your
  organization's defined metrics or a read-only query.
- Open a saved dashboard, change its date range or filters for this view, and read every card.
- Check whether your data is up to date: which syncs are healthy, which failed and why, which app needs you to
  sign in again, and the link to fix it.
- Build a dashboard from the chat, card by card, and pause, resume or retry a data sync.
- Add a source from the chat: for many apps Databurst gives you a one-time link and you sign in to the app yourself;
  for other apps, databases and files it links you to their setup in the Databurst web app.
- See your plan's usage against its limits.

Who it is for: business owners, marketers and analysts who use Databurst, or want to start, and data teams who want
the Databurst CLI's reach from a chat.

Limits: Databurst acts as you, with your own roles, and sees only what you may see. It changes something only after
you agree to it, and a change no tool offers is made in the Databurst web app. Database details and files are entered
in the Databurst web app, never in the chat. Results are capped at a fixed number of rows and say when they were cut.

## What this plugin holds

- The Databurst connector, a remote MCP server at https://app.databurst.tech/mcp. Claude lists it under Connectors on this plugin's page; you sign in with your own account, and every tool acts as you.
- Skills that teach Claude the common jobs:
- `ask-about-the-business`
- `connect-a-first-app`
- `draw-databurst-charts`
- `fix-a-broken-pipe`
- `read-a-dashboard`
- `refine-the-graph`

The plugin runs nothing on your computer and sends nothing anywhere except to that connector, which you sign in to yourself.

## Support

support@databurst.tech, or https://databurst.tech/support.html.
Privacy policy: https://databurst.tech/privacy-policy.html. Terms: https://databurst.tech/terms-of-service.html.
