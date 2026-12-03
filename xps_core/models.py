"""Measured energy arrays are immutable inputs to sample-wide charge correction."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
import numpy as np

if TYPE_CHECKING:
    from .fitting import FitResult


@dataclass
class Spectrum:
    be: np.ndarray
    raw: np.ndarray
    metadata: dict = field(default_factory=dict)
    av: dict[str, np.ndarray] = field(default_factory=dict)
    unit: str = "counts/s"

    def __post_init__(self):
        x, y = np.asarray(self.be, float), np.asarray(self.raw, float)
        if x.ndim != 1 or y.shape != x.shape or len(x) < 3:
            raise ValueError("每条谱至少需要三个有效能量和强度数据点")
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            raise ValueError("能量或原始强度包含无效数据")
        order = np.argsort(-x, kind="stable")
        self.be, self.raw = x[order], y[order]
        if np.any(np.diff(self.be) == 0):
            raise ValueError("结合能存在重复采样点，请检查谱图区段")
        for key, values in self.av.items():
            a = np.asarray(values, float)
            if a.shape != x.shape:
                raise ValueError(f"{key} 与原始谱长度不符")
            self.av[key] = a[order]


@dataclass(eq=False)
class Sample:
    name: str
    spectra: dict[str, Spectrum]
    doping: str = ""
    source: str = ""
    status: str = "未校正"
    shift_ev: float = 0.0
    fits: dict[str, FitResult] = field(default_factory=dict)

    def energy(self, region):
        return self.spectra[region].be + self.shift_ev
