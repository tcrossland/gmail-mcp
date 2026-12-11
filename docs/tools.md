# The tools

What each tool does, which mailboxes get it, and the limits on what a call can carry. The
[README](../README.md) has the short version and how to set a mailbox up.

Every mailbox has nine tools that read and draft. A mailbox signed in with `--manage` gets
eighteen more that change mail, and one signed in with `--send` gets three that send it.
`--send` and `--manage` are separate choices, and a mailbox can have either, both or neither.

## Tools every mailbox has

| Tool | What it does |
|---|---|
| `list_accounts` | Names the mailbox, its address and the server's version. |
| `search_threads` | Searches with Gmail search syntax, such as `from:x newer_than:7d`, up to 50 threads a page. |
| `get_thread` | Reads every message in a thread as plain text, and lists each one's attachments. With `format` set to `headers` it returns each message's headers and snippet only, to scan a long thread. |
| `get_message` | Reads one message as plain text. `format` set to `headers` returns its headers and snippet only, and `html` its HTML as it came, cut at 100,000 characters. |
| `list_labels` | Lists the mailbox's labels. |
| `create_draft` | Creates a draft, or a reply in an existing thread with the message it answers quoted after the new text. It can carry files and your Gmail signature. It isn't sent. |
| `list_drafts` | Lists drafts, newest first, up to 50 a page; a search query narrows them. |
| `get_draft` | Reads one draft. |
| `download_attachment` | Reads one attachment, up to 12 MB: text as text, a picture as a picture, any other file as itself. |

Each result that names a thread or a draft has a `view_url` that opens it in Gmail.

By default there is no tool that sends, deletes, archives or labels mail. The OAuth grant
holds two scopes: `gmail.readonly`, and `gmail.compose` for drafts. Google offers no scope
that allows drafts without also allowing sending, so what stops such a mailbox sending is
that the server gives it no tool that sends. `tests/test_server.py` checks the tool list is
exactly these nine and that they only read or create a draft, and `tests/test_oauth.py` that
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
| `update_draft` | Replaces a draft's recipients, subject and body. It isn't sent. A draft with an attachment, a Reply-To or another From address is refused. |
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
| `send_message` | Sends a new message, or a draft that already exists. It can go in an existing thread as a reply, with the message it answers quoted, and can carry files. A draft with another From address is refused. |
| `reply` | Replies to a message in its thread: to the address it is from, or to everyone with `reply_all`. The original is quoted after the new text, with its formatting and the pictures shown inside its text, unless the call sets `quote_original` to false. A message with a Reply-To address is refused until the call names who the reply goes to. |
| `forward` | Sends a message on with its text, formatting and attachments, after an optional note. The original's HTML goes as it came. A message over 10 MB is refused, and so is one with a file the server can't read out of it. |

Each sends at once, from the mailbox's own address, as plain text with an optional HTML
version. None can send from another address.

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

## Attachments

`create_draft`, `send_message` and `reply` take `attachments`: up to 20 files and 10 MB
together. A file is given in the call as base64, or named by the `message_id` and `part_id`
of an attachment already in the mailbox, which the server fetches itself. `update_draft`
refuses a draft that has files. In a reply that quotes the original, the files share the
10 MB with the quoted text and the pictures it shows; `quote_original` false leaves the
whole 10 MB to the files. A file's name can't be over 255 characters, or hold an encoded
word such as `=?utf-8?b?...?=`, which a mail program may show as some other name. A reply
that quotes lists the pictures it carried as `inline_pictures` in its result, as a forward
does.

In claude.ai, naming a file in the mailbox is the form that works. A file uploaded to the
chat can't be handed to the server: the model would have to write its base64 out in the
call, and a 34 KB picture already overran what it can write (tested 2026-12-10). Base64
suits only content of a few kilobytes that the model writes itself.

## Signatures

Every tool that writes mail takes `include_signature`, which adds a Gmail signature after
the new text: the one chosen under "For new emails use" in Gmail's settings for the
mailbox's address. A signature that is saved there but not chosen isn't added. It is off
unless the call sets it.

## The sender's name

A draft, and any mail a mailbox sends, shows the same sender as mail you write in Gmail: the
mailbox's address, with your name beside it when the Google account has one. Gmail writes
that itself. The server builds each message with no From header, and Gmail adds one when it
stores the draft or sends the message (seen 2026-12-11 on a Google Workspace mailbox).

So the name is the one Gmail shows under **Send mail as** in its settings. Nothing else that
sends as the mailbox, such as a device's notifications, has any say in it. Not tried: a
mailbox whose default **Send mail as** address is another one, where Gmail might write that
address instead.

Each answer's `from` is read back from the draft or message Gmail stored, in one short try.
If that read fails, the answer gives the address alone; the draft is still made, or the mail
still sent.

## Trying a request again

When Gmail refuses a request as one too many (HTTP 429), the server waits and tries again,
up to twice. It does the same for a read that meets a server error at Google. A request that
changes mail is not repeated after a server error, since it may have gone through, and a
request that sends mail is never repeated.
