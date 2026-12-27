"""卡牌展示数据的唯一来源。

前端原来直接读取手工维护的 frontend/js/card_info.json，卡牌改字后经常忘记同步。
现在统一从 Cards.py 的卡牌定义生成，服务端接口和导出脚本都走这里。
"""
from __future__ import annotations

from typing import Any

from .Cards import allCards
from .classes.Target import UnitCard


def CardEntry(card: Any) -> dict[str, Any]:
    isUnit = isinstance(card, UnitCard)
    entry: dict[str, Any] = {
        "name": card.name,
        "cost": card.cost,
        "type": "unit" if isUnit else "command",
        "effect": card.dect,
    }
    if isUnit:
        entry.update({
            "attack": card.attack,
            "defense": card.defense,
            "actionCost": card.actionCost,
        })
    return entry


def BuildCardInfo() -> list[dict[str, Any]]:
    return [CardEntry(card) for card in allCards]
