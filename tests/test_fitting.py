from copy import deepcopy
import unittest
import numpy as np
from scipy.integrate import cumulative_trapezoid

from xps_core.models import Sample,Spectrum
from model_cases import demo_series, fit_spectrum, health_check, PRESETS
from xps_core.fitting import (
    AUTO, SB_WARNING, background, calibrate,
    main_peak, pseudo_voigt, template_states,
)


def synthetic(region,gl=.3):
    # Construct major and minor lines independently of the production profile builder.
    terms = template_states(region, PRESETS)
    # Wide margins leave the two Linear anchors clear of the Lorentzian tails.
    x = np.arange(min(s.center for p,s in terms)-20,max(s.center+p.split for p,s in terms)+20,0.04)
    y = 25+0.3*(x-x[0])
    expected = {}
    for i,(p,s) in enumerate(terms):
        c,w,area = s.center+0.05,0.95+0.07*i,1800/(1+i)
        a,b = p.ratio
        y += area*a/(a+b)*pseudo_voigt(x,c,w,gl)
        if b:
            y += area*b/(a+b)*pseudo_voigt(x,c+p.split,w,gl)
        expected[s.label] = (c,w,area)
    return Sample("model",{region:Spectrum(x,y)}),expected


class CalibrationTests(unittest.TestCase):
    def test_calibration_absolute_synchronized_and_repeatable(self):
        s = demo_series()[0]
        before = {r:spec.be.copy() for r,spec in s.spectra.items()}
        measured = main_peak(s,"C 1s")
        s.fits["Bi 4f"] = object()
        calibrate(s)
        self.assertEqual(s.status,AUTO)
        self.assertFalse(s.fits)
        self.assertAlmostEqual(s.shift_ev,284.8-measured,8)
        self.assertAlmostEqual(main_peak(s,"C 1s"),284.8,8)
        shift = s.shift_ev
        self.assertEqual(calibrate(s),shift)
        for r,x in before.items():
            np.testing.assert_array_equal(s.spectra[r].be,x)
            np.testing.assert_allclose(s.energy(r),x+shift)

    def test_manual_platform_and_uncorrected(self):
        s = demo_series("series2")[0]
        for mode,value,want in (("手工平移",0.41,0.41),("平台已校",4,0),("未校正",0,0)):
            self.assertEqual(calibrate(s,mode,value),want)
            self.assertEqual(s.status,mode)
        with self.assertRaises(ValueError):
            calibrate(s,"手工平移",np.nan)

    def test_missing_and_edge_carbon(self):
        s = Sample("empty",{})
        with self.assertRaisesRegex(ValueError,"缺少"):
            calibrate(s)
        s.spectra["C 1s"] = Spectrum([283,284,285],[10,20,30])
        with self.assertRaisesRegex(ValueError,"完整主峰"):
            calibrate(s)


class BackgroundTests(unittest.TestCase):
    def test_linear_nonuniform_edges_and_reversal(self):
        x = np.array([1,1.2,2.5,4,7,8])
        linear = 3*x+2
        y = linear + [0,12,23,14,2,0]
        for sign in (1,-1):
            np.testing.assert_allclose(background(x[::sign],y[::sign],"Linear"),linear[::sign])

    def test_shirley_integral_fixed_point_on_irregular_grid(self):
        x = np.linspace(0,1,301)**1.2*10
        signal = np.maximum(0,1-(x-4.8)**2/6)*160
        integral = cumulative_trapezoid(signal,x,initial=0)
        true_bg = 8+40*integral/integral[-1]
        for sign in (1,-1):
            actual = background(x[::sign],(signal+true_bg)[::sign])
            np.testing.assert_allclose(actual,true_bg[::sign],atol=1e-5)
        np.testing.assert_allclose(background(x,np.full_like(x,5)),5)


