import base64
import hashlib
import itertools
import json
import urllib.parse

import httpx2
import pytest
from conftest import CLIENT, FakeGoogle, MemoryBackend

from gmail_mcp import cli, oauth


def fixed_tokens():
    values = iter(["state-xyz", "verifier-abc"])
    return lambda _n: next(values)


def make_request():
    return oauth.new_auth_request(
        CLIENT, "http://127.0.0.1:5555/", "me@example.com", token=fixed_tokens()
    )


def test_auth_url_requests_exactly_readonly_and_compose_with_pkce_s256():
    request = make_request()
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.url).query))

    assert params["scope"].split() == list(oauth.SCOPES)
    assert params["state"] == "state-xyz"
    assert params["code_challenge_method"] == "S256"
    expected = base64.urlsafe_b64encode(hashlib.sha256(b"verifier-abc").digest()).rstrip(b"=")
    assert params["code_challenge"] == expected.decode()
    assert params["redirect_uri"] == "http://127.0.0.1:5555/"
    assert params["login_hint"] == "me@example.com"


def test_a_plain_sign_in_asks_for_exactly_readonly_and_compose():
    assert set(oauth.SCOPES) == {
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose",
    }


def test_callback_returns_code_when_state_matches():
    assert oauth.code_from_callback("state=s1&code=abc", "s1") == "abc"


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("state=other&code=abc", "state mismatch"),
        ("code=abc", "state mismatch"),
        ("state=s1", "no authorisation code"),
        ("error=access_denied&state=s1", "access_denied"),
    ],
)
def test_callback_rejects_bad_redirects(query, message):
    with pytest.raises(oauth.AuthError, match=message):
        oauth.code_from_callback(query, "s1")


def test_grant_missing_compose_is_refused():
    with pytest.raises(oauth.AuthError, match="gmail.compose"):
        oauth.check_granted_scopes("https://www.googleapis.com/auth/gmail.readonly")


def test_parse_client_json_reads_desktop_client_and_rejects_web_client():
    desktop = {"installed": {"client_id": "a", "client_secret": "b", "redirect_uris": []}}
    assert oauth.parse_client_json(json.dumps(desktop)) == oauth.Client("a", "b")
    with pytest.raises(oauth.AuthError, match="Desktop app"):
        oauth.parse_client_json(json.dumps({"web": {"client_id": "a"}}))


def sign_in_fake(email: str, scope: str = " ".join(oauth.SCOPES)) -> FakeGoogle:
    return FakeGoogle(
        {
            ("POST", "/token"): {
                "access_token": "at",
                "refresh_token": "rt",
                "expires_in": 3600,
                "scope": scope,
            },
            ("GET", "/gmail/v1/users/me/profile"): {"emailAddress": email},
            ("POST", "/revoke"): {},
        }
    )


def test_sign_in_sends_pkce_verifier_and_returns_refresh_token():
    fake = sign_in_fake("Me@Example.com")
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    request = make_request()

    refresh, signed_in = cli.complete_sign_in(
        http, CLIENT, request, "state=state-xyz&code=c0de", "me@example.com", 0.0
    )

    assert (refresh, signed_in) == ("rt", "Me@Example.com")
    form = fake.form(0)
    assert form["code_verifier"] == "verifier-abc"
    assert form["code"] == "c0de"
    assert form["grant_type"] == "authorization_code"
    assert "POST /revoke" not in fake.paths()


def test_sign_in_as_another_account_revokes_and_refuses():
    fake = sign_in_fake("someone.else@example.com")
    http = httpx2.Client(transport=httpx2.MockTransport(fake))

    with pytest.raises(oauth.AuthError, match="revoked and not stored"):
        cli.complete_sign_in(
            http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0
        )

    assert fake.paths()[-1] == "POST /revoke"
    assert fake.form(len(fake.requests) - 1)["token"] == "rt"


