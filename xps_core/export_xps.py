"""Clipboard tables and Excel workbooks use native, unresampled energy grids."""
import csv
import io
import os
import re
import tempfile
from itertools import zip_longest
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .fitting import main_peak, RATIO_TITLE


def stack_curves(samples, region, normalized=True, offset=0.65):
    available = [s for s in samples if region in s.spectra]
    span = max((np.ptp(s.spectra[region].raw) for s in available), default=1)
    for i,s in enumerate(available):
        y = s.spectra[region].raw
        if normalized:
            y = (y-y.min()) / (np.ptp(y) or 1)
        yield s,y + i*offset*(1 if normalized else span)


def curve_columns(s, region, window_only=False):
    spec = s.spectra[region]
    fit = s.fits.get(region)
    x, y = s.energy(region), spec.raw
    if fit and window_only:
        x, y = fit.x, fit.raw
    cols = {"BE (eV)":x, f"Raw ({spec.unit})":y}
    if fit:
        inside = np.isin(x,fit.x)
        curves = {"Background":fit.bg,"Envelope":fit.envelope,"Residual":fit.residual}
        for name, values in fit.curves.items():
            while name in curves or name in ("BE", "Raw", "Display") or name.startswith("AV "):
                name = "Peak " + name
            curves[name] = values
        for name,values in curves.items():
            col = np.full(len(x),np.nan)
            col[inside] = values
            cols[f"{name} ({spec.unit})"] = col
    for name,values in spec.av.items():
        prefix = "AV " if fit else ""
        cols[f"{prefix}{name} ({spec.unit})"] = values[np.isin(s.energy(region),x)]
    if not fit and "Envelope" in spec.av:
        cols[f"Residual ({spec.unit})"] = y-spec.av["Envelope"]
    for key in ("Background","Envelope"):
        cols.setdefault(f"{key} ({spec.unit})", np.full(len(x),np.nan))
    return cols


def origin_tsv(samples, region, mode="series", normalized=True, offset=0.65):
    if mode not in ("series","fit") or (mode=="fit" and len(samples)!=1):
        raise ValueError("请选择一个拟合样品或一组对比样品")
    headers, series = [], []
    for s,display in stack_curves(samples,region,normalized,offset):
        cols = curve_columns(s,region,window_only=mode=="fit")
        if mode=="series":
            unit = "a.u." if normalized else s.spectra[region].unit
            cols[f"Display ({unit})"] = display
        for key,values in cols.items():
            headers.append(f"{s.name} | {region} | {key}")
            series.append(values)
    if not series:
        raise ValueError("当前视图无可复制的曲线")
    buf = io.StringIO()
    writer = csv.writer(buf,delimiter="\t",lineterminator="\n")
    writer.writerow(headers)
    for row in zip_longest(*series,fillvalue=np.nan):
        writer.writerow([format(v,".12g") if np.isfinite(v) else "" for v in row])
    return buf.getvalue()


def export_excel(path, samples, reference):
    if not samples or reference not in samples:
        raise ValueError("需要样品和有效对照样")
    book = Workbook()
    book.properties.creator = book.properties.lastModifiedBy = None
    summary = book.active
    summary.title = "Shift_And_Ratio"
    summary.append(["样品","掺杂量","对照样","谱区","校正状态","平移量 (eV)","主峰 BE (eV)",
                    "相对对照 ΔBE (eV)","氧化态 · "+RATIO_TITLE,"拟合窗口高端 (eV)",
                    "拟合窗口低端 (eV)","背底","体检提示","曲线工作表"])
    params = book.create_sheet("Fit_Parameters")
    params.append(["样品","谱区","元素模板","化学态","主峰 BE (eV)","伴峰 BE (eV)","联动 FWHM (eV)",
                   "主峰面积","伴峰面积","完整面积","积分单位","GL 洛伦兹 (%)","固定 ΔE (eV)",
                   "固定面积比",RATIO_TITLE])
    for s in samples:
        for region,spec in s.spectra.items():
            name = re.sub(r"[\[\]:*?/\\]", "_", f"{s.name} {region}").strip("'")[:31] or "Curve"
            base, n = name, 1
            while name.lower() in {t.lower() for t in book.sheetnames}:
                n += 1
                suffix = f"_{n}"
                name = base[:31-len(suffix)]+suffix
            table = book.create_sheet(name)
            fit = s.fits.get(region)
            peak = main_peak(s,region)
            delta = peak-main_peak(reference,region) if region in reference.spectra else None
            summary.append([s.name,s.doping,reference.name,region,s.status,s.shift_ev,peak,delta,
                            fit.oxide_percent() if fit else None,fit.x[0] if fit else None,
                            fit.x[-1] if fit else None,fit.method if fit else None,
                            "；".join(fit.warnings) if fit else None,name])
            if fit:
                for p in fit.peaks:
                    preset = fit.constraints[p.region, p.state]
                    a,b = preset.ratio
                    params.append([s.name,region,p.region,p.state,p.center,p.partner_be,p.fwhm,p.area,
                                   p.partner_area,p.total,spec.unit+" · eV",100*fit.gl,preset.split,
                                   f"{a}:{b}" if b else "单峰",fit.fractions().get(p.state)])
            cols = curve_columns(s,region)
            table.append(list(cols))
            for row in zip(*cols.values()):
                table.append([float(v) if np.isfinite(v) else None for v in row])
    for sheet in book:
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        for j,cell in enumerate(sheet[1],1):
            cell.font = Font(bold=True,color="40392F")
            cell.fill = PatternFill("solid",fgColor="F8E8BD")
            sheet.column_dimensions[get_column_letter(j)].width = min(55,max(16,2*len(cell.value)+2))
        # Imported sample and column names always remain literal worksheet text.
        for row in sheet:
            for cell in row:
                if cell.data_type=="f":
                    cell.data_type = "s"
    for row in summary.iter_rows(min_row=2,min_col=6,max_col=11):
        for cell in row:
            cell.number_format = "0.00" if cell.column==9 else "0.000"
    for row in params.iter_rows(min_row=2):
        for cell in row:
            if cell.column in (5,6,7,13):
                cell.number_format = "0.000"
            elif cell.column in (8,9,10,12,15):
                cell.number_format = "0.00"
    path = Path(path)
    fd,tmp = tempfile.mkstemp(dir=path.parent,suffix=".xlsx")
    os.close(fd)
    try:
        book.save(tmp)
        os.replace(tmp,path)
    finally:
        book.close()
        Path(tmp).unlink(missing_ok=True)