class FitTests(unittest.TestCase):
    def test_peak_line_shape_unit_area_and_fwhm(self):
        from scipy.integrate import quad
        for gl in (0,0.3,1):
            area,_ = quad(lambda x:pseudo_voigt(x,1.2,0.82,gl),-np.inf,np.inf)
            self.assertAlmostEqual(area,1,places=8)
            center = pseudo_voigt(1.2,1.2,0.82,gl)
            half_height = pseudo_voigt(1.2+0.41,1.2,0.82,gl)
            self.assertAlmostEqual(half_height,center/2)

    def test_all_templates_against_known_centers_widths_and_areas(self):
        for region,preset in PRESETS.items():
            with self.subTest(region=region):
                s,expected = synthetic(region,gl=0.45)
                fit = fit_spectrum(s,region,method="Linear",gl=0.45)
                self.assertEqual(len(fit.peaks),len(expected))
                for peak in fit.peaks:
                    c,w,area = expected[peak.state]
                    self.assertAlmostEqual(peak.center,c,delta=0.025)
                    self.assertAlmostEqual(peak.fwhm,w,delta=0.04)
                    self.assertAlmostEqual(peak.total,area,delta=0.045*area)
                    p = PRESETS[peak.region]
                    if p.split:
                        self.assertAlmostEqual(peak.partner_be-peak.center,p.split,places=8)
                        self.assertAlmostEqual(peak.area/peak.partner_area,p.ratio[0]/p.ratio[1])
                    else:
                        self.assertIsNone(peak.partner_be)
                np.testing.assert_allclose(fit.envelope,fit.bg+sum(fit.curves.values()))
                self.assertLess(np.sqrt(np.mean(fit.residual**2)),3)
                self.assertFalse(health_check(fit.peaks))
                by_element = {}
                for peak in fit.peaks:
                    by_element[peak.region] = by_element.get(peak.region,0)+fit.fractions()[peak.state]
                for total in by_element.values():
                    self.assertAlmostEqual(total,100)
                if region not in ("O 1s","C 1s"):
                    target = [p for p in fit.peaks if p.region==region]
                    oxide = sum(p.total for p in target if p.oxide)
                    self.assertAlmostEqual(fit.oxide_percent(),100*oxide/sum(p.total for p in target))

    def test_sb_missing_clean_partner_and_complete_guided_fit(self):
        s = demo_series()[1]
        calibrate(s)
        with self.assertRaisesRegex(ValueError,SB_WARNING):
            fit_spectrum(s,"Sb 3d",(535,525))
        fit = fit_spectrum(s,"Sb 3d",(542.8,525.5))
        self.assertEqual({p.region for p in fit.peaks},{"Sb 3d","O 1s"})
        sb = [p for p in fit.peaks if p.region=="Sb 3d"]
        self.assertAlmostEqual(fit.oxide_percent(),100*sb[1].total/sum(p.total for p in sb))
        self.assertGreater(fit.oxide_percent(),8)
        self.assertLess(fit.oxide_percent(),17)

    def test_window_and_selective_chemical_states(self):
        s = demo_series()[0]
        fit = fit_spectrum(s,"Te 3d",(589,570),states=["碲化物"])
        self.assertGreaterEqual(fit.x[-1],570)
        self.assertLessEqual(fit.x[0],589)
        self.assertEqual(len(fit.peaks),1)
        self.assertEqual(int(fit.fractions()["碲化物"]),100)
        for options in ({"gl":1.1},{"states":[]},{"window":(570,589)}):
            with self.assertRaises(ValueError):
                fit_spectrum(s,"Te 3d",**options)

    def test_health_checks(self):
        fit = fit_spectrum(demo_series()[0],"Bi 4f")
        bad = deepcopy(fit.peaks)
        bad[0].fwhm,bad[1].fwhm = 0.4,4
        bad[0].partner_be += 0.2
        bad[0].partner_area *= 0.8
        notes = " ".join(health_check(bad,["Bi–O"]))
        for word in ("过窄","过宽","劈裂能偏离","面积比偏离","边界"):
            self.assertIn(word,notes)
