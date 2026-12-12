"""Command line: import a client, sign in, check, sign out, and serve one mailbox.

Sign-in is only ever started here, by the owner; the MCP server has no sign-in tool.
"""

import argparse
import http.server
import os
import pathlib
import re
import sys
import threading
import urllib.parse
import webbrowser
from collections.abc import Callable
from importlib.metadata import version

import httpx2

from . import gmail, oauth, store

ALIAS = re.compile(r"[a-z][a-z0-9-]{0,30}")
SIGN_IN_TIMEOUT = 300


def _alias(value: str) -> str:
    if not ALIAS.fullmatch(value):
        raise argparse.ArgumentTypeError("alias: lower-case letters, digits and hyphens")
    return value


def _same_address(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def _load_client(alias: str, backend=store.keyring) -> oauth.Client:
    text = store.load_client(alias, backend)
    if text is None:
        raise SystemExit(f"no OAuth client for '{alias}': run `gmail-mcp import-client` first")
    return oauth.client_from_json(text)


def _wait_for_redirect(
    request_for: Callable[[str], oauth.AuthRequest],
) -> tuple[oauth.AuthRequest, str]:
    """Listen on a loopback port, open the browser, return the redirect's query string.

    Only a request carrying this sign-in's state ends the wait; anything else is ignored.
    """
    received: dict[str, str] = {}
    expected: dict[str, str] = {}
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 10  # drop a connection that sends nothing

        def do_GET(self):  # noqa: N802 - the stdlib's name
            query = urllib.parse.urlsplit(self.path).query
            state = urllib.parse.parse_qs(query).get("state", [""])[0]
            if not done.is_set() and state == expected.get("state"):
                received["query"] = query
                done.set()
                message = b"Sign-in received. You can close this tab."
            else:
                message = b"Waiting for Google's redirect."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(message)

        def log_message(self, format, *args):
            pass

    # One thread per connection: a browser can open a connection it never uses, and the
    # redirect mustn't wait behind it.
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as listener:
        request = request_for(f"http://127.0.0.1:{listener.server_address[1]}/")
        expected["state"] = request.state
        thread = threading.Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        print(
            "Opening Google's sign-in page. If no browser opens, visit:\n" + request.url,
            file=sys.stderr,
        )
        webbrowser.open(request.url)
        finished = done.wait(SIGN_IN_TIMEOUT)
        listener.shutdown()
    if not finished:
        raise SystemExit("sign-in timed out")
    return request, received["query"]


def read_client_file(path: str) -> str:
    """The OAuth client from Google's JSON file, as the JSON this project stores."""
    try:
        text = pathlib.Path(path).read_text()
    except (OSError, UnicodeError) as error:
        raise SystemExit(f"error: can't read {path}: {error}") from None
    return oauth.client_to_json(oauth.parse_client_json(text))


def cmd_import_client(args) -> None:
    store.save_client(args.alias, read_client_file(args.file))
    print(f"Stored the OAuth client for '{args.alias}' in the Keychain. Delete {args.file} now.")


def complete_sign_in(
    http: httpx2.Client,
    client: oauth.Client,
    request: oauth.AuthRequest,
    query: str,
    expected_email: str,
    now: float,
    manage: bool = False,
    send: bool = False,
    filters: bool = False,
) -> tuple[str, str]:
    """Check the redirect, exchange the code, and confirm which account signed in.

    Returns (refresh token, signed-in address). Whenever Google issued a token that won't be
    kept (wrong scopes, wrong account, or the account couldn't be checked), it is revoked and
    an AuthError raised, so it is never stored.
    """
    code = oauth.code_from_callback(query, request.state)
    grant = oauth.exchange_code(http, client, request, code, now)

    def refuse(reason: str) -> oauth.AuthError:
        if oauth.revoke(http, grant.refresh_token):
            outcome = "the token was revoked and not stored"
        else:
            outcome = "the token was not stored, and Google didn't confirm revoking it: check "
            outcome += "myaccount.google.com/connections"
        return oauth.AuthError(f"{reason}: {outcome}")

    try:
        oauth.check_granted_scopes(grant.scope, manage, send, filters)
    except oauth.AuthError as error:
        raise refuse(str(error)) from None
    try:
        response = http.get(
            f"{gmail.API}/profile", headers={"Authorization": f"Bearer {grant.access.token}"}
        )
        signed_in = response.json().get("emailAddress", "") if response.status_code == 200 else ""
    except httpx2.HTTPError, ValueError, AttributeError:
        raise refuse("couldn't check which account signed in") from None
    if not _same_address(signed_in, expected_email):
        raise refuse(f"signed in as {signed_in or 'an unknown account'}, expected {expected_email}")
    return grant.refresh_token, signed_in


def retire_stored_token(http: httpx2.Client, alias: str, backend=store.keyring) -> str | None:
    """Revoke and forget the alias's stored refresh token, if it has one.

    Runs before a new sign-in, not after: revoking a token can end the client's whole grant
    for the account, which would take a newly issued token with it.
    """
    old = store.load_refresh_token(alias, backend)
    if old is None:
        return None
    revoked = oauth.revoke(http, old)
    store.delete_refresh_token(alias, backend)
    if revoked:
        return "Revoked the previous token at Google."
    return (
        "Google didn't confirm revoking the previous token (it may have expired already); "
        "check myaccount.google.com/connections."
    )


def cmd_login(args) -> None:
    client = _load_client(args.alias)
    if store.load_refresh_token(args.alias) is not None and not args.relink:
        raise SystemExit(
            f"'{args.alias}' is already linked. To sign in again, pass --relink: it revokes the "
            "current token first, and running servers need reconnecting afterwards."
        )
    with httpx2.Client(timeout=30) as http:
        message = retire_stored_token(http, args.alias)
    if message:
        print(message, file=sys.stderr)
    request, query = _wait_for_redirect(
        lambda redirect: oauth.new_auth_request(
            client,
            redirect,
            args.email,
            manage=args.manage,
            send=args.send,
            filters=args.filters,
        )
    )
    with httpx2.Client(timeout=30) as http:
        try:
            refresh, signed_in = complete_sign_in(
                http,
                client,
                request,
                query,
                args.email,
                oauth.wall_clock(),
                args.manage,
                args.send,
                args.filters,
            )
        except oauth.AuthError as error:
            raise SystemExit(str(error)) from None
    store.save_refresh_token(args.alias, refresh)
    store.save_address(args.alias, signed_in)
    chosen = chosen_tools(args.manage, args.send, args.filters)
    print(f"Linked '{args.alias}' ({signed_in}){chosen}.")


def chosen_tools(manage: bool, send: bool, filters: bool = False) -> str:
    """What a sign-in's flags add, for the line that reports it."""
    chosen = [
        *(["tools that change mail"] if manage else []),
        *(["tools that send mail"] if send else []),
        *(["tools that make and delete filters"] if filters else []),
    ]
    return ", with " + " and ".join(chosen) if chosen else ""


def check_stored_address(alias: str, email: str, backend=store.keyring) -> None:
    """Refuse to serve an alias under an address other than the one its sign-in verified."""
    stored = store.load_address(alias, backend)
    if stored is None:
        raise SystemExit(
            f"no verified address for '{alias}': run `gmail-mcp status --alias {alias} "
            "--email <address>` in a terminal once"
        )
    if not _same_address(stored, email):
        raise SystemExit(f"'{alias}' is linked to {stored}, not {email}")


def _session(args, http: httpx2.Client, backend=store.keyring) -> gmail.Session:
    refresh = store.load_refresh_token(args.alias, backend)
    if refresh is None:
        raise SystemExit(f"'{args.alias}' isn't linked: run `gmail-mcp login` first")
    client = _load_client(args.alias, backend)
    return gmail.Session(args.alias, args.email, client, refresh, http)


def cmd_status(args) -> None:
    with httpx2.Client(timeout=30) as http:
        profile = gmail.get_profile(_session(args, http))
    signed_in = profile.get("emailAddress", "")
    if not _same_address(signed_in, args.email):
        raise SystemExit(f"'{args.alias}' holds a token for {signed_in}, not {args.email}")
    store.save_address(args.alias, signed_in)
    print(f"'{args.alias}' OK: {signed_in}, {profile.get('messagesTotal')} messages.")


def cmd_logout(args) -> None:
    refresh = store.load_refresh_token(args.alias)
    if args.keep_grant and refresh is not None:
        print("Didn't revoke the token at Google: a deployed server that uses it carries on.")
    elif refresh is not None:
        with httpx2.Client(timeout=30) as http:
            revoked = oauth.revoke(http, refresh)
        print(
            "Revoked the token at Google."
            if revoked
            else "Google didn't confirm the revocation; check myaccount.google.com/connections."
        )
    deleted = (
        store.delete_all(args.alias)
        if args.forget_client
        else store.delete_refresh_token(args.alias)
    )
    print(f"Removed from the Keychain: {', '.join(deleted) or 'nothing'}.")


def cmd_serve(args) -> None:
    from .server import build_server, grant_capabilities, log_calls_to_stderr

    log_calls_to_stderr()
    check_stored_address(args.alias, args.email)
    http = httpx2.Client(timeout=30)
    session = _session(args, http)
    can = grant_capabilities(session)
    build_server(session, can.manage, can.send, filters=can.filters).run("stdio")


def bearer_sha256(secrets_dir: str | None, environ) -> str:
    """The bearer token's SHA-256: from the environment, else from the secrets directory."""
    value = environ.get("GMAIL_MCP_TOKEN_SHA256", "")
    if not value.strip() and secrets_dir:
        path = pathlib.Path(secrets_dir) / "bearer-sha256" / "value"
        value = path.read_text() if path.is_file() else ""
    return value.strip().lower()


def public_hosts(value: str) -> list[str]:
    """Host names from --public-host, separated by commas or spaces."""
    return [host for host in re.split(r"[,\s]+", value) if host]


def cmd_serve_http(args) -> None:
    import uvicorn

    from .remote import build_http_app
    from .server import grant_capabilities, log_calls_to_stderr

    log_calls_to_stderr()
    backend = store.SecretFileBackend(args.secrets_dir) if args.secrets_dir else store.keyring
    expected = bearer_sha256(args.secrets_dir, os.environ)
    if not expected:
        raise SystemExit(
            "no bearer token hash: set GMAIL_MCP_TOKEN_SHA256, or mount it at "
            "<secrets-dir>/bearer-sha256/value"
        )
    check_stored_address(args.alias, args.email, backend)
    session = _session(args, httpx2.Client(timeout=30), backend)
    can = grant_capabilities(session)
    try:
        app = build_http_app(
            session,
            public_hosts=public_hosts(args.public_host),
            expected_sha256=expected,
            manage=can.manage,
            send=can.send,
            filters=can.filters,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from None
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


def cmd_new_bearer(args) -> None:
    from .remote import new_bearer_token

    token, digest = new_bearer_token()
    print(f"Bearer token for '{args.alias}', for the claude.ai connector (shown once):")
    print(token)
    print("Its SHA-256, for the server's GMAIL_MCP_TOKEN_SHA256:")
    print(digest)


MANAGE_HELP = "also ask for gmail.modify, so the mailbox gets the tools that change mail"
SEND_HELP = "also ask for gmail.send, so the mailbox gets the tools that send mail"
FILTERS_HELP = (
    "also ask for gmail.settings.basic, so the mailbox gets the tools that make and delete filters"
)
SOURCE = pathlib.Path(__file__).resolve().parents[2]


def _ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def cmd_remote(args) -> None:
    import shutil

    from . import cloudrun

    if not sys.stdin.isatty():
        # The owner runs these from their own terminal; they act on Google Cloud as the owner.
        raise SystemExit("gmail-mcp remote runs only in a terminal you type in")
    if shutil.which("gcloud") is None:
        raise SystemExit("gcloud isn't installed: https://cloud.google.com/sdk/docs/install")
    if not (SOURCE / "Dockerfile").is_file():
        raise SystemExit(f"run this from the gmail-mcp checkout; no Dockerfile in {SOURCE}")

    def say(line: str) -> None:
        print(line, flush=True)

    try:
        target = cloudrun.Target(args.alias, args.email, args.project, args.region)
        cloud = cloudrun.Cloud(
            target,
            run=cloudrun.subprocess_runner(say),
            status=cloudrun.http_status,
            say=say,
            source=SOURCE,
        )
        cloudrun.check_signed_in(cloud)
        if args.action == "deploy":
            cloudrun.deploy(cloud, args.billing_account)
        elif args.action == "link":
            client_json = read_client_file(args.client_file) if args.client_file else None

            def sign_in(client: oauth.Client) -> tuple[str, str]:
                try:
                    request, query = _wait_for_redirect(
                        lambda redirect: oauth.new_auth_request(
                            client,
                            redirect,
                            args.email,
                            manage=args.manage,
                            send=args.send,
                            filters=args.filters,
                        )
                    )
                except SystemExit as timed_out:  # so `link` can say what a failure leaves
                    raise oauth.AuthError(str(timed_out)) from None
                with httpx2.Client(timeout=30) as http:
                    return complete_sign_in(
                        http,
                        client,
                        request,
                        query,
                        args.email,
                        oauth.wall_clock(),
                        args.manage,
                        args.send,
                        args.filters,
                    )

            def revoke(token: str) -> bool:
                with httpx2.Client(timeout=30) as http:
                    return oauth.revoke(http, token)

            cloudrun.link(cloud, sign_in, revoke, client_json, args.billing_account, args.relink)
            if args.client_file:
                say(f"Delete {args.client_file} now.")
        elif args.action == "rotate":
            cloudrun.rotate(cloud)
        elif args.action == "refresh-token":
            cloudrun.refresh_token(cloud)
        elif args.action == "pull":
            cloudrun.pull(cloud, store.keyring, args.replace)
        else:
            prompt = (
                f"Delete {target.service}, its secrets, service account and budget in "
                f"{target.project}? Type the alias to confirm: "
            )
            if not args.yes and _ask(prompt) != target.alias:
                raise SystemExit("not confirmed; nothing deleted")
            if cloudrun.remove(cloud):
                raise SystemExit(1)
    except cloudrun.DeployError as error:
        raise SystemExit(f"error: {error}") from None


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="gmail-mcp", description=__doc__)
    root.add_argument("--version", action="version", version=f"gmail-mcp {version('gmail-mcp')}")
    commands = root.add_subparsers(required=True)

    def command(name, fn, help_text, email=True):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--alias", required=True, type=_alias)
        if email:
            sub.add_argument("--email", required=True, help="the mailbox's address")
        sub.set_defaults(fn=fn)
        return sub

    command(
        "import-client", cmd_import_client, "store a Desktop app client JSON", email=False
    ).add_argument("--file", required=True)
    login = command("login", cmd_login, "sign in to the mailbox in the browser")
    login.add_argument(
        "--relink", action="store_true", help="revoke the current token and sign in again"
    )
    login.add_argument("--manage", action="store_true", help=MANAGE_HELP)
    login.add_argument("--send", action="store_true", help=SEND_HELP)
    login.add_argument("--filters", action="store_true", help=FILTERS_HELP)
    command("status", cmd_status, "check the stored token works for the expected address")
    command("logout", cmd_logout, "revoke the token and remove it from the Keychain", email=False)
    logout = commands.choices["logout"]
    logout.add_argument("--forget-client", action="store_true", help="also remove the OAuth client")
    logout.add_argument(
        "--keep-grant",
        action="store_true",
        help="remove the Keychain entries without revoking the token, for a deployed mailbox",
    )
    command("serve", cmd_serve, "run the MCP server over stdio")
    env = os.environ.get
    http_serve = commands.add_parser(
        "serve-http",
        help="run the MCP server over HTTP",
        description="Each option can come from its GMAIL_MCP_* environment variable instead.",
    )
    http_serve.set_defaults(fn=cmd_serve_http)
    for flag, variable, help_text, kind in (
        ("--alias", "GMAIL_MCP_ALIAS", "the mailbox's alias", _alias),
        ("--email", "GMAIL_MCP_EMAIL", "the mailbox's address", str),
        ("--public-host", "GMAIL_MCP_PUBLIC_HOST", "host names clients use, comma-separated", str),
    ):
        http_serve.add_argument(
            flag, type=kind, default=env(variable), required=env(variable) is None, help=help_text
        )
    http_serve.add_argument("--host", default="127.0.0.1", help="address to listen on")
    http_serve.add_argument(
        "--port", type=int, default=os.environ.get("PORT", "8080"), help="port to listen on"
    )
    http_serve.add_argument(
        "--secrets-dir",
        default=os.environ.get("GMAIL_MCP_SECRETS_DIR"),
        help="read secrets from <dir>/<name>/value instead of the Keychain",
    )
    command("new-bearer", cmd_new_bearer, "make a bearer token for serve-http", email=False)
    remote = commands.add_parser(
        "remote",
        help="link a mailbox and run its server on Cloud Run for claude.ai",
        description="Runs gcloud as --email, in --project. Steps: docs/remote.md.",
    )
    actions = remote.add_subparsers(required=True)
    for name, help_text in (
        ("link", "sign in and keep the mailbox's secrets in Secret Manager, not the Keychain"),
        ("deploy", "set up or update the service; safe to run again"),
        ("rotate", "make a new bearer token and switch the service to it"),
        ("refresh-token", "copy the Keychain's refresh token to the service, after a relink"),
        ("pull", "copy the mailbox's client and token from Secret Manager to the Keychain"),
        ("remove", "delete the service, its secrets, service account, build role and budget"),
    ):
        sub = actions.add_parser(name, help=help_text)
        sub.add_argument("--alias", required=True, type=_alias)
        sub.add_argument("--email", required=True, help="the mailbox's address; gcloud acts as it")
        sub.add_argument("--project", required=True, help="the mailbox's Google Cloud project ID")
        if name == "pull":  # touches no regional resource
            sub.set_defaults(region="")
        else:
            sub.add_argument("--region", required=True, help="the Cloud Run region")
        sub.set_defaults(fn=cmd_remote, action=name)
        if name in ("deploy", "link"):
            sub.add_argument(
                "--billing-account", help="billing account ID to link, if the project has none"
            )
        if name == "link":
            sub.add_argument("--client-file", help="the OAuth client's JSON file, the first time")
            sub.add_argument(
                "--relink", action="store_true", help="revoke the stored token and sign in again"
            )
            sub.add_argument("--manage", action="store_true", help=MANAGE_HELP)
            sub.add_argument("--send", action="store_true", help=SEND_HELP)
            sub.add_argument("--filters", action="store_true", help=FILTERS_HELP)
        if name == "pull":
            sub.add_argument(
                "--replace",
                action="store_true",
                help="overwrite different Keychain entries, without revoking the old token",
            )
        if name == "remove":
            sub.add_argument("--yes", action="store_true", help="don't ask before deleting")
    return root


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    try:
        args.fn(args)
    except (oauth.AuthError, gmail.GmailError) as error:
        raise SystemExit(f"error: {error}") from None
    except httpx2.HTTPError as error:
        raise SystemExit(f"error: couldn't reach Google: {type(error).__name__}") from None
