from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

DEFAULT_DATA_DIR = Path(__file__).resolve().parent


class ItemDef(BaseModel):
    item_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    category: Literal["upgrade", "consumable", "cosmetic", "collectible"] = "collectible"
    price: int = Field(ge=0)
    usable: bool = False
    effect: Literal["none", "expand_bank", "coin_box", "equip_title"] = "none"
    effect_value: int | str | None = None


class AchievementDef(BaseModel):
    achievement_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    trigger_event: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    threshold: int = Field(ge=1)
    reward_coins: int = Field(default=0, ge=0)


class CatalogRegistry:
    """Validated in-memory registry of static Phase 1 items and achievements."""

    def __init__(
        self,
        *,
        items: dict[str, ItemDef],
        achievements: dict[str, AchievementDef],
    ) -> None:
        self.items = items
        self.achievements = achievements

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> CatalogRegistry:
        raw_items = json.loads((data_dir / "items.json").read_text(encoding="utf-8"))
        items: dict[str, ItemDef] = {}
        for entry in raw_items:
            item = ItemDef.model_validate(entry)
            if item.item_id in items:
                raise ValueError(f"Duplicate item_id in items.json: {item.item_id}")
            items[item.item_id] = item

        raw_achs = json.loads((data_dir / "achievements.json").read_text(encoding="utf-8"))
        achievements: dict[str, AchievementDef] = {}
        for entry in raw_achs:
            ach = AchievementDef.model_validate(entry)
            if ach.achievement_id in achievements:
                raise ValueError(
                    f"Duplicate achievement_id in achievements.json: {ach.achievement_id}"
                )
            achievements[ach.achievement_id] = ach

        return cls(items=items, achievements=achievements)

    def achievements_for_event(self, event_type: str) -> list[AchievementDef]:
        return [a for a in self.achievements.values() if a.trigger_event == event_type]
