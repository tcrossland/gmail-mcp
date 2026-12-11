"""Sending and drafting from a mailbox's other addresses: the ones its owner has added under
"Send mail as" in Gmail and verified. See ADR 0007."""

import base64
import email
import email.message
import email.policy

import httpx2
import pytest
from conftest import API_PATH, FAILED_FROM_READS
from mcp.server.mcpserver.exceptions import ToolError
from test_send import ROUTES as SEND_ROUTES
from test_send import call, sent_message

from gmail_mcp import gmail, server
from gmail_mcp.gmail import Sender

SETTINGS = ("GET", f"{API_PATH}/settings/sendAs")
# The primary's entry has no verification status, as Gmail returns it.
PRIMARY = {
    "sendAsEmail": "me@example.com",
    "displayName": "",
    "isPrimary": True,
    "isDefault": True,
    "signature": "<div>Me, at home</div>",
}
ALIAS = {
    "sendAsEmail": "Tax@Example.com",
    "displayName": "Tax Desk",
    "replyToAddress": "replies@example.com",
    "signature": "<div>The tax desk</div>",
    "verificationStatus": "accepted",
    "treatAsAlias": True,
}
PENDING = {"sendAsEmail": "soon@example.com", "verificationStatus": "pending"}
DRAFT = {"id": "d1", "message": {"id": "m8", "threadId": "t1"}}
OLD_DRAFT = {
    **DRAFT,
    "message": {
        **DRAFT["message"],
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "From", "value": "me@example.com"}],
        },
    },
}
ROUTES = {
    **SEND_ROUTES,
    ("POST", f"{API_PATH}/drafts"): DRAFT,
    ("GET", f"{API_PATH}/drafts/d1"): OLD_DRAFT,
    ("PUT", f"{API_PATH}/drafts/d1"): DRAFT,
}
# Each tool that writes mail, with arguments that would work.
WRITES = {
    "create_draft": {"to": "a@example.org", "subject": "Hi", "body": "Hello"},
    "update_draft": {"draft_id": "d1", "to": "a@example.org", "subject": "Hi", "body": "Hello"},
    "send_message": {"to": "a@example.org", "subject": "Hi", "body": "Hello"},
    "reply": {"message_id": "m1", "body": "Yes"},
    "forward": {"message_id": "m1", "to": "a@example.org"},
}


def listing(*entries):
    return {SETTINGS: {"sendAs": list(entries)}}


def mailbox(make_session, *entries):
    session, fake = make_session({**ROUTES, **listing(*entries)})
    return server.build_server(session, manage=True, send=True), fake


def written(fake):
    """The message in the last request, whether it made a draft or sent."""
    body = fake.json_body(len(fake.requests) - 1)
    raw = body.get("raw") or body["message"]["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


def changes(fake):
    return [p for p in fake.paths() if not p.startswith("GET") and p != "POST /token"]


# Which entry mail is from.

ENTRIES = (
    Sender("me@example.com", primary=True, default=True),
    Sender("tax@example.com", name="Tax Desk"),
    Sender("soon@example.com", usable=False),
)


def test_with_no_address_named_the_mail_is_from_the_default():
    assert gmail.sender_for(ENTRIES, None).address == "me@example.com"


@pytest.mark.parametrize("given", ["tax@example.com", "TAX@example.com", " tax@example.com "])
def test_a_verified_address_is_found_whatever_its_case(given):
    assert gmail.sender_for(ENTRIES, given).name == "Tax Desk"


def test_an_address_gmail_does_not_list_is_refused_and_the_usable_ones_named():
    with pytest.raises(gmail.GmailError) as refused:
        gmail.sender_for(ENTRIES, "boss@example.com")

    assert "boss@example.com isn't one of this mailbox's addresses" in str(refused.value)
    assert "me@example.com, tax@example.com." in str(refused.value)
    assert "soon@example.com" not in str(refused.value)


def test_an_address_awaiting_verification_is_refused():
    with pytest.raises(gmail.GmailError, match="soon@example.com is awaiting verification"):
        gmail.sender_for(ENTRIES, "soon@example.com")


@pytest.mark.parametrize(
    "given",
    [
        "Boss <tax@example.com>",
        "<tax@example.com>",
        '"Boss" tax@example.com',
        "tax@example.com, me@example.com",
        "tax@example.com (Boss)",
        "tax",
        "",
        "tax@example.com\nBcc: x@example.org",
        "tax@example.com\u202e",  # a direction mark
        "tax\u200b@example.com",  # a zero-width space
        "tax@example.com\x00",
    ],
)
def test_anything_more_than_an_address_is_refused(given):
    with pytest.raises(gmail.GmailError, match="an address alone"):
        gmail.sender_for(ENTRIES, given)


def test_the_primary_is_usable_though_gmail_gives_it_no_verification_status(make_session):
    session, _ = make_session(listing(PRIMARY, ALIAS, PENDING))

    usable = {entry.address: entry.usable for entry in gmail.senders(session)}

    assert usable == {"me@example.com": True, "Tax@Example.com": True, "soon@example.com": False}


def test_a_listing_without_the_primary_still_has_it_as_the_default(make_session):
    session, _ = make_session(listing(ALIAS))

    primary, alias = gmail.senders(session)

    assert (primary.address, primary.primary, primary.default) == ("me@example.com", True, True)
    assert not alias.default


def test_a_default_gmail_would_not_send_from_gives_way_to_the_primary(make_session):
    session, _ = make_session(listing({**PRIMARY, "isDefault": False}, {**PENDING, "isDefault": 1}))

    assert [entry.address for entry in gmail.senders(session) if entry.default] == [
        "me@example.com"
    ]


# What is written on the message.


@pytest.mark.parametrize("tool", sorted(WRITES))
def test_mail_from_another_address_carries_its_name_and_reply_to(make_session, tool):
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS, PENDING)
    fake.written_from = "Tax Desk <Tax@Example.com>"

    result = call(mcp_server, tool, WRITES[tool] | {"from_address": "tax@example.com"})

    message = written(fake)
    assert message["From"] == "Tax Desk <Tax@Example.com>"
    assert message["Reply-To"] == "replies@example.com"
    assert result["from"] == "Tax Desk <Tax@Example.com>"


