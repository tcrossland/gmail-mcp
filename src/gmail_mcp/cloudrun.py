"""Set up, update, rotate and remove one mailbox's server on Cloud Run, through gcloud.

The owner runs these with `gmail-mcp remote`, signed in to gcloud as the mailbox's address.
Each step reads what exists before changing it, so `deploy` can run again to update. Secret
values reach gcloud on stdin, never as arguments, and are never printed; the one exception is
a new bearer token, shown once for pasting into claude.ai.
"""

import codecs
import dataclasses
import json
import os
import pathlib
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from types import ModuleType
from typing import Protocol

import httpx2
import keyring.errors

from . import store
from .oauth import AuthError, Client, client_from_json
from .remote import HEALTH_PATH, MCP_PATH, SHA256_HEX, new_bearer_token

SECRETS = ("client", "refresh-token", "address", "bearer-sha256")
KEYCHAIN_SECRETS = ("client", "refresh-token", "address")
APIS = (
    "run.googleapis.com",
    "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "billingbudgets.googleapis.com",
)
SECRETS_DIR = "/secrets"
# Requests one instance handles at once. A call carrying 10 MB of attachments peaks near
# 110 MB, so four fit in Cloud Run's default 512 MiB where its default of 80 would not.
CONCURRENCY = 4
CHECK_ATTEMPTS = 6
CHECK_PAUSE = 5.0
CHECK_TIMEOUT = 10.0
# A service account ID is at most 30 characters, and this one is gmail-mcp-<alias>.
MAX_ALIAS = 30 - len("gmail-mcp-")


class DeployError(Exception):
    """A step failed. The message says which, and what to do about it."""


@dataclasses.dataclass(frozen=True)
class Result:
    code: int
    stdout: str = ""

    @property
    def ok(self) -> bool:
        return self.code == 0

    def json(self):
        try:
            return json.loads(self.stdout or "null")
        except json.JSONDecodeError:
            raise DeployError("gcloud printed something other than the JSON asked for") from None


# run(argv, input=None, quiet=False) -> Result. `quiet` hides stderr, for reads that may
# fail because something doesn't exist yet.
Runner = Callable[..., Result]


# What `link` needs from the sign-in code: a browser sign-in for an OAuth client, returning
# (refresh token, verified address), and a revocation that says whether Google confirmed it.
SignIn = Callable[[Client], tuple[str, str]]
Revoke = Callable[[str], bool]


class Status(Protocol):
    """An HTTP request's status, or 0 if no answer came."""

    def __call__(self, method: str, url: str, token: str | None = None) -> int: ...


@dataclasses.dataclass(frozen=True)
class Target:
    alias: str
    email: str
    project: str
    region: str

    def __post_init__(self):
        if len(self.alias) > MAX_ALIAS:
            raise DeployError(f"alias {self.alias!r} is longer than {MAX_ALIAS} characters")

    @property
    def service(self) -> str:
        return f"gmail-mcp-{self.alias}"

    @property
    def service_account(self) -> str:
        return f"{self.service}@{self.project}.iam.gserviceaccount.com"

    def secret(self, name: str) -> str:
        return f"{self.service}-{name}"


@dataclasses.dataclass(frozen=True)
class Cloud:
    """What every step needs: the target and the ways to act and report."""

    target: Target
    run: Runner
    status: Status
    say: Callable[[str], None]
    source: pathlib.Path
    sleep: Callable[[float], None] = time.sleep


@dataclasses.dataclass(frozen=True)
class Deployed:
    url: str
    token: str | None
    budget: bool


# --- the real world -------------------------------------------------------------------


