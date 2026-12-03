"""Load and enforce the development boundary."""

from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from types import SimpleNamespace
import tomllib

# Independent of experiment settings. Phase 1 has no holdout entry point.
HOLDOUT = date(2024, 1, 1)


@dataclass(frozen=True)
class Config:
    path: Path
    periods: SimpleNamespace
    data: SimpleNamespace
    signal: SimpleNamespace
    risk: SimpleNamespace
    cost: SimpleNamespace
    exit: SimpleNamespace
    label: SimpleNamespace

    def check(self, start: date, end: date) -> None:
        if not self.periods.start <= start <= end <= self.periods.development_end:
            raise ValueError("Requested dates are outside the configured development range")
        if end >= HOLDOUT:
            raise ValueError("Phase 1 holdout is sealed")


def load_config(path: Path) -> Config:
    sections = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    cfg = Config(path, **{key: SimpleNamespace(**value) for key, value in sections.items()})
    p, r, e, s, c = cfg.periods, cfg.risk, cfg.exit, cfg.signal, cfg.cost
    if not p.start <= p.initial_end < p.development_end < p.sealed_start == HOLDOUT:
        raise ValueError("Invalid development/holdout dates")
    if not (r.initial_cash > 0 and r.max_positions > 0 and r.lot_size > 0
            and all(0 < v <= 1 for v in (r.risk_fraction, r.max_weight, r.max_turnover_fraction))):
        raise ValueError("Invalid risk budget")
    if not (e.max_sessions > 0 and e.stop_atr > 0 and e.single_target_r > 0
            and e.tp2_r > e.tp1_r > 0 and 0 < e.tp1_fraction < 1
            and 0 <= e.post_tp1_stop_r < e.tp1_r and e.trailing_atr > 0):
        raise ValueError("Invalid exit rules")
    if not 0 < s.ema_fast < s.ema_slow or min(
        s.atr_period, s.rsi_period, s.flow_days, s.liquidity_days, cfg.label.sequence_days
    ) < 1:
        raise ValueError("Invalid feature windows")
    if (min(c.commission_rate, c.minimum_fee, c.sell_tax_rate, c.slippage_bps) < 0
            or c.commission_rate + c.sell_tax_rate + c.slippage_bps / 10_000 >= 1):
        raise ValueError("Invalid trading costs")
    if cfg.label.embargo_sessions < 0:
        raise ValueError("Invalid embargo")
    for section, keys in ((cfg.signal, ("decision_time",)),
                          (cfg.data, ("price_ready", "institutional_ready", "index_ready"))):
        for key in keys:
            setattr(section, key, time.fromisoformat(getattr(section, key)))
    return cfg
