"""Versioned, local settings and validation of user-defined model groups."""
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .presets import FREE, Preset, State


def catalog(rows):
    """Compile the editable table into independent state and region constraints."""
    presets = {}
    for row in rows:
        region, label, center, radius, split, ratio, oxide, linked = row
        if not region or region == FREE or not label:
            raise ValueError("请填写谱区和态名，自由峰为保留名称")
        try:
            center, radius, split = map(float, (center, radius, split))
            a, b = map(int, ratio.replace("：", ":").split(":"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} 的能量栏须为数值，面积比格式为两个整数（如 3:2）") from exc
        if not all(map(math.isfinite, (center, radius, split))) or radius <= 0 or split < 0:
            raise ValueError("中心须为有限数值，搜索半宽须为正，劈裂须非负")
        if a <= 0 or b < 0 or (split == 0) != (b == 0):
            raise ValueError("单峰使用零劈裂和 1:0，双峰须填写正劈裂和正面积比")
        if region in presets:
            previous = presets[region]
            if previous.linked != linked:
                raise ValueError(f"{region} 各行的关联谱区须一致")
            states = previous.states
        else:
            states = ()
        state = State(label, center, radius, oxide, split, (a, b))
        states += (state,)
        anchor = region == "Sb 3d" and linked == "O 1s" and all(s.split > 0 for s in states)
        presets[region] = Preset(region, split, (a, b), states, anchor, linked)
    for p in presets.values():
        states = p.states
        if p.linked:
            if p.linked == p.region or p.linked not in presets:
                raise ValueError(f"{p.region} 的关联谱区须为本组中的其他谱区")
            states += presets[p.linked].states
        if len({s.label for s in states}) != len(states):
            raise ValueError(f"{p.region} 的参与拟合态名须唯一")
    return presets


def defaults():
    return dict(schema_version=1, library=[], selected_ids=[], last_params={}, preferences={}, recent=[])


class UserStore:
    def __init__(self):
        local = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local/share")
        self.path = Path(os.getenv("APRXPS_CONFIG_DIR") or local / "AprXPS") / "settings.json"
        self.data = defaults()
        self.error = ""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("schema_version") != 1:
                raise ValueError("不支持的配置版本")
            for key, default in self.data.items():
                if type(data.get(key)) is type(default):
                    self.data[key] = data[key]
            for group in self.data["library"]:
                if not all(isinstance(group[k], str) for k in ("id", "name")):
                    raise ValueError("元素组名称或标识无效")
                catalog(group["rows"])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.data = defaults()
            self.error = f"无法读取本地配置 · {exc}"

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        name = None
        try:
            with NamedTemporaryFile("w", dir=self.path.parent, delete=False, encoding="utf-8") as tmp:
                name = tmp.name
                json.dump(self.data, tmp, ensure_ascii=False, indent=2, allow_nan=False)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(name, self.path)
        finally:
            if name:
                Path(name).unlink(missing_ok=True)
