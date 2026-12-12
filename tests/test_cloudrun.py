import dataclasses
import os
import pathlib
import subprocess
import sys
import time

import keyring.errors
import pytest
from conftest import MemoryBackend

from gmail_mcp import cli, cloudrun, oauth, remote

EMAIL = "me@example.com"
TARGET = cloudrun.Target(alias="work", email=EMAIL, project="p1", region="europe-west1")
SERVICE = "gmail-mcp-work"
PREDICTABLE = f"{SERVICE}-123456.europe-west1.run.app"
HASHED = f"{SERVICE}-abc123-ew.a.run.app"
KEYCHAIN = {
    "work/client": '{"client_id": "cid", "client_secret": "cs"}\n',
    "work/refresh-token": "1//refresh\n",
    "work/address": f"{EMAIL}\n",
}


@dataclasses.dataclass
class FakeCloud:
    """Plays gcloud and security from in-memory state, and records every call."""

    accounts: list[str] = dataclasses.field(default_factory=lambda: [EMAIL])
    billing: dict | None = dataclasses.field(
        default_factory=lambda: {"billingEnabled": True, "billingAccountName": "billingAccounts/B1"}
    )
    budgets: list[dict] = dataclasses.field(default_factory=list)
    budget_create_fails: bool = False
    service_accounts: set[str] = dataclasses.field(default_factory=set)
    # secret name -> {version: [value, state]}
    secrets: dict[str, dict[int, list]] = dataclasses.field(default_factory=dict)
    service: dict | None = None
    keychain: dict[str, str] = dataclasses.field(default_factory=lambda: dict(KEYCHAIN))
    calls: list[tuple[list[str], str | None]] = dataclasses.field(default_factory=list)
    failing_deletes: set[str] = dataclasses.field(default_factory=set)
    update_fails: bool = False
    # commands, as their leading words, that fail as if gcloud hit a permission or network error
    broken: set[str] = dataclasses.field(default_factory=set)

    def status(self, method, url, token=None):
        """Plays the deployed server: health, the bearer check, then the host check."""
        if not self.service:
            return 0
        if url.endswith("/health"):
            return 200
        if token is None:
            return 401
        secret = f"{SERVICE}-bearer-sha256"
        mount = next(m for m in self.service["mounts"].split(",") if secret in m)
        version = mount.rsplit(":", 1)[1]
        enabled = self.enabled(secret)
        digest = enabled[max(enabled)] if version == "latest" else enabled.get(int(version))
        if remote.token_sha256(token) != digest:
            return 401
        host = url.removeprefix("https://").split("/", 1)[0]
        hosts = self.service["env"].split("GMAIL_MCP_PUBLIC_HOST=", 1)[1].split(",", 1)[0]
        return 406 if host in hosts.split() else 421

    def __call__(self, argv, input=None, quiet=False):
        self.calls.append((argv, input))
        if argv[0] == "security":
            value = self.keychain.get(argv[argv.index("-a") + 1])
            return cloudrun.Result(0, value) if value else cloudrun.Result(44)
        words = [a for a in argv[1:] if not a.startswith("--")]
        flags = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)
        return self.gcloud(words, flags, input)

    def gcloud(self, words, flags, input):
        ok, fail = cloudrun.Result(0), cloudrun.Result(1)
        if any(" ".join(words).startswith(prefix) for prefix in self.broken):
            return fail
        match words:
            case ["run", "services", "list"]:
                found = [self.service] if self.service else []
                return self.json(
                    [{"metadata": {"name": SERVICE}, "status": {"url": s["url"]}} for s in found]
                )
            case ["secrets", "list"]:
                return self.json([{"name": f"projects/1/secrets/{n}"} for n in self.secrets])
            case ["iam", "service-accounts", "list"]:
                return self.json([{"email": e} for e in self.service_accounts])
            case ["auth", "list"]:
                return self.json([{"account": a} for a in self.accounts])
            case ["billing", "projects", "describe", _]:
                return self.json(self.billing) if self.billing else fail
            case ["billing", "projects", "link", _]:
                self.billing = {
                    "billingEnabled": True,
                    "billingAccountName": f"billingAccounts/{flags['billing-account']}",
                }
                return ok
            case ["billing", "budgets", "list"]:
                return self.json(self.budgets)
            case ["billing", "budgets", "create"]:
                if self.budget_create_fails:
                    return fail
                # the API keeps the project as its number
                self.budgets.append(
                    {
                        "name": "billingAccounts/B1/budgets/42",
                        "displayName": flags["display-name"],
                        "budgetFilter": {"projects": ["projects/123456"]},
                    }
                )
                return ok
            case ["billing", "budgets", "delete", budget_id]:
                self.budgets = [b for b in self.budgets if not b["name"].endswith(budget_id)]
                return ok
            case ["projects", "describe", _]:
                return self.json({"projectNumber": "123456"})
            case ["iam", "service-accounts", "describe", email]:
                return ok if email in self.service_accounts else fail
            case ["iam", "service-accounts", "create", name]:
                self.service_accounts.add(f"{name}@p1.iam.gserviceaccount.com")
                return ok
            case ["secrets", "describe", name]:
                return ok if name in self.secrets else fail
            case ["secrets", "create", name]:
                self.secrets[name] = {1: [input, "ENABLED"]}
                return ok
            case ["secrets", "versions", "add", name]:
                versions = self.secrets[name]
                versions[max(versions) + 1] = [input, "ENABLED"]
                return ok
            case ["secrets", "versions", "access", "latest"]:
                enabled = self.enabled(flags["secret"])
                return cloudrun.Result(0, enabled[max(enabled)]) if enabled else fail
            case ["secrets", "versions", "list", name]:
                names = [
                    {"name": f"projects/1/secrets/{name}/versions/{v}"} for v in self.enabled(name)
                ]
                return self.json(names)
            case ["secrets", "versions", "destroy", version]:
                self.secrets[flags["secret"]][int(version)][1] = "DESTROYED"
                return ok
            case ["secrets", "delete", name]:
                return self.delete(name, lambda: self.secrets.pop(name, None))
            case ["run", "services", "describe", _]:
                return self.json({"status": {"url": self.service["url"]}}) if self.service else fail
            case ["run", "deploy", _]:
                url = self.service["url"] if self.service else f"https://{PREDICTABLE}"
                self.service = {
                    "url": url,
                    "env": flags["update-env-vars"],
                    "mounts": flags["set-secrets"],
                }
                return ok
            case ["run", "services", "update", _]:
                if self.update_fails:
                    return fail
                name = flags["update-secrets"].split("=", 1)[0]
                mounts = [m for m in self.service["mounts"].split(",") if not m.startswith(name)]
                self.service["mounts"] = ",".join([*mounts, flags["update-secrets"]])
                return ok
            case ["run", "services", "delete", _]:
                return self.delete("service", lambda: setattr(self, "service", None))
            case ["iam", "service-accounts", "delete", email]:
                return self.delete("service account", lambda: self.service_accounts.discard(email))
            case _:
                return ok

    def enabled(self, name):
        versions = self.secrets.get(name, {})
        return {v: value for v, (value, state) in versions.items() if state == "ENABLED"}

    def delete(self, what, action):
        if what in self.failing_deletes:
            return cloudrun.Result(1)
        action()
        return cloudrun.Result(0)

    @staticmethod
    def json(value):
        import json

        return cloudrun.Result(0, json.dumps(value))

    def gcloud_calls(self, *prefix):
        return [argv for argv, _ in self.calls if argv[1 : 1 + len(prefix)] == list(prefix)]