@pytest.mark.parametrize("tool", sorted(WRITES))
@pytest.mark.parametrize("named", [{}, {"from_address": "me@example.com"}])
def test_mail_from_the_default_address_has_no_from_header(make_session, tool, named):
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS)

    call(mcp_server, tool, WRITES[tool] | named)

    message = written(fake)
    assert message["From"] is None
    assert message["Reply-To"] is None


def test_a_default_that_is_not_the_primary_gets_its_reply_to_and_no_from(make_session):
    mcp_server, fake = mailbox(
        make_session, {**PRIMARY, "isDefault": False}, {**ALIAS, "isDefault": True}
    )

    call(mcp_server, "send_message", WRITES["send_message"])

    message = written(fake)
    assert message["From"] is None  # Gmail writes the default itself
    assert message["Reply-To"] == "replies@example.com"


def test_the_primary_named_when_it_is_not_the_default_is_written(make_session):
    mcp_server, fake = mailbox(
        make_session,
        {**PRIMARY, "isDefault": False, "displayName": "Ada Example"},
        {**ALIAS, "isDefault": True},
    )

    call(mcp_server, "send_message", WRITES["send_message"] | {"from_address": "me@example.com"})

    assert written(fake)["From"] == "Ada Example <me@example.com>"


def test_the_primary_with_no_name_in_gmails_settings_goes_out_as_its_address(make_session):
    # The Google account's name, which Gmail's own apps would show, can't be read.
    mcp_server, fake = mailbox(
        make_session, {**PRIMARY, "isDefault": False}, {**ALIAS, "isDefault": True}
    )

    call(mcp_server, "send_message", WRITES["send_message"] | {"from_address": "me@example.com"})

    assert written(fake)["From"] == "me@example.com"


def test_a_name_with_a_comma_or_an_accent_is_written_so_it_reads_back(make_session):
    mcp_server, fake = mailbox(
        make_session, PRIMARY, {**ALIAS, "displayName": "Desk, Tax (Zoë) <x@example.org>"}
    )

    call(mcp_server, "send_message", WRITES["send_message"] | {"from_address": "tax@example.com"})

    (sender,) = written(fake)["From"].addresses
    assert sender.display_name == "Desk, Tax (Zoë) <x@example.org>"
    assert sender.addr_spec == "Tax@Example.com"


def test_an_entry_with_no_name_is_written_as_its_address(make_session):
    mcp_server, fake = mailbox(make_session, PRIMARY, {**ALIAS, "displayName": ""})

    call(mcp_server, "send_message", WRITES["send_message"] | {"from_address": "tax@example.com"})

    assert written(fake)["From"] == "Tax@Example.com"


