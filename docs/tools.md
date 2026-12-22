# The tools

What each tool does, which mailboxes get it, and the limits on what a call can carry. The
[README](../README.md) has the short version and how to set a mailbox up.

Every mailbox has ten tools that read and draft. A mailbox signed in with `--manage` gets
eighteen more that change mail, one signed in with `--send` gets three that send it, and one
signed in with `--filters` gets two that make and delete filters. The three flags are
separate choices, and a mailbox can have any of them, all or none.

## Tools every mailbox has

| Tool | What it does |
|---|---|
| `list_accounts` | Names the mailbox, its address, the addresses its mail can be from and the server's version. |
| `search_threads` | Searches with Gmail search syntax, such as `from:x newer_than:7d`, up to 50 threads a page. Each result gives the thread's latest message, with the names of its attachments; `messages_per_thread`, up to 5, adds the messages before it as `earlier`. |
| `get_thread` | Reads every message in a thread as plain text, and lists each one's attachments. With `format` set to `headers` it returns each message's headers, snippet and attachment names, with no body, to scan a long thread. |
| `get_message` | Reads one message as plain text. `format` set to `headers` returns its headers, snippet and attachment names, with no body, and `html` its HTML as it came, cut at 100,000 characters. |
| `list_labels` | Lists the mailbox's labels. |
| `list_filters` | Lists the mailbox's [filters](#filters): what each matches, and the labels it adds and removes. |
| `create_draft` | Creates a draft, or a reply in an existing thread with the message it answers quoted after the new text. It can carry files and your Gmail signature, and can be from [another of the mailbox's addresses](#sending-from-another-address). It isn't sent. |
| `list_drafts` | Lists drafts, newest first, up to 50 a page, each with the names of its attachments; a search query narrows them. |
| `get_draft` | Reads one draft. |
| `download_attachment` | Reads one attachment, up to 12 MB: text as text, a picture as a picture, any other file as itself. |

Each result that names a thread or a draft has a `view_url` that opens it in Gmail.

By default there is no tool that sends, deletes, archives or labels mail. The OAuth grant
holds two scopes: `gmail.readonly`, and `gmail.compose` for drafts. Google offers no scope
that allows drafts without also allowing sending, so what stops such a mailbox sending is
that the server gives it no tool that sends. `tests/test_server.py` checks the tool list is
exactly these ten and that they only read or create a draft, and `tests/test_oauth.py` that
the scopes are these two.

## Tools that change mail

A mailbox you sign in with `--manage` gets eighteen more tools. Its grant then also holds
`gmail.modify`, the narrowest scope Google accepts for labels and Trash.

| Tools | What they do |
|---|---|
| `label_thread`, `label_message` | Add labels, by the ids `list_labels` gives. `STARRED` stars and `UNREAD` marks unread. |
| `unlabel_thread`, `unlabel_message` | Remove labels. Removing `INBOX` archives and removing `UNREAD` marks read. |
| `update_message_labels` | Add some labels to a message and remove others in one call. |
| `trash_thread`, `trash_message` | Move to Trash, where Gmail keeps mail for 30 days. |
| `untrash_thread`, `untrash_message` | Take out of Trash. |
| `mark_thread_spam`, `mark_message_spam` | Move to Spam, out of the inbox. |
| `unmark_thread_spam`, `unmark_message_spam` | Move from Spam back to the inbox. |
| `create_label`, `update_label`, `delete_label` | Create, rename or delete a label of your own. Deleting is permanent and takes the label off every message. |
| `update_draft` | Replaces a draft's recipients, subject and body, keeping the address it is from. It isn't sent. A draft with an attachment, a Reply-To you set yourself or a From address that isn't the mailbox's is refused. |
| `delete_draft` | Deletes a draft. Permanent: it doesn't go to Trash. |

None of these tools sends mail, and none deletes a received or sent message for good: only a
draft or a label. `gmail.modify` doesn't allow deleting mail without Trash. The server reads
the grant's scopes from Google each time it starts and offers these tools only when the grant
holds `gmail.modify` and nothing unexpected, so there is no setting that turns them on
without the sign-in. `list_accounts` reports `can_change_mail`.

Opting a mailbox in has a cost. Mail is text other people wrote, and a message can try to
steer Claude into archiving or trashing other mail, deleting a label, or rewriting a draft you
wrote before you send it. Set these tools to **Always ask**, and leave a mailbox out if you
use it from chats that skip approval. To opt in or out, see
[Letting a mailbox change mail](remote.md#letting-a-mailbox-change-mail). The reasoning
is in [ADR 0005](design/0005-mail-changing-tools-opt-in-per-mailbox.md).

## Tools that send mail

A mailbox you sign in with `--send` gets three more tools.

| Tool | What it does |
|---|---|
| `send_message` | Sends a new message, or a draft that already exists. It can go in an existing thread as a reply, with the message it answers quoted, and can carry files. A draft whose From address isn't one of the mailbox's is refused. |
| `reply` | Replies to a message in its thread: to the address it is from, or to everyone with `reply_all`. The original is quoted after the new text, with its formatting and the pictures shown inside its text, unless the call sets `quote_original` to false. A message with a Reply-To address is refused until the call names who the reply goes to. |
| `forward` | Sends a message on with its text, formatting and attachments, after an optional note. The original's HTML goes as it came. A message over 10 MB is refused, and so is one with a file the server can't read out of it. |

Each sends at once. A message, like a draft, carries a plain-text and an HTML version. With
no `html_body` in the call, the HTML version shows the same text, line breaks and spacing,
with a tab as four spaces: Gmail opens a draft that has only plain text in its plain-text
mode, and mail sent from that mode goes out with a line break every 70 characters or so
(seen 2026-12-11). When you edit a draft in Gmail and send it from there, Gmail writes the
plain-text version again from the HTML and wraps it; the HTML version, which mail programs
show, is not wrapped. The mail is from the
mailbox's own address, or from another address you have verified for it in Gmail: see
[Sending from another address](#sending-from-another-address). None can send from an address
Gmail doesn't list for the mailbox.

The sign-in asks Google for one more scope, `gmail.send`. It gives the grant no new power,
since `gmail.compose` can already send: the server reads it as the sign that you chose
sending, and offers these tools only when it is there. `list_accounts` reports `can_send`.

Sending is the one thing here that can't be undone. A message can try to steer Claude into
mailing your mail to someone else, or sending in your name, and `forward` hands over a
message and its attachments in one call. A reply carries the text of the message it answers
to everyone it goes to. The server doesn't check who mail goes to: your
approval of each call is the only guard. Set these tools to **Always ask** and read each
call before approving it. Two calls don't show who the mail goes to: `reply` with
`reply_all`, which copies everyone the message went to, and `send_message` with a draft's
id. Ask Claude to list the recipients, or read the draft, first. Leave a mailbox out if you
use it from chats that skip approval. To opt in or out, see
[Letting a mailbox send mail](remote.md#letting-a-mailbox-send-mail). The reasoning is
in [ADR 0006](design/0006-sending-mail-opt-in-per-mailbox.md).

## Filters

A Gmail filter acts on mail as it arrives: it can label it, skip the inbox, mark it read and
so on. Every mailbox has `list_filters`, which shows the filters already set and needs no
more than the read scope. A mailbox you sign in with `--filters` gets two more tools:

| Tool | What it does |
|---|---|
| `create_filter` | Makes a filter. Criteria, at least one: `sender`, `to`, `subject`, `query` and `negated_query` in Gmail search syntax, `has_attachment`, and `larger_than` or `smaller_than` in bytes; `exclude_chats` narrows them. Actions, at least one: `add_label_id` (one of your own labels), `star`, `mark_important` or `never_important`, `skip_inbox`, `mark_read` and `never_spam`. |
| `delete_filter` | Deletes a filter by the `filter_id` that `list_filters` gives. Permanent. Mail it already acted on stays as it is. |

A filter made here can't forward mail, send it to Trash or mark it as spam. `create_filter`
has no argument for any of them, and a label other than one of your own is refused before
Gmail is asked. Set those filters in Gmail yourself. Gmail has no way to change a filter:
delete it and make another.

The sign-in asks Google for one more scope, `gmail.settings.basic`, which Google lists as
restricted. Beyond filters it also reaches the auto-reply, IMAP and POP access, the language
and the mailbox's own name and signature. No tool here uses those, but the token can. A
stolen token could set an auto-reply, or make a filter that trashes mail, marks it as spam,
or forwards it to an address you have already verified for forwarding in Gmail. It can't
add a forwarding address. `list_accounts` reports `can_manage_filters`.

A filter goes on working after the chat that made it, on mail no one has approved anything
for. A message can try to steer Claude into a filter that skips the inbox for a bank's
alerts, say, and you would see nothing go missing. `never_spam` is the other way round: a
filter for a sender with it set lets their mail past Gmail's spam filter, phishing
included. `delete_filter` can remove a filter you made in Gmail, one that forwards or trashes
included, which `create_filter` can't make again; its answer gives the whole filter, so you
can set it up again in Gmail. Set these two tools to **Always ask**,
read the criteria before approving, and look at `list_filters` now and then. To opt in or
out, see [Letting a mailbox manage filters](remote.md#letting-a-mailbox-manage-filters).
The reasoning is in [ADR 0009](design/0009-mail-filters-opt-in-per-mailbox.md).

## Attachments

`create_draft`, `send_message` and `reply` take `attachments`: up to 20 files and 10 MB
together. A file is given in the call as base64, or named by the `message_id` and `part_id`
of an attachment already in the mailbox, which the server fetches itself. `update_draft`
refuses a draft that has files or pictures inside its text. In a reply that quotes the
original, the files share the 10 MB with the quoted text and the pictures it shows;
`quote_original` false leaves the whole 10 MB to the files. A file's name can't be over 255
characters, or hold an encoded word such as `=?utf-8?b?...?=`, which a mail program may
show as some other name. A reply that quotes lists the pictures it carried as
`inline_pictures` in its result, as a forward does.

A picture can show inside the text instead of as a file. Set `inline` to true on its
attachment, give it an image type in `mime_type` (a file from the mailbox has one already),
and point at it from `html_body` as `cid:attN`, N being its place in `attachments` counting
from 0. Claude's built-in Gmail connector uses the same form. For a chart attached after a
PDF:

```json
{
  "html_body": "<p>This week's figures:</p><img src=\"cid:att1\">",
  "attachments": [
    {"message_id": "m5", "part_id": "1"},
    {"message_id": "m6", "part_id": "2", "inline": true}
  ]
}
```

A picture the reader wouldn't see is refused before anything is written: one with no
`html_body`, one without an image type, and one `html_body` doesn't point at. It counts
towards the 20 files and 10 MB, and the result lists it under `inline_pictures` rather than
`attachments`. In a quoting reply, a picture whose `attN` is already the name of one in the
original is refused; reply with `quote_original` false instead.

In claude.ai, naming a file in the mailbox is the form that works. A file uploaded to the
chat can't be handed to the server: the model would have to write its base64 out in the
call, and a 34 KB picture already overran what it can write (tested 2026-12-10). Base64
suits only content of a few kilobytes that the model writes itself.

In the Code tab of the Claude desktop app, the app tells Claude that its built-in Gmail
connector takes a local file by reference, `sha256:<hash>:<path>`, and that the app fills in
the file's bytes. It didn't offer this for this server: given such a reference, it refused
the call before sending it (tested 2026-12-12). There too, a large file has to be one
already in the mailbox.

## Signatures

Every tool that writes mail takes `include_signature`, which adds a Gmail signature after
the new text: the one chosen under "For new emails use" in Gmail's settings for the
address the mail is from. A signature that is saved there but not chosen isn't added. It is
off unless the call sets it.

## The sender's name

A draft, and any mail a mailbox sends, shows the same sender as mail you write in Gmail: the
address, with the name Gmail holds for it under **Send mail as** in its settings. Nothing
else that sends as the mailbox, such as a device's notifications, has any say in it, and a
call can't supply a name.

One case differs. When another address is the default, mail from the mailbox's own address
carries only the name set for it under **Send mail as**. If none is set there, Gmail's own
apps show the Google account's name, which the server can't read, so the mail goes out with
the address alone. Set a name on that entry to avoid it.

For the mailbox's default address the server builds the message with no From header, and
Gmail adds one when it stores the draft or sends the message (seen 2026-12-11 on a Google
Workspace mailbox). For any other address the server writes the header itself, with the name
from Gmail's settings.

Each answer's `from` is read back from the draft or message Gmail stored, in one short try.
If that read fails, the draft is still made, or the mail still sent. The answer then gives
the address the server meant, with `from_unconfirmed` set to true: Gmail writes the primary
address on mail from an address it no longer accepts, so check the draft or the sent message
in Gmail when it matters which address was used.

## Sending from another address

A mailbox can draft and send from any address Gmail lists for it under **Send mail as**, once
you have verified it there. On Google Workspace this is how one person sends as
`accounts@example.com` as well as their own address. There is no flag for it at sign-in:
verifying the address in Gmail is what allows it.

To add an address, open Gmail's settings, then **See all settings** > **Accounts** (or
**Accounts and Import**) > **Send mail as** > **Add another email address**. Gmail mails a
confirmation to the address, including one in your own domain, and the address can't be used
until you confirm it (seen 2026-12-11).

`list_accounts` lists the addresses as `send_from`, each with its name and whether it is the
default. The tools that write mail (`create_draft`, `update_draft`, `send_message`, `reply`
and `forward`) take `from_address`:

| The call | The mail is from |
|---|---|
| Gives `from_address` | That address. One Gmail doesn't list, or lists as unverified, is refused and nothing is written. |
| New mail or a forward, without it | The default address in Gmail's settings. |
| A reply, without it | The address the message was sent to, when exactly one of the mailbox's addresses is in its To and Cc. For a message the mailbox sent, the address that sent it. Otherwise the default. |
| `update_draft`, without it | The address the draft was already from. |

`from_address` is an address alone. The server adds the name and the reply-to address that
Gmail's settings hold for it, and `include_signature` adds that address's signature.

The server chooses a reply's address itself, since Gmail's "Reply from the same address the
message was sent to" setting has no effect on mail made through its API (seen 2026-12-11).
The address isn't among the arguments you approve unless the call gives `from_address`; the
answer's `from` says which it was. To choose it yourself, ask Claude to name the address.

All of a mailbox's addresses count as its own. A reply to all copies none of them, and a
draft from any of them can be sent or updated.

Things to know before relying on it:

- **The mailbox's own address shows in the headers.** Mail from another address carries the
  mailbox's own address as its `Return-Path`, which a recipient can see by reading the
  headers (seen 2026-12-11). It doesn't hide who sent the mail.
- **The domain needs an SPF record that includes Google.** Without one, mail from another
  address was refused by its recipient with `550 5.7.26`, while mail from the mailbox's own
  address was delivered (seen 2026-12-11). Gmail didn't add a DKIM signature to mail from
  another address, so SPF is what the recipient checks.
- **An address at another mail provider may bounce.** Gmail lists an address at another
  mail provider as usable once you verify it, and so does `list_accounts`. Mail the server
  sent from one was refused by its recipient with `550 5.7.26`, as unauthenticated mail from
  that provider's domain (seen 2026-12-11). That refusal points to the mail leaving through
  Google's servers, which the provider's DMARC policy doesn't accept. The server doesn't
  read whether Gmail is set to send such an address through the provider's SMTP server, and
  it isn't known whether Gmail's API uses that setting. Gmail's help says **Send mail as**
  for addresses at other providers ends in January 2027.
- **A refusal arrives later, as a bounce.** The tool answers that the mail was sent, and the
  bounce notice lands in the mailbox's inbox a few seconds afterwards.
- **Gmail doesn't refuse an address it won't use.** Given one, it sends the mail from the
  mailbox's own address without saying so. The server checks the address against Gmail's
  list before every write for that reason.

The reasoning is in [ADR 0007](design/0007-sending-from-other-addresses.md).

## Trying a request again

When Gmail refuses a request as one too many (HTTP 429), the server waits and tries again,
up to twice. It does the same for a read that meets a server error at Google. A request that
changes mail is not repeated after a server error, since it may have gone through, and a
request that sends mail is never repeated.

A call can still fail with Google's "Quota exceeded" message (seen 2026-12-22): wait a minute,
then ask again. Gmail limits what a mailbox can read each minute, and by
[Google's published costs](https://developers.google.com/workspace/gmail/api/reference/quota)
one search returning 50 threads uses about all of it. That page gives HTTP 403 as the status
for a user over the limit, which the server doesn't try again.
