"""What the server tells its owner: its version, when to sign in again, and a log line for
each call that drafts, changes or sends."""

import base64
import email
import email.policy
import json
import logging
import sys
from importlib.metadata import version

import anyio
import httpx2
import pytest
from conftest import API_PATH, CLIENT, FakeGoogle
from mcp.server.mcpserver.exceptions import ToolError

from gmail_mcp import cli, oauth, server
from gmail_mcp.server import build_server

THREAD = {"id": "t1", "messages": [{"id": "m1", "threadId": "t1", "labelIds": ["INBOX"]}]}
SECRET_WORDS = ("a@example.org", "Quarterly", "figures attached", "Receipts")


def run(mcp_server, name, arguments):
    return anyio.run(mcp_server.call_tool, name, arguments)


def info_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]


def test_the_command_line_prints_its_version(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--version"])

    assert stopped.value.code == 0
    assert capsys.readouterr().out.strip() == f"gmail-mcp {version('gmail-mcp')}"


def test_list_accounts_names_the_server_version(make_session):
    session, _ = make_session({})
    answer = run(build_server(session), "list_accounts", {})
    result = answer.structured_content or json.loads(answer.content[0].text)

    assert result["server_version"] == version("gmail-mcp")


def refusing(error: str) -> httpx2.Client:
    fake = FakeGoogle({("POST", "/token"): httpx2.Response(400, json={"error": error})})
    return httpx2.Client(transport=httpx2.MockTransport(fake))


def test_a_refused_refresh_token_says_how_to_sign_in_again():
    with pytest.raises(oauth.AuthError) as refused:
        oauth.refresh_access_token(refusing("invalid_grant"), CLIENT, "rt-old", now=0.0)

    message = str(refused.value)
    assert "expired or been revoked" in message
    assert "gmail-mcp login --relink" in message
    assert "gmail-mcp remote link --relink" in message
    assert "rt-old" not in message


def test_another_refresh_failure_keeps_googles_reason():
    with pytest.raises(oauth.AuthError, match="token endpoint refused the request: invalid_client"):
        oauth.refresh_access_token(refusing("invalid_client"), CLIENT, "rt-old", now=0.0)


def test_a_refused_sign_in_code_is_not_told_to_sign_in_again():
    request = oauth.AuthRequest("https://x", "state", "verifier", "http://127.0.0.1:1/")
    with pytest.raises(oauth.AuthError, match="token endpoint refused the request: invalid_grant"):
        oauth.exchange_code(refusing("invalid_grant"), CLIENT, request, "code", now=0.0)


def test_a_tool_call_with_a_refused_token_says_how_to_sign_in_again(make_session):
    refused = httpx2.Response(400, json={"error": "invalid_grant"})
    session, _ = make_session({("POST", "/token"): refused})

    with pytest.raises(ToolError, match=r"\[work\] Google refused this mailbox's token"):
        run(build_server(session), "list_labels", {})


def test_a_draft_leaves_one_log_line_with_ids_and_no_mail(make_session, caplog):
    made = {"id": "d1", "message": {"id": "m9", "threadId": "t9"}}
    session, _ = make_session({("POST", f"{API_PATH}/drafts"): made})
    caplog.set_level(logging.INFO, logger="gmail_mcp")

    run(
        build_server(session),
        "create_draft",
        {"to": "a@example.org", "subject": "Quarterly", "body": "figures attached"},
    )

    lines = info_lines(caplog)
    assert lines == ["[work] create_draft ok result.message_id=m9 result.thread_id=t9 "
                     "result.draft_id=d1"]  # fmt: skip
    assert not [word for word in SECRET_WORDS if word in caplog.text]


def test_a_change_logs_the_ids_the_call_named(make_session, caplog):
    session, _ = make_session({("POST", f"{API_PATH}/threads/t1/trash"): THREAD})
    caplog.set_level(logging.INFO, logger="gmail_mcp")

    run(build_server(session, manage=True), "trash_thread", {"thread_id": "t1"})

    assert info_lines(caplog) == ["[work] trash_thread ok thread_id=t1 result.thread_id=t1"]


def test_label_ids_are_logged_and_a_new_labels_name_is_not(make_session, caplog):
    label = {"id": "Label_7", "name": "Receipts", "type": "user"}
    session, _ = make_session(
        {
            ("POST", f"{API_PATH}/labels"): label,
            ("POST", f"{API_PATH}/threads/t1/modify"): THREAD,
        }
    )
    caplog.set_level(logging.INFO, logger="gmail_mcp")
    mailbox = build_server(session, manage=True)

    run(mailbox, "create_label", {"name": "Receipts"})
    run(mailbox, "label_thread", {"thread_id": "t1", "label_ids": ["Label_7", "STARRED"]})

    assert info_lines(caplog) == [
        "[work] create_label ok result.label_id=Label_7",
        "[work] label_thread ok thread_id=t1 label_ids=Label_7,STARRED result.thread_id=t1",
    ]
    assert "Receipts" not in caplog.text


def test_a_failed_call_is_logged_as_failed(make_session, caplog):
    refused = httpx2.Response(404, json={"error": {"message": "Requested entity was not found."}})
    session, _ = make_session({("POST", f"{API_PATH}/threads/t1/trash"): refused})
    caplog.set_level(logging.INFO, logger="gmail_mcp")

    with pytest.raises(ToolError):
        run(build_server(session, manage=True), "trash_thread", {"thread_id": "t1"})

    assert info_lines(caplog) == ["[work] trash_thread failed thread_id=t1"]


def test_an_argument_that_is_not_an_id_is_not_logged(make_session, caplog):
    session, _ = make_session({})
    caplog.set_level(logging.INFO, logger="gmail_mcp")

    with pytest.raises(ToolError):
        run(
            build_server(session, manage=True),
            "trash_thread",
            {"thread_id": "a@example.org\nINFO forged line"},
        )

    assert info_lines(caplog) == ["[work] trash_thread failed thread_id=?"]
    assert "forged" not in caplog.text


def test_a_read_logs_nothing(make_session, caplog):
    session, _ = make_session({("GET", f"{API_PATH}/threads/t1"): THREAD})
    caplog.set_level(logging.INFO, logger="gmail_mcp")

    run(build_server(session), "get_thread", {"thread_id": "t1"})
    run(build_server(session), "list_accounts", {})

    assert info_lines(caplog) == []


def test_every_tool_that_does_not_only_read_is_logged(make_session):
    session, _ = make_session({})
    mailbox = build_server(session, manage=True, send=True)

    for tool in anyio.run(mailbox.list_tools):
        made = mailbox._tool_manager.get_tool(tool.name).fn
        assert hasattr(made, "__wrapped__") != tool.annotations.read_only_hint, tool.name


def test_a_logged_tool_keeps_its_arguments(make_session):
    session, _ = make_session({})
    tools = {t.name: t for t in anyio.run(build_server(session, manage=True).list_tools)}

    assert set(tools["label_thread"].input_schema["properties"]) == {"thread_id", "label_ids"}
    assert tools["label_thread"].input_schema["required"] == ["thread_id", "label_ids"]


def test_a_failed_calls_labels_are_counted_not_shown(make_session, caplog):
    refused = httpx2.Response(400, json={"error": {"message": "Invalid label"}})
    session, _ = make_session({("POST", f"{API_PATH}/threads/t1/modify"): refused})
    caplog.set_level(logging.INFO, logger="gmail_mcp")

    with pytest.raises(ToolError):
        run(
            build_server(session, manage=True),
            "label_thread",
            {"thread_id": "t1", "label_ids": ["Receipts", "Clients"]},
        )

    assert info_lines(caplog) == ["[work] label_thread failed thread_id=t1 label_ids=2 given"]
    assert "Receipts" not in caplog.text


@pytest.fixture
def serving_logs():
    """The loggers as a serve command leaves them, put back afterwards."""
    package, client = logging.getLogger("gmail_mcp"), logging.getLogger("httpx2")
    before = (package.level, list(package.handlers), package.propagate, client.level)
    package.handlers.clear()
    client.setLevel(logging.NOTSET)  # an earlier test's serve command may have raised it
    server.log_calls_to_stderr()
    server.log_calls_to_stderr()
    yield package
    package.setLevel(before[0])
    package.handlers[:] = before[1]
    package.propagate = before[2]
    client.setLevel(before[3])


def test_the_serve_commands_let_info_lines_out_once(serving_logs):
    assert serving_logs.level == logging.INFO
    # pytest hangs its own capture handlers on the logger too
    assert [type(h) for h in serving_logs.handlers].count(logging.StreamHandler) == 1
    assert serving_logs.propagate is False
    assert logging.getLogger("httpx2").getEffectiveLevel() == logging.WARNING


def test_a_served_call_writes_one_line_and_a_search_writes_none(serving_logs, make_session, capsys):
    session, _ = make_session(
        {
            ("GET", f"{API_PATH}/threads"): {},
            ("POST", f"{API_PATH}/threads/t1/trash"): THREAD,
        }
    )
    mailbox = build_server(session, manage=True)
    serving_logs.handlers[0].setStream(sys.stderr)  # the stream capsys reads
    # Outside pytest the MCP library gives the root logger a stderr handler at INFO. Under
    # pytest it doesn't, so do the same here.
    root = logging.getLogger()
    as_served = logging.StreamHandler(sys.stderr)
    level = root.level
    root.addHandler(as_served)
    root.setLevel(logging.INFO)

    run(mailbox, "search_threads", {"query": "from:a@example.org subject:Quarterly"})
    run(mailbox, "trash_thread", {"thread_id": "t1"})

    root.removeHandler(as_served)
    root.setLevel(level)
    written = capsys.readouterr().err
    assert "HTTP Request" not in written
    assert written.count("trash_thread ok") == 1
    assert "Quarterly" not in written
    assert "example.org" not in written


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("Ada Example <me@example.com>", "Ada Example <me@example.com>"),
        ('"Example, Ada" <me@example.com>', '"Example, Ada" <me@example.com>'),
        ("=?UTF-8?B?Wm/DqyBFeGFtcGxl?= <me@example.com>", "Zoë Example <me@example.com>"),
        ("Ada\r\n Example <me@example.com>", "Ada Example <me@example.com>"),
        ("me@example.com", "me@example.com"),
        ("", "me@example.com"),
        (None, "me@example.com"),
    ],
)
def test_a_draft_answers_with_the_sender_gmail_wrote_on_it(make_session, written, shown):
    made = {"id": "d1", "message": {"id": "m9", "threadId": "t9"}}
    session, fake = make_session({("POST", f"{API_PATH}/drafts"): made})
    fake.written_from = written
    mailbox = build_server(session)

    answer = run(mailbox, "create_draft", {"to": "a@example.org", "body": "hi"})
    result = answer.structured_content or json.loads(answer.content[0].text)

    raw = fake.json_body(-1)["message"]["raw"]
    sent = email.message_from_bytes(base64.urlsafe_b64decode(raw), policy=email.policy.default)
    assert sent["From"] is None, "the server leaves From for Gmail to write"
    assert result["from"] == shown
    assert result["address"] == "me@example.com"
    assert [r.url.path for r in fake.read_back][:1] == [f"{API_PATH}/messages/m9"]


@pytest.mark.parametrize("answered", [{}, {"type": None}, {"type": "user"}])
def test_a_new_label_is_always_the_users(make_session, answered):
    label = {"id": "Label_7", "name": "Receipts", **answered}
    session, _ = make_session({("POST", f"{API_PATH}/labels"): label})

    answer = run(build_server(session, manage=True), "create_label", {"name": "Receipts"})
    result = answer.structured_content or json.loads(answer.content[0].text)

    assert result["label"] == {"id": "Label_7", "name": "Receipts", "type": "user"}
