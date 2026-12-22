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

- Archive the repository — chore — value: M, effort: L — why now: development has stopped, as the README says. The move to Claude's built-in Gmail connector ([ADR 0010](design/0010-googles-mcp-requirement-covers-this-server.md)) was finished on 2026-12-22. Wait until the connector has run a few weeks past 2027-02-01 without trouble, since an archived repository is read-only. Deploying the server again is the fallback only until 2027-02-01. First: (1) delete the "An address at another mail provider may bounce" bullet in `docs/tools.md` once Gmail no longer lists such addresses under **Send mail as**, which its help says it stops doing in January 2027; (2) change the description on GitHub, which still promotes the server; (3) change the README's notice to say the repository is archived, and `SECURITY.md` to say nothing is supported. Then archive it in GitHub's settings; don't delete it, since the ADRs are of use to anyone facing the same rule

## Later / maybe
- (none)

## Parked (with reason)
- (none)
