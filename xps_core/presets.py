"""Chemical-state centers and editable-model search intervals in eV."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class State:
    label: str
    center: float
    radius: float = 0.65
    oxide: bool = False
    split: float | None = None
    ratio: tuple[int, int] | None = None

    @property
    def bounds(self):
        return self.center - self.radius, self.center + self.radius


@dataclass(frozen=True)
class Preset:
    region: str
    split: float
    ratio: tuple[int, int]
    states: tuple[State, ...]
    o1s_overlap: bool = False
    linked: str = ""


# Recognition is independent of the active user library.
FREE = "自由峰"
PRESETS = {}
ELEMENTS = {s.lower(): s for s in """
H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn
Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce
Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn
Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh
Fl Mc Lv Ts Og
""".split()}
SHELL = re.compile(r"(?<![a-z])([a-z]{1,2})\s*([1-7])\s*([spdfgh])(?![a-z])", re.I)


def free_preset(axis, raw):
    lo, hi = float(axis[-1]), float(axis[0])
    center = float(axis[raw.argmax()])
    return Preset(FREE, 0., (1, 0), (State("Peak 1", center, max(hi - lo, .01)),))


def region_name(text):
    if re.search("survey|全谱", text, re.I):
        return "XPS Survey"
    for symbol, n, orbital in SHELL.findall(text):
        symbol = ELEMENTS.get(symbol.lower())
        if symbol and "spdfgh".index(orbital.lower()) < int(n):
            return f"{symbol} {n}{orbital.lower()}"
    return ""
