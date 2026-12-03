"""Deterministic, mathematical spectra for an opt-in, temporary session."""
import numpy as np

from .fitting import state_profile
from .models import Sample, Spectrum
from .presets import Preset, State


def demo_presets():
    return {p.region: p for p in (
        Preset("Core 1", 0, (1, 0), (State("Peak A", 102), State("Peak B", 104))),
        Preset("C 1s", 0, (1, 0), (State("C 1s", 284.8),)),
    )}


def demo_series():
    samples = []
    for i, (letter, charge) in enumerate(zip("ABC", (.18, -.12, .29))):
        spectra = {}
        for region, p in demo_presets().items():
            x = np.arange(p.states[0].center - 5, p.states[-1].center + 5.01, .05)
            y = np.full_like(x, 125.)
            for j, state in enumerate(p.states):
                shift = .12*i if region == "Core 1" else 0
                area = 3200 - 300*i if j == 0 else 900 + 250*i
                y += state_profile(x, state.center + shift, .95 + .12*j, area, .3, p)
            spectra[region] = Spectrum(x + charge, y, {"来源": "数学合成", "Energy Step Size": "0.050 eV"})
        samples.append(Sample("Sample-" + letter, spectra, source="临时合成示例"))
    return samples
