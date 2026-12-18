"""Persistent action marker and exclusive optimizer lock."""

import fcntl
import json
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from optimizer.decisions import Action
from optimizer.journal import JournalError


@dataclass(frozen=True, slots=True)
class PendingAction:
    action: str
    target: str
    started_at: float
    step: str


class TransactionStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.path = self.directory / "pending-action.json"
        self.lock_path = self.directory / "optimizer.lock"

    def _sync_directory(self):
        fd = os.open(
            self.directory,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @contextmanager
    def exclusive(self):
        """Prevent concurrent optimizer processes."""

        self.directory.mkdir(parents=True, exist_ok=True)

        with self.lock_path.open("a+") as stream:
            try:
                fcntl.flock(
                    stream.fileno(),
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )
            except BlockingIOError as exc:
                raise JournalError("Another optimizer process is active") from exc

            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def read(self) -> PendingAction | None:
        try:
            payload = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise JournalError(f"Transaction read failed: {exc}") from exc

        try:
            import math

            pending = PendingAction(**json.loads(payload))

            if pending.action not in {
                Action.CONSOLIDATE.value,
                Action.RESTORE.value,
                Action.RIGHTSIZE.value,
            }:
                raise ValueError("Invalid pending action")

            if (
                not isinstance(pending.target, str)
                or not pending.target.strip()
                or not isinstance(pending.step, str)
                or not pending.step.strip()
                or not math.isfinite(pending.started_at)
            ):
                raise ValueError("Invalid transaction")

            return pending

        except (ValueError, TypeError) as exc:
            raise JournalError(f"Invalid transaction: {exc}") from exc

    def _write(self, pending: PendingAction):
        temporary = self.path.with_suffix(".tmp")

        try:
            with temporary.open("w", encoding="utf-8") as stream:
                json.dump(
                    asdict(pending),
                    stream,
                    allow_nan=False,
                )

                stream.flush()
                os.fsync(stream.fileno())

            os.replace(temporary, self.path)
            self._sync_directory()

        except (OSError, ValueError) as exc:
            raise JournalError(f"Transaction write failed: {exc}") from exc

    def begin(
        self,
        action: Action,
        target: str,
        now: float,
    ):
        if self.read() is not None:
            raise JournalError("An unfinished action already exists")

        self._write(
            PendingAction(
                action=action.value,
                target=target,
                started_at=now,
                step="started",
            )
        )

    def advance(self, step: str):
        pending = self.read()

        if pending is None:
            raise JournalError("No active transaction")

        self._write(
            PendingAction(
                action=pending.action,
                target=pending.target,
                started_at=pending.started_at,
                step=step,
            )
        )

    def clear(self):
        try:
            self.path.unlink()
            self._sync_directory()
        except OSError as exc:
            raise JournalError(f"Transaction cleanup failed: {exc}") from exc
