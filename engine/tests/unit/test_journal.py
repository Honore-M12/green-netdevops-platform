"""Persistent journal and transaction tests."""

import pytest

from optimizer.decisions import Action
from optimizer.journal import (
    DecisionJournal,
    JournalError,
    make_entry,
)
from optimizer.transactions import TransactionStore

NOW = 1_800_000_000
TARGET = "k3d-green-agent-2"


def entry(
    action=Action.CONSOLIDATE,
    target=TARGET,
    result="success",
    dry_run=False,
    timestamp=NOW,
):
    return make_entry(
        run_id="test-run",
        action=action,
        target=target,
        observed={"requested_cpu": 1.0},
        dry_run=dry_run,
        result=result,
        detail="test decision",
        timestamp=timestamp,
    )


def test_missing_journal(tmp_path):
    journal = DecisionJournal(tmp_path / "decisions.jsonl")

    with pytest.raises(JournalError):
        journal.read()

    with pytest.raises(JournalError):
        journal.append(entry())

    assert not journal.path.exists()


def test_explicit_initialization(tmp_path):
    journal = DecisionJournal(tmp_path / "decisions.jsonl")

    journal.initialize()

    assert journal.read() == []

    with pytest.raises(JournalError):
        journal.initialize()


def test_persistence_after_restart(tmp_path):
    path = tmp_path / "decisions.jsonl"

    journal = DecisionJournal(path)
    journal.initialize()
    journal.append(entry())

    restarted = DecisionJournal(path)

    assert restarted.read() == [entry()]
    assert restarted.last_node_action() == NOW


@pytest.mark.parametrize(
    "payload",
    [
        "invalid JSON\n",
        "{}\n",
        '{"timestamp":',
    ],
)
def test_corrupted_journal(tmp_path, payload):
    path = tmp_path / "decisions.jsonl"
    path.write_text(payload)

    with pytest.raises(JournalError):
        DecisionJournal(path).read()


def test_cooldown_ignores_dry_run_and_skipped(tmp_path):
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    journal.initialize()

    journal.append(entry())

    journal.append(entry(dry_run=True, timestamp=NOW + 30))

    journal.append(entry(result="skipped", timestamp=NOW + 60))

    assert journal.last_node_action() == NOW


def test_failed_action_applies_cooldown(tmp_path):
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    journal.initialize()

    journal.append(entry(result="failed"))

    assert journal.last_node_action() == NOW


def test_rightsize_cooldown_per_target(tmp_path):
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    journal.initialize()

    journal.append(
        entry(
            action=Action.RIGHTSIZE,
            target="default/web",
        )
    )

    assert journal.last_rightsize("default/web") == NOW
    assert journal.last_rightsize("default/api") is None
    assert journal.last_node_action() is None


def test_transaction_survives_restart(tmp_path):
    store = TransactionStore(tmp_path)

    with store.exclusive():
        store.begin(Action.CONSOLIDATE, TARGET, NOW)

        store.advance("cordon_verified")

    restarted = TransactionStore(tmp_path)

    assert restarted.read().target == TARGET
    assert restarted.read().step == "cordon_verified"


def test_unfinished_action_blocks_new_action(tmp_path):
    store = TransactionStore(tmp_path)

    with store.exclusive():
        store.begin(Action.CONSOLIDATE, TARGET, NOW)

        with pytest.raises(JournalError):
            store.begin(Action.RESTORE, TARGET, NOW)


def test_exclusive_lock(tmp_path):
    first = TransactionStore(tmp_path)
    second = TransactionStore(tmp_path)

    with first.exclusive():
        with pytest.raises(JournalError):
            with second.exclusive():
                pytest.fail("Concurrent lock acquired")


def test_transaction_completion(tmp_path):
    store = TransactionStore(tmp_path)

    with store.exclusive():
        store.begin(Action.CONSOLIDATE, TARGET, NOW)

        store.clear()

        assert store.read() is None


def test_corrupted_transaction(tmp_path):
    store = TransactionStore(tmp_path)
    store.path.write_text("invalid")

    with pytest.raises(JournalError):
        store.read()


def test_invalid_utf8_transaction(tmp_path):
    store = TransactionStore(tmp_path)
    store.path.write_bytes(b"\xff")
    with pytest.raises(JournalError):
        store.read()


def test_transaction_preserves_rightsizing_intent(tmp_path):
    store = TransactionStore(tmp_path)
    intent = {"current_request_m": 500, "new_request_m": 150}
    store.begin(Action.RIGHTSIZE, "default/deployment/web", NOW, intent=intent)
    store.advance("request_patch_pending")
    assert TransactionStore(tmp_path).read().intent == intent