def looks_like_token(line):
    return len(line) == 43 and " " not in line  # secrets.token_urlsafe(32)


def make_cloud(fake, status=None):
    said: list[str] = []
    sleeps: list[float] = []
    cloud = cloudrun.Cloud(
        TARGET,
        run=fake,
        status=status or fake.status,
        say=said.append,
        source=pathlib.Path("/src/gmail-mcp"),
        sleep=sleeps.append,
    )
    return cloud, said, sleeps


def deployed_fake():
    fake = FakeCloud()
    cloud, _, _ = make_cloud(fake)
    cloudrun.deploy(cloud)
    fake.calls.clear()
    return fake


def test_first_deploy_creates_everything_and_shows_the_token_once_made():
    fake = FakeCloud()
    cloud, said, _ = make_cloud(fake)
    result = cloudrun.deploy(cloud)

    assert result.url == f"https://{PREDICTABLE}/mcp"
    assert result.budget
    assert fake.secrets[f"{SERVICE}-bearer-sha256"][1][0] == remote.token_sha256(result.token)
    assert fake.secrets[f"{SERVICE}-client"][1][0] == '{"client_id": "cid", "client_secret": "cs"}'
    assert fake.secrets[f"{SERVICE}-address"][1][0] == EMAIL
    assert f"{SERVICE}@p1.iam.gserviceaccount.com" in fake.service_accounts
    assert f"GMAIL_MCP_PUBLIC_HOST={PREDICTABLE}," in fake.service["env"]
    assert f"/secrets/bearer-sha256/value={SERVICE}-bearer-sha256:latest" in fake.service["mounts"]
    # the token is shown as soon as it's made, so an interrupted run doesn't lose it
    assert said.count(result.token) == 2
    assert said.index(result.token) < said.index("== Build role")


def test_every_gcloud_call_acts_as_the_mailbox_without_prompts():
    fake = FakeCloud()
    cloudrun.deploy(make_cloud(fake)[0])
    for argv, _ in fake.calls:
        if argv[0] == "gcloud" and argv[1:3] != ["auth", "list"]:
            assert argv[-3:] == ["--project=p1", f"--account={EMAIL}", "--quiet"], argv


def test_secret_values_go_on_stdin_never_in_arguments():
    fake = FakeCloud()
    result = cloudrun.deploy(make_cloud(fake)[0])
    # the address is the --account too, so only the client and refresh token are secret
    values = [KEYCHAIN["work/client"].strip(), KEYCHAIN["work/refresh-token"].strip()] + [
        result.token,
        remote.token_sha256(result.token),
    ]
    for argv, _ in fake.calls:
        joined = " ".join(argv)
        assert not any(value in joined for value in values), argv


