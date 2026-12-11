# ADR 0007 — Sending from a mailbox's other addresses

**Status:** accepted   **Date:** 2026-12-11

## Context

ADR 0006 says the From address is always the mailbox's own, and leaves Gmail's **Send mail
as** addresses out. Its amendment of 2026-12-11 has the server write no From header at all,
so that Gmail writes the sender.

An owner can have more than one address on one mailbox: a Workspace user with alias
addresses in the same domain, for example. Gmail lists each under **Send mail as**, with a
name, an optional reply-to address and a signature, once the owner has added and verified
it. One of them is the default.

Google's reference doesn't say what the API does with a From header, so it was tried on a
Workspace mailbox on 2026-12-11. The full record is in the plan,
`docs/plans/archive/send-as-addresses.md`, under "Facts found". What this decision rests on:

- **With no From, Gmail writes the default address**, not the primary, with that entry's
  name. So the server as released already sends from another address when the owner changes
  the default in Gmail.
- **Gmail keeps a From that names the primary or a verified entry.** Any other From is
  rewritten to the primary, on a draft and on a send alike, with no error. That includes an
  entry still awaiting verification, an unlisted address in the domain and an address
  outside it.
- **Given an address, Gmail adds nothing from the entry**: not its name, and not its
  reply-to. A name written in From is kept, whatever it says.
- **Gmail never chooses From by who a message was addressed to.** A reply made through the
  API goes from the default under either value of Gmail's **When replying to a message**
  setting. The API doesn't return that setting.
- **The envelope sender is always the primary.** It shows as `Return-Path` to anyone who
  reads the headers. Gmail adds no `Sender` header.
- **Mail from an entry is only delivered when the domain's SPF record covers Google.** The
  primary's mail carries a DKIM signature under a Google domain; mail from an entry carried
  none. Without SPF it bounced, and the bounce reached the mailbox seconds after the tool
  had answered that the mail was sent.
- Listing the entries needs only `gmail.readonly`. The primary's entry has no verification
  status, and its name is empty when the name comes from the Google account.
- Claude's built-in Gmail connector has no From argument.

Three parts of the released server assume the sender is the primary: the tool descriptions
say so, a draft is sent or updated only when its From is the primary, and only the primary
is left out of a reply's recipients. With another default, the server refuses to send or
update the drafts it has just made.

## Decision

A mailbox can draft and send from any address Gmail lists for it as usable. The server
checks the address; it does not rely on Gmail's rewriting.

- **The addresses a mailbox may send as** are the primary and every entry Gmail lists as
  `accepted`. The server reads the list from Gmail on each call that writes mail. It keeps
  no list of its own, and no sign-in flag covers this: the owner's verification of the
  address in Gmail is the opt-in. `--send` still decides whether the mailbox sends at all.
- **`from_address`**, on `create_draft`, `update_draft`, `send_message`, `reply` and
  `forward`, names one of those addresses. It is an address alone. Anything else is refused
  before a draft is made or mail sent: an address not on the list, one awaiting
  verification, or a value with a name in it.
- **Left out, the sender is the default address**, as Gmail has it, for new mail and
  forwards. This is what the released server already does.
- **A reply goes from the address the original was sent to.** When exactly one of the
  mailbox's addresses is among the original's To and Cc, the reply is from it. A reply to a
  message the mailbox sent is from the address that sent it. Otherwise it is from the
  default. `from_address` overrides this. The same holds for a reply drafted with
  `reply_to_message_id`.
- **The server writes the entry's name and reply-to, and nobody else's.** For the default
  address it writes no From, as now, so Gmail writes the address and the name its own apps
  use. For any other it writes the entry's name and address. For either, it adds the
  entry's reply-to address when there is one. A caller can't supply a name.
- **`include_signature` adds the signature of the address the mail is from.**
- **All of the mailbox's addresses are its own.** None is added as a recipient of a reply,
  and a draft from any of them can be sent and updated.
- **`list_accounts` reports the addresses**, with each one's name and which is the default,
  so a chat can tell the owner what it can send from.
- **Each answer still reports the sender Gmail stored.**

This amends ADR 0006, which says the From address is always the mailbox's own and that
send-as addresses are not offered. It needs no new scope and changes no invariant.

## Consequences

- A chat steered by hostile mail can now choose which of the owner's addresses mail comes
  from. It can't choose one the owner hasn't verified, and it can't choose the name.
- A reply's sender is worked out from the original and isn't in the arguments the owner
  approves. It is always an address the correspondent already wrote to, and the answer
  names it. The tool's description states the rule.
- Each call that writes mail makes one more request to Gmail, for the list.
- An address removed in Gmail between the list being read and the mail being stored would
  be rewritten to the primary. The answer's `from` would show it; nothing would stop it.
- The primary's address is visible in the headers of mail sent from another address. The
  docs say so: an alias doesn't hide who sent the mail.
- Mail from another address can bounce where the primary's doesn't, and the tool can't
  know. The docs name the SPF record as a prerequisite, and say that a failure arrives as a
  bounce in the mailbox.
- A mailbox whose default is the primary and whose calls give no `from_address` behaves as
  before, bar the extra request and replies to mail addressed to another of its addresses.
- The server follows Gmail's list whatever is on it. Gmail's help says **Send mail as** for
  addresses at other providers ends in January 2027; such an entry stops being listed, and
  nothing here needs to change.
- The owner's **When replying to a message** setting has no effect on mail made here. An
  owner who chose "Always reply from default address" gets replies from the address the
  original went to unless the call says otherwise.

## Alternatives considered

- Pass From through and let Gmail decide — rejected because Gmail rewrites silently. A call
  approved as coming from one address would go out from the primary.
- Leave the name and reply-to to Gmail — not possible. Gmail adds neither when it is given
  an address.
- Take a name from the caller — rejected because a chat could then send under any name.
  The 2026-12-11 amendment to ADR 0006 removed a name the server had worked out for itself,
  for the same reason.
- Replies always from the default unless `from_address` is given — rejected because a chat
  that forgets the argument answers from the wrong address, and shows the correspondent one
  they didn't write to. That is worse than a sender the owner didn't see before approving.
- Refuse a reply whose sender isn't the default until `from_address` is given, as `reply`
  does for a Reply-To — rejected because it puts a step before the common case, and the
  address is the owner's own.
- A sign-in flag for sending from other addresses — rejected because the owner already
  opts each address in, in Gmail, and can remove it there.
- Always write the primary when `from_address` is left out — rejected because it would
  override the default the owner set in Gmail, which the released server follows.
- Keep a list of allowed addresses in the server's settings — rejected for the reasons in
  ADR 0005: a stored setting can drift from what Gmail allows.