def test_sign_in_with_a_box_unticked_is_revoked_before_any_profile_call():
    fake = sign_in_fake("me@example.com", scope=oauth.SCOPES[0])
    http = httpx2.Client(transport=httpx2.MockTransport(fake))

    with pytest.raises(oauth.AuthError, match="didn't grant"):
        cli.complete_sign_in(
            http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0
        )
    assert fake.paths() == ["POST /token", "POST /revoke"]


def test_relinking_revokes_and_forgets_the_previous_token_first():
    fake = FakeGoogle({("POST", "/revoke"): {}})
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    backend = MemoryBackend(
        {("gmail-mcp", "work/refresh-token"): "old-rt", ("gmail-mcp", "work/client"): "{}"}
    )

    message = cli.retire_stored_token(http, "work", backend)

    assert message == "Revoked the previous token at Google."
    assert fake.paths() == ["POST /revoke"]
    assert fake.form(0)["token"] == "old-rt"
    assert backend.items == {("gmail-mcp", "work/client"): "{}"}


def test_first_link_has_nothing_to_revoke():
    fake = FakeGoogle({})
    http = httpx2.Client(transport=httpx2.MockTransport(fake))

    assert cli.retire_stored_token(http, "work", MemoryBackend()) is None
    assert fake.requests == []


def test_login_retires_the_old_token_before_the_browser_opens(monkeypatch):
    events = []
    monkeypatch.setattr(cli, "_load_client", lambda alias: CLIENT)
    monkeypatch.setattr(cli.store, "load_refresh_token", lambda alias: "old-rt")
    monkeypatch.setattr(cli, "retire_stored_token", lambda http, alias: events.append("retire"))

    def stop_at_browser(_request_for):
        events.append("browser")
        raise SystemExit("stop")

    monkeypatch.setattr(cli, "_wait_for_redirect", stop_at_browser)
    with pytest.raises(SystemExit):
        cli.main(["login", "--alias", "work", "--email", "me@example.com", "--relink"])

    assert events == ["retire", "browser"]


def test_login_refuses_to_replace_a_linked_token_without_relink(monkeypatch):
    monkeypatch.setattr(cli, "_load_client", lambda alias: CLIENT)
    monkeypatch.setattr(cli.store, "load_refresh_token", lambda alias: "old-rt")
    monkeypatch.setattr(cli, "retire_stored_token", lambda *a: pytest.fail("revoked"))

    with pytest.raises(SystemExit, match="--relink"):
        cli.main(["login", "--alias", "work", "--email", "me@example.com"])


def test_grant_with_an_extra_scope_is_refused():
    with pytest.raises(oauth.AuthError, match="must not hold"):
        oauth.check_granted_scopes(" ".join(oauth.SCOPES) + " https://mail.google.com/")


def test_unconfirmed_revocation_is_reported_as_such():
    fake = sign_in_fake("someone.else@example.com")
    fake.routes[("POST", "/revoke")] = httpx2.Response(400, json={"error": "invalid_token"})
    http = httpx2.Client(transport=httpx2.MockTransport(fake))

    with pytest.raises(oauth.AuthError, match="didn't confirm revoking"):
        cli.complete_sign_in(
            http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0
        )


def test_profile_check_failure_revokes_the_new_token():
    def broken_profile(request):
        raise httpx2.ConnectError("down", request=request)

    fake = sign_in_fake("me@example.com")
    fake.routes[("GET", "/gmail/v1/users/me/profile")] = broken_profile
    http = httpx2.Client(transport=httpx2.MockTransport(fake))

    with pytest.raises(oauth.AuthError, match="couldn't check which account"):
        cli.complete_sign_in(
            http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0
        )
    assert fake.paths()[-1] == "POST /revoke"


def test_non_ascii_state_is_a_mismatch_not_a_crash():
    with pytest.raises(oauth.AuthError, match="state mismatch"):
        oauth.code_from_callback("state=%C3%A9&code=abc", "s1")


def test_alias_with_trailing_newline_is_refused():
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["status", "--alias", "work\n", "--email", "me@example.com"])


