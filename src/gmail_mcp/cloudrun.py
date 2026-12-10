"""Set up, update, rotate and remove one mailbox's server on Cloud Run, through gcloud.

The owner runs these with `gmail-mcp remote`, signed in to gcloud as the mailbox's address.
Each step reads what exists before changing it, so `deploy` can run again to update. Secret
values reach gcloud on stdin, never as arguments, and are never printed; the one exception is
a new bearer token, shown once for pasting into claude.ai.
"""

import dataclasses
import json
import pathlib
import shlex
import subprocess
import time
from collections.abc import Callable

import httpx2

from .remote import HEALTH_PATH, MCP_PATH, new_bearer_token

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
CHECK_ATTEMPTS = 6
CHECK_PAUSE = 5.0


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
        return json.loads(self.stdout or "null")


# run(argv, input=None, quiet=False) -> Result. `quiet` hides stderr, for reads that may
# fail because something doesn't exist yet.
Runner = Callable[..., Result]
# status(method, url) -> HTTP status, or 0 if no answer came.
Status = Callable[[str, str], int]


@dataclasses.dataclass(frozen=True)
class Target:
    alias: str
    email: str
    project: str
    region: str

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


def subprocess_runner(say: Callable[[str], None]) -> Runner:
    """Run commands for real, showing each one that isn't a quiet read."""

    def run(argv: list[str], input: str | None = None, quiet: bool = False) -> Result:
        if not quiet:
            say("$ " + shlex.join(argv))
        # argv is built here from fixed words and the owner's own options, never from mail.
        done = subprocess.run(  # noqa: S603
            argv,
            input=input,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL if quiet else None,
            text=True,
            check=False,
        )
        return Result(done.returncode, done.stdout)

    return run


def http_status(method: str, url: str) -> int:
    try:
        return httpx2.request(method, url, timeout=20).status_code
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
    t = c.target
    found = gcloud(
        c,
        "run",
        "services",
        "describe",
        t.service,
        f"--region={t.region}",
        "--format=json",
        check=False,
        quiet=True,
    )
    return ((found.json() or {}).get("status") or {}).get("url") if found.ok else None


def host_of(url: str) -> str:
    return url.removeprefix("https://").rstrip("/")


# --- secrets -----------------------------------------------------------------------------


def secret_length(c: Cloud, name: str) -> int:
    """Characters in the secret's latest version, 0 if there is none. Never shown."""
    read = gcloud(
        c,
        "secrets",
        "versions",
        "access",
        "latest",
        f"--secret={c.target.secret(name)}",
        check=False,
        quiet=True,
    )
    return len(read.stdout) if read.ok else 0


def put_secret(c: Cloud, name: str, value: str) -> None:
    """Store the value as the secret's newest version, creating the secret if needed."""
    if not value:
        raise DeployError(f"refusing to store an empty {name}")
    secret = c.target.secret(name)
    if gcloud(c, "secrets", "describe", secret, check=False, quiet=True).ok:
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
    """Read the mailbox's entry from the Keychain; macOS asks the owner first."""
    account = f"{c.target.alias}/{name}"
    read = c.run(["security", "find-generic-password", "-s", "gmail-mcp", "-a", account, "-w"])
    value = read.stdout.rstrip("\n") if read.ok else ""
    if not value:
        raise DeployError(f"couldn't read {account} from the Keychain; was the prompt allowed?")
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


def show_token(c: Cloud, token: str) -> None:
    c.say("Bearer token, shown once: paste it into claude.ai as Authorization: Bearer.")
    c.say(token)


# --- deploy steps ------------------------------------------------------------------------