# Refusals happen before anything is written.


@pytest.mark.parametrize("tool", sorted(WRITES))
@pytest.mark.parametrize(
    ("given", "says"),
    [
        ("boss@example.com", "isn't one of this mailbox's addresses"),
        ("soon@example.com", "awaiting verification"),
        ("Boss <tax@example.com>", "an address alone"),
    ],
)
def test_an_address_the_mailbox_cannot_send_from_writes_nothing(make_session, tool, given, says):
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS, PENDING)

    with pytest.raises(ToolError, match=says):
        call(mcp_server, tool, WRITES[tool] | {"from_address": given})

    assert changes(fake) == []


@pytest.mark.parametrize("tool", ["create_draft", "send_message", "reply", "forward"])
def test_an_address_that_is_more_than_an_address_fetches_nothing(make_session, tool):
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS)

    with pytest.raises(ToolError, match="an address alone"):
        call(mcp_server, tool, WRITES[tool] | {"from_address": "Boss <tax@example.com>"})

    assert [p for p in fake.paths() if p != "POST /token"] == []


@pytest.mark.parametrize("tool", sorted(WRITES))
def test_when_the_addresses_cannot_be_read_nothing_is_written(make_session, tool):
    refusal = httpx2.Response(403, json={"error": {"message": "no"}})
    session, fake = make_session({**ROUTES, SETTINGS: refusal})

    with pytest.raises(ToolError):
        call(server.build_server(session, manage=True, send=True), tool, WRITES[tool])

    assert changes(fake) == []


def test_a_draft_being_sent_takes_no_from_address(make_session):
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS)

    with pytest.raises(ToolError):
        call(mcp_server, "send_message", {"draft_id": "d1", "from_address": "tax@example.com"})

    assert changes(fake) == []


# The signature is the sending address's own.


@pytest.mark.parametrize(
    ("named", "signed"),
    [({}, "Me, at home"), ({"from_address": "tax@example.com"}, "The tax desk")],
)
def test_the_signature_is_the_one_of_the_address_the_mail_is_from(make_session, named, signed):
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS)

    result = call(
        mcp_server, "send_message", WRITES["send_message"] | named | {"include_signature": True}
    )

    text = written(fake).get_body(("plain",)).get_content()
    assert text.replace("\r\n", "\n") == f"Hello\n\n-- \n{signed}\n"
    assert result["signature_included"] is True


def test_an_address_with_no_signature_does_not_borrow_another(make_session):
    mcp_server, fake = mailbox(make_session, PRIMARY, {**ALIAS, "signature": ""})

    result = call(
        mcp_server,
        "send_message",
        WRITES["send_message"] | {"from_address": "tax@example.com", "include_signature": True},
    )

    assert written(fake).get_body(("plain",)).get_content().strip() == "Hello"
    assert result["signature_included"] is False


# What the answer says.


@pytest.mark.parametrize("failure", FAILED_FROM_READS)
def test_when_the_sender_cannot_be_read_back_the_answer_names_the_address_meant(
    make_session, failure
):
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS)
    fake.written_from = failure

    result = call(
        mcp_server, "send_message", WRITES["send_message"] | {"from_address": "tax@example.com"}
    )

    assert result["from"] == "Tax@Example.com"


# A mailbox with one address.


@pytest.mark.parametrize("tool", sorted(WRITES))
def test_a_mailbox_with_one_address_reads_the_list_once_and_writes_no_from(make_session, tool):
    session, fake = make_session(ROUTES)

    call(server.build_server(session, manage=True, send=True), tool, WRITES[tool])

    assert len(fake.listed) == 1
    assert written(fake)["From"] is None
    assert len(changes(fake)) == 1


def test_reading_tools_do_not_read_the_list(make_session):
    session, fake = make_session(ROUTES)

    call(server.build_server(session), "get_draft", {"draft_id": "d1"})

    assert fake.listed == []


# list_accounts.


def test_list_accounts_names_the_addresses_mail_can_be_from(make_session):
    mcp_server, _ = mailbox(make_session, {**PRIMARY, "isDefault": False}, ALIAS | {"isDefault": 1})
    mcp_server_pending, _ = mailbox(make_session, PRIMARY, PENDING)

    (account,) = call(mcp_server, "list_accounts", {})["accounts"]
    (other,) = call(mcp_server_pending, "list_accounts", {})["accounts"]

    assert account["address"] == "me@example.com"
    assert account["send_from"] == [
        {"address": "me@example.com", "name": "", "default": False},
        {"address": "Tax@Example.com", "name": "Tax Desk", "default": True},
    ]
    assert other["send_from"] == [{"address": "me@example.com", "name": "", "default": True}]