def test_serve_refuses_an_address_other_than_the_verified_one():
    backend = MemoryBackend({("gmail-mcp", "work/address"): "me@example.com"})

    cli.check_stored_address("work", "ME@example.com", backend)
    with pytest.raises(SystemExit, match="linked to me@example.com"):
        cli.check_stored_address("work", "other@example.com", backend)
    with pytest.raises(SystemExit, match="no verified address"):
        cli.check_stored_address("home", "me@example.com", backend)


def test_secrets_stay_out_of_reprs():
    request = make_request()
    grant = oauth.Grant("rt-secret", oauth.AccessToken("at-secret", 1.0), "scope")
    for value in (CLIENT, request, grant):
        text = repr(value)
        assert "csecret" not in text
        assert "verifier-abc" not in text
        assert "secret" not in text.replace("client_secret", "")


def test_sign_in_listener_answers_the_redirect_while_another_connection_idles(monkeypatch):
    """A browser may open a connection it never uses; the redirect must not wait behind it."""
    import socket
    import urllib.request

    idle = []

    def browser(url):
        host, port = urllib.parse.urlsplit(url).netloc.split(":")
        idle.append(socket.create_connection((host, int(port))))
        with urllib.request.urlopen(f"{url}?state=st&code=c", timeout=5) as response:  # noqa: S310
            assert b"Sign-in received" in response.read()

    monkeypatch.setattr(cli.webbrowser, "open", browser)
    monkeypatch.setattr(cli, "SIGN_IN_TIMEOUT", 5)
    try:
        request, query = cli._wait_for_redirect(
            lambda redirect: oauth.AuthRequest(redirect, "st", "verifier", redirect)
        )
    finally:
        for connection in idle:
            connection.close()

    assert urllib.parse.parse_qs(query) == {"state": ["st"], "code": ["c"]}
    assert request.state == "st"


def test_a_refused_token_ends_status_with_one_line_not_a_traceback(monkeypatch):
    fake = FakeGoogle({("POST", "/token"): httpx2.Response(400, json={"error": "invalid_grant"})})
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    backend = MemoryBackend(
        {
            ("gmail-mcp", "work/client"): oauth.client_to_json(CLIENT),
            ("gmail-mcp", "work/refresh-token"): "rt-revoked",
        }
    )
    monkeypatch.setattr(cli.httpx2, "Client", lambda **_kwargs: http)
    monkeypatch.setattr(cli.store.keyring, "get_password", backend.get_password)

    with pytest.raises(
        SystemExit, match="error: Google refused this mailbox.s token \\(invalid_grant\\)"
    ):
        cli.main(["status", "--alias", "work", "--email", "me@example.com"])


@pytest.mark.parametrize("text", ["not json", "[1, 2]", '{"web": {}}'])
def test_import_client_refuses_a_bad_file_with_one_line(tmp_path, text):
    path = tmp_path / "client.json"
    path.write_text(text)
    with pytest.raises(SystemExit, match="error: client file"):
        cli.main(["import-client", "--alias", "work", "--file", str(path)])


def test_import_client_says_when_the_file_cant_be_read(tmp_path):
    with pytest.raises(SystemExit, match="error: can't read"):
        cli.main(["import-client", "--alias", "work", "--file", str(tmp_path / "missing.json")])


def test_logout_keeping_the_grant_forgets_the_keychain_without_asking_google(monkeypatch, capsys):
    backend = MemoryBackend(
        {
            ("gmail-mcp", "work/client"): oauth.client_to_json(CLIENT),
            ("gmail-mcp", "work/refresh-token"): "rt-shared",
            ("gmail-mcp", "work/address"): "me@example.com",
        }
    )
    monkeypatch.setattr(cli.store.keyring, "get_password", backend.get_password)
    monkeypatch.setattr(cli.store.keyring, "delete_password", backend.delete_password)
    monkeypatch.setattr(cli.httpx2, "Client", lambda **_kwargs: pytest.fail("reached Google"))

    cli.main(["logout", "--alias", "work", "--keep-grant", "--forget-client"])

    assert backend.items == {}
    assert "Didn't revoke the token" in capsys.readouterr().out