def _relay(read_fd: int) -> None:
    """Copy a command's progress to our stderr as it arrives. Not a line at a time: `gcloud`
    names a stage, adds a dot while it runs, and ends the line only when the stage is done."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    with open(read_fd, "rb", buffering=0) as progress:
        while chunk := progress.read(4096):
            sys.stderr.write(decoder.decode(chunk))
            sys.stderr.flush()
    sys.stderr.write(decoder.decode(b"", final=True))
    sys.stderr.flush()


def subprocess_runner(say: Callable[[str], None]) -> Runner:
    """Run commands for real, showing each one that isn't a quiet read.

    A command's progress reaches the terminal through a pipe, not directly: `gcloud` animates
    a spinner when its stderr is a terminal, which reads badly in a log or a terminal pane.
    """

    def run(argv: list[str], input: str | None = None, quiet: bool = False) -> Result:
        if not quiet:
            say("$ " + shlex.join(argv))
        read_fd, write_fd = (None, None) if quiet else os.pipe()
        # argv is built here from fixed words and the owner's own options, never from mail.
        try:
            process = subprocess.Popen(  # noqa: S603
                argv,
                stdin=subprocess.PIPE if input is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL if quiet else write_fd,
                text=True,
            )
        except OSError as error:
            for fd in (read_fd, write_fd):
                if fd is not None:
                    os.close(fd)
            if isinstance(error, FileNotFoundError):  # as with `security` off macOS
                return Result(127)
            raise
        relay = None
        if read_fd is not None and write_fd is not None:
            os.close(write_fd)  # only the command, and anything it starts, can write now
            relay = threading.Thread(target=_relay, args=(read_fd,))
            relay.start()
        try:
            with process:
                try:
                    stdout, _ = process.communicate(input)
                except BaseException:  # an interrupt must not leave the command running
                    process.kill()
                    raise
        finally:
            if relay:
                relay.join()
        return Result(process.returncode, stdout)

    return run


def http_status(method: str, url: str, token: str | None = None) -> int:
    headers = {"authorization": f"Bearer {token}"} if token else {}
    try:
        return httpx2.request(method, url, headers=headers, timeout=CHECK_TIMEOUT).status_code
    except httpx2.HTTPError:
        return 0


# --- gcloud ------------------------------------------------------------------------------


def gcloud(
    c: Cloud, *args: str, input: str | None = None, check: bool = True, quiet: bool = False
) -> Result:
    """Run gcloud as the mailbox's address, in its project, never waiting on a prompt."""
    t = c.target
    argv = ["gcloud", *args, f"--project={t.project}", f"--account={t.email}", "--quiet"]
    result = c.run(argv, input=input, quiet=quiet)
    if check and not result.ok:
        raise DeployError(f"`gcloud {' '.join(args[:3])}` failed; its error is above")
    return result


def check_signed_in(c: Cloud) -> None:
    listed = c.run(["gcloud", "auth", "list", "--format=json"], quiet=True)
    accounts = {entry.get("account") for entry in (listed.json() or [])} if listed.ok else set()
    email = c.target.email
    if email not in accounts:
        raise DeployError(
            f"gcloud isn't signed in as {email}: run gcloud auth login {email} --no-launch-browser"
        )


def project_number(c: Cloud) -> str:
    info = gcloud(c, "projects", "describe", c.target.project, "--format=json").json()
    return str(info["projectNumber"])


def predictable_host(c: Cloud, number: str) -> str:
    t = c.target
    return f"{t.service}-{number}.{t.region}.run.app"


def service_url(c: Cloud) -> str | None:
    """The service's URL, or None if it doesn't exist. Any other failure is an error.

    Listing rather than describing: a list succeeds, empty, when the service is absent.
    """
    t = c.target
    listed = gcloud(c, "run", "services", "list", f"--region={t.region}", "--format=json")
    for service in listed.json() or []:
        if (service.get("metadata") or {}).get("name") == t.service:
            return (service.get("status") or {}).get("url") or ""
    return None


def secret_names(c: Cloud) -> set[str]:
    listed = gcloud(c, "secrets", "list", "--format=json")
    return {secret["name"].rsplit("/", 1)[1] for secret in listed.json() or []}


def service_account_exists(c: Cloud) -> bool:
    listed = gcloud(c, "iam", "service-accounts", "list", "--format=json")
    return any(a.get("email") == c.target.service_account for a in listed.json() or [])


def host_of(url: str) -> str:
    return url.removeprefix("https://").rstrip("/")


# --- secrets -----------------------------------------------------------------------------


def secret_value(c: Cloud, name: str) -> str | None:
    """The secret's latest value, or None if it has no enabled version. Never shown."""
    if c.target.secret(name) not in secret_names(c) or not enabled_versions(c, name):
        return None
    read = gcloud(c, "secrets", "versions", "access", "latest", f"--secret={c.target.secret(name)}")
    return read.stdout


