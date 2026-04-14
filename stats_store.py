"""
In-memory store for transfer statistics. Thread-safe.
"""

import threading
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass
class TransferRecord:
    from_address: str
    to_address: str
    amount_trx: Decimal
    at: datetime = field(default_factory=datetime.now)


class StatsStore:
    def __init__(self) -> None:
        self._records: list[TransferRecord] = []
        self._lock = threading.Lock()

    def add(self, from_address: str, to_address: str, amount_trx: Decimal) -> None:
        with self._lock:
            self._records.append(
                TransferRecord(
                    from_address=from_address,
                    to_address=to_address,
                    amount_trx=amount_trx,
                )
            )

    def get_summary(self, filter_wallet: str | None = None) -> dict:
        with self._lock:
            records = self._records
            if filter_wallet is not None:
                records = [r for r in records if r.from_address == filter_wallet or r.to_address == filter_wallet]
            if not records:
                return {
                    "total_transfers": 0,
                    "total_trx": Decimal("0"),
                    "by_source": {},
                    "by_destination": {},
                    "sent_from_wallet": Decimal("0"),
                    "received_to_wallet": Decimal("0"),
                }
            total = sum(r.amount_trx for r in records)
            by_source: dict[str, Decimal] = {}
            by_dest: dict[str, Decimal] = {}
            sent = Decimal("0")
            received = Decimal("0")
            for r in records:
                by_source[r.from_address] = by_source.get(r.from_address, Decimal("0")) + r.amount_trx
                by_dest[r.to_address] = by_dest.get(r.to_address, Decimal("0")) + r.amount_trx
                if filter_wallet:
                    if r.from_address == filter_wallet:
                        sent += r.amount_trx
                    if r.to_address == filter_wallet:
                        received += r.amount_trx
            out = {
                "total_transfers": len(records),
                "total_trx": total,
                "by_source": by_source,
                "by_destination": by_dest,
            }
            if filter_wallet is not None:
                out["sent_from_wallet"] = sent
                out["received_to_wallet"] = received
            return out

    def get_all(self, filter_wallet: str | None = None) -> list[TransferRecord]:
        with self._lock:
            if filter_wallet is None:
                return list(self._records)
            return [r for r in self._records if r.from_address == filter_wallet or r.to_address == filter_wallet]
