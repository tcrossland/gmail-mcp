"""Sending and drafting from a mailbox's other addresses: the ones its owner has added under
"Send mail as" in Gmail and verified. See ADR 0007."""

import base64
import email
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


def test_sent_message_helper_agrees(make_session):  # the shared helper reads what `written` reads
    mcp_server, fake = mailbox(make_session, PRIMARY, ALIAS)

    call(mcp_server, "send_message", WRITES["send_message"] | {"from_address": "tax@example.com"})

    assert sent_message(fake)[0]["From"] == "Tax Desk <Tax@Example.com>"