def check_value(t: Target, name: str, value: str) -> None:
    """Refuse a value the server couldn't start with. The message never shows a secret."""
    if not value.strip():
        raise DeployError(f"the {name} for {t.alias} is empty")
    if name == "address" and value.strip().casefold() != t.email.strip().casefold():
        raise DeployError(f"the stored address for {t.alias} is {value.strip()!r}, not {t.email}")
    if name == "client":
        try:
            client_from_json(value)
        except ValueError, KeyError, TypeError:
            raise DeployError(
                f"the OAuth client for {t.alias} isn't valid; run `gmail-mcp import-client` again"
            ) from None
    if name == "bearer-sha256" and not SHA256_HEX.fullmatch(value.strip()):
        raise DeployError(f"the stored bearer hash for {t.alias} isn't a SHA-256")


def put_secret(c: Cloud, name: str, value: str) -> None:
    """Store the value as the secret's newest version, creating the secret if needed."""
    if not value:
        raise DeployError(f"refusing to store an empty {name}")
    secret = c.target.secret(name)
    if secret in secret_names(c):
        gcloud(c, "secrets", "versions", "add", secret, "--data-file=-", input=value)
    else:
        gcloud(
            c,
            "secrets",
            "create",
            secret,
            "--replication-policy=automatic",
            "--data-file=-",
            input=value,
        )


def keychain(c: Cloud, name: str) -> str:
    """Read the mailbox's entry from the Keychain, which asks the owner first, and check it."""
    t = c.target
    account = f"{t.alias}/{name}"
    read = c.run(["security", "find-generic-password", "-s", "gmail-mcp", "-a", account, "-w"])
    value = read.stdout.rstrip("\n") if read.ok else ""
    if not value:
        raise DeployError(
            f"couldn't read {account} from the Keychain; was the prompt allowed? For a mailbox "
            "that isn't linked on this machine, run `gmail-mcp remote link` first"
        )
    check_value(t, name, value)
    return value


def enabled_versions(c: Cloud, name: str) -> list[int]:
    listed = gcloud(
        c,
        "secrets",
        "versions",
        "list",
        c.target.secret(name),
        "--filter=state=ENABLED",
        "--format=json",
    )
    return sorted(int(v["name"].rsplit("/", 1)[1]) for v in listed.json() or [])


def switch_secret(c: Cloud, name: str) -> int:
    """Point the service at the secret's newest version, then destroy the older ones.

    The new revision reads the new value at start-up. Disabled versions are still billed, so
    the old ones are destroyed rather than disabled.
    """
    t = c.target
    versions = enabled_versions(c, name)
    if not versions:
        raise DeployError(f"{t.secret(name)} has no enabled version")
    newest = versions[-1]
    gcloud(
        c,
        "run",
        "services",
        "update",
        t.service,
        f"--region={t.region}",
        f"--update-secrets={SECRETS_DIR}/{name}/value={t.secret(name)}:{newest}",
    )
    for old in versions[:-1]:
        gcloud(c, "secrets", "versions", "destroy", str(old), f"--secret={t.secret(name)}")
    c.say(f"The service now reads version {newest} of {t.secret(name)}; older ones are destroyed.")
    return newest


def keep_newest(c: Cloud, name: str) -> None:
    """Destroy every enabled version of the secret but the newest."""
    for old in enabled_versions(c, name)[:-1]:
        gcloud(c, "secrets", "versions", "destroy", str(old), f"--secret={c.target.secret(name)}")


def show_token(c: Cloud, token: str) -> None:
    c.say("Bearer token, shown once: paste it into claude.ai as Authorization: Bearer.")
    c.say(token)


# --- deploy steps ------------------------------------------------------------------------


def ensure_billing(c: Cloud, billing_account: str | None) -> str:
    """Link billing if needed; return the billing account's ID."""
    project = c.target.project
    found = gcloud(c, "billing", "projects", "describe", project, "--format=json", check=False)
    if not found.ok:
        # gcloud's own error went to the terminal, and isn't captured to tell the causes apart.
        raise DeployError(
            f"gcloud couldn't read {project}'s billing; its error is above. If that says 429 or "
            "names a quota, Google is limiting requests: run the command again in a minute. "
            f"Otherwise, is {c.target.email} the project's owner?"
        )
    info = found.json() or {}
    if not info.get("billingEnabled"):
        if not billing_account:
            raise DeployError(
                f"billing isn't linked to {project}: pass --billing-account "
                "(gcloud billing accounts list)"
            )
        gcloud(c, "billing", "projects", "link", project, f"--billing-account={billing_account}")
        return billing_account
    account = info.get("billingAccountName", "").removeprefix("billingAccounts/")
    if not account:
        raise DeployError(f"gcloud didn't say which billing account {project} uses")
    return account