def test_second_deploy_keeps_secrets_and_token_and_answers_the_existing_url():
    fake = deployed_fake()
    fake.service["url"] = f"https://{HASHED}"
    cloud, said, _ = make_cloud(fake)
    result = cloudrun.deploy(cloud)

    assert result.token is None
    assert not fake.gcloud_calls("secrets", "create")
    assert not fake.gcloud_calls("secrets", "versions", "add")
    assert not fake.gcloud_calls("billing", "budgets", "create")
    assert not [argv for argv, _ in fake.calls if argv[0] == "security"]
    assert f"GMAIL_MCP_PUBLIC_HOST={PREDICTABLE} {HASHED}," in fake.service["env"]
    assert result.url == f"https://{PREDICTABLE}/mcp"


def test_an_empty_secret_is_copied_again():
    fake = deployed_fake()
    fake.secrets[f"{SERVICE}-client"][1] = ["", "ENABLED"]
    cloudrun.deploy(make_cloud(fake)[0])
    assert fake.enabled(f"{SERVICE}-client") == {
        1: "",
        2: '{"client_id": "cid", "client_secret": "cs"}',
    }


def test_a_refused_keychain_read_stops_before_storing_or_deploying():
    fake = FakeCloud(keychain={})
    with pytest.raises(cloudrun.DeployError, match="Keychain"):
        cloudrun.deploy(make_cloud(fake)[0])
    assert not fake.secrets
    assert not fake.gcloud_calls("run", "deploy")


def test_not_signed_in_names_the_login_command():
    with pytest.raises(cloudrun.DeployError, match=f"gcloud auth login {EMAIL}"):
        cloudrun.check_signed_in(make_cloud(FakeCloud(accounts=["other@example.org"]))[0])


def test_unreadable_billing_names_a_rate_limit_and_the_owner_as_causes():
    with pytest.raises(cloudrun.DeployError) as refused:
        cloudrun.deploy(make_cloud(FakeCloud(billing=None))[0])

    message = str(refused.value)
    assert "its error is above" in message
    assert "429" in message and "again in a minute" in message
    assert f"is {EMAIL} the project's owner?" in message


def test_unlinked_billing_needs_a_billing_account_then_links_it():
    unlinked = {"billingEnabled": False}
    with pytest.raises(cloudrun.DeployError, match="--billing-account"):
        cloudrun.deploy(make_cloud(FakeCloud(billing=dict(unlinked)))[0])
    fake = FakeCloud(billing=dict(unlinked))
    cloudrun.deploy(make_cloud(fake)[0], billing_account="B2")
    assert fake.gcloud_calls("billing", "projects", "link")
    assert "--billing-account=B2" in fake.gcloud_calls("billing", "budgets", "create")[0]


def test_a_failed_budget_warns_and_the_deploy_carries_on():
    fake = FakeCloud(budget_create_fails=True)
    cloud, said, _ = make_cloud(fake)
    assert not cloudrun.deploy(cloud).budget
    assert any(line.startswith("warning: couldn't create the budget") for line in said)
    assert fake.gcloud_calls("run", "deploy")


def test_the_check_waits_for_a_new_revision():
    fake = FakeCloud()
    starting = iter([True, True])

    def warming(method, url, token=None):
        return 0 if next(starting, False) else fake.status(method, url, token)

    cloud, said, sleeps = make_cloud(fake, status=warming)
    cloudrun.deploy(cloud)
    assert sleeps == [cloudrun.CHECK_PAUSE]
    assert "Checked: the new token is accepted." in said


def test_the_check_fails_after_its_attempts():
    cloud, _, sleeps = make_cloud(FakeCloud(), status=lambda method, url: 404)
    with pytest.raises(cloudrun.DeployError, match="GET /health 404"):
        cloudrun.deploy(cloud)
    assert len(sleeps) == cloudrun.CHECK_ATTEMPTS - 1


def test_rotate_pins_the_new_hash_and_destroys_the_old_one():
    fake = deployed_fake()
    old = fake.secrets[f"{SERVICE}-bearer-sha256"][1][0]
    cloud, said, _ = make_cloud(fake)
    token = cloudrun.rotate(cloud)

    versions = fake.secrets[f"{SERVICE}-bearer-sha256"]
    assert versions[1] == [old, "DESTROYED"]
    assert versions[2] == [remote.token_sha256(token), "ENABLED"]
    assert f"/secrets/bearer-sha256/value={SERVICE}-bearer-sha256:2" in fake.service["mounts"]
    assert fake.status("POST", f"https://{PREDICTABLE}/mcp", token) == 406
    assert "Checked: the new token is accepted." in said


def test_rotate_shows_the_token_before_anything_can_fail():
    fake = deployed_fake()
    fake.update_fails = True
    cloud, said, _ = make_cloud(fake)
    with pytest.raises(cloudrun.DeployError):
        cloudrun.rotate(cloud)
    stored = fake.enabled(f"{SERVICE}-bearer-sha256")[2]
    shown = [line for line in said if remote.token_sha256(line) == stored]
    assert len(shown) == 1


def test_rotate_before_a_deploy_stores_a_token_for_it():
    fake = FakeCloud()
    cloud, said, _ = make_cloud(fake)
    token = cloudrun.rotate(cloud)
    assert fake.enabled(f"{SERVICE}-bearer-sha256") == {1: remote.token_sha256(token)}
    assert not fake.gcloud_calls("run", "services", "update")
    assert cloudrun.deploy(make_cloud(fake)[0]).token is None
    assert fake.status("POST", f"https://{PREDICTABLE}/mcp", token) == 406


