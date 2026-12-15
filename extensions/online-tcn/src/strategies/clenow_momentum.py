"""Pure Clenow score shared by R1 and the ranker feature panel."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


def clenow_scores(closes: np.ndarray, window: int = 90) -> np.ndarray:
    """Annualized log-linear slope times R², aligned to each window's close."""
    scores = np.full(len(closes), np.nan)
    if len(closes) < window:
        return scores
    log_price = np.log(closes)
    history = sliding_window_view(log_price, window)
    x = np.arange(window) - (window - 1) / 2
    xx = x @ x
    centered = history - history.mean(axis=1, keepdims=True)
    xy = np.einsum("ij,j->i", centered, x)
    yy = np.einsum("ij,ij->i", centered, centered)
    r_squared = np.divide(xy ** 2, xx * yy, out=np.zeros_like(xy), where=yy != 0)
    scores[window - 1:] = np.expm1(252 * xy / xx) * np.clip(r_squared, 0, 1)
    return scores