def own_budgets(c: Cloud, billing_account: str, number: str) -> list[str] | None:
    """IDs of the budgets named after this service and scoped to its project; None if the
    list couldn't be read. Matching the project too keeps another project's budget of the
    same name safe from `remove`."""
    t = c.target
    listed = gcloud(
        c,
        "billing",
        "budgets",
        "list",
        f"--billing-account={billing_account}",
        f"--billing-project={t.project}",
        "--format=json",
        check=False,
    )
    if not listed.ok:
        return None
    scopes = {f"projects/{t.project}", f"projects/{number}"}
    return [
        budget["name"].rsplit("/", 1)[1]
        for budget in listed.json() or []
        if budget.get("displayName") == t.service
        and scopes & set((budget.get("budgetFilter") or {}).get("projects") or [])
    ]


def ensure_budget(c: Cloud, billing_account: str, number: str) -> bool:
    """A budget of 2 a month in the billing account's currency; warn rather than stop."""
    t = c.target
    if own_budgets(c, billing_account, number):
        c.say(f"Budget {t.service} exists.")
        return True
    created = gcloud(
        c,
        "billing",
        "budgets",
        "create",
        f"--billing-account={billing_account}",
        f"--billing-project={t.project}",
        f"--display-name={t.service}",
        "--budget-amount=2",
        f"--filter-projects=projects/{t.project}",
        "--threshold-rule=percent=0.5",
        "--threshold-rule=percent=1.0",
        "--threshold-rule=percent=1.0,basis=forecasted-spend",
        check=False,
    )
    if created.ok:
        c.say(f"Budget {t.service} created: 2 a month in the billing account's currency.")
        return True
    c.say("warning: couldn't create the budget; create it in the console (docs/remote.md).")
    return False


def ensure_service_account(c: Cloud) -> None:
    t = c.target
    if not service_account_exists(c):
        gcloud(
            c,
            "iam",
            "service-accounts",
            "create",
            t.service,
            f"--display-name=gmail-mcp for {t.alias}",
        )


def ensure_secrets(c: Cloud) -> str | None:
    """Copy missing secrets from the Keychain; make a bearer token if there is none.

    Returns the new token, or None if a stored hash was kept.
    """
    t = c.target
    for name in KEYCHAIN_SECRETS:
        stored = secret_value(c, name)
        if stored:
            check_value(t, name, stored)
            c.say(f"{t.secret(name)}: kept.")
        else:
            put_secret(c, name, keychain(c, name))
            c.say(f"{t.secret(name)}: copied from the Keychain.")
    token = None
    stored = secret_value(c, "bearer-sha256")
    if stored:
        check_value(t, "bearer-sha256", stored)
        c.say(f"{t.secret('bearer-sha256')}: kept; `gmail-mcp remote rotate` makes a new token.")
    else:
        token, digest = new_bearer_token()
        put_secret(c, "bearer-sha256", digest)
        show_token(c, token)
    for name in SECRETS:
        gcloud(
            c,
            "secrets",
            "add-iam-policy-binding",
            t.secret(name),
            f"--member=serviceAccount:{t.service_account}",
            "--role=roles/secretmanager.secretAccessor",
        )
    return token


def builder_member(number: str) -> str:
    return f"serviceAccount:{number}-compute@developer.gserviceaccount.com"


def deploy_service(c: Cloud, hosts: list[str]) -> None:
    t = c.target
    env = {
        "GMAIL_MCP_ALIAS": t.alias,
        "GMAIL_MCP_EMAIL": t.email,
        "GMAIL_MCP_PUBLIC_HOST": " ".join(hosts),
        "GMAIL_MCP_SECRETS_DIR": SECRETS_DIR,
    }
    mounts = (f"{SECRETS_DIR}/{name}/value={t.secret(name)}:latest" for name in SECRETS)
    gcloud(
        c,
        "run",
        "deploy",
        t.service,
        f"--source={c.source}",
        f"--region={t.region}",
        f"--service-account={t.service_account}",
        "--no-invoker-iam-check",
        "--min-instances=0",
        "--max-instances=2",
        f"--concurrency={CONCURRENCY}",
        "--update-env-vars=" + ",".join(f"{k}={v}" for k, v in env.items()),
        "--set-secrets=" + ",".join(mounts),
    )


