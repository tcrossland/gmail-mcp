import dataclasses
import pathlib

import pytest

from gmail_mcp import cli, cloudrun, remote

EMAIL = "me@example.com"
TARGET = cloudrun.Target(alias="work", email=EMAIL, project="p1", region="europe-west1")
SERVICE = "gmail-mcp-work"
PREDICTABLE = f"{SERVICE}-123456.europe-west1.run.app"
HASHED = f"{SERVICE}-abc123-ew.a.run.app"
KEYCHAIN = {
    "work/client": '{"installed": {}}\n',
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
        match words:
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
                self.budgets.append(
                    {"name": "billingAccounts/B1/budgets/42", "displayName": flags["display-name"]}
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
                self.service["mounts"] = flags["update-secrets"]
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


def healthy(method, url):
    return 401 if url.endswith("/mcp") else 200


def make_cloud(fake, status=healthy):
    said: list[str] = []
    sleeps: list[float] = []
    cloud = cloudrun.Cloud(
        TARGET,
        run=fake,
        status=status,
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
    assert fake.secrets[f"{SERVICE}-client"][1][0] == '{"installed": {}}'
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
    assert fake.enabled(f"{SERVICE}-client") == {1: "", 2: '{"installed": {}}'}


def test_a_refused_keychain_read_stops_before_storing_or_deploying():
    fake = FakeCloud(keychain={})
    with pytest.raises(cloudrun.DeployError, match="Keychain"):
        cloudrun.deploy(make_cloud(fake)[0])
    assert not fake.secrets
    assert not fake.gcloud_calls("run", "deploy")


def test_not_signed_in_names_the_login_command():
    with pytest.raises(cloudrun.DeployError, match=f"gcloud auth login {EMAIL}"):
        cloudrun.check_signed_in(make_cloud(FakeCloud(accounts=["other@example.org"]))[0])


def test_unreadable_billing_says_the_account_may_not_own_the_project():
    with pytest.raises(cloudrun.DeployError, match="project's owner"):
        cloudrun.deploy(make_cloud(FakeCloud(billing=None))[0])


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
    answers = iter([0, 0, 401, 200])

    def warming(method, url):
        return next(answers, 401 if url.endswith("/mcp") else 200)

    cloud, said, sleeps = make_cloud(FakeCloud(), status=warming)
    cloudrun.deploy(cloud)
    assert sleeps == [cloudrun.CHECK_PAUSE]


def test_the_check_fails_after_its_attempts():
    cloud, _, sleeps = make_cloud(FakeCloud(), status=lambda method, url: 404)
    with pytest.raises(cloudrun.DeployError, match="GET /health 404"):
        cloudrun.deploy(cloud)
    assert len(sleeps) == cloudrun.CHECK_ATTEMPTS - 1


def test_rotate_pins_the_new_hash_and_destroys_the_old_one():
    fake = deployed_fake()
    old = fake.secrets[f"{SERVICE}-bearer-sha256"][1][0]
    token = cloudrun.rotate(make_cloud(fake)[0])

    versions = fake.secrets[f"{SERVICE}-bearer-sha256"]
    assert versions[1] == [old, "DESTROYED"]
    assert versions[2] == [remote.token_sha256(token), "ENABLED"]
    assert fake.service["mounts"] == f"/secrets/bearer-sha256/value={SERVICE}-bearer-sha256:2"


def test_rotate_needs_a_deployed_service():
    with pytest.raises(cloudrun.DeployError, match="isn't deployed"):
        cloudrun.rotate(make_cloud(FakeCloud())[0])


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
    assert cloudrun.remove(cloud) == ["service account"]
    assert fake.service is None
    assert not fake.secrets
    assert not fake.budgets
    assert fake.gcloud_calls("billing", "budgets", "delete")[0][4] == "42"
    assert fake.gcloud_calls("projects", "remove-iam-policy-binding")
    assert "except: service account" in said[-1]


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
