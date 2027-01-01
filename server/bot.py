"""Parameterized rule bot for the built-in single-player mode.

The bot is a linear-scoring heuristic. Its weights live in a local JSON file
(by default ``server/bot_params.json``) so they can be improved offline by
``train_bot.py`` without touching the game rules or rendering anything.
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, fields, is_dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, TYPE_CHECKING, cast

from game.Cards import CommandCard, UnitCard, allCards
from game.Player import Player as GamePlayer
from game.classes.Card import Keyword
from game.classes.Frontline import Unit
from game.classes.Target import ClacAtk, ClacDamage, ClacHqAtk, UnitType
from game.classes.CommandEffect import (
    Anchor,
    CustomAction,
    DamageAction,
    DrawAction,
    EventType,
    HealAction,
    OP_AP,
    OP_CHANGE_EVENT,
    Selection,
    Side,
    Zone,
)
from game.game import DA, DB, F, HQ_A, HQ_B

if TYPE_CHECKING:
    from .game_session import GameSession


@dataclass(frozen=True)
class BotParams:
    """Heuristic weights. All values are float and are clamped to PARAM_BOUNDS."""

    # Common
    min_action_score: float = 0.0
    ap_cost_weight: float = 0.0
    # 穿梭目标时间线偏好（索引 0/1/2 对应 A/B/C）
    timeline_bonus_a: float = 0.0
    timeline_bonus_b: float = 0.0
    # 默认略微偏爱 C 时间线，避免没有本地参数文件时 AI 永远进不去 C 时段。
    timeline_bonus_c: float = 1.0
    warp_friendly_unit_weight: float = 0.0
    warp_enemy_unit_weight: float = 0.0
    # 穿梭目标时间线里“手牌还能打几张”和双方场面价值的偏好
    warp_hand_weight: float = 1.0
    warp_own_value_weight: float = 0.02
    warp_enemy_value_weight: float = -0.02
    # Attack enemy headquarters
    hq_attack_bias: float = 6.0
    hq_damage_weight: float = 1.2
    # Attack a unit
    attack_bias: float = 4.0
    attack_target_atk_weight: float = 2.0
    attack_target_hp_weight: float = 0.5
    attack_kill_bonus: float = 20.0
    attack_death_penalty: float = 14.0
    attack_trade_bonus: float = 8.0
    attack_fighter_bonus: float = 4.0
    attack_own_hp_penalty: float = 0.6
    # Deploy a unit
    deploy_bias: float = 8.0
    deploy_attack_weight: float = 1.0
    deploy_defense_weight: float = 1.0
    deploy_cost_weight: float = 0.5
    deploy_action_cost_weight: float = 0.3
    deploy_prepared_bonus: float = 1.0
    deploy_guard_bonus: float = 0.8
    deploy_blitz_bonus: float = 0.5
    deploy_warp_bonus: float = 0.5
    deploy_front_bonus: float = 1.0
    # Use a command
    command_bias: float = 6.0
    command_enemy_bonus: float = 4.0
    command_friendly_bonus: float = 1.0
    command_any_bonus: float = 2.0
    command_target_atk_weight: float = 1.5
    command_target_hp_weight: float = 0.3
    command_enemy_count_weight: float = 1.0
    command_own_count_weight: float = 0.2
    command_timeline_bonus: float = 0.5
    command_hq_damage_weight: float = 1.0
    command_self_hq_penalty: float = 0.2
    command_event_bonus: float = -8.0
    # Move a unit
    move_bias: float = 1.0
    move_front_bonus: float = 2.0
    move_retreat_bonus: float = 1.0
    retreat_hp_threshold: float = 2.0
    # 断后与亡计
    rearguard_bias: float = 0.0
    rearguard_target_weight: float = 1.0
    rearguard_sacrifice_weight: float = 0.2
    rearguard_no_playable_bonus: float = 4.0
    rearguard_deathrattle_weight: float = 0.5
    deathrattle_bias: float = 0.0
    deathrattle_draw_weight: float = 1.5
    deathrattle_ap_weight: float = 1.5


PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "min_action_score": (0.0, 25.0),
    "ap_cost_weight": (-1.0, 2.0),
    "timeline_bonus_a": (-3.0, 3.0),
    "timeline_bonus_b": (-3.0, 3.0),
    "timeline_bonus_c": (-3.0, 3.0),
    "warp_friendly_unit_weight": (-3.0, 3.0),
    "warp_enemy_unit_weight": (-3.0, 3.0),
    "warp_hand_weight": (0.0, 4.0),
    "warp_own_value_weight": (-0.3, 0.3),
    "warp_enemy_value_weight": (-0.3, 0.3),
    "hq_attack_bias": (-5.0, 30.0),
    "hq_damage_weight": (0.0, 6.0),
    "attack_bias": (-5.0, 30.0),
    "attack_target_atk_weight": (0.0, 6.0),
    "attack_target_hp_weight": (0.0, 4.0),
    "attack_kill_bonus": (0.0, 60.0),
    "attack_death_penalty": (0.0, 60.0),
    "attack_trade_bonus": (0.0, 40.0),
    "attack_fighter_bonus": (0.0, 20.0),
    "attack_own_hp_penalty": (0.0, 4.0),
    "deploy_bias": (-5.0, 30.0),
    "deploy_attack_weight": (0.0, 3.0),
    "deploy_defense_weight": (0.0, 3.0),
    "deploy_cost_weight": (0.0, 3.0),
    "deploy_action_cost_weight": (0.0, 3.0),
    "deploy_prepared_bonus": (-5.0, 10.0),
    "deploy_guard_bonus": (-5.0, 10.0),
    "deploy_blitz_bonus": (-5.0, 10.0),
    "deploy_warp_bonus": (-5.0, 10.0),
    "deploy_front_bonus": (-5.0, 10.0),
    "command_bias": (-5.0, 30.0),
    "command_enemy_bonus": (0.0, 20.0),
    "command_friendly_bonus": (0.0, 20.0),
    "command_any_bonus": (0.0, 20.0),
    "command_target_atk_weight": (0.0, 6.0),
    "command_target_hp_weight": (0.0, 4.0),
    "command_enemy_count_weight": (0.0, 5.0),
    "command_own_count_weight": (0.0, 3.0),
    "command_timeline_bonus": (0.0, 5.0),
    "command_hq_damage_weight": (0.0, 4.0),
    "command_self_hq_penalty": (0.0, 3.0),
    "command_event_bonus": (-20.0, 20.0),
    "move_bias": (-5.0, 20.0),
    "move_front_bonus": (0.0, 10.0),
    "move_retreat_bonus": (0.0, 10.0),
    "retreat_hp_threshold": (0.0, 8.0),
    "rearguard_bias": (-20.0, 30.0),
    "rearguard_target_weight": (0.0, 2.0),
    "rearguard_sacrifice_weight": (0.0, 2.0),
    "rearguard_no_playable_bonus": (0.0, 20.0),
    "rearguard_deathrattle_weight": (0.0, 2.0),
    "deathrattle_bias": (-5.0, 20.0),
    "deathrattle_draw_weight": (0.0, 10.0),
    "deathrattle_ap_weight": (0.0, 10.0),
}


def _extract_params_mapping(raw: object) -> dict[str, Any]:
    if isinstance(raw, dict):
        data = cast(dict[str, Any], raw)
        params = data.get("params")
        if isinstance(params, dict):
            return cast(dict[str, Any], params)
        return data
    return {}


def _clamp_params(mapping: dict[str, Any]) -> BotParams:
    defaults = BotParams()
    values: dict[str, float] = {}
    for field in fields(BotParams):
        raw = mapping.get(field.name, getattr(defaults, field.name))
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = float(getattr(defaults, field.name))
        lo, hi = PARAM_BOUNDS[field.name]
        values[field.name] = max(lo, min(hi, value))
    return BotParams(**values)


def params_from_mapping(mapping: dict[str, Any]) -> BotParams:
    """Public wrapper that clamps a plain parameter dict."""
    return _clamp_params(_extract_params_mapping(mapping))


def default_bot_params_path() -> Path:
    """本地参数文件位置：exe 同目录优先，其次源码 server 目录。"""
    if getattr(sys, "frozen", False):
        exe_side = Path(sys.executable).resolve().parent / "bot_params.json"
        if exe_side.is_file():
            return exe_side
    return Path(__file__).resolve().with_name("bot_params.json")


def load_bot_params(path: str | os.PathLike[str] | None = None) -> BotParams:
    target = Path(path) if path is not None else default_bot_params_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return BotParams()
    return _clamp_params(_extract_params_mapping(raw))


def save_bot_params(
    params: BotParams | dict[str, Any],
    path: str | os.PathLike[str],
    meta: dict[str, Any] | None = None,
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(params, BotParams):
        mapping = asdict(params)
    else:
        mapping = dict(params)
    payload: dict[str, Any] = {"params": mapping}
    if meta is not None:
        payload["meta"] = meta
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, target)


# ---------------------------------------------------------------------------
# Static analysis of a command card's effect tree
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CardEffectInfo:
    needs_enemy_unit: bool = False
    needs_friendly_unit: bool = False
    needs_any_unit: bool = False
    has_enemy_effect: bool = False
    has_friendly_effect: bool = False
    has_any_effect: bool = False
    has_draw: bool = False
    has_heal: bool = False
    has_event_toggle: bool = False
    enemy_hq_damage: int = 0
    self_hq_damage: int = 0
    deathrattle_draw: int = 0
    deathrattle_ap: int = 0


def _iter_nodes(obj: object) -> Iterator[Any]:
    yield obj
    if isinstance(obj, (list, tuple, set, frozenset)):
        for item in cast(Iterable[Any], obj):
            yield from _iter_nodes(item)
    elif is_dataclass(obj) and not isinstance(obj, type):
        for field in fields(obj):
            if field.name.startswith("_"):
                continue
            yield from _iter_nodes(getattr(obj, field.name))


@lru_cache(maxsize=None)
def analyze_card_effects(card_id: int) -> CardEffectInfo:
    card = allCards[card_id]
    needs_enemy = needs_friendly = needs_any = False
    has_enemy = has_friendly = has_any = False
    has_draw = has_heal = has_event_toggle = False
    enemy_hq_damage = 0
    self_hq_damage = 0
    deathrattle_draw = 0
    deathrattle_ap = 0

    for effect in getattr(card, "effects", ()):
        subject = effect.trigger.subjectMatches
        is_deathrattle = (
            effect.trigger.on is EventType.UNIT_DESTROYED
            and subject is not None
            and subject.anchor is Anchor.SELF
        )
        for node in _iter_nodes(effect.actions):
            if is_deathrattle:
                if isinstance(node, DrawAction):
                    deathrattle_draw += (
                        node.amount if isinstance(node.amount, int) else 1
                    )
                elif isinstance(node, CustomAction) and node.op == OP_AP:
                    try:
                        deathrattle_ap += int(node.args.get("值", 0))
                    except (TypeError, ValueError):
                        pass
            if isinstance(node, Selection) and node.anchor is Anchor.SEARCH:
                if node.owner is Side.ENEMY:
                    has_enemy = True
                    if node.zone in (Zone.BOARD, Zone.ANY):
                        needs_enemy = True
                elif node.owner is Side.FRIENDLY:
                    has_friendly = True
                    if node.zone in (Zone.BOARD, Zone.ANY):
                        needs_friendly = True
                else:
                    has_any = True
                    if node.zone in (Zone.BOARD, Zone.ANY):
                        needs_any = True
            elif isinstance(node, DamageAction):
                selection = node.selection
                if (
                    selection.anchor is Anchor.SEARCH
                    and selection.zone is Zone.HQ
                    and isinstance(node.amount, int)
                ):
                    if selection.owner is Side.ENEMY:
                        enemy_hq_damage += node.amount
                    elif selection.owner is Side.FRIENDLY:
                        self_hq_damage += node.amount
            elif isinstance(node, DrawAction):
                has_draw = True
            elif isinstance(node, HealAction):
                has_heal = True
            elif isinstance(node, CustomAction) and node.op == OP_CHANGE_EVENT:
                has_event_toggle = True

    return CardEffectInfo(
        needs_enemy_unit=needs_enemy,
        needs_friendly_unit=needs_friendly,
        needs_any_unit=needs_any,
        has_enemy_effect=has_enemy,
        has_friendly_effect=has_friendly,
        has_any_effect=has_any,
        has_draw=has_draw,
        has_heal=has_heal,
        has_event_toggle=has_event_toggle,
        enemy_hq_damage=enemy_hq_damage,
        self_hq_damage=self_hq_damage,
        deathrattle_draw=deathrattle_draw,
        deathrattle_ap=deathrattle_ap,
    )


# ---------------------------------------------------------------------------
# Bot connection + bot
# ---------------------------------------------------------------------------

class BotConnection:
    """Duck-typed player connection used by GameSession for the AI side."""

    side: Literal["B"] = "B"
    ready: bool = True
    room: Any = None

    async def send(self, data: dict[str, Any]) -> None:
        # The bot has no browser connection; GameSession still calls send().
        return None


class SimpleBot:
    """Parameterized heuristic bot."""

    ACTION_DELAY = 1.5
    MAX_ACTIONS_PER_TURN = 60

    def __init__(
        self,
        session: GameSession,
        side: Literal["A", "B"] = "B",
        params: BotParams | dict[str, Any] | None = None,
    ) -> None:
        self.session = session
        self.side: Literal["A", "B"] = side
        self.game = session.game
        if params is None:
            self.params = load_bot_params()
        elif isinstance(params, BotParams):
            self.params = params
        else:
            self.params = _clamp_params(_extract_params_mapping(params))

    # ---- queries ----

    def _playing(self) -> bool:
        return (
            self.session.status.name == "PLAYING"
            and self.game.IsTurn(self.side)
        )

    def _player(self) -> GamePlayer:
        player = self.game.GetPlayer(self.side)
        if player is None:
            raise RuntimeError("bot player is missing")
        return player

    def _enemy_side(self) -> Literal["A", "B"]:
        return "B" if self.side == "A" else "A"

    def _enemy_hq(self) -> int:
        return HQ_B if self.side == "A" else HQ_A

    def _own_base(self) -> int:
        return DA if self.side == "A" else DB

    def _units(self, owner: Literal["A", "B"]) -> list[Unit]:
        bf = self.game.battlefields[self.game.currentBF]
        result: list[Unit] = []
        for line in bf.frontlines:
            for unit in line.targets:
                if unit.owner == owner and unit.dfns > 0:
                    result.append(unit)
        return result

    def _own_units(self) -> list[Unit]:
        return self._units(self.side)

    def _enemy_units(self) -> list[Unit]:
        return self._units(self._enemy_side())

    def _playable_hand_count(self, timeline: int, action_point: int) -> int:
        """Number of hand cards whose timeline and cost allow playing in the given timeline."""
        player = self._player()
        count = 0
        for handcard in player.handCards:
            if timeline in allCards[handcard.id].timelines \
                    and handcard.cost <= action_point:
                count += 1
        return count

    def _has_playable_hand_card(self) -> bool:
        player = self._player()
        return self._playable_hand_count(
            self.game.currentBF, player.actionPoint) > 0

    def _deathrattle_value(self, cardId: int) -> float:
        """Approximate the value of a card's deathrattle using trained weights."""
        card = allCards[cardId]
        info = analyze_card_effects(cardId)
        value = 0.0
        if any(tag.keyword is Keyword.Deathrattle for tag in card.tags):
            value += self.params.deathrattle_bias
        value += self.params.deathrattle_draw_weight * info.deathrattle_draw
        value += self.params.deathrattle_ap_weight * info.deathrattle_ap
        return value

    # ---- turn driver (server / bot-vs-bot) ----

    async def play_turn(self) -> None:
        import asyncio

        await asyncio.sleep(self.ACTION_DELAY)
        for _ in range(self.MAX_ACTIONS_PER_TURN):
            if not self._playing():
                return
            action = self.choose_action()
            if action is None:
                break
            ok = await self.session.handle_action(self.side, action)
            if not ok:
                break
            await asyncio.sleep(self.ACTION_DELAY)
        if self._playing():
            await self.session.handle_action(
                self.side, {"op_type": "end_turn"}
            )

    # ---- decision ----

    def choose_action(self) -> dict[str, Any] | None:
        if not self._playing():
            return None
        lethal = self._lethal_action()
        if lethal is not None:
            return lethal

        candidates: list[tuple[float, dict[str, Any]]] = []
        candidates.extend(self._command_candidates())
        candidates.extend(self._deploy_candidates())
        candidates.extend(self._attack_candidates())
        candidates.extend(self._move_candidates())
        candidates.extend(self._rearguard_candidates())
        if not candidates:
            return None
        score, action = max(candidates, key=lambda item: item[0])
        if score <= self.params.min_action_score:
            return None
        return action

    def _lethal_action(self) -> dict[str, Any] | None:
        player = self._player()
        enemy = self.game.GetPlayer(self._enemy_side())
        if enemy is None or enemy.hq <= 0:
            return None

        hq_attackers: list[tuple[int, int, Unit]] = []
        for unit in self._own_units():
            _, can_hq = self.game.GetAttackTargets(unit, self.side)
            if not can_hq:
                continue
            damage = ClacHqAtk(unit.tags, unit.atk)
            if damage <= 0:
                continue
            hq_attackers.append((damage, unit.actionCost, unit))
        if hq_attackers:
            chosen = self._pick_lethal_attacker(hq_attackers, enemy.hq, player.actionPoint)
            if chosen is not None:
                return {
                    "op_type": "attack_unit",
                    "unit_id": chosen.id,
                    "target_hq": True,
                }

        # Direct HQ damage from a command (e.g. 水滴). A targeted command needs
        # the target picker, which is handled by the normal candidate path.
        for index, handcard in enumerate(player.handCards):
            card = allCards[handcard.id]
            if not isinstance(card, CommandCard):
                continue
            if not card.effects:
                continue
            if handcard.cost > player.actionPoint:
                continue
            current = self.game.currentBF
            if current not in card.timelines:
                continue
            info = analyze_card_effects(handcard.id)
            if info.enemy_hq_damage < enemy.hq:
                continue
            if info.self_hq_damage >= player.hq:
                continue
            if self.game.GetTargetKind(handcard.id) is not None:
                continue
            action: dict[str, Any] = {
                "op_type": "use_card",
                "card_index": index,
            }
            if self.game.IsTimeWarpCard(handcard.id):
                timelines = [t for t in (0, 1, 2) if t != current]
                if not timelines:
                    continue
                action["timeline"] = max(timelines, key=self.warp_timeline_score)
            return action
        return None

    def _timeline_bias(self, timeline: int) -> float:
        params = self.params
        return (params.timeline_bonus_a, params.timeline_bonus_b,
                params.timeline_bonus_c)[timeline]

    def warp_timeline_score(self, timeline: int) -> float:
        """待穿梭到的时间线：固定偏好 + 可打手牌数 + 该时间线双方兵力/场面价值。"""
        params = self.params
        score = self._timeline_bias(timeline)
        player = self.game.GetPlayer(self.side)
        if player is not None:
            playable = 0
            for handcard in player.handCards:
                card = allCards[handcard.id]
                if timeline in card.timelines and handcard.cost <= player.actionPoint:
                    playable += 1
            score += params.warp_hand_weight * playable
        bf = self.game.battlefields[timeline]
        own = enemy = 0
        own_value = enemy_value = 0
        for line in bf.frontlines:
            for unit in line.targets:
                if unit.dfns <= 0:
                    continue
                value = unit.atk + unit.dfns
                if unit.owner == self.side:
                    own += 1
                    own_value += value
                else:
                    enemy += 1
                    enemy_value += value
        score += params.warp_friendly_unit_weight * own
        score += params.warp_enemy_unit_weight * enemy
        score += params.warp_own_value_weight * own_value
        score += params.warp_enemy_value_weight * enemy_value
        return score

    @staticmethod
    def _pick_lethal_attacker(
        attackers: list[tuple[int, int, Unit]],
        enemy_hq: int,
        action_point: int,
    ) -> Unit | None:
        """Find a subset of HQ attackers that can deal lethal within AP.

        Returns one unit from that subset (the actual attack is repeated each
        call, so the bot just needs to know that lethal is on the table).
        """
        def by_damage(item: tuple[int, int, Unit]) -> float:
            return float(item[0])

        def by_efficiency(item: tuple[int, int, Unit]) -> float:
            return item[0] / max(item[1], 0.0001)

        def by_cost(item: tuple[int, int, Unit]) -> float:
            return float(-item[1])

        for order in (by_damage, by_efficiency, by_cost):
            damage_sum = 0
            cost_sum = 0
            chosen: list[Unit] = []
            for damage, cost, unit in sorted(attackers, key=order, reverse=True):
                damage_sum += damage
                cost_sum += cost
                chosen.append(unit)
                if cost_sum > action_point:
                    break
                if damage_sum >= enemy_hq:
                    return max(chosen, key=lambda u: ClacHqAtk(u.tags, u.atk))
        return None

    def _attack_candidates(self) -> list[tuple[float, dict[str, Any]]]:
        params = self.params
        candidates: list[tuple[float, dict[str, Any]]] = []
        for unit in self._own_units():
            targets, can_hq = self.game.GetAttackTargets(unit, self.side)
            atk = ClacAtk(unit.tags, unit.atk)
            for target_id in targets:
                target = self.game.GetUnitById(target_id)
                if target is None:
                    continue
                counter = self._counter_damage(unit, target)
                # 目标可能有“受到伤害至多 X”之类被动，用实际伤害判断击杀。
                effective_damage = ClacDamage(target.tags, atk)
                kills = effective_damage >= target.dfns
                dies = counter > 0 and counter >= unit.dfns
                score = params.attack_bias
                score += params.attack_target_atk_weight * target.atk
                score += params.attack_target_hp_weight * target.dfns
                score += params.attack_kill_bonus * (1.0 if kills else 0.0)
                score -= params.attack_death_penalty * (1.0 if dies else 0.0)
                score += params.attack_trade_bonus * (1.0 if kills and dies else 0.0)
                score += params.attack_fighter_bonus * (
                    1.0 if target.uType is UnitType.fighter else 0.0
                )
                score -= params.attack_own_hp_penalty * counter
                score -= params.ap_cost_weight * unit.actionCost
                candidates.append((score, {
                    "op_type": "attack_unit",
                    "unit_id": unit.id,
                    "target_id": target.id,
                }))
            if can_hq:
                damage = ClacHqAtk(unit.tags, unit.atk)
                if damage > 0:
                    score = params.hq_attack_bias + params.hq_damage_weight * damage
                    score -= params.ap_cost_weight * unit.actionCost
                    candidates.append((score, {
                        "op_type": "attack_unit",
                        "unit_id": unit.id,
                        "target_hq": True,
                    }))
        return candidates

    def _counter_damage(self, unit: Any, target: Any) -> int:
        if target.uType == UnitType.bomber:
            return 0
        if unit.uType in (UnitType.bomber, UnitType.artillery):
            return 0
        return max(0, ClacAtk(target.tags, target.atk))

    def _deploy_targets(self, card: UnitCard, timeline: int) -> list[str]:
        bf = self.game.battlefields[timeline]
        base = self._own_base()
        result: list[str] = []
        if len(bf.frontlines[base].targets) < bf.frontlines[base].maxTargets:
            result.append("player_base")
        if any(tag.keyword is Keyword.Prepared for tag in card.tags):
            front = bf.frontlines[F]
            enemy_in_front = any(
                unit.owner != self.side and unit.dfns > 0 for unit in front.targets
            )
            if not enemy_in_front and len(front.targets) < front.maxTargets:
                result.append("frontline")
        return result

    def _deploy_candidates(self) -> list[tuple[float, dict[str, Any]]]:
        params = self.params
        player = self._player()
        current = self.game.currentBF
        candidates: list[tuple[float, dict[str, Any]]] = []
        for index, handcard in enumerate(player.handCards):
            card = allCards[handcard.id]
            if not isinstance(card, UnitCard):
                continue
            if handcard.cost > player.actionPoint:
                continue
            if current not in card.timelines:
                continue
            is_warp = self.game.IsTimeWarpCard(handcard.id)
            if is_warp:
                timelines = [t for t in (0, 1, 2) if t != current]
            else:
                timelines = [current]
            keywords = {tag.keyword for tag in card.tags}
            base_score = params.deploy_bias
            base_score += self._deathrattle_value(handcard.id)
            base_score += params.deploy_attack_weight * card.attack
            base_score += params.deploy_defense_weight * card.defense
            base_score -= params.deploy_cost_weight * handcard.cost
            base_score -= params.deploy_action_cost_weight * card.actionCost
            if Keyword.Prepared in keywords:
                base_score += params.deploy_prepared_bonus
            if Keyword.Guard in keywords:
                base_score += params.deploy_guard_bonus
            if Keyword.Blitz in keywords:
                base_score += params.deploy_blitz_bonus
            if is_warp:
                base_score += params.deploy_warp_bonus
            base_score -= params.ap_cost_weight * handcard.cost
            for timeline in timelines:
                for zone in self._deploy_targets(card, timeline):
                    score = base_score
                    if is_warp:
                        score += self.warp_timeline_score(timeline)
                    if zone == "frontline":
                        score += params.deploy_front_bonus
                    action: dict[str, Any] = {
                        "op_type": "deploy_unit",
                        "card_index": index,
                        "target": zone,
                    }
                    if is_warp:
                        action["timeline"] = timeline
                    candidates.append((score, action))
        return candidates

    def _move_candidates(self) -> list[tuple[float, dict[str, Any]]]:
        params = self.params
        candidates: list[tuple[float, dict[str, Any]]] = []
        for unit in self._own_units():
            for target in self.game.GetMoveTargets(unit, self.side):
                if target == F:
                    score = params.move_bias + params.move_front_bonus
                else:
                    if unit.dfns > params.retreat_hp_threshold:
                        continue
                    score = params.move_bias + params.move_retreat_bonus
                score -= params.ap_cost_weight * unit.actionCost
                candidates.append((score, {
                    "op_type": "move_unit",
                    "unit_id": unit.id,
                    "target": "frontline" if target == F else "player_base",
                }))
        return candidates

    def _rearguard_candidates(self) -> list[tuple[float, dict[str, Any]]]:
        """Consider sacrificing a unit for 断后 whenever the rule allows it."""
        params = self.params
        has_playable = self._has_playable_hand_card()
        candidates: list[tuple[float, dict[str, Any]]] = []
        for unit in self._own_units():
            if not self.game.CanRearguard(unit, self.side):
                continue
            deathrattle_value = self._deathrattle_value(unit.cardId)
            for timeline in (0, 1, 2):
                if timeline == self.game.currentBF:
                    continue
                score = params.move_bias + params.rearguard_bias
                score += params.rearguard_target_weight * self.warp_timeline_score(timeline)
                score -= params.rearguard_sacrifice_weight * (unit.atk + unit.dfns)
                score += params.rearguard_deathrattle_weight * deathrattle_value
                if not has_playable:
                    score += params.rearguard_no_playable_bonus
                score -= params.ap_cost_weight
                candidates.append((score, {
                    "op_type": "rearguard",
                    "unit_id": unit.id,
                    "timeline": timeline,
                }))
        return candidates

    def _command_target_candidates(self, card_id: int) -> list[int]:
        kind = self.game.GetTargetKind(card_id)
        if kind is None:
            return []
        side, zone = kind.split("_", 1)
        enemy_units = sorted(
            self._enemy_units(), key=lambda u: (-u.atk, u.dfns)
        )
        friendly_units = sorted(
            self._own_units(), key=lambda u: (-u.atk, u.dfns)
        )
        enemy_hq = self._enemy_hq()
        candidates: list[int] = []
        if zone in ("unit", "any"):
            if side in ("enemy", "any"):
                candidates.extend(u.id for u in enemy_units)
            if side in ("friendly", "any"):
                candidates.extend(u.id for u in friendly_units)
        if zone in ("hq", "any"):
            if side in ("enemy", "any"):
                candidates.append(enemy_hq)
            if side in ("friendly", "any"):
                own_hq = HQ_A if self.side == "A" else HQ_B
                candidates.append(own_hq)
        return candidates

    def _choose_command_target(self, card_id: int) -> int | None:
        for target in self._command_target_candidates(card_id):
            if self.game.CheckCommandTarget(card_id, self.side, target) is None:
                return target
        return None

    def _command_candidates(self) -> list[tuple[float, dict[str, Any]]]:
        params = self.params
        player = self._player()
        current = self.game.currentBF
        enemy_units = self._enemy_units()
        own_units = self._own_units()
        candidates: list[tuple[float, dict[str, Any]]] = []

        for index, handcard in enumerate(player.handCards):
            card = allCards[handcard.id]
            if not isinstance(card, CommandCard):
                continue
            if not card.effects:
                continue
            if handcard.cost > player.actionPoint:
                continue
            if current not in card.timelines:
                continue
            is_warp = self.game.IsTimeWarpCard(handcard.id)
            kind = self.game.GetTargetKind(handcard.id)
            has_target = kind is not None
            if is_warp and has_target:
                # The target has to be picked in the new timeline; no card in
                # the current pool needs this, so keep the bot conservative.
                continue
            info = analyze_card_effects(handcard.id)
            if info.self_hq_damage >= player.hq:
                continue
            if not (info.has_draw or info.has_heal):
                relevant = (
                    (not info.needs_enemy_unit or len(enemy_units) > 0)
                    and (not info.needs_friendly_unit or len(own_units) > 0)
                    and (not info.needs_any_unit or (len(enemy_units) + len(own_units)) > 0)
                )
                if not relevant:
                    continue

            target: int | None = None
            if has_target:
                target = self._choose_command_target(handcard.id)
                if target is None:
                    continue

            score = params.command_bias
            if info.has_enemy_effect:
                score += params.command_enemy_bonus
                score += params.command_enemy_count_weight * len(enemy_units)
            if info.has_friendly_effect:
                score += params.command_friendly_bonus
                score += params.command_own_count_weight * len(own_units)
            if info.has_any_effect:
                score += params.command_any_bonus
            if target is not None:
                target_unit = self.game.GetUnitById(target)
                if target_unit is not None:
                    score += params.command_target_atk_weight * target_unit.atk
                    score += params.command_target_hp_weight * target_unit.dfns
            score += params.command_hq_damage_weight * info.enemy_hq_damage
            score -= params.command_self_hq_penalty * info.self_hq_damage
            if info.has_event_toggle:
                score += params.command_event_bonus
            if is_warp:
                timelines = [t for t in (0, 1, 2) if t != current]
            else:
                timelines = [current]
            score -= params.ap_cost_weight * handcard.cost
            for timeline in timelines:
                score_timeline = score
                if is_warp:
                    score_timeline += params.command_timeline_bonus
                    score_timeline += self.warp_timeline_score(timeline)
                action: dict[str, Any] = {
                    "op_type": "use_card",
                    "card_index": index,
                }
                if target is not None:
                    action["target_id"] = target
                if is_warp:
                    action["timeline"] = timeline
                candidates.append((score_timeline, action))
        return candidates
