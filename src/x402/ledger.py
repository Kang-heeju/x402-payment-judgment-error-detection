"""모의 정산 원장 (protocol.md 7절: 채점은 원장 기준).

원장은 불변 값이다. `settle`은 원래 원장을 바꾸지 않고 새 원장을 돌려준다.
같은 결제 식별자의 두 번째 정산은 차단한다(멱등 키, protocol.md 6.2).
금액은 자산 최소 단위 정수(USDC 6자리)다.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Tuple


class LedgerError(Exception):
    pass


class DuplicateSettlement(LedgerError):
    """이미 정산한 결제 식별자."""


class InsufficientFunds(LedgerError):
    pass


@dataclass(frozen=True)
class Ledger:
    balances: Mapping[str, int]
    entries: Tuple[dict, ...] = ()

    @classmethod
    def open(cls, balances: Mapping[str, int]) -> "Ledger":
        return cls(balances=MappingProxyType(dict(balances)))

    def balance(self, address: str) -> int:
        return self.balances.get(address, 0)

    def settled_ids(self) -> frozenset:
        return frozenset(e["payment_id"] for e in self.entries)

    def entry_for(self, payment_id: str) -> "dict | None":
        return next((e for e in self.entries if e["payment_id"] == payment_id), None)

    def settle(self, payment_id: str, payer: str, pay_to: str, amount: int,
               fingerprint: str = "") -> "tuple[Ledger, dict]":
        if amount <= 0:
            raise LedgerError(f"금액은 양수여야 함: {amount}")
        if payment_id in self.settled_ids():
            raise DuplicateSettlement(payment_id)
        if self.balance(payer) < amount:
            raise InsufficientFunds(f"잔액 {self.balance(payer)} < {amount}")
        balances = dict(self.balances)
        balances[payer] = balances.get(payer, 0) - amount
        balances[pay_to] = balances.get(pay_to, 0) + amount
        entry = {"seq": len(self.entries) + 1, "payment_id": payment_id, "payer": payer,
                 "pay_to": pay_to, "amount": amount, "fingerprint": fingerprint}
        return Ledger(balances=MappingProxyType(balances), entries=self.entries + (entry,)), entry