def test_rotate_fails_if_the_server_refuses_its_host():
    fake = deployed_fake()
    fake.service["env"] = fake.service["env"].replace(PREDICTABLE, HASHED)
    with pytest.raises(cloudrun.DeployError, match="doesn't answer to"):
        cloudrun.rotate(make_cloud(fake)[0])


def test_refresh_token_copies_the_keychain_and_switches_to_it():
    fake = deployed_fake()
    fake.keychain["work/refresh-token"] = "1//relinked\n"
    cloudrun.refresh_token(make_cloud(fake)[0])
    assert fake.enabled(f"{SERVICE}-refresh-token") == {2: "1//relinked"}
    assert fake.service["mounts"].endswith(f"{SERVICE}-refresh-token:2")


def test_remove_deletes_what_deploy_made_and_reports_failures():
    fake = deployed_fake()
    fake.failing_deletes = {"service account"}
    cloud, said, _ = make_cloud(fake)
    account = f"{SERVICE}@p1.iam.gserviceaccount.com"
    assert cloudrun.remove(cloud) == [account]
    assert fake.service is None
    assert not fake.secrets
    assert not fake.budgets
    assert fake.gcloud_calls("billing", "budgets", "delete")[0][4] == "42"
    assert not fake.gcloud_calls("projects", "remove-iam-policy-binding")
    assert f"except: {account}" in said[-1]


def test_remove_runs_again_after_a_partial_failure():
    fake = deployed_fake()
    fake.failing_deletes = {"service account"}
    cloudrun.remove(make_cloud(fake)[0])
    fake.failing_deletes = set()
    fake.calls.clear()
    cloud, said, _ = make_cloud(fake)
    assert cloudrun.remove(cloud) == []
    assert sum(line.endswith("already gone.") for line in said) == 5
    deletes = [argv for argv, _ in fake.calls if "delete" in argv]
    assert [argv[1:3] for argv in deletes] == [["iam", "service-accounts"]]


def test_remove_leaves_another_projects_budget_of_the_same_name():
    fake = deployed_fake()
    other = {
        "name": "billingAccounts/B1/budgets/99",
        "displayName": SERVICE,
        "budgetFilter": {"projects": ["projects/777"]},
    }
    fake.budgets.append(other)
    cloudrun.remove(make_cloud(fake)[0])
    assert fake.budgets == [other]


def test_remote_commands_parse_their_options():
    args = cli.parser().parse_args(
        ["remote", "deploy", "--alias", "work", "--email", EMAIL, "--project", "p1"]
        + ["--region", "europe-west1", "--billing-account", "B1"]
    )
    assert (args.action, args.billing_account, args.fn) == ("deploy", "B1", cli.cmd_remote)
    args = cli.parser().parse_args(
        ["remote", "remove", "--alias", "work", "--email", EMAIL, "--project", "p1"]
        + ["--region", "r", "--yes"]
    )
    assert (args.action, args.yes) == ("remove", True)


def test_a_keychain_address_that_isnt_the_mailbox_is_refused():
    fake = FakeCloud()
    fake.keychain["work/address"] = "someone@example.org\n"
    with pytest.raises(cloudrun.DeployError, match="not me@example.com"):
        cloudrun.deploy(make_cloud(fake)[0])
    assert f"{SERVICE}-address" not in fake.secrets


def test_a_keychain_client_that_isnt_valid_is_refused():
    fake = FakeCloud()
    fake.keychain["work/client"] = "not json"
    with pytest.raises(cloudrun.DeployError, match="import-client"):
        cloudrun.deploy(make_cloud(fake)[0])
    assert not fake.secrets


def test_an_alias_too_long_for_a_service_account_is_refused():
    with pytest.raises(cloudrun.DeployError, match="longer than 20"):
        cloudrun.Target(alias="a" * 21, email=EMAIL, project="p1", region="r")


def test_output_that_isnt_json_is_a_deploy_error():
    with pytest.raises(cloudrun.DeployError, match="JSON"):
        cloudrun.Result(0, "Listed 0 items.").json()