def ensure_billing(c: Cloud, billing_account: str | None) -> str:
    """Link billing if needed; return the billing account's ID."""
    project = c.target.project
    found = gcloud(c, "billing", "projects", "describe", project, "--format=json", check=False)
    if not found.ok:
        raise DeployError(
            f"{c.target.email} can't read {project}'s billing; is it the project's owner?"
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
    return info["billingAccountName"].removeprefix("billingAccounts/")


def ensure_budget(c: Cloud, billing_account: str) -> bool:
    """A budget of 2 a month in the billing account's currency; warn rather than stop."""
    t = c.target
    common = (f"--billing-account={billing_account}", f"--billing-project={t.project}")
    listed = gcloud(c, "billing", "budgets", "list", *common, "--format=json", check=False)
    if listed.ok and any(b.get("displayName") == t.service for b in listed.json() or []):
        c.say(f"Budget {t.service} exists.")
        return True
    created = gcloud(
        c,
        "billing",
        "budgets",
        "create",
        *common,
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
    if not gcloud(
        c, "iam", "service-accounts", "describe", t.service_account, check=False, quiet=True
    ).ok:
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
        if secret_length(c, name):
            c.say(f"{t.secret(name)}: kept.")
        else:
            put_secret(c, name, keychain(c, name))
            c.say(f"{t.secret(name)}: copied from the Keychain.")
    token = None
    if secret_length(c, "bearer-sha256"):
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
        "--update-env-vars=" + ",".join(f"{k}={v}" for k, v in env.items()),
        "--set-secrets=" + ",".join(mounts),
    )


def check_endpoint(c: Cloud, host: str) -> None:
    """No token must get 401 and the health route 200; a new revision may take a moment."""
    wanted = {("POST", MCP_PATH): 401, ("GET", HEALTH_PATH): 200}
    seen: dict[tuple[str, str], int] = {}
    for attempt in range(CHECK_ATTEMPTS):
        seen = {key: c.status(key[0], f"https://{host}{key[1]}") for key in wanted}
        if seen == wanted:
            c.say(f"Checked https://{host}: no token gets 401, {HEALTH_PATH} gets 200.")
            return
        if attempt < CHECK_ATTEMPTS - 1:
            c.sleep(CHECK_PAUSE)
    got = ", ".join(f"{m} {path} {code or 'no answer'}" for (m, path), code in seen.items())
    raise DeployError(f"https://{host} answered {got}; expected 401 and 200")


# --- commands ----------------------------------------------------------------------------


def deploy(c: Cloud, billing_account: str | None = None) -> Deployed:
    t = c.target
    c.say("== Billing")
    account = ensure_billing(c, billing_account)
    c.say("Billing is linked.")
    c.say("== APIs")
    gcloud(c, "services", "enable", *APIS)
    c.say("== Budget")
    budget = ensure_budget(c, account)
    c.say("== Service account")
    ensure_service_account(c)
    c.say(t.service_account)
    c.say("== Secrets")
    token = ensure_secrets(c)
    c.say("== Build role")
    number = project_number(c)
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
    require_service(c)
    token, digest = new_bearer_token()
    put_secret(c, "bearer-sha256", digest)
    switch_secret(c, "bearer-sha256")
    check_endpoint(c, predictable_host(c, project_number(c)))
    show_token(c, token)
    c.say("Remove the connector in claude.ai and add it again with it, then clear the terminal.")
    return token


def refresh_token(c: Cloud) -> None:
    require_service(c)
    put_secret(c, "refresh-token", keychain(c, "refresh-token"))
    switch_secret(c, "refresh-token")


def remove(c: Cloud) -> list[str]:
    """Delete everything deploy made but the project; return what couldn't be deleted."""
    t = c.target
    failed: list[str] = []

    def attempt(what: str, *args: str) -> None:
        if not gcloud(c, *args, check=False).ok:
            failed.append(what)

    number = project_number(c)
    found = gcloud(c, "billing", "projects", "describe", t.project, "--format=json", check=False)
    account = ((found.json() or {}).get("billingAccountName") or "").removeprefix(
        "billingAccounts/"
    )
    attempt("service", "run", "services", "delete", t.service, f"--region={t.region}")
    for name in SECRETS:
        attempt(t.secret(name), "secrets", "delete", t.secret(name))
    attempt("service account", "iam", "service-accounts", "delete", t.service_account)
    attempt(
        "build role",
        "projects",
        "remove-iam-policy-binding",
        t.project,
        f"--member={builder_member(number)}",
        "--role=roles/run.builder",
        "--condition=None",
    )
    if account:
        common = (f"--billing-account={account}", f"--billing-project={t.project}")
        listed = gcloud(c, "billing", "budgets", "list", *common, "--format=json", check=False)
        for budget in (listed.json() or []) if listed.ok else []:
            if budget.get("displayName") == t.service:
                budget_id = budget["name"].rsplit("/", 1)[1]
                attempt("budget", "billing", "budgets", "delete", budget_id, *common)
    c.say(
        "Removed"
        + (f", except: {', '.join(failed)}" if failed else "")
        + ". The project, its OAuth client and the images in Artifact Registry stay."
    )
    return failed
