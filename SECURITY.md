# Security

## Reporting a vulnerability

Report it privately through GitHub: on this repository's **Security** tab, choose **Report a
vulnerability**. Please don't open a public issue for it.

Say what you did, what happened, and which commit you were on. This is a one-person project,
so there is no promised response time.

## Supported versions

Only the latest release is supported: a fix goes to `main` and ships in the next release.
Until the first release is tagged, that means `main`.

## What the server treats as hostile

Mail is written by other people, so everything in a message is untrusted: its headers, text,
HTML, file names and attachments. The server is built so that reading or forwarding a message
can't make it do more than the tool call asked.

- **Headers.** A value that would add a header or a second sender is refused before a draft or
  a message is built.
- **Ids.** A message, thread, draft, label or filter id is checked before it goes into a
  request to Gmail, so it can't point the request somewhere else.
- **Time.** A pattern that runs over mail is written to take time in step with the mail's
  length, and a test times it on long input, so a crafted message can't stall the server.
- **Size.** A forward or a quoting reply refuses a message over 10 MB, a download refuses an
  attachment over 12 MB, and new attachments are refused over 20 files or 10 MB together. A
  quoting reply's files and the original it quotes share one 10 MB limit.

A bug in any of these is a vulnerability. So is a way to reach a tool the mailbox didn't opt
in to, to read a token, or to get past the bearer token of a deployed server.

## What it doesn't defend against

- **A model steered by mail.** Text in a message can tell the model reading it to send, forward
  or delete. The server can't tell such a call from one you asked for. The check is your
  approval of each call, and it holds only if the client is set to ask every time, which is
  not its default for every tool. Sending and changing mail are off unless a mailbox opts in.
  See "How it keeps mail and tokens safe" in the [README](README.md) and
  "Letting a mailbox send mail" in [docs/remote.md](docs/remote.md).
- **What a forward carries.** A forward passes on the original's HTML unchanged, links and
  remote pictures included, and its attachments. The recipient's mail program handles them as it
  would have handled the original. A reply quotes the original's HTML the same way, without
  the attachments. The quoted markup can close the quotation, so text from the original can
  appear outside it in the HTML version; the plain version marks every quoted line.
- **A filter that hides or lets in mail.** In a mailbox signed in with `--filters`, a
  steered chat can make a filter that skips the inbox or relabels future mail, or one with
  `never_spam` that lets a sender's phishing past Gmail's spam filter, and it goes on working
  after the chat. It can also delete a filter the owner made, a forwarding one included. A
  filter made here can't forward, trash or mark spam. The token for such a mailbox can do
  more than the tools: set an auto-reply, or make a filter that trashes, marks spam or
  forwards to an address already verified in Gmail. See "Filters" in
  [docs/tools.md](docs/tools.md).
- **What an attachment carries.** `send_message` and `reply` can attach any file already in
  the mailbox to mail going anywhere, or show a picture from it inside the text. Like a
  forward, the check is your approval of the call. It shows the ids of the message and the
  part, not the file's name, and the call can give the file another name: ask for the file
  to be named before approving.
- **Your signature.** The signature set in Gmail goes into the HTML version as it is. It is
  your own markup, so the server doesn't clean it.
- **Your own Google Cloud project.** A deployed server is as safe as the project it runs in:
  who can read its secrets, deploy to it or see its logs is yours to control.

The design decisions behind these are in [docs/design/](docs/design/).
