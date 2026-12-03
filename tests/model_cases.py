"""Explicit synthetic models for the physical and UI regression suite."""
from functools import partial

import numpy as np
from scipy.integrate import cumulative_trapezoid

from xps_core import fitting
from xps_core.fitting import state_profile, template_states
from xps_core.models import Sample, Spectrum
from xps_core.presets import Preset, State


def oxide(label, center, radius=0.65):
    return State(label, center, radius, True)


PRESETS = {p.region: p for p in (
    Preset("Bi 4f", 5.31, (4, 3), (State("Bi A",157.0), oxide("Bi–O",159.0))),
    Preset("Te 3d", 10.39, (3, 2), (State("碲化物",572.8), oxide("TeO2",576.0))),
    Preset("Sb 3d", 9.34, (3, 2), (State("Sb 晶格",528.4), oxide("Sb–O",530.4)), True),
    Preset("Ag 3d", 6.00, (3, 2), (State("Ag-Se",368.1,0.23), oxide("Ag–O 参考",367.7,0.20))),
    Preset("Se 3d", 0.86, (3, 2), (State("Ag-Se",53.8), State("Se0",55.2), oxide("SeOx",58.8))),
    Preset("Pb 4f", 4.87, (4, 3), (State("Pb A",136.8), oxide("PbO",138.4))),
    Preset("Sn 3d", 8.41, (3, 2), (State("Sn A",485.4), oxide("SnO2",486.7))),
    Preset("Ge 3d", 0.58, (3, 2), (State("Ge A",29.6), oxide("GeO2",32.6))),
    Preset("C 1s", 0, (1, 0), (State("C–C / C–H",284.8),)),
    Preset("O 1s", 0, (1, 0), (State("M–O",530.2), State("–OH / 吸附氧",531.8))),
)}


def demo_series(family="series1"):
    if family not in ("series1","series2"):
        raise ValueError("未知示例系列")
    regions = ("Te 3d","Bi 4f","Sb 3d","C 1s") if family=="series1" else ("Ag 3d","Se 3d","C 1s")
    rng = np.random.default_rng(152 if family=="series1" else 247)
    samples = []
    for i,charge in enumerate((0.18,-0.12,0.29)):
        spectra = {}
        for region in regions:
            terms = template_states(region, PRESETS)
            lo = min(s.center for p,s in terms)-4
            hi = max(s.center+p.split for p,s in terms)+4
            x = np.arange(lo,hi+0.04,0.05)
            y = np.zeros_like(x)
            for j,(p,s) in enumerate(terms):
                displacement = 0 if region=="C 1s" else i*0.045
                area = (7000-500*i) if j==0 else (750+i*450)/(1+0.3*j)
                width = 0.73 if region=="Ag 3d" else 1.0+0.09*j
                y += state_profile(x,s.center+displacement,width,area,0.30,p)
            integral = cumulative_trapezoid(y,x,initial=0)
            baseline = 125 + 240*integral/integral[-1]
            raw = rng.poisson(y+baseline)
            spectra[region] = Spectrum(x+charge,raw,{"来源":"合成示例","Energy Step Size":"0.050 eV"})
        samples.append(Sample(f"{family}-{i+1:02}",spectra,f"{i*0.5:g} at.%","合成示例"))
    return samples

# These callers explicitly opt into the regression library.

fit_spectrum = partial(fitting.fit_spectrum, presets=PRESETS)
health_check = partial(fitting.health_check, presets=PRESETS)