MANAGE_GRANT = " ".join((*oauth.SCOPES, oauth.MANAGE_SCOPE))


def test_a_manage_sign_in_asks_for_modify_as_well_and_nothing_else():
    request = oauth.new_auth_request(
        CLIENT, "http://127.0.0.1:5555/", "me@example.com", token=fixed_tokens(), manage=True
    )
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.url).query))

    assert set(params["scope"].split()) == {
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose",
        "https://www.googleapis.com/auth/gmail.modify",
    }


def test_a_plain_sign_in_refuses_a_grant_that_holds_modify():
    with pytest.raises(oauth.AuthError, match="must not hold"):
        oauth.check_granted_scopes(MANAGE_GRANT)


def test_a_manage_sign_in_refuses_a_grant_without_modify_and_accepts_one_with_it():
    with pytest.raises(oauth.AuthError, match=r"didn't grant .*gmail\.modify"):
        oauth.check_granted_scopes(" ".join(oauth.SCOPES), manage=True)
    oauth.check_granted_scopes(MANAGE_GRANT, manage=True)
    with pytest.raises(oauth.AuthError, match="must not hold"):
        oauth.check_granted_scopes(MANAGE_GRANT + " https://mail.google.com/", manage=True)


def test_a_manage_sign_in_keeps_a_three_scope_grant_and_a_plain_one_revokes_it():
    fake = sign_in_fake("me@example.com", scope=MANAGE_GRANT)
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    refresh, _ = cli.complete_sign_in(
        http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0, manage=True
    )
    assert refresh == "rt"
    assert "POST /revoke" not in fake.paths()

    fake = sign_in_fake("me@example.com", scope=MANAGE_GRANT)
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    with pytest.raises(oauth.AuthError, match="must not hold"):
        cli.complete_sign_in(
            http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0
        )
    assert fake.paths() == ["POST /token", "POST /revoke"]


SEND_GRANT = " ".join((*oauth.SCOPES, oauth.SEND_SCOPE))
BOTH_GRANT = " ".join((*oauth.SCOPES, oauth.MANAGE_SCOPE, oauth.SEND_SCOPE))
FILTERS_GRANT = " ".join((*oauth.SCOPES, oauth.FILTERS_SCOPE))
NOTHING = oauth.Capabilities()


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        (" ".join(oauth.SCOPES), NOTHING),
        (MANAGE_GRANT, oauth.Capabilities(manage=True)),
        (" ".join(reversed(MANAGE_GRANT.split())), oauth.Capabilities(manage=True)),
        (SEND_GRANT, oauth.Capabilities(send=True)),
        (BOTH_GRANT, oauth.Capabilities(manage=True, send=True)),
        (" ".join(reversed(BOTH_GRANT.split())), oauth.Capabilities(manage=True, send=True)),
        (FILTERS_GRANT, oauth.Capabilities(filters=True)),
        (
            BOTH_GRANT + " " + oauth.FILTERS_SCOPE,
            oauth.Capabilities(manage=True, send=True, filters=True),
        ),
    ],
)
def test_a_grant_a_sign_in_can_produce_says_what_the_mailbox_may_do(scope, expected):
    assert oauth.capabilities(scope) == expected


@pytest.mark.parametrize(
    "scope",
    [
        "",
        oauth.MANAGE_SCOPE,
        oauth.SEND_SCOPE,
        "https://www.googleapis.com/auth/gmail.readonly " + oauth.SEND_SCOPE,
        MANAGE_GRANT + " https://mail.google.com/",
        SEND_GRANT + " https://mail.google.com/",
        BOTH_GRANT + " https://www.googleapis.com/auth/gmail.settings.sharing",
        oauth.FILTERS_SCOPE,
        FILTERS_GRANT + " https://mail.google.com/",
    ],
)
def test_any_other_set_of_scopes_is_no_grant_this_server_knows(scope):
    assert oauth.capabilities(scope) is None


FLAG_SCOPES = {
    "manage": oauth.MANAGE_SCOPE,
    "send": oauth.SEND_SCOPE,
    "filters": oauth.FILTERS_SCOPE,
}


