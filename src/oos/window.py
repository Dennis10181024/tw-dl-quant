"""A capability for explicitly authorized evaluation and paper windows."""

from dataclasses import dataclass
from datetime import date

from twquant.config import Config, DEVELOPMENT_START


@dataclass(frozen=True)
class EvaluationConfig(Config):
    authorized_end: date = date(2026, 12, 3)

    def admits_session(self, day):
        return DEVELOPMENT_START <= day <= self.authorized_end

    def check(self, start, end):
        if not DEVELOPMENT_START <= start <= end <= self.authorized_end:
            raise ValueError("Requested dates are outside the authorized Phase 3 range")


def evaluation_config(cfg, end):
    return EvaluationConfig(**vars(cfg), authorized_end=end)