@pytest.mark.parametrize(
    "answer",
    [httpx2.Response(403, json={"error": {"message": "no"}}), httpx2.Response(500, text="oops")],
)
def test_list_accounts_still_answers_when_the_addresses_cannot_be_read(make_session, answer):
    session, _ = make_session({SETTINGS: answer})

    result = call(server.build_server(session), "list_accounts", {})

    (account,) = result["accounts"]
    assert account["send_from_unavailable"] is True
    assert "send_from" not in account
    assert result["mailbox"] == "work"


def test_list_accounts_names_the_mailbox_whatever_goes_wrong_with_the_addresses(
    make_session, monkeypatch
):
    def broken(_session):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(gmail, "senders", broken)
    session, _ = make_session({})

    result = call(server.build_server(session), "list_accounts", {})

    assert result["mailbox"] == "work"
    assert result["accounts"][0]["send_from_unavailable"] is True


def test_sent_message_helper_agrees(make_session):  # the shared helper reads what `written` reads
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS)

    call(mcp_server, "send_message", WRITES["send_message"] | {"from_address": "tax@example.com"})

    assert sent_message(fake)[0]["From"] == "Tax Desk <Tax@Example.com>"


# Replies: the address the original was sent to.

TWO = (
    Sender("me@example.com", primary=True, default=True),
    Sender("Tax@Example.com", name="Tax Desk", reply_to="replies@example.com"),
    Sender("soon@example.com", usable=False),
)


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"from": "ann@example.org", "to": "tax@example.com"}, "Tax@Example.com"),
        (
            {"from": "ann@example.org", "to": "x@example.org", "cc": "TAX@example.com"},
            "Tax@Example.com",
        ),
        (
            {"from": "ann@example.org", "to": "Tax <tax@example.com>, tax@example.com"},
            "Tax@Example.com",
        ),
        ({"from": "ann@example.org", "to": "me@example.com"}, "me@example.com"),
        # Both of the mailbox's addresses, or neither: the default.
        (
            {"from": "ann@example.org", "to": "me@example.com", "cc": "tax@example.com"},
            "me@example.com",
        ),
        ({"from": "ann@example.org", "to": "list@example.org"}, "me@example.com"),
        ({"from": "ann@example.org"}, "me@example.com"),
        ({}, "me@example.com"),
        # An address awaiting verification isn't one the mailbox can answer from.
        ({"from": "ann@example.org", "to": "soon@example.com"}, "me@example.com"),
        # Mail the mailbox sent is answered from the address that sent it.
        ({"from": "Tax Desk <tax@example.com>", "to": "ann@example.org"}, "Tax@Example.com"),
        ({"from": "tax@example.com", "to": "me@example.com"}, "Tax@Example.com"),
    ],
)
def test_a_reply_is_from_the_address_the_original_was_sent_to(headers, expected):
    assert gmail.reply_sender(TWO, headers).address == expected


def test_a_named_address_overrides_the_one_the_original_was_sent_to():
    headers = {"from": "ann@example.org", "to": "tax@example.com"}

    assert gmail.reply_sender(TWO, headers, "me@example.com").address == "me@example.com"
    with pytest.raises(gmail.GmailError, match="awaiting verification"):
        gmail.reply_sender(TWO, headers, "soon@example.com")


def test_when_the_default_is_another_address_a_reply_to_the_primary_is_from_the_primary():
    entries = (Sender("me@example.com", primary=True), Sender("tax@example.com", default=True))

    sender = gmail.reply_sender(entries, {"from": "ann@example.org", "to": "me@example.com"})

    assert sender.address == "me@example.com"


def original(**headers):
    """A route for message m1 with these headers, whichever format is asked for."""
    listed = [{"name": name.title(), "value": value} for name, value in headers.items()]
    listed.append({"name": "Message-ID", "value": "<orig@example.org>"})
    message = email.message.EmailMessage(policy=email.policy.SMTP)
    for name, value in headers.items():
        message[name.title()] = value
    message["Subject"] = "Lunch"
    message["Message-ID"] = "<orig@example.org>"
    message.set_content("Shall we?\n")
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()

    def route(request):
        if request.url.params.get("format") == "raw":
            return {"id": "m1", "threadId": "t1", "raw": raw}
        return {"id": "m1", "threadId": "t1", "payload": {"headers": listed}}

    return {("GET", f"{API_PATH}/messages/m1"): route}


