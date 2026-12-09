from conftest import MemoryBackend

from gmail_mcp import store


def test_entries_are_kept_per_alias_under_one_service():
    backend = MemoryBackend()
    store.save_client("work", '{"client_id": "a"}', backend)
    store.save_refresh_token("work", "rt-work", backend)
    store.save_refresh_token("home", "rt-home", backend)

    assert store.load_refresh_token("work", backend) == "rt-work"
    assert store.load_refresh_token("home", backend) == "rt-home"
    assert {service for service, _ in backend.items} == {"gmail-mcp"}


def test_logout_keeps_the_client_unless_asked():
    backend = MemoryBackend()
    store.save_client("work", "{}", backend)
    store.save_refresh_token("work", "rt", backend)

    store.save_address("work", "me@example.com", backend)

    assert store.delete_refresh_token("work", backend) == ["work/refresh-token", "work/address"]
    assert store.load_client("work", backend) == "{}"
    assert store.delete_all("work", backend) == ["work/client"]
    assert backend.items == {}
