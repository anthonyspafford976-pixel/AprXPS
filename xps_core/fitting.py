"""Charge calibration, window backgrounds and area-normalized GL fits."""
from dataclasses import dataclass, replace
import numpy as np
from scipy.integrate import cumulative_trapezoid
from scipy.optimize import least_squares

from .presets import FREE, PRESETS, free_preset

AUTO = "C 1s 284.8 eV 校正"
STATUS = ("未校正", "平台已校", AUTO, "手工平移")
SB_WARNING = "窗口未覆盖 Sb 3d₃/₂，暂停输出 Sb 价态比例"
RATIO_TITLE = "表面谱区拟合面积占比 (%)"


def peak_position(x, y):
    """Interpolate the measured maximum locally on the native energy grid."""
    x, y = np.asarray(x), np.asarray(y)
    i = int(np.argmax(y))
    if i == 0 or i == len(x)-1:
        return float(x[i])
    dx = x[i-1:i+2] - x[i]
    a, b, _ = np.polyfit(dx, y[i-1:i+2], 2)
    offset = -b/(2*a) if a < 0 else 0
    return float(x[i] + np.clip(offset, min(dx), max(dx)))


def calibrate(sample, status=AUTO, shift_ev=0.0):
    if status not in STATUS:
        raise ValueError("未知校正状态")
    if status == AUTO:
        c = sample.spectra.get("C 1s")
        if c is None:
            raise ValueError("此样品缺少 C 1s 谱区")
        mask = (c.be >= 281) & (c.be <= 289)
        y = c.raw[mask]
        if len(y) < 3 or np.argmax(y) in (0,len(y)-1) or np.ptp(y) == 0:
            raise ValueError("C 1s 搜索区内没有完整主峰")
        shift_ev = 284.8 - peak_position(c.be[mask], y)
    elif status != "手工平移":
        shift_ev = 0.0
    if not np.isfinite(shift_ev):
        raise ValueError("校正量必须为有限数值")
    if sample.shift_ev != shift_ev:
        sample.fits.clear()
    sample.shift_ev, sample.status = float(shift_ev), status
    return sample.shift_ev


def main_peak(sample, region):
    return peak_position(sample.energy(region), sample.spectra[region].raw)


def background(x, y, kind="Shirley"):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if x.ndim != 1 or x.shape != y.shape or len(x) < 2 or not np.all(np.isfinite([x,y])):
        raise ValueError("背底需要成对的有效数据")
    if x[0] > x[-1]:
        return background(x[::-1], y[::-1], kind)[::-1]
    if np.any(np.diff(x) <= 0):
        raise ValueError("结合能必须单调")
    step = y[-1] - y[0]
    line = y[0] + step * (x-x[0])/(x[-1]-x[0])
    if kind == "Linear":
        return line
    if kind != "Shirley":
        raise ValueError("未知背底类型")
    estimate = line.copy()
    for _ in range(250):
        integral = cumulative_trapezoid(np.maximum(y-estimate, 0), x, initial=0)
        if integral[-1] <= np.finfo(float).eps:
            return line
        updated = y[0] + step * integral / integral[-1]
        if np.max(np.abs(updated-estimate)) <= 1e-8 * max(1,abs(step)):
            return updated
        estimate = (estimate+updated)/2
    raise ValueError("Shirley 背底未收敛，请调整窗口端点或使用 Linear")


def pseudo_voigt(x, center, width, gl):
    """Unit-integral Gaussian/Lorentzian mixture sharing the same FWHM."""
    u = (np.asarray(x)-center)/width
    gaussian = np.sqrt(4*np.log(2)/np.pi)*np.exp(-4*np.log(2)*u*u)
    lorentz = (2/np.pi)/(1+4*u*u)
    return ((1-gl)*gaussian + gl*lorentz)/width


def state_profile(x, center, width, area, gl, preset):
    major, minor = preset.ratio
    y = pseudo_voigt(x,center,width,gl)*major
    if minor:
        y += pseudo_voigt(x,center+preset.split,width,gl)*minor
    return area*y/(major+minor)


@dataclass
class Peak:
    region: str
    state: str
    center: float
    fwhm: float
    area: float
    partner_be: float | None
    partner_area: float
    oxide: bool

    @property
    def total(self):
        return self.area + self.partner_area


@dataclass
class FitResult:
    x: np.ndarray
    raw: np.ndarray
    bg: np.ndarray
    envelope: np.ndarray
    curves: dict
    peaks: list[Peak]
    gl: float
    method: str
    template: str
    warnings: list[str]
    constraints: dict

    @property
    def residual(self):
        return self.raw-self.envelope

    def fractions(self):
        totals = {}
        for p in self.peaks:
            totals[p.region] = totals.get(p.region,0) + p.total
        return {p.state:100*p.total/totals[p.region] for p in self.peaks if totals[p.region] > 0}

    def oxide_percent(self):
        if self.template in ("C 1s", "O 1s", FREE):
            return None
        fractions = self.fractions()
        return sum(fractions[p.state] for p in self.peaks if p.oxide and p.region == self.template)


def state_constraints(preset, state):
    if state.split is None:
        return preset
    return replace(preset, split=state.split, ratio=state.ratio)