REPLIES = {
    "reply": {"message_id": "m1", "body": "Yes"},
    "send_message": {"to": "ann@example.org", "body": "Yes", "reply_to_message_id": "m1"},
    "create_draft": {"to": "ann@example.org", "body": "Yes", "reply_to_message_id": "m1"},
}


def replying(make_session, entries, **headers):
    session, fake = make_session({**ROUTES, **listing(*entries), **original(**headers)})
    return server.build_server(session, manage=True, send=True), fake


@pytest.mark.parametrize("tool", sorted(REPLIES))
def test_each_way_of_replying_answers_from_the_address_written_to(make_session, tool):
    mcp_server, fake = replying(
        make_session, (PRIMARY, ALIAS), **{"from": "ann@example.org", "to": "tax@example.com"}
    )

    call(mcp_server, tool, REPLIES[tool])

    message = written(fake)
    assert message["From"] == "Tax Desk <Tax@Example.com>"
    assert message["Reply-To"] == "replies@example.com"
    assert message["In-Reply-To"] == "<orig@example.org>"


@pytest.mark.parametrize("tool", sorted(REPLIES))
def test_a_reply_to_mail_for_two_of_the_addresses_is_from_the_default(make_session, tool):
    mcp_server, fake = replying(
        make_session,
        (PRIMARY, ALIAS),
        **{"from": "ann@example.org", "to": "tax@example.com, me@example.com"},
    )

    call(mcp_server, tool, REPLIES[tool])

    assert written(fake)["From"] is None


def test_a_reply_signs_with_the_signature_of_the_address_written_to(make_session):
    mcp_server, fake = replying(
        make_session, (PRIMARY, ALIAS), **{"from": "ann@example.org", "to": "tax@example.com"}
    )

    call(
        mcp_server, "reply", REPLIES["reply"] | {"include_signature": True, "quote_original": False}
    )

    assert "The tax desk" in written(fake).get_body(("plain",)).get_content()


def test_a_reply_to_all_copies_none_of_the_mailboxes_addresses(make_session):
    mcp_server, fake = replying(
        make_session,
        (PRIMARY, ALIAS, PENDING),
        **{
            "from": "ann@example.org",
            "to": "tax@example.com, bob@example.org",
            "cc": "Me <ME@example.com>, soon@example.com",
        },
    )

    result = call(mcp_server, "reply", REPLIES["reply"] | {"reply_all": True})

    assert result["to"] == ["ann@example.org"]
    # The address awaiting verification isn't the mailbox's own yet, so it stays a recipient.
    assert result["cc"] == ["bob@example.org", "soon@example.com"]
    assert written(fake)["From"] is None  # sent to two of its addresses: the default


def test_mail_sent_from_another_address_is_treated_as_sent_by_this_mailbox(make_session):
    mcp_server, fake = replying(
        make_session, (PRIMARY, ALIAS), **{"from": "tax@example.com", "to": "ann@example.org"}
    )

    with pytest.raises(ToolError, match="give `to`"):
        call(mcp_server, "reply", REPLIES["reply"])
    assert changes(fake) == []

    result = call(mcp_server, "reply", REPLIES["reply"] | {"to": "ann@example.org"})

    assert result["to"] == ["ann@example.org"]
    assert written(fake)["From"] == "Tax Desk <Tax@Example.com>"


def test_a_forward_is_from_the_default_whoever_the_original_was_sent_to(make_session):
    mcp_server, fake = replying(
        make_session, (PRIMARY, ALIAS), **{"from": "ann@example.org", "to": "tax@example.com"}
    )

    call(mcp_server, "forward", WRITES["forward"])

    assert written(fake)["From"] is None


# Drafts from any of the mailbox's addresses can be sent and updated.

AS_DEFAULT = ({**PRIMARY, "isDefault": False}, {**ALIAS, "isDefault": True})


def stored(*headers, text="old"):
    listed = [{"name": name, "value": value} for name, value in headers]
    payload = {"mimeType": "text/plain", "headers": listed, "body": {"data": text}}
    return {
        ("GET", f"{API_PATH}/drafts/d1"): {
            **DRAFT,
            "message": {**DRAFT["message"], "payload": payload},
        }
    }


