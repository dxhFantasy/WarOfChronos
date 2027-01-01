import os

os.environ["WOC_DEBUG"] = "0"

import unittest
from types import SimpleNamespace
from typing import Any, cast

from game.ActionRecord import ActionType, LogEntry
from game.Cards import CardToHand, allCards
from game.classes.Card import Timeline
from game.classes.Frontline import CardToUnit, Unit
from game.classes.Target import UnitCard
from game.game import Game
from server.bot import BotParams, SimpleBot


def addUnit(
    game: Game, cardId: int, owner: str, battlefield: Timeline,
    frontline: int, unitId: int
) -> Unit:
    card = allCards[cardId]
    assert isinstance(card, UnitCard)
    unit = CardToUnit(card, timeline=battlefield)
    unit.id = unitId
    unit.owner = owner
    unit.fl = frontline
    game.battlefields[battlefield].frontlines[frontline].targets.append(unit)
    return unit


class RearguardTests(unittest.TestCase):
    def makeDisadvantagedGame(self) -> tuple[Game, Unit]:
        game = Game()
        game.totalTurn = 1
        game.currentBF = 1
        game.playerA.actionPoint = 5
        unitA = addUnit(game, 12, "A", 1, 0, 9001)
        addUnit(game, 12, "B", 1, 2, 9002)
        addUnit(game, 12, "B", 1, 2, 9003)
        return game, unitA

    def test_rearguard_sacrifices_unit_and_switches_timeline(self) -> None:
        game, unitA = self.makeDisadvantagedGame()
        self.assertTrue(game.CanRearguard(unitA, "A"))

        result = game.ProcessRecord(LogEntry(
            TurnNumber=game.totalTurn,
            actorPlayer="A",
            actionType=ActionType.Rearguard,
            actorId=unitA.id,
            target=None,
            handCardIdx=None,
            timeline=2,
        ))

        self.assertEqual(result.state, "ok")
        self.assertEqual(game.currentBF, 2)
        self.assertEqual(game.playerA.actionPoint, 4)
        self.assertNotIn(unitA, game.battlefields[1].frontlines[0].targets)
        self.assertIn("A", game.rearguardUsed)

    def test_rearguard_requires_being_behind_in_units(self) -> None:
        game = Game()
        game.totalTurn = 1
        game.currentBF = 1
        game.playerA.actionPoint = 5
        unitA = addUnit(game, 12, "A", 1, 0, 9001)
        addUnit(game, 12, "B", 1, 2, 9002)
        # 有当前时间线可打出的牌，且不处于单位劣势：不能断后。
        game.playerA.handCards = [CardToHand(64)]

        self.assertFalse(game.CanRearguard(unitA, "A"))
        result = game.ProcessRecord(LogEntry(
            TurnNumber=game.totalTurn,
            actorPlayer="A",
            actionType=ActionType.Rearguard,
            actorId=unitA.id,
            target=None,
            handCardIdx=None,
            timeline=2,
        ))
        self.assertEqual(result.state, "err")

    def test_rearguard_allowed_when_hand_has_no_playable_card(self) -> None:
        game = Game()
        game.totalTurn = 1
        game.currentBF = 1
        game.playerA.actionPoint = 5
        unitA = addUnit(game, 64, "A", 1, 0, 9001)
        addUnit(game, 64, "B", 1, 2, 9002)
        game.playerA.handCards = [CardToHand(50)]

        self.assertTrue(game.CanRearguard(unitA, "A"))

    def test_rearguard_is_once_per_turn(self) -> None:
        game, unitA = self.makeDisadvantagedGame()
        game.rearguardUsed.append("A")

        self.assertFalse(game.CanRearguard(unitA, "A"))
        result = game.ProcessRecord(LogEntry(
            TurnNumber=game.totalTurn,
            actorPlayer="A",
            actionType=ActionType.Rearguard,
            actorId=unitA.id,
            target=None,
            handCardIdx=None,
            timeline=2,
        ))
        self.assertEqual(result.state, "err")

    def deployThenRearguard(self, cardId: int) -> tuple[Game, int]:
        game = Game()
        game.totalTurn = 1
        game.currentBF = 1
        game.playerA.actionPoint = 10
        addUnit(game, 64, "B", 1, 2, 9002)
        addUnit(game, 64, "B", 1, 2, 9003)
        game.playerA.handCards = [CardToHand(cardId)]
        deployed = game.ProcessRecord(LogEntry(
            TurnNumber=game.totalTurn,
            actorPlayer="A",
            actionType=ActionType.Deploy,
            actorId=cardId,
            target=0,
            handCardIdx=0,
        ))
        self.assertEqual(deployed.state, "ok")
        unit = next(
            u
            for fl in game.battlefields[1].frontlines
            for u in fl.targets
            if u.owner == "A" and u.cardId == cardId
        )
        handAfterDeploy = len(game.playerA.handCards)
        result = game.ProcessRecord(LogEntry(
            TurnNumber=game.totalTurn,
            actorPlayer="A",
            actionType=ActionType.Rearguard,
            actorId=unit.id,
            target=None,
            handCardIdx=None,
            timeline=2,
        ))
        self.assertEqual(result.state, "ok")
        return game, handAfterDeploy

    def test_new_signalman_draws_when_sacrificed(self) -> None:
        game, handAfterDeploy = self.deployThenRearguard(75)
        self.assertEqual(game.currentBF, 2)
        self.assertEqual(game.playerA.actionPoint, 8)
        self.assertEqual(handAfterDeploy, 0)
        self.assertEqual(len(game.playerA.handCards), 1)

    def test_new_engineer_refunds_action_point(self) -> None:
        game, handAfterDeploy = self.deployThenRearguard(76)
        self.assertEqual(game.currentBF, 2)
        self.assertEqual(game.playerA.actionPoint, 8)
        self.assertEqual(handAfterDeploy, 0)
        self.assertEqual(len(game.playerA.handCards), 0)

    def test_bot_considers_rearguard_even_with_playable_hand(self) -> None:
        game, unitA = self.makeDisadvantagedGame()
        game.playerA.handCards = [CardToHand(64)]
        game.moved.append(unitA.id)
        game.attacked.append(unitA.id)
        session = SimpleNamespace(
            game=game,
            status=SimpleNamespace(name="PLAYING"),
        )
        bot = SimpleBot(cast(Any, session), "A", BotParams(rearguard_bias=1000.0))

        action = bot.choose_action()

        self.assertIsNotNone(action)
        assert action is not None
        self.assertEqual(action["op_type"], "rearguard")

    def test_bot_uses_rearguard_when_hand_is_stuck(self) -> None:
        game = Game()
        game.totalTurn = 1
        game.currentBF = 1
        game.playerA.actionPoint = 5
        unitA = addUnit(game, 64, "A", 1, 0, 9001)
        addUnit(game, 64, "B", 1, 2, 9002)
        addUnit(game, 64, "B", 1, 2, 9003)
        # 当前 B 时段完全打不出的 C 时段牌。
        game.playerA.handCards = [CardToHand(50)]
        # 让该单位没有普通移动/攻击候选，只剩断后。
        game.moved.append(unitA.id)
        game.attacked.append(unitA.id)
        session = SimpleNamespace(
            game=game,
            status=SimpleNamespace(name="PLAYING"),
        )
        bot = SimpleBot(cast(Any, session), "A", BotParams())

        action = bot.choose_action()

        self.assertIsNotNone(action)
        assert action is not None
        self.assertEqual(action["op_type"], "rearguard")
        self.assertEqual(action["timeline"], 2)


if __name__ == "__main__":
    unittest.main()
