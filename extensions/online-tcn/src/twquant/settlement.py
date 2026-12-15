"""Trade-date equity and cash actually available for T+2 settlement."""

from dataclasses import dataclass, field
from decimal import Decimal

from .market import ZERO


@dataclass
class Settlement:
    settled: Decimal
    debits: dict[int, Decimal] = field(default_factory=dict)
    credits: dict[int, Decimal] = field(default_factory=dict)
    session: int = -1

    @property
    def cash(self):
        return self.settled + sum(self.credits.values(), ZERO) - sum(self.debits.values(), ZERO)

    @property
    def buying_power(self):
        # Reserve every outstanding buy and exclude uncleared sale proceeds.
        return self.settled - sum(self.debits.values(), ZERO)

    def advance(self, session: int):
        for due in sorted(set(self.debits) | set(self.credits)):
            if due > session:
                break
            credit, debit = self.credits.get(due, ZERO), self.debits.get(due, ZERO)
            balance = self.settled + credit - debit
            if balance < 0:
                raise ValueError("T+2 settlement default")
            self.settled = balance
            self.credits.pop(due, None)
            self.debits.pop(due, None)
        self.session = session

    def record(self, amount: Decimal):
        due = self.session + 2
        if amount < 0:
            if -amount > self.buying_power:
                raise ValueError("Insufficient settled buying power for the T+2 debit")
            self.debits[due] = self.debits.get(due, ZERO) - amount
        else:
            self.credits[due] = self.credits.get(due, ZERO) + amount

    def balances(self):
        return (self.settled, self.debits.get(self.session + 1, ZERO), self.debits.get(self.session + 2, ZERO),
                self.credits.get(self.session + 1, ZERO), self.credits.get(self.session + 2, ZERO),
                self.buying_power)