def health_check(peaks, boundary=(), presets=PRESETS):
    notes = []
    for p in peaks:
        model = presets[p.region]
        state = next((s for s in model.states if s.label == p.state), None)
        template = state_constraints(model, state) if state else model
        if p.fwhm < 0.5:
            notes.append(f"{p.state} 的 FWHM 过窄（< 0.5 eV）")
        if p.fwhm > 3.5:
            notes.append(f"{p.state} 的 FWHM 过宽（> 3.5 eV）")
        if template.split:
            if p.partner_be is None or abs(p.partner_be-p.center-template.split) > 0.01:
                notes.append(f"{p.state} 劈裂能偏离模板")
            a,b = template.ratio
            if not np.isclose(p.area*b,p.partner_area*a,rtol=0.01,atol=1e-8):
                notes.append(f"{p.state} 面积比偏离模板")
    notes.extend(f"{name} 参数触及拟合边界" for name in boundary)
    return notes


def template_states(region, presets=PRESETS):
    p = presets[region]
    terms = [(state_constraints(p, s),s) for s in p.states]
    if p.linked or p.o1s_overlap:
        other = presets[p.linked or "O 1s"]
        terms.extend((state_constraints(other, s),s) for s in other.states)
    return terms


def fit_spectrum(sample, region, window=None, method="Shirley", gl=0.3, template=None, states=None, presets=PRESETS):
    if template is None and region not in presets and region in sample.spectra:
        presets = {**presets, FREE: free_preset(sample.energy(region), sample.spectra[region].raw)}
        template = FREE
    template = template or region
    if template not in presets:
        raise ValueError("请选择适用于该谱区的元素模板")
    if not 0 <= gl <= 1:
        raise ValueError("GL 洛伦兹比例应在 0 至 100% 之间")
    terms = [(p,s) for p,s in template_states(template, presets) if states is None or s.label in states]
    if not terms or not any(p.region == template for p,s in terms):
        raise ValueError("请至少选择一个当前元素的化学态")
    x = sample.energy(region)
    hi,lo = (x[0],x[-1]) if window is None else window
    mask = (x <= hi+1e-9) & (x >= lo-1e-9)
    x,y = x[mask], sample.spectra[region].raw[mask]
    if presets[template].o1s_overlap and (not len(x) or x.min() > 537 or x.max() < 540):
        raise ValueError(SB_WARNING)
    if len(x) < max(8,4*len(terms)):
        raise ValueError("拟合窗口内有效数据点不足，请检查上下限")
    bg = background(x,y,method)
    scale = float(np.max(y-bg))
    if scale <= np.finfo(float).eps:
        raise ValueError("所选窗口未检测到正峰")
    signal = (y-bg)/scale
    guesses, lower, upper = [], [], []
    for p,s in terms:
        if not x[-1] <= s.center <= s.center+p.split <= x[0]:
            raise ValueError(f"窗口未覆盖 {s.label} 的模板峰位")
        low,high = s.bounds
        weight = sum(p.ratio)/p.ratio[0]
        guesses.extend([s.center, 1.0, max(0.02,np.interp(s.center,x[::-1],signal[::-1])*weight)])
        lower.extend([low, 0.20, 0])
        upper.extend([high, 5.0, np.inf])
    params = np.array(guesses)
    if presets[template].o1s_overlap:
        # Fit only clean high-BE partner lines before the simultaneous Sb/O fit.
        n = sum(p.region == template for p,s in terms)
        anchor = x >= 535.5
        if anchor.sum() <= 3*n:
            raise ValueError(SB_WARNING)

        def anchor_residual(vector):
            result = np.zeros(anchor.sum())
            for (p,_),(c,w,a) in zip(terms[:n],vector.reshape(-1,3)):
                result += a*p.ratio[1]/sum(p.ratio)*pseudo_voigt(x[anchor],c+p.split,w,gl)
            return result-signal[anchor]

        params[:3*n] = least_squares(anchor_residual,params[:3*n],
                                      bounds=(lower[:3*n],upper[:3*n])).x

    def profiles(vector):
        return [state_profile(x,c,w,a,gl,p) for (p,_),(c,w,a) in zip(terms,vector.reshape(-1,3))]

    result = least_squares(lambda v: np.sum(profiles(v),axis=0)-signal, params,
                           bounds=(lower,upper), x_scale="jac", max_nfev=1000)
    if not result.success:
        raise ValueError("分峰拟合未收敛，请调整窗口或化学态")
    curves, peaks, boundary = {}, [], []
    for i, ((p,s),(c,w,a),curve) in enumerate(zip(terms,result.x.reshape(-1,3),profiles(result.x))):
        a *= scale
        major,minor = p.ratio
        peaks.append(Peak(p.region,s.label,c,w,a*major/(major+minor),
                          c+p.split if minor else None,a*minor/(major+minor),s.oxide))
        curves[s.label] = scale*curve
        low,high = s.bounds
        if min(c-low,high-c,w-0.2,5-w) < 0.002 or a/scale < 0.0001 or any(result.active_mask[3*i:3*i+3]):
            boundary.append(s.label)
    warnings = health_check(peaks,boundary,presets)
    if template == "Ag 3d" and len(terms)>1:
        warnings.append("Ag 化学态峰位接近，面积比例对模型敏感，可结合 Ag MNN 谱核验")
    return FitResult(x,y,bg,bg+sum(curves.values()),curves,peaks,gl,method,template,warnings,{(p.region,s.label):p for p,s in terms})