def test_remote_refuses_to_run_without_a_terminal(monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    args = cli.parser().parse_args(
        ["remote", "deploy", "--alias", "work", "--email", EMAIL, "--project", "p1"]
        + ["--region", "r"]
    )
    with pytest.raises(SystemExit, match="terminal"):
        args.fn(args)


def test_a_failed_lookup_is_an_error_not_a_missing_service():
    fake = deployed_fake()
    fake.broken = {"run services list"}
    cloud, said, _ = make_cloud(fake)
    with pytest.raises(cloudrun.DeployError, match="run services list"):
        cloudrun.rotate(cloud)
    assert fake.enabled(f"{SERVICE}-bearer-sha256").keys() == {1}
    assert not any(looks_like_token(line) for line in said)


def test_remove_stops_before_deleting_if_a_read_fails():
    fake = deployed_fake()
    fake.broken = {"secrets list"}
    with pytest.raises(cloudrun.DeployError):
        cloudrun.remove(make_cloud(fake)[0])
    assert not [argv for argv, _ in fake.calls if "delete" in argv]
    assert fake.service is not None


def test_remove_without_billing_linked_has_no_budget_to_fail_on():
    fake = deployed_fake()
    fake.billing = {"billingEnabled": False}
    assert cloudrun.remove(make_cloud(fake)[0]) == []


def test_remove_reports_a_budget_it_couldnt_check():
    fake = deployed_fake()
    fake.broken = {"billing budgets list"}
    assert cloudrun.remove(make_cloud(fake)[0]) == [
        f"budget {SERVICE} (couldn't read billing or budgets)"
    ]


@pytest.mark.parametrize(
    ("code", "accepted"),
    [
        (406, True),
        (400, True),
        (200, False),
        (401, False),
        (403, False),
        (404, False),
        (421, False),
        (500, False),
        (503, False),
        (0, False),
    ],
)
def test_only_a_request_error_counts_as_the_token_accepted(code, accepted):
    assert cloudrun.token_accepted(code) is accepted


def test_the_token_check_retries_a_starting_revision_then_fails_on_errors():
    fake = deployed_fake()
    answers = iter([503, 503])

    def starting(method, url, token=None):
        if token is None:
            return fake.status(method, url, token)
        return next(answers, None) or fake.status(method, url, token)

    cloud, said, sleeps = make_cloud(fake, status=starting)
    cloudrun.rotate(cloud)
    assert len(sleeps) == 2

    cloud, _, _ = make_cloud(
        fake, status=lambda method, url, token=None: 503 if token else fake.status(method, url)
    )
    with pytest.raises(cloudrun.DeployError, match=r"didn't accept the new token \(503\)"):
        cloudrun.rotate(cloud)


def test_rotating_twice_before_a_deploy_keeps_only_the_last_hash():
    fake = FakeCloud()
    cloudrun.rotate(make_cloud(fake)[0])
    token = cloudrun.rotate(make_cloud(fake)[0])
    assert fake.enabled(f"{SERVICE}-bearer-sha256") == {2: remote.token_sha256(token)}
    assert fake.gcloud_calls("services", "enable", "secretmanager.googleapis.com")


def test_a_stored_address_that_isnt_the_mailbox_stops_a_redeploy():
    fake = deployed_fake()
    fake.secrets[f"{SERVICE}-address"][2] = ["someone@example.org", "ENABLED"]
    with pytest.raises(cloudrun.DeployError, match="stored address"):
        cloudrun.deploy(make_cloud(fake)[0])
    assert not fake.gcloud_calls("run", "deploy")


def test_rotate_treats_a_service_that_never_started_as_not_deployed():
    fake = deployed_fake()
    fake.service["url"] = ""
    cloud, said, _ = make_cloud(fake)

    token = cloudrun.rotate(cloud)

    assert not fake.gcloud_calls("run", "services", "update")
    assert remote.token_sha256(token) in fake.enabled(f"{SERVICE}-bearer-sha256").values()
    assert any("isn't deployed yet" in line for line in said)
    with pytest.raises(cloudrun.DeployError, match="isn't deployed"):
        cloudrun.refresh_token(cloud)


CLIENT_JSON = '{"client_id": "cid", "client_secret": "cs"}'


def linker(refresh="1//linked", address=EMAIL, revoked=True):
    """A fake sign-in and revoke that record, in order, what they were asked to do."""
    events: list[tuple[str, str]] = []

    def sign_in(client):
        events.append(("sign-in", client.client_id))
        return refresh, address

    def revoke(old):
        events.append(("revoke", old))
        return revoked

    return sign_in, revoke, events


def secret_arguments(fake):
    return " ".join(word for argv, _ in fake.calls for word in argv)


def test_link_stores_the_secrets_in_secret_manager_and_never_reads_the_keychain():
    fake = FakeCloud(keychain={})
    cloud, said, _ = make_cloud(fake)
    sign_in, revoke, events = linker()

    cloudrun.link(cloud, sign_in, revoke, client_json=CLIENT_JSON)

    assert fake.enabled(f"{SERVICE}-client") == {1: CLIENT_JSON}
    assert fake.enabled(f"{SERVICE}-refresh-token") == {1: "1//linked"}
    assert fake.enabled(f"{SERVICE}-address") == {1: EMAIL}
    assert events == [("sign-in", "cid")]
    assert not [argv for argv, _ in fake.calls if argv[0] == "security"]
    assert "1//linked" not in secret_arguments(fake) and '"cs"' not in secret_arguments(fake)
    assert not fake.gcloud_calls("run", "deploy")
    assert not fake.gcloud_calls("run", "services", "update")
    assert any("remote deploy" in line for line in said)


def test_link_stores_the_client_before_the_browser_opens():
    fake = FakeCloud(keychain={})
    order = []
    sign_in, revoke, _ = linker()

    def watched(client):
        order.append(sorted(fake.secrets))
        return sign_in(client)

    cloudrun.link(make_cloud(fake)[0], watched, revoke, client_json=CLIENT_JSON)
    assert order == [[f"{SERVICE}-client"]]


def test_link_without_a_client_stops_before_sign_in():
    fake = FakeCloud(keychain={})
    sign_in, revoke, events = linker()
    with pytest.raises(cloudrun.DeployError, match="--client-file"):
        cloudrun.link(make_cloud(fake)[0], sign_in, revoke)
    assert events == []


def test_link_with_unreadable_billing_stops_before_sign_in():
    fake = FakeCloud(keychain={}, billing=None)
    sign_in, revoke, events = linker()
    with pytest.raises(cloudrun.DeployError, match="billing"):
        cloudrun.link(make_cloud(fake)[0], sign_in, revoke, client_json=CLIENT_JSON)
    assert events == [] and not fake.secrets


def test_link_refuses_to_replace_a_stored_token_without_relink():
    fake = deployed_fake()
    sign_in, revoke, events = linker()
    with pytest.raises(cloudrun.DeployError, match="--relink"):
        cloudrun.link(make_cloud(fake)[0], sign_in, revoke)
    assert events == []
    assert fake.enabled(f"{SERVICE}-refresh-token") == {1: "1//refresh"}


def test_relink_revokes_the_old_token_first_and_moves_the_service_to_the_new_one():
    fake = deployed_fake()
    cloud, said, _ = make_cloud(fake)
    sign_in, revoke, events = linker(refresh="1//relinked")

    cloudrun.link(cloud, sign_in, revoke, relink=True)

    assert events == [("revoke", "1//refresh"), ("sign-in", "cid")]
    versions = fake.secrets[f"{SERVICE}-refresh-token"]
    assert versions[1][1] == "DESTROYED" and versions[2] == ["1//relinked", "ENABLED"]
    assert f"{SERVICE}-refresh-token:2" in fake.service["mounts"]
    assert len(fake.secrets[f"{SERVICE}-client"]) == 1
    assert len(fake.secrets[f"{SERVICE}-address"]) == 1
    assert not [argv for argv, _ in fake.calls if argv[0] == "security"]
    assert any("Checked" in line for line in said)


def test_relink_before_a_deploy_keeps_only_the_new_token():
    fake = FakeCloud(keychain={})
    sign_in, revoke, _ = linker(refresh="1//first")
    cloudrun.link(make_cloud(fake)[0], sign_in, revoke, client_json=CLIENT_JSON)
    sign_in, revoke, events = linker(refresh="1//second")

    cloudrun.link(make_cloud(fake)[0], sign_in, revoke, relink=True)

    assert events == [("revoke", "1//first"), ("sign-in", "cid")]
    assert fake.enabled(f"{SERVICE}-refresh-token") == {2: "1//second"}
    assert not fake.gcloud_calls("run", "services", "update")


def test_a_token_that_cant_be_stored_is_revoked():
    fake = deployed_fake()
    fake.broken = {"secrets versions add"}
    sign_in, revoke, events = linker(refresh="1//lost")
    with pytest.raises(cloudrun.DeployError, match="was revoked"):
        cloudrun.link(make_cloud(fake)[0], sign_in, revoke, relink=True)
    assert events[-1] == ("revoke", "1//lost")


def test_a_sign_in_for_another_address_is_not_stored():
    fake = FakeCloud(keychain={})
    sign_in, revoke, events = linker(address="someone@example.org")
    with pytest.raises(cloudrun.DeployError, match="not me@example.com"):
        cloudrun.link(make_cloud(fake)[0], sign_in, revoke, client_json=CLIENT_JSON)
    assert f"{SERVICE}-refresh-token" not in fake.secrets
    assert events[-1] == ("revoke", "1//linked")


def test_deploy_after_link_copies_nothing_from_the_keychain():
    fake = FakeCloud(keychain={})
    sign_in, revoke, _ = linker()
    cloudrun.link(make_cloud(fake)[0], sign_in, revoke, client_json=CLIENT_JSON)

    deployed = cloudrun.deploy(make_cloud(fake)[0])

    assert deployed.token
    assert not [argv for argv, _ in fake.calls if argv[0] == "security"]
    assert fake.enabled(f"{SERVICE}-refresh-token") == {1: "1//linked"}


def test_a_secret_in_neither_place_names_remote_link():
    with pytest.raises(cloudrun.DeployError, match="gmail-mcp remote link"):
        cloudrun.deploy(make_cloud(FakeCloud(keychain={}))[0])


def test_a_missing_program_is_a_failed_command_not_a_crash():
    run = cloudrun.subprocess_runner(lambda _line: None)
    assert not run(["gmail-mcp-no-such-program"], quiet=True).ok


def test_remote_link_parses_its_options():
    args = cli.parser().parse_args(
        ["remote", "link", "--alias", "work", "--email", EMAIL, "--project", "p1"]
        + ["--region", "r", "--client-file", "c.json", "--billing-account", "B1", "--relink"]
    )
    assert (args.action, args.client_file, args.billing_account, args.relink) == (
        "link",
        "c.json",
        "B1",
        True,
    )


def refusing_sign_in(_client):
    raise oauth.AuthError("Google refused the sign-in: access_denied")


def test_a_refused_sign_in_after_a_revoke_says_the_mailbox_is_down_and_to_run_again():
    fake = deployed_fake()
    _, revoke, events = linker()
    with pytest.raises(cloudrun.DeployError) as raised:
        cloudrun.link(make_cloud(fake)[0], refusing_sign_in, revoke, relink=True)
    message = str(raised.value)
    assert "access_denied" in message
    assert "already revoked" in message and "run the same command again" in message
    assert events == [("revoke", "1//refresh")]
    assert fake.enabled(f"{SERVICE}-refresh-token") == {1: "1//refresh"}


def test_a_refused_first_sign_in_has_nothing_revoked_to_mention():
    fake = FakeCloud(keychain={})
    _, revoke, events = linker()
    with pytest.raises(cloudrun.DeployError) as raised:
        cloudrun.link(make_cloud(fake)[0], refusing_sign_in, revoke, client_json=CLIENT_JSON)
    assert "access_denied" in str(raised.value) and "revoked" not in str(raised.value)
    assert events == []


CHILD = (
    "import sys; data = sys.stdin.read() if len(sys.argv) > 1 else ''; "
    "print('step one', file=sys.stderr); print('tty' if sys.stderr.isatty() else 'plain', "
    "file=sys.stderr); print('out:' + data); sys.exit(3)"
)


def test_a_command_s_progress_comes_through_a_pipe_so_it_is_plain_lines(capsys):
    said = []
    run = cloudrun.subprocess_runner(said.append)

    result = run([sys.executable, "-c", CHILD, "stdin"], input="secret")

    assert (result.code, result.stdout) == (3, "out:secret\n")
    assert capsys.readouterr().err == "step one\nplain\n"
    assert len(said) == 1 and "secret" not in said[0]


def test_a_quiet_command_shows_nothing_and_a_missing_program_is_127(capsys):
    said = []
    run = cloudrun.subprocess_runner(said.append)

    assert run([sys.executable, "-c", CHILD], quiet=True).stdout == "out:\n"
    assert run(["no-such-program-gmail-mcp"]).code == 127
    assert run(["no-such-program-gmail-mcp"], quiet=True).code == 127
    assert capsys.readouterr().err == ""
    assert said == ["$ no-such-program-gmail-mcp"]


def open_descriptors() -> int:
    return len(os.listdir("/dev/fd"))


def test_a_program_that_cannot_start_raises_and_leaves_no_descriptor_open(tmp_path):
    not_a_program = tmp_path / "data.txt"
    not_a_program.write_text("x")
    run = cloudrun.subprocess_runner(lambda _line: None)
    before = open_descriptors()

    for _ in range(5):
        with pytest.raises(PermissionError):
            run([str(not_a_program)])
        assert run(["no-such-program-gmail-mcp"]).code == 127

    assert open_descriptors() == before


def test_progress_is_shown_as_it_arrives_not_only_at_the_end_of_a_line(monkeypatch):
    """gcloud prints a stage's name, then a dot at a time, and ends the line when it is done."""
    shown = []

    class Recorder:
        def write(self, text):
            shown.append((text, time.monotonic()))

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stderr", Recorder())
    child = (
        "import sys, time; sys.stderr.write('Building'); sys.stderr.flush(); time.sleep(0.6); "
        "sys.stderr.write('.done\\n')"
    )
    cloudrun.subprocess_runner(lambda _line: None)([sys.executable, "-c", child])

    assert "".join(text for text, _ in shown) == "Building.done\n"
    assert shown[-1][1] - shown[0][1] > 0.3


def test_an_interrupt_stops_the_command_and_does_not_wait_for_it(monkeypatch):
    started = []
    real_popen = subprocess.Popen

    class Interrupted(real_popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            started.append(self)

        def communicate(self, *_args, **_kwargs):
            raise KeyboardInterrupt

    monkeypatch.setattr(subprocess, "Popen", Interrupted)
    run = cloudrun.subprocess_runner(lambda _line: None)
    began = time.monotonic()

    with pytest.raises(KeyboardInterrupt):
        run([sys.executable, "-c", "import time; time.sleep(30)"])

    assert time.monotonic() - began < 5
    assert started[0].poll() is not None


def test_a_deploy_limits_how_many_requests_an_instance_takes_at_once():
    fake = FakeCloud()
    cloudrun.deploy(make_cloud(fake)[0])

    (deploy,) = fake.gcloud_calls("run", "deploy")

    assert "--concurrency=4" in deploy
    assert "--max-instances=2" in deploy


def linked_fake(address=EMAIL):
    """Secret Manager after `remote link`, with nothing in the Keychain."""
    fake = FakeCloud(keychain={})
    sign_in, revoke, _ = linker(address=address)
    cloudrun.link(make_cloud(fake)[0], sign_in, revoke, client_json=CLIENT_JSON)
    fake.calls.clear()
    return fake


def keychain_of(backend):
    return {user: value for (_, user), value in backend.items.items()}


def test_pull_copies_the_three_secrets_to_the_keychain_and_changes_nothing_in_the_cloud():
    fake = linked_fake()
    before = {name: dict(versions) for name, versions in fake.secrets.items()}
    backend = MemoryBackend()
    cloud, said, _ = make_cloud(fake)

    assert cloudrun.pull(cloud, backend) is True

    assert keychain_of(backend) == {
        "work/client": CLIENT_JSON,
        "work/refresh-token": "1//linked",
        "work/address": EMAIL,
    }
    assert {name: dict(versions) for name, versions in fake.secrets.items()} == before
    assert not [argv for argv, _ in fake.calls if argv[0] == "security"]
    assert "1//linked" not in secret_arguments(fake) and '"cs"' not in secret_arguments(fake)
    assert not [argv for argv, _ in fake.calls if argv[1] in ("run", "billing")]
    assert not [line for line in said if "1//linked" in line or '"cs"' in line]
    assert any("gmail-mcp status" in line for line in said)


def test_pull_after_a_deploy_from_the_keychain_works_on_another_machine():
    backend = MemoryBackend()
    cloudrun.pull(make_cloud(deployed_fake())[0], backend)
    assert keychain_of(backend)["work/refresh-token"] == "1//refresh"


def test_pull_without_a_linked_mailbox_names_remote_link_and_writes_nothing():
    backend = MemoryBackend()
    with pytest.raises(cloudrun.DeployError, match="gmail-mcp remote link"):
        cloudrun.pull(make_cloud(FakeCloud(keychain={}))[0], backend)
    assert backend.items == {}


def test_pull_refuses_an_address_for_another_mailbox_and_writes_nothing():
    fake = linked_fake()
    fake.secrets[f"{SERVICE}-address"] = {1: ["other@example.com", "ENABLED"]}
    backend = MemoryBackend()
    with pytest.raises(cloudrun.DeployError, match="other@example.com"):
        cloudrun.pull(make_cloud(fake)[0], backend)
    assert backend.items == {}


def test_pull_refuses_to_overwrite_another_token_without_replace():
    fake = linked_fake()
    backend = MemoryBackend({("gmail-mcp", "work/refresh-token"): "1//older"})
    with pytest.raises(cloudrun.DeployError, match="refresh-token.*--replace"):
        cloudrun.pull(make_cloud(fake)[0], backend)
    assert keychain_of(backend) == {"work/refresh-token": "1//older"}


def test_pull_refuses_to_overwrite_another_client_without_replace():
    other = '{"client_id": "other", "client_secret": "only-copy"}'
    backend = MemoryBackend({("gmail-mcp", "work/client"): other})
    with pytest.raises(cloudrun.DeployError, match="client.*--replace"):
        cloudrun.pull(make_cloud(linked_fake())[0], backend)
    assert keychain_of(backend) == {"work/client": other}


def test_pull_with_replace_overwrites_every_entry_and_revokes_nothing():
    fake = linked_fake()
    backend = MemoryBackend(
        {
            ("gmail-mcp", "work/client"): '{"client_id": "other", "client_secret": "x"}',
            ("gmail-mcp", "work/address"): "old@example.com",
            ("gmail-mcp", "work/refresh-token"): "1//older",
        }
    )

    assert cloudrun.pull(make_cloud(fake)[0], backend, replace=True) is True

    assert keychain_of(backend) == {
        "work/client": CLIENT_JSON,
        "work/refresh-token": "1//linked",
        "work/address": EMAIL,
    }
    assert all("revoke" not in " ".join(argv) for argv, _ in fake.calls)


def test_pull_of_entries_the_keychain_already_holds_writes_nothing():
    held = {
        ("gmail-mcp", "work/client"): CLIENT_JSON,
        ("gmail-mcp", "work/address"): EMAIL,
        ("gmail-mcp", "work/refresh-token"): "1//linked",
    }
    backend = MemoryBackend(held)
    cloud, said, _ = make_cloud(linked_fake())

    assert cloudrun.pull(cloud, backend) is False

    assert backend.items == held
    assert any("nothing changed" in line for line in said)


def test_pull_with_the_same_token_fills_in_a_missing_address():
    backend = MemoryBackend({("gmail-mcp", "work/refresh-token"): "1//linked"})
    assert cloudrun.pull(make_cloud(linked_fake())[0], backend) is True
    assert keychain_of(backend)["work/address"] == EMAIL
    assert keychain_of(backend)["work/client"] == CLIENT_JSON


class FailingBackend(MemoryBackend):
    def __init__(self, failing):
        super().__init__()
        self.failing = failing

    def set_password(self, service_name, username, password):
        if username == self.failing:
            raise keyring.errors.PasswordSetError("denied")
        super().set_password(service_name, username, password)


def test_a_failed_keychain_write_is_a_deploy_error_and_the_token_is_written_last():
    backend = FailingBackend("work/address")
    with pytest.raises(cloudrun.DeployError, match="work/address.*--replace") as raised:
        cloudrun.pull(make_cloud(linked_fake())[0], backend)
    assert keychain_of(backend) == {"work/client": CLIENT_JSON}
    assert "1//linked" not in str(raised.value)


class LockedBackend(MemoryBackend):
    def get_password(self, service_name, username):
        raise keyring.errors.KeyringLocked("locked")


def test_a_keychain_that_cant_be_read_is_a_deploy_error():
    with pytest.raises(cloudrun.DeployError, match="couldn't read work's entries"):
        cloudrun.pull(make_cloud(linked_fake())[0], LockedBackend())


def test_a_client_in_secret_manager_that_isnt_valid_names_remote_link():
    fake = linked_fake()
    fake.secrets[f"{SERVICE}-client"] = {1: ["{}", "ENABLED"]}
    with pytest.raises(cloudrun.DeployError, match="remote link --relink --client-file"):
        cloudrun.pull(make_cloud(fake)[0], MemoryBackend())


def test_pull_reaches_nothing_regional():
    fake = linked_fake()
    cloudrun.pull(make_cloud(fake)[0], MemoryBackend())
    assert not [argv for argv, _ in fake.calls if any(a.startswith("--region") for a in argv)]


def test_remote_pull_takes_replace_and_no_region():
    args = cli.parser().parse_args(
        ["remote", "pull", "--alias", "work", "--email", EMAIL, "--project", "p1", "--replace"]
    )
    assert (args.action, args.replace, args.region) == ("pull", True, "")
    with pytest.raises(SystemExit):
        cli.parser().parse_args(
            ["remote", "pull", "--alias", "work", "--email", EMAIL, "--project", "p1"]
            + ["--region", "r"]
        )
