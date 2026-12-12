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
- Test whether the Claude app fills a `sha256:` file reference for a custom connector — chore — value: M, effort: L — a tool field declared `format: byte` may let the app hand an uploaded file to the server itself. If it does, a chat can attach a local file without the model writing out its base64, and the advice under Attachments in `docs/tools.md` changes

## Later / maybe
- Drop the caveat about addresses at other providers — chore — value: L, effort: L — Gmail's help says it removes **Send mail as** for addresses at other providers in January 2027, existing entries included. Once Gmail no longer lists one, delete the "An address at another mail provider may bounce" bullet in `docs/tools.md`. Dropped on 2026-12-12: reading `smtpMsa` to warn about or refuse such an address isn't needed, since the server follows Gmail's list (ADR 0007), so it stops offering them with no change, and the bullet covers the weeks until then. If Gmail still lists one in February 2027, reopen that work
- Drafts and sent mail carry a Date in a zone Gmail picks — fix — value: L, effort: L — the server writes no Date header, so Gmail stamps mail made through its API: offsets of −08:00, −06:00 and −05:00 were seen on 2026-12-11 for an owner in UTC+1. The instant is right and mail clients show it in the reader's zone, so only the raw header looks odd. Probe first whether Gmail keeps a Date it is given; if so, write one in UTC
- More than the latest message in a search result — feat — value: L, effort: L — `search_threads` gives each thread's latest message only, where Google's own server returns up to five. `get_thread` with `format` set to `headers` covers the need in a second call.
- Inline pictures in new mail — feat — value: L, effort: M — new attachments go as files only; the built-in Gmail connector can show one inside the text
- Mail filters (`list_filters`, `create_filter`) — feat — value: M, effort: H — needs `gmail.settings.basic`, so an ADR, a change to the scope invariant and its own opt-in; a filter that forwards or deletes is a standing rule
- Workspace sensitivity labels — feat — value: L, effort: M — the built-in Gmail connector applies them; the scope it needs is unchecked

## Parked (with reason)
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — a server-side check on where mail goes, noted in ADR 0006. Parked by the owner on 2026-12-10, with every tool on both connectors set to Always ask
