"""Hydrate safety state from persistent optimizer records."""

import logging
from dataclasses import replace

from optimizer.journal import DecisionJournal, JournalError
from optimizer.models import SafetyState

LOGGER = logging.getLogger(__name__)


def hydrate_safety_state(
    state: SafetyState,
    journal: DecisionJournal,
    transactions,
) -> SafetyState:
    """Restore persistent cooldowns and detect unfinished actions."""

    journal_ok = True
    transaction_ok = True
    last_action = None
    pending = None

    try:
        pending = transactions.read()
    except JournalError as exc:
        transaction_ok = False
        LOGGER.error("Transaction unavailable: %s", exc)

    try:
        last_action = journal.last_node_action()
    except JournalError as exc:
        journal_ok = False
        LOGGER.error("Journal unavailable: %s", exc)

    return replace(
        state,
        journal_ok=journal_ok,
        last_node_action_at=last_action,
        action_in_progress=(pending is not None or not transaction_ok),
        degraded=(state.degraded or not journal_ok or not transaction_ok),
    )
