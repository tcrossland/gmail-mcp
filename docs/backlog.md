# Backlog

Ordered top to bottom. The top item is what gets picked up next.
Tag each item — type: feat/fix/debt/chore, value: H/M/L, effort: H/M/L — and a
one-line "why now". Optional ID (BL-NN) only if you want plans or commits to
reference items. Next may group its items under a heading for the release they are
meant for ("### <version>"), earliest first, with the rest under "### Unscheduled";
the release ritual lists any item still under a version's heading when that version
is cut. Later is never grouped by release. When an item ships, delete the line here.
Until a first version is released, CHANGELOG.md (Unreleased) lists only what that
release adds, a line for each capability, so an item that refines one already listed
gets no line of its own. After the first release, move each shipped item's
user-facing outcome to Unreleased. Now names the active plan's file, and reads
"(none — no active plan)" when no plan is live.

## Now (this plan)
- (none — no active plan)

## Next

### 0.1.0
- (none)

### Unscheduled
- Link a mailbox for Claude Code when it was linked with `remote link` — feat — value: M, effort: M — such a mailbox has nothing in the Keychain, and the client that Secret Manager holds is not in the form `import-client` reads, so the only way to add the local server today is to fetch the client's file from Google again
- Warn about a send-as address Gmail can't deliver for — fix — value: M, effort: M — `list_accounts` offers every verified address, and mail from one at another provider bounced with `550 5.7.26` on 2026-12-11. Read each entry's `smtpMsa`, find out by a send from Gmail's own compose window whether the API uses it, then mark such an address in `send_from` or refuse it. Gmail's help says it ends **Send mail as** for addresses at other providers in January 2027, which may leave nothing to fix
- Test whether the Claude app fills a `sha256:` file reference for a custom connector — chore — value: M, effort: L — a tool field declared `format: byte` may let the app hand an uploaded file to the server itself. If it does, a chat can attach a local file without the model writing out its base64, and the advice under Attachments in `docs/tools.md` changes

## Later / maybe
- Drafts and sent mail carry a Date in a zone Gmail picks — fix — value: L, effort: L — the server writes no Date header, so Gmail stamps mail made through its API: offsets of −08:00, −06:00 and −05:00 were seen on 2026-12-11 for an owner in UTC+1. The instant is right and mail clients show it in the reader's zone, so only the raw header looks odd. Probe first whether Gmail keeps a Date it is given; if so, write one in UTC
- More than the latest message in a search result — feat — value: L, effort: L — `search_threads` gives each thread's latest message only, where Google's own server returns up to five. `get_thread` with `format` set to `headers` covers the need in a second call.
- Inline pictures in new mail — feat — value: L, effort: M — new attachments go as files only; the built-in Gmail connector can show one inside the text
- Mail filters (`list_filters`, `create_filter`) — feat — value: M, effort: H — needs `gmail.settings.basic`, so an ADR, a change to the scope invariant and its own opt-in; a filter that forwards or deletes is a standing rule
- Workspace sensitivity labels — feat — value: L, effort: M — the built-in Gmail connector applies them; the scope it needs is unchecked

## Parked (with reason)
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — a server-side check on where mail goes, noted in ADR 0006. Parked by the owner on 2026-12-10, with every tool on both connectors set to Always ask
