"""Explicit first-time decision journal initialization."""

import logging

from optimizer.config import ConfigurationError, load_config
from optimizer.journal import DecisionJournal, JournalError
from optimizer.transactions import TransactionStore

LOGGER = logging.getLogger(__name__)


def main() -> int:
    logging.basicConfig(level=logging.INFO)

    try:
        _, runtime = load_config()

        journal = DecisionJournal(runtime.decision_log)

        transactions = TransactionStore(runtime.decision_log.parent)

        with transactions.exclusive():
            if transactions.read() is not None:
                raise JournalError("An unfinished transaction exists")

            journal.initialize()

        LOGGER.info(
            "Journal initialized: %s",
            runtime.decision_log,
        )

        return 0

    except (ConfigurationError, JournalError, OSError) as exc:
        LOGGER.error("Initialization refused: %s", exc)

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