def wait_for(c: Cloud, probe: Callable[[], bool]) -> bool:
    """Try the probe until it passes, pausing between tries while a new revision starts."""
    for attempt in range(CHECK_ATTEMPTS):
        if probe():
            return True
        if attempt < CHECK_ATTEMPTS - 1:
            c.sleep(CHECK_PAUSE)
    return False


def check_endpoint(c: Cloud, host: str) -> None:
    """No token must get 401 and the health route 200."""
    wanted = {("POST", MCP_PATH): 401, ("GET", HEALTH_PATH): 200}
    seen: dict[tuple[str, str], int] = {}

    def answers() -> bool:
        seen.update({key: c.status(key[0], f"https://{host}{key[1]}") for key in wanted})
        return seen == wanted

    if not wait_for(c, answers):
        got = ", ".join(f"{m} {path} {code or 'no answer'}" for (m, path), code in seen.items())
        raise DeployError(f"https://{host} answered {got}; expected 401 and 200")
    c.say(f"Checked https://{host}: no token gets 401, {HEALTH_PATH} gets 200.")


def token_accepted(code: int) -> bool:
    """What a request with the right token and no body gets: an error about the request."""
    return 400 <= code < 500 and code not in (401, 403, 404, 421)


def check_token(c: Cloud, host: str, token: str) -> None:
    """The new token must get past the bearer check, and the server must answer the host.

    401 (an old revision), 5xx (a revision starting) and no answer are retried.
    """
    url = f"https://{host}{MCP_PATH}"
    seen: list[int] = []

    def settled() -> bool:
        seen.append(c.status("POST", url, token))
        return token_accepted(seen[-1]) or seen[-1] == 421

    wait_for(c, settled)
    if seen[-1] == 421:
        raise DeployError(f"{url} took the token but doesn't answer to {host}")
    if not token_accepted(seen[-1]):
        raise DeployError(f"{url} didn't accept the new token ({seen[-1] or 'no answer'})")
    c.say("Checked: the new token is accepted.")


# --- commands ----------------------------------------------------------------------------


def deploy(c: Cloud, billing_account: str | None = None) -> Deployed:
    t = c.target
    c.say("== Billing")
    account = ensure_billing(c, billing_account)
    c.say("Billing is linked.")
    c.say("== APIs")
    gcloud(c, "services", "enable", *APIS)
    number = project_number(c)
    c.say("== Budget")
    budget = ensure_budget(c, account, number)
    c.say("== Service account")
    ensure_service_account(c)
    c.say(t.service_account)
    c.say("== Secrets")
    token = ensure_secrets(c)
    c.say("== Build role")
    gcloud(
        c,
        "projects",
        "add-iam-policy-binding",
        t.project,
        f"--member={builder_member(number)}",
        "--role=roles/run.builder",
        "--condition=None",
    )
    c.say("== Deploy (Cloud Build takes a few minutes)")
    host = predictable_host(c, number)
    existing = service_url(c)
    hosts = [host] + ([host_of(existing)] if existing and host_of(existing) != host else [])
    deploy_service(c, hosts)
    c.say("== Check")
    check_endpoint(c, host)
    if token:
        check_token(c, host, token)
    url = f"https://{host}{MCP_PATH}"
    c.say("== Done")
    c.say(f"Connector URL: {url}")
    if token:
        show_token(c, token)
        c.say("Then clear the terminal.")
    c.say("Next: add the connector in claude.ai (docs/remote.md, step 2).")
    return Deployed(url=url, token=token, budget=budget)


def require_service(c: Cloud) -> str:
    url = service_url(c)
    if not url:
        raise DeployError(f"{c.target.service} isn't deployed; run `gmail-mcp remote deploy`")
    return url


