---
name: write-checks-hotspots
description: Weak spots in the checks writing tools make before they fetch or send (mime.holds_encoded_word, check_envelope, gmail._within_limit, update_labels), from the 2026-12-10 light review of feat/low-effort-items
metadata:
  type: project
---

Reviewed 2026-12-10, branch feat/low-effort-items at f50d922 (plan
docs/plans/low-effort-items.md), a light review. Re-check each against the current code
before citing it. Attachments and names: [[later-items-hotspots]]. Sending: [[send-hotspots]].

The fact behind the encoded-word finding (probed, Python 3.15): `EmailMessage.add_attachment(
filename=...)` itself decodes an RFC 2047 encoded word in the name, so `mime.build_raw_message`
writes the decoded name while the tool result lists the name as given. The stdlib's pattern
(`email.header.ecre`, `email._header_value_parser.rfc2047_matcher`) is
`=\?[^?]*\?[qQbB]\?.*?\?=`: an empty charset and spaces in the text both decode.

Open at f50d922:
- `mime.ENCODED_WORD` is narrower than the stdlib's pattern. `=?utf-8?q?inv =E2=80=AEfdp.exe?=`
  and `=??q?x.exe?=` pass `holds_encoded_word` and `usable_file_name`, and go out as
  `inv <U+202E>fdp.exe` and `x.exe`. So the direction-mark check can be passed too.
- Forwarded names and inline picture names don't go through `holds_encoded_word`; a
  double-encoded name in an original is decoded once more when the forward is built.
- Surviving mutants: `check_envelope` removed from `forward`; removed from `update_draft`
  (no test of the order there; `build_raw_message` refuses the same input later); the text
  and HTML terms dropped from `_within_limit` (the test only sizes a picture and a file).
- `update_labels` compares the two lists exactly, so `inbox` added and `INBOX` removed isn't
  caught as "both"; Gmail decides.
- `_decode_part` now decodes as UTF-8 when the charset name fails `mime.CHARSET`. Python does
  know such names: `codecs.lookup("iso 8859-1")` and `"utf 8"` resolve. Rare in mail.

Held up: `quote_original is not False` (mutant to `bool()` killed); the label tool is added
only in `_add_manage_tools`; `ENCODED_WORD.search` is linear, since `?` ends each scan.

**Why:** these checks exist so the result a tool shows matches what was sent, and so nothing
is fetched for a message that can't go.
**How to apply:** for any name check, build the message and read the name back rather than
reasoning from the pattern. A mutant over a scratch copy takes about 6 s (repo `.venv`
python, `PYTHONPATH=<copy>/src`, `-p no:cacheprovider`).