@pytest.mark.parametrize(
    "chosen",
    [set(c) for n in range(4) for c in itertools.combinations(FLAG_SCOPES, n)],
)
def test_a_sign_in_asks_for_and_accepts_exactly_the_scopes_of_its_flags(chosen):
    flags = dict.fromkeys(chosen, True)
    extra = {FLAG_SCOPES[flag] for flag in chosen}
    wanted = set(oauth.SCOPES) | extra
    request = oauth.new_auth_request(
        CLIENT, "http://127.0.0.1:5555/", "me@example.com", token=fixed_tokens(), **flags
    )
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.url).query))
    assert set(params["scope"].split()) == wanted

    oauth.check_granted_scopes(" ".join(sorted(wanted)), **flags)
    for other in set(FLAG_SCOPES.values()) - extra:
        with pytest.raises(oauth.AuthError, match="must not hold"):
            oauth.check_granted_scopes(" ".join(sorted(wanted | {other})), **flags)
    for scope in extra:
        with pytest.raises(oauth.AuthError, match="didn't grant"):
            oauth.check_granted_scopes(" ".join(sorted(wanted - {scope})), **flags)


def test_a_send_sign_in_keeps_its_grant_and_a_plain_one_revokes_it():
    fake = sign_in_fake("me@example.com", scope=SEND_GRANT)
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    refresh, _ = cli.complete_sign_in(
        http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0, send=True
    )
    assert refresh == "rt"
    assert "POST /revoke" not in fake.paths()

    fake = sign_in_fake("me@example.com", scope=SEND_GRANT)
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    with pytest.raises(oauth.AuthError, match="must not hold"):
        cli.complete_sign_in(
            http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0
        )
    assert fake.paths() == ["POST /token", "POST /revoke"]


def test_a_refreshed_token_carries_the_scopes_google_reports():
    fake = FakeGoogle({("POST", "/token"): {"access_token": "at", "scope": MANAGE_GRANT}})
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    assert oauth.refresh_access_token(http, CLIENT, "rt", 0.0).scope == MANAGE_GRANT

    fake = FakeGoogle({("POST", "/token"): {"access_token": "at"}})
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    assert oauth.refresh_access_token(http, CLIENT, "rt", 0.0).scope == ""


@pytest.mark.parametrize(
    "argv",
    [
        ["login", "--alias", "work", "--email", "me@example.com"],
        [
            "remote",
            "link",
            "--alias",
            "work",
            "--email",
            "me@example.com",
            "--project",
            "p",
            "--region",
            "r",
        ],
    ],
)
def test_manage_and_send_are_off_unless_the_sign_in_command_asks_for_them(argv):
    plain = cli.parser().parse_args(argv)
    assert (plain.manage, plain.send) == (False, False)
    assert cli.parser().parse_args([*argv, "--manage"]).manage is True
    only_send = cli.parser().parse_args([*argv, "--send"])
    assert (only_send.manage, only_send.send) == (False, True)
    assert plain.filters is False
    only_filters = cli.parser().parse_args([*argv, "--filters"])
    assert (only_filters.manage, only_filters.send, only_filters.filters) == (False, False, True)


def test_a_filters_sign_in_keeps_its_grant_and_a_plain_one_revokes_it():
    fake = sign_in_fake("me@example.com", scope=FILTERS_GRANT)
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    refresh, _ = cli.complete_sign_in(
        http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0, filters=True
    )
    assert refresh == "rt"
    assert "POST /revoke" not in fake.paths()

    fake = sign_in_fake("me@example.com", scope=FILTERS_GRANT)
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    with pytest.raises(oauth.AuthError, match="must not hold"):
        cli.complete_sign_in(
            http, CLIENT, make_request(), "state=state-xyz&code=c", "me@example.com", 0.0
        )
    assert fake.paths() == ["POST /token", "POST /revoke"]


def test_the_sign_in_line_names_the_filter_tools():
    assert cli.chosen_tools(False, False, True) == ", with tools that make and delete filters"
