import os

os.environ["WOC_DEBUG"] = "0"

import json
import subprocess
import sys
import unittest
from pathlib import Path

from game.ActionRecord import ActionType, LogEntry
from game.Cards import CardToHand, allCards, cardIds
from game.CardInfo import BuildCardInfo
from game.classes.Frontline import CardToUnit
from game.classes.Target import UnitCard
from game.game import Game, E4

ROOT = Path(__file__).resolve().parent.parent


class CardDataTests(unittest.TestCase):
    def test_frontend_card_info_matches_cards_py(self) -> None:
        path = ROOT / "frontend" / "js" / "card_info.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data, BuildCardInfo())
        self.assertEqual(len(data), len(allCards))

    def test_non_debug_deck_splits_whole_pool(self) -> None:
        self.assertNotIn(68, cardIds)
        game = Game()
        covered = set(game.playerA.deck) | set(game.playerB.deck)
        self.assertEqual(covered, set(cardIds))
        self.assertEqual(len(game.playerA.deck) + len(game.playerB.deck), len(cardIds))
        self.assertEqual(len(game.playerA.deck), len(cardIds) // 2)

    def test_every_card_with_effects_has_description(self) -> None:
        for card in allCards:
            if card.effects:
                self.assertTrue(
                    str(card.dect).strip(),
                    f"{card.name} 有效果但没有文案",
                )

    def test_debug_pool_contains_easter_egg_card(self) -> None:
        code = (
            "import json; from game.Cards import cardIds; "
            "print(json.dumps({'len': len(cardIds), 'has68': 68 in cardIds}))"
        )
        env = os.environ.copy()
        env["WOC_DEBUG"] = "1"
        completed = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        data = json.loads(completed.stdout.strip().splitlines()[-1])
        self.assertTrue(data["has68"])
        self.assertGreater(data["len"], len(cardIds))

    def test_chen_qing_zhi_adds_two_white_robes(self) -> None:
        game = Game()
        game.InitDraw()
        game.currentBF = 0
        game.playerA.handCards = [CardToHand(6)]
        game.playerA.actionPoint = 99
        entry = LogEntry(
            TurnNumber=1,
            actorPlayer="A",
            actionType=ActionType.UseCommand,
            actorId=6,
            target=None,
            handCardIdx=0,
            timeline=None,
        )
        result = game.ProcessRecord(entry)
        self.assertEqual(result.state, "ok")
        self.assertEqual(game.playerA.deck[-2:], [8, 8])

    def test_third_world_war_applies_to_both_sides(self) -> None:
        game = Game()
        card_a = allCards[12]
        card_b = allCards[13]
        assert isinstance(card_a, UnitCard)
        assert isinstance(card_b, UnitCard)
        unit_a = CardToUnit(card_a, timeline=1)
        unit_b = CardToUnit(card_b, timeline=1)
        unit_a.id, unit_b.id = 9001, 9002
        unit_a.owner, unit_b.owner = "A", "B"
        unit_a.fl, unit_b.fl = 0, 2
        game.battlefields[1].frontlines[0].targets.append(unit_a)
        game.battlefields[1].frontlines[2].targets.append(unit_b)
        game.playerA.handCards = [CardToHand(9)]
        game.playerB.handCards = [CardToHand(9)]
        before_a, before_b = unit_a.actionCost, unit_b.actionCost

        game.ChangeEvent(E4)

        self.assertEqual(unit_a.actionCost, max(0, before_a - 1))
        self.assertEqual(unit_b.actionCost, max(0, before_b - 1))
        self.assertEqual(game.playerA.handCards[0].cost, 2)
        self.assertEqual(game.playerB.handCards[0].cost, 2)


if __name__ == "__main__":
    unittest.main()
