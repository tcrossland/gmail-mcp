# Backlog

Ordered top to bottom. The top item is what gets picked up next.
Tag each item — type: feat/fix/debt/chore, value: H/M/L, effort: H/M/L — and a
one-line "why now". Optional ID (BL-NN) only if you want plans or commits to
reference items. Next may group its items under a heading for the release they are
meant for ("### <version>"), earliest first, with the rest under "### Unscheduled";
the release ritual lists any item still under a version's heading when that version
is cut. Later is never grouped by release. When an item ships, delete the line here
and move its user-facing outcome to Unreleased in CHANGELOG.md. Now names the active
plan's file, and reads "(none — no active plan)" when no plan is live.

## Now (this plan)
- (none — no active plan)

## Next

### Unscheduled

- Try calling Google's Gmail MCP server in place of the Gmail API — chore — value: H, effort: M — why now: [ADR 0010](design/0010-googles-mcp-requirement-covers-this-server.md) finds that Google's terms rule out the direct calls from 2027-02-01. On one mailbox, with an OAuth client marked for an AI agent that the owner creates, check that Google's server accepts calls from this one, that the scopes still keep each opt-in apart, and what is lost (attachment downloads, and deleting drafts, labels and filters, aren't among its documented tools). Check archiving too: [one developer reports](https://discuss.google.dev/t/418398) (2026-12-14, not checked here) that Google's server asks for approval of every archive, with no "always allow", on consumer and Workspace accounts, so it would fail in a scheduled task with no one there. Reading and labelling ran unattended. Then choose between moving, the built-in connector and stopping, and record it in the ADR. Do this before the two quota items below, which a move would change
- Make `search_threads` cost less of Gmail's quota — fix — value: H, effort: M — why now: on 2026-12-22 an inbox triage ran into the per-minute limit and three `get_thread` calls failed. A summary is fetched with `format=full`, which [Google prices](https://developers.google.com/workspace/gmail/api/reference/quota) at 120 units a thread against 40 for `metadata`, so a page of 50 costs 6,010 of the 6,000 units a user has each minute. `metadata` leaves out the parts, and with them the attachment names. The built-in Gmail connector's search gives none either; its `get_thread` does. Decide between dropping the names, asking for them with a parameter, and marking threads that have a file through a second `threads.list` with `has:attachment` (10 units, untried). `list_drafts` has the same choice, at 60 units against 20
- Try again when Gmail refuses a request with a 403 for its rate limit — fix — value: M, effort: L — why now: Google's quota page gives 403 as the status for a user over the limit, and the server tries again only on 429 and, for a read, a server error. Check the status and reason Gmail sends, keep every other 403 final, and never repeat a send. The waits of 1 and 2 seconds are short for a limit counted by the minute, so choose between longer ones and an error that says when to try again
- Measure where a tool call's time goes on Cloud Run — chore — value: M, effort: M — why now: in one triage each on 2026-12-22, a batch of calls took 2.2 to 7.9 seconds here and 1.0 to 1.8 through the built-in Gmail connector, small batches after the quota errors included. Separate cold start, the limit of four requests an instance, and Gmail's own time before changing anything

## Later / maybe
- Drop the caveat about addresses at other providers — chore — value: L, effort: L — Gmail's help says it removes **Send mail as** for addresses at other providers in January 2027, existing entries included. Once Gmail no longer lists one, delete the "An address at another mail provider may bounce" bullet in `docs/tools.md`. Dropped on 2026-12-12: reading `smtpMsa` to warn about or refuse such an address isn't needed, since the server follows Gmail's list (ADR 0007), so it stops offering them with no change, and the bullet covers the weeks until then. If Gmail still lists one in February 2027, reopen that work
- Workspace sensitivity labels — feat — value: L, effort: M — the built-in Gmail connector applies them; the scope it needs is unchecked

## Parked (with reason)
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — a server-side check on where mail goes, noted in ADR 0006. Parked by the owner on 2026-12-10, with every tool on both connectors set to Always ask