def rotate(c: Cloud) -> str:
    """A new bearer token, shown before its hash is stored, so no failure can lose it."""
    # A service with no URL never started, so it counts as not deployed, as in require_service.
    deployed = bool(service_url(c))
    if not deployed:
        gcloud(c, "services", "enable", "secretmanager.googleapis.com")
    token, digest = new_bearer_token()
    show_token(c, token)
    put_secret(c, "bearer-sha256", digest)
    if not deployed:
        keep_newest(c, "bearer-sha256")
        c.say("The service isn't deployed yet; `gmail-mcp remote deploy` will use this token.")
        return token
    switch_secret(c, "bearer-sha256")
    host = predictable_host(c, project_number(c))
    check_endpoint(c, host)
    check_token(c, host, token)
    c.say("Remove the connector in claude.ai and add it again with it, then clear the terminal.")
    return token


def link(
    c: Cloud,
    sign_in: SignIn,
    revoke: Revoke,
    client_json: str | None = None,
    billing_account: str | None = None,
    relink: bool = False,
) -> None:
    """Sign in and keep the mailbox's secrets in Secret Manager only; the Keychain isn't used.

    Everything that could fail without a sign-in runs first, so the browser opens only once
    the token can be stored. A token that then can't be stored is revoked.
    """
    t = c.target
    c.say("== Billing and Secret Manager")
    ensure_billing(c, billing_account)
    gcloud(c, "services", "enable", "secretmanager.googleapis.com")

    c.say("== OAuth client")
    stored_client = (secret_value(c, "client") or "").strip()
    chosen = (client_json or "").strip() or stored_client
    if not chosen:
        raise DeployError(
            f"no OAuth client for {t.alias} in Secret Manager: pass --client-file with the "
            "JSON file Google offered when the client was created"
        )
    check_value(t, "client", chosen)
    old = (secret_value(c, "refresh-token") or "").strip()
    if old and not relink:
        raise DeployError(
            f"{t.alias} already has a token in Secret Manager. To sign in again, pass --relink: "
            "it revokes the current token first, so the service fails until the new one is stored"
        )
    changed = []
    if chosen != stored_client:
        put_secret(c, "client", chosen)
        changed.append("client")
    c.say(f"{t.secret('client')}: {'stored' if changed else 'kept'}.")

    c.say("== Sign-in")
    if old:
        if revoke(old):
            c.say("Revoked the previous token at Google.")
        else:
            c.say(
                "Google didn't confirm revoking the previous token (it may have expired "
                "already); check myaccount.google.com/connections."
            )
    try:
        token, address = sign_in(client_from_json(chosen))
    except AuthError as error:
        if not old:
            raise DeployError(str(error)) from None
        raise DeployError(
            f"{error}. The previous token is already revoked, so {t.alias} can't reach Gmail "
            "until a sign-in succeeds: run the same command again"
        ) from None
    try:
        check_value(t, "address", address)
        put_secret(c, "refresh-token", token)
        changed.append("refresh-token")
        if address.strip() != (secret_value(c, "address") or "").strip():
            put_secret(c, "address", address.strip())
            changed.append("address")
    except DeployError as error:
        outcome = (
            "the new token was revoked"
            if revoke(token)
            else "Google didn't confirm revoking the new token: check "
            "myaccount.google.com/connections"
        )
        raise DeployError(f"{error}; {outcome}") from None
    c.say(f"{t.secret('refresh-token')}: stored.")

    if service_url(c):
        for name in changed:
            switch_secret(c, name)
        check_endpoint(c, predictable_host(c, project_number(c)))
        c.say(f"Linked {t.alias} ({t.email}); the service reads the new token.")
    else:
        for name in changed:
            keep_newest(c, name)
        c.say(f"Linked {t.alias} ({t.email}). Next: `gmail-mcp remote deploy`.")


