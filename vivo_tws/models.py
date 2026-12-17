"""vivo / iQOO TWS 51-model database extracted from assets/tws_config.json."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


@dataclass
class TwsModelConfig:
    model: int
    name: str
    device_type: int = 1
    project_name: str = ""
    features: Dict[str, Any] = field(default_factory=dict)
    file_model: int = 0

    def feature_level(self, key: str, default: int = 0) -> int:
        val = self.features.get(key, default)
        try:
            return int(val)
        except (TypeError, ValueError):
            return default

    @property
    def supports_anc(self) -> bool:
        return self.feature_level("noise_reduction") > 0

    @property
    def supports_transparent_effect(self) -> bool:
        lv = self.feature_level("noise_reduction")
        return lv in (2, 3, 5)

    @property
    def supports_dual_connection(self) -> bool:
        return self.feature_level("dual_connection") > 0

    @property
    def supports_spatial_audio(self) -> bool:
        return self.feature_level("spatial_audio") > 0 or self.feature_level("spatial_audio_3d") > 0

    @property
    def supports_low_latency(self) -> bool:
        return self.feature_level("low_latency_gaming") > 0

    @property
    def supports_wind_noise(self) -> bool:
        return self.feature_level("noise_anti_wind") > 0

    @property
    def supports_hq_codec(self) -> bool:
        return self.feature_level("high_quality_audio") > 0 or self.feature_level("super_audio") > 0

    @property
    def find_earphone_v1(self) -> bool:
        return self.feature_level("find_earphone") == 1

    def icon_paths(self, assets_dir: Path = ASSETS_DIR) -> Dict[str, Optional[str]]:
        folder = assets_dir / str(self.file_model)
        if not folder.exists():
            folder = assets_dir / str(self.model)
        left = folder / "ic_left.png"
        right = folder / "ic_right.png"
        return {
            "left": f"/assets/{folder.name}/ic_left.png" if left.exists() else None,
            "right": f"/assets/{folder.name}/ic_right.png" if right.exists() else None,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model": self.model,
            "name": self.name,
            "device_type": self.device_type,
            "project_name": self.project_name,
            "features": self.features,
            "icons": self.icon_paths(),
            "capabilities": {
                "anc": self.supports_anc,
                "anc_version": self.feature_level("noise_reduction"),
                "transparent_effect": self.supports_transparent_effect,
                "dual_connection": self.supports_dual_connection,
                "spatial_audio": self.supports_spatial_audio,
                "low_latency_gaming": self.supports_low_latency,
                "wind_noise": self.supports_wind_noise,
                "hq_codec": self.supports_hq_codec,
                "find_earphone": self.feature_level("find_earphone"),
                "audio_effect": self.feature_level("audio_effect"),
                "touch_operation": self.feature_level("touch_operation"),
                "earphone_monitor": self.feature_level("earphone_monitor"),
                "earphone_fit_test": self.feature_level("earphone_fit_test"),
                "hearing_protection": self.feature_level("hearing_protection"),
            },
        }


class ModelDatabase:
    """In-memory index of all vivo & iQOO TWS models from tws_config.json."""

    def __init__(self, assets_dir: Path = ASSETS_DIR) -> None:
        self.assets_dir = assets_dir
        self._by_id: Dict[int, TwsModelConfig] = {}
        self._by_name_lower: Dict[str, TwsModelConfig] = {}
        self._load()

    def _load(self) -> None:
        cfg_file = self.assets_dir / "tws_config.json"
        if not cfg_file.exists():
            return
        raw = json.loads(cfg_file.read_text(encoding="utf-8"))
        entries = raw.get("tws_config", raw) if isinstance(raw, dict) else raw
        for item in entries:
            model_id = int(item.get("model", -1))
            if model_id < 0:
                continue
            name = str(item.get("name", f"vivo TWS ({model_id})"))
            bdata = item.get("bitmap_data") or {}
            file_model = int(bdata.get("file_model", model_id))
            cfg = TwsModelConfig(
                model=model_id,
                name=name,
                device_type=int(item.get("device_type", 1)),
                project_name=str(item.get("project_name", "")),
                features=dict(item.get("feature") or {}),
                file_model=file_model,
            )
            self._by_id[model_id] = cfg
            self._by_name_lower[name.lower()] = cfg
            if cfg.project_name:
                self._by_name_lower[cfg.project_name.lower()] = cfg

    def get_by_id(self, model_id: int) -> Optional[TwsModelConfig]:
        return self._by_id.get(model_id)

    def match_by_name(self, bt_name: str) -> Optional[TwsModelConfig]:
        if not bt_name:
            return None
        low = bt_name.strip().lower()
        if low in self._by_name_lower:
            return self._by_name_lower[low]
        # Longest substring match so "vivo TWS 3 Pro" beats "vivo TWS 3"
        best: Optional[TwsModelConfig] = None
        best_len = 0
        for name_key, cfg in self._by_name_lower.items():
            if len(name_key) >= 4 and (name_key in low or low in name_key):
                if len(name_key) > best_len:
                    best = cfg
                    best_len = len(name_key)
        return best

    def all_models(self) -> List[TwsModelConfig]:
        return [self._by_id[k] for k in sorted(self._by_id)]

    def __len__(self) -> int:
        return len(self._by_id)