def with_draft(make_session, entries, *headers):
    session, fake = make_session({**ROUTES, **listing(*entries), **stored(*headers)})
    return server.build_server(session, manage=True, send=True), fake


# As Gmail stores a draft the server made when the default is another address.
FROM_ALIAS = (("From", "Tax Desk <tax@example.com>"), ("Reply-To", "replies@example.com"))


def test_a_draft_from_a_default_that_is_not_the_primary_is_sent(make_session):
    mcp_server, fake = with_draft(make_session, AS_DEFAULT, *FROM_ALIAS, ("To", "a@example.org"))
    fake.written_from = None  # the read-back fails, so the answer is the address expected

    result = call(mcp_server, "send_message", {"draft_id": "d1"})

    assert changes(fake) == ["POST /gmail/v1/users/me/drafts/send"]
    assert (result["from"], result["from_unconfirmed"]) == ("Tax@Example.com", True)


@pytest.mark.parametrize(
    "sender",
    ["soon@example.com", "boss@example.org", "tax@example.com, me@example.com", "nonsense"],
)
def test_a_draft_from_an_address_the_mailbox_cannot_send_from_is_left_alone(make_session, sender):
    mcp_server, fake = with_draft(make_session, (PRIMARY, ALIAS, PENDING), ("From", sender))

    for tool, arguments in (
        ("send_message", {"draft_id": "d1"}),
        ("update_draft", WRITES["update_draft"]),
    ):
        with pytest.raises(ToolError, match="From isn't one of this mailbox's addresses"):
            call(mcp_server, tool, arguments)

    assert changes(fake) == []


def test_an_updated_draft_keeps_the_address_it_was_from(make_session):
    mcp_server, fake = with_draft(make_session, (PRIMARY, ALIAS), *FROM_ALIAS)

    call(mcp_server, "update_draft", WRITES["update_draft"] | {"include_signature": True})

    message = written(fake)
    assert message["From"] == "Tax Desk <Tax@Example.com>"
    assert message["Reply-To"] == "replies@example.com"
    assert "The tax desk" in message.get_body(("plain",)).get_content()


@pytest.mark.parametrize("stored_as", ["<replies@example.com>", " Replies@Example.com "])
def test_the_servers_own_reply_to_is_known_however_gmail_spells_it(make_session, stored_as):
    mcp_server, fake = with_draft(
        make_session, (PRIMARY, ALIAS), ("From", "tax@example.com"), ("Reply-To", stored_as)
    )

    call(mcp_server, "update_draft", WRITES["update_draft"])

    assert written(fake)["Reply-To"] == "replies@example.com"


def test_an_updated_draft_from_a_non_primary_default_leaves_from_to_gmail(make_session):
    mcp_server, fake = with_draft(make_session, AS_DEFAULT, *FROM_ALIAS)

    call(mcp_server, "update_draft", WRITES["update_draft"])

    message = written(fake)
    assert message["From"] is None
    assert message["Reply-To"] == "replies@example.com"


def test_an_update_can_move_a_draft_to_another_address(make_session):
    mcp_server, fake = with_draft(make_session, (PRIMARY, ALIAS), *FROM_ALIAS)

    call(mcp_server, "update_draft", WRITES["update_draft"] | {"from_address": "me@example.com"})

    message = written(fake)
    assert message["From"] is None  # the default: Gmail writes it
    assert message["Reply-To"] is None


@pytest.mark.parametrize(
    "headers",
    [
        (("From", "me@example.com"), ("Reply-To", "replies@example.com")),  # not this address's
        (("From", "tax@example.com"), ("Reply-To", "elsewhere@example.org")),
        (("From", "tax@example.com"), ("Reply-To", "replies@example.com, x@example.org")),
        (("From", "tax@example.com"), ("Reply-To", "Boss <replies@example.com>")),  # a name
        # Nothing that reads as an address, on a draft whose address has no reply-to.
        (("From", "me@example.com"), ("Reply-To", "undisclosed:;")),
        (("From", "me@example.com"), ("Reply-To", "nonsense")),
        (("From", "me@example.com"), ("Reply-To", "")),
    ],
)
def test_a_reply_to_the_owner_wrote_still_stops_an_update(make_session, headers):
    mcp_server, fake = with_draft(make_session, (PRIMARY, ALIAS), *headers)

    with pytest.raises(ToolError, match="Reply-To"):
        call(mcp_server, "update_draft", WRITES["update_draft"])

    assert changes(fake) == []