def pull(c: Cloud, backend: store.Backend | ModuleType, replace: bool = False) -> bool:
    """Copy the mailbox's client, token and address from Secret Manager to the Keychain.

    The local server and the deployed one then share one token, as for a mailbox linked with
    `login` and deployed. Nothing is revoked: a second token under the same client, or a
    revoke of the old Keychain token, could end the grant the service runs on. An entry the
    Keychain holds with another value is overwritten only with `replace`, since a client's
    secret may exist nowhere else. Returns True when it wrote, False when the Keychain
    already matched.
    """
    t = c.target
    wanted = {}
    for name in KEYCHAIN_SECRETS:
        value = (secret_value(c, name) or "").strip()
        if not value:
            raise DeployError(
                f"{t.secret(name)} isn't in Secret Manager: link the mailbox with "
                "`gmail-mcp remote link` first"
            )
        try:
            check_value(t, name, value)
        except DeployError as error:
            if name != "client":
                raise
            raise DeployError(
                f"the OAuth client in {t.secret(name)} isn't valid; store it again with "
                "`gmail-mcp remote link --relink --client-file <file>`"
            ) from error
        wanted[name] = value
    try:
        held = {
            "client": store.load_client(t.alias, backend),
            "address": store.load_address(t.alias, backend),
            "refresh-token": store.load_refresh_token(t.alias, backend),
        }
    except keyring.errors.KeyringError as error:
        raise DeployError(
            f"couldn't read {t.alias}'s entries from the Keychain ({type(error).__name__})"
        ) from None
    differing = [name for name, value in held.items() if value and value != wanted[name]]
    if differing and not replace:
        raise DeployError(
            f"the Keychain holds another {' and '.join(differing)} for {t.alias}. To overwrite "
            "them with what Secret Manager holds, pass --replace; nothing is revoked"
        )
    writes = [name for name in ("client", "address", "refresh-token") if held[name] != wanted[name]]
    if not writes:
        c.say(
            f"The Keychain already holds {t.alias}'s entries from Secret Manager; nothing changed."
        )
        return False
    save = {
        "client": store.save_client,
        "address": store.save_address,
        "refresh-token": store.save_refresh_token,
    }
    try:
        for name in writes:  # the token last, so a mailbox is never left with only a token
            save[name](t.alias, wanted[name], backend)
    except keyring.errors.KeyringError as error:
        raise DeployError(
            f"couldn't write {t.alias}/{name} to the Keychain ({type(error).__name__}); it may "
            "hold part of the copy. Run the same command with --replace to complete it"
        ) from None
    c.say(
        f"Copied {t.alias}'s {', '.join(writes)} to the Keychain; the deployed server shares "
        "the token. Next: `gmail-mcp status`, then docs/setup.md from step 4."
    )
    return True


def refresh_token(c: Cloud) -> None:
    require_service(c)
    put_secret(c, "refresh-token", keychain(c, "refresh-token"))
    switch_secret(c, "refresh-token")


def remove(c: Cloud) -> list[str]:
    """Delete what deploy made for this mailbox; return what couldn't be deleted.

    Everything is read first, so a read that fails stops it before anything is deleted, and
    what's already gone is skipped, so it can run again. Cloud Build's build permission stays,
    since every service in the project builds through it.
    """
    t = c.target
    failed: list[str] = []
    number = project_number(c)
    deployed = service_url(c) is not None
    secrets = secret_names(c)
    has_account = service_account_exists(c)
    found = gcloud(c, "billing", "projects", "describe", t.project, "--format=json", check=False)
    account = ((found.json() or {}) if found.ok else {}).get("billingAccountName", "")
    account = account.removeprefix("billingAccounts/")
    budgets = own_budgets(c, account, number) if account else []
    if not found.ok or budgets is None:
        failed.append(f"budget {t.service} (couldn't read billing or budgets)")

    def delete(what: str, present: bool, *args: str) -> None:
        if not present:
            c.say(f"{what}: already gone.")
        elif not gcloud(c, *args, check=False).ok:
            failed.append(what)

    delete(t.service, deployed, "run", "services", "delete", t.service, f"--region={t.region}")
    for name in SECRETS:
        secret = t.secret(name)
        delete(secret, secret in secrets, "secrets", "delete", secret)
    delete(
        t.service_account,
        has_account,
        "iam",
        "service-accounts",
        "delete",
        t.service_account,
    )
    for budget_id in budgets or []:
        delete(
            f"budget {t.service}",
            True,
            "billing",
            "budgets",
            "delete",
            budget_id,
            f"--billing-account={account}",
            f"--billing-project={t.project}",
        )
    c.say(
        "Removed"
        + (f", except: {', '.join(failed)}" if failed else "")
        + ". The project, its OAuth client, Cloud Build's build permission and the images in"
        " Artifact Registry stay."
    )
    return failed
