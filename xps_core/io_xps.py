"""Read physical column positions, including Avantage's unnamed counts/s column."""
import csv
import re
from pathlib import Path
import numpy as np
import openpyxl
import xlrd

from .models import Sample, Spectrum
from .presets import region_name


def _number(v):
    try:
        return float(str(v).replace("\x00", "").strip().replace(",", "."))
    except (TypeError, ValueError):
        return np.nan


def _text(v):
    return "" if v is None else str(v).strip()


def _is_explicit_be(v):
    return re.search(r"binding\s*energy|结合能|^b\.?e\.?\b", _text(v), re.I)


def _is_energy(v):
    return _is_explicit_be(v) or re.search(r"^energy\s*(?:[\[(].*?[\])])?$|^eV$", _text(v), re.I)


def _metadata(rows):
    out = {}
    for row in rows:
        parts = [_text(v) for v in row if _text(v)]
        if parts:
            key, _, value = parts[0].replace("：", ":").partition(":")
            tail = " ".join([value.strip(), *parts[1:]]).strip()
            if not tail:
                match = re.fullmatch(r"(Source Gun Type|Pass Energy|Energy Step Size|Number of Scans)\s+(.+)",
                                     key.strip(),re.I)
                if match:
                    key,tail = match.groups()
            if tail:
                out[key.strip()] = tail
    return out


def _parse(rows, name, fallback):
    rows = [row for row in rows if any(_text(v) for v in row)]
    header = next(((i,j) for i,row in enumerate(rows) for j,v in enumerate(row)
                   if _is_explicit_be(v)), None)
    if header is None:
        header = next(((i,j) for i,row in enumerate(rows) for j,v in enumerate(row)
                       if _is_energy(v) and not (j > 0 and _text(row[j-1]).lower() == "axis")), None)
    start, xi = header if header else (-1, 0)
    first = next((i for i in range(start+1,len(rows)) if len(rows[i]) > xi
                  and np.isfinite(_number(rows[i][xi]))
                  and sum(np.isfinite(_number(v)) for v in rows[i]) >= 2), None)
    if first is None:
        return {}
    labels = rows[start] if header else (rows[first-1] if first else [])
    units = rows[first-1] if header and first > start+1 else []
    data = [r for r in rows[first:] if len(r) > xi and np.isfinite(_number(r[xi]))]
    if len(data) < 3:
        return {}
    width = max(map(len, data))
    values = np.array([[_number(r[j]) if j < len(r) else np.nan for j in range(width)]
                       for r in data])
    columns = [j for j in range(width) if j != xi and np.isfinite(values[:,j]).any()]
    if not columns:
        return {}

    def label(j):
        return _text(labels[j]) if j < len(labels) else ""

    generic_name = "通用谱区" if name in ("Sheet1","Sheet",fallback) else name
    region = region_name(name) or region_name(fallback) or generic_name
    av_layout = "binding energy (e)" in label(xi).lower() or any(
        re.search("backg|envelope|背底|包络",label(j),re.I) for j in columns)
    has_units = bool(units)
    raw = next((j for j in columns if re.search(r"^raw\b|intensity|^counts|^cps$|强度",label(j),re.I)),columns[0])
    if av_layout or has_units:
        raw = next((j for j in columns if not label(j) and j < len(units)
                    and "count" in _text(units[j]).lower()),raw)
    extras, separate = {}, {}
    for j in columns:
        if j == raw:
            continue
        title = label(j) or f"Y{j+1}"
        if re.search("backg|背景|背底",title,re.I):
            title = "Background"
        if re.search("envelope|包络|total fit",title,re.I):
            title = "Envelope"
        if av_layout or title in ("Background","Envelope") or re.search("peak|component|分峰",title,re.I):
            key = title if title not in extras else f"{title} ({j+1})"
            extras[key] = values[:,j]
        else:
            separate[j] = title
    meta = _metadata(rows[:start]) if header else {}
    meta["工作表"] = name

    def spectrum(j, curves):
        ok = np.isfinite(values[:,j])
        raw_unit = _text(units[j]) if j < len(units) else label(j)
        unit = "a.u."
        if re.search(r"counts?\s*/\s*s|cps",raw_unit,re.I):
            unit = "counts/s"
        elif re.search(r"\bcounts?\b",raw_unit,re.I):
            unit = "counts"
        return Spectrum(values[ok,xi],values[ok,j],meta.copy(),{k:v[ok] for k,v in curves.items()},unit)

    primary = region_name(label(raw)) or (label(raw) if separate else "") or region
    result = {primary:spectrum(raw, extras)}
    for j,title in separate.items():
        key = region_name(title) or title
        result[key if key not in result else f"{key} ({j+1})"] = spectrum(j,{})
    return result


def _delimited(path):
    raw = path.read_bytes()
    encodings = ("utf-16",) if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else ("utf-8-sig","gb18030")
    for enc in encodings:
        try:
            text = raw.decode(enc)
            break
        except UnicodeError:
            continue
    else:
        raise ValueError("无法识别文本编码")
    lines = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            line = line.lstrip()[1:].strip()
            if not _is_energy(line):
                continue
        if line.strip():
            lines.append(line)
    # Score actual numeric rows, so punctuation in titles cannot select a delimiter.
    def score(sep):
        total = 0
        for row in csv.reader(lines[-50:],delimiter=sep):
            fields = [v for v in row if v.strip()]
            if len(fields)>=2 and all(np.isfinite(_number(v)) for v in fields):
                total += 1
        return total
    separators = ("\t",";",",")
    scores = [score(sep) for sep in separators]
    if max(scores)>0:
        return list(csv.reader(lines,delimiter=separators[scores.index(max(scores))]))
    # Some tables have text flags in every numeric row.
    for sep in separators:
        if lines and sum(sep in line for line in lines)>=min(3,len(lines)):
            return list(csv.reader(lines,delimiter=sep))
    rows = []
    for line in lines:
        # Keep conventional multiword column names attached to their units.
        line = re.sub(r"binding\s+energy","BE",line,flags=re.I)
        line = re.sub(r"counts\s*/\s*s","counts/s",line,flags=re.I)
        line = re.sub(r"(?<=\w)\s+(?=[\[(])","",line)
        rows.append(re.split(r"\s+",line.strip()))
    return rows


def read_sample(path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".xls":
        book = xlrd.open_workbook(str(path),on_demand=True)
        try:
            sheets = {s.name:[s.row_values(i) for i in range(s.nrows)] for s in book.sheets()}
        finally:
            book.release_resources()
    elif ext == ".xlsx":
        book = openpyxl.load_workbook(path,read_only=True,data_only=True)
        try:
            sheets = {s.title:list(s.values) for s in book.worksheets}
        finally:
            book.close()
    elif ext in (".csv",".txt"):
        sheets = {path.stem:_delimited(path)}
    else:
        raise ValueError(f"不支持的文件类型 {ext}")
    thermo = any("binding energy (e)" in _text(value).lower()
                 for rows in sheets.values() for row in rows[:32] for value in row)
    spectra = {}
    for name,rows in sheets.items():
        if name.strip().lower() in ("peak table","titles"):
            continue
        if thermo and not any(_is_energy(v) for row in rows[:40] for v in row):
            continue
        for key,spectrum in _parse(rows,name,path.stem).items():
            spectra[key if key not in spectra else f"{key} · {name}"] = spectrum
    if not spectra:
        raise ValueError(f"{path.name} 中未找到有效的谱图数据")
    return Sample(path.stem,spectra,source=str(path))
