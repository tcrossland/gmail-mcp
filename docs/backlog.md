# Backlog

Ordered top to bottom. The top item is what gets picked up next.
Tag each item — type: feat/fix/debt/chore, value: H/M/L, effort: H/M/L — and a
one-line "why now". Optional ID (BL-NN) only if you want plans or commits to
reference items. Next may group its items under a heading for the release they are
meant for ("### <version>"), earliest first, with the rest under "### Unscheduled";
the release ritual lists any item still under a version's heading when that version
is cut. Later is never grouped by release. When an item ships, move its user-facing
outcome to CHANGELOG.md (Unreleased), then delete the line here. Now names the
active plan's file, and reads "(none — no active plan)" when no plan is live.

## Now (this plan)
- (none — no active plan)

## Next

### Unscheduled
- [ ] Sign in straight to Secret Manager for a mailbox used only from claude.ai — feat — value: M, effort: M — why now: Cloud Run is the main use, yet `login` stores the token in the macOS Keychain and `remote deploy` copies it out, so a remote-only mailbox needs a Mac and keeps a second copy of its token. Changes where tokens live, so it starts with an ADR. Do it before any scope change, so mailboxes sign in again once
- [ ] Label, Trash and Spam tools, with draft update and delete, opt-in per mailbox — feat — value: H, effort: M — why now: the built-in connector offers them for one mailbox only. Changes the invariants on tools and scopes in `CLAUDE.md`, so it starts with an ADR; labels, Trash and Spam need `gmail.modify`, and every mailbox signs in again

## Later / maybe
- Send, reply and forward tools, opt-in per mailbox — feat — value: H, effort: H — a send tool would be reachable mostly from claude.ai, where auto mode, Research mode and scheduled tasks skip approval, so a message could steer a chat into mailing its contents out; forward also needs attachments, which the draft builder doesn't handle. Needs its own ADR after the label and Trash tools

## Parked (with reason)
- (none)
