import os

os.environ["WOC_DEBUG"] = "0"

import unittest
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

from game.Cards import CardToHand
from game.game import Game
from server.bot import (
    BotParams,
    PARAM_BOUNDS,
    SimpleBot,
    analyze_card_effects,
    params_from_mapping,
)
from server.bot_trainer import play_headless_match


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def test_headless_match_finishes_without_protocol_errors(self) -> None:
        result = await play_headless_match(
            BotParams(), BotParams(), seed=123, max_turns=150
        )
        self.assertNotIn("error", result)
        self.assertIn(result["winner"], ("A", "B", "draw"))
        self.assertLessEqual(result["turns"], 150)

    def test_parameters_are_clamped(self) -> None:
        params = params_from_mapping({
            "attack_bias": 99999,
            "deploy_bias": -99999,
            "unknown_parameter": 1,
        })
        self.assertEqual(params.attack_bias, PARAM_BOUNDS["attack_bias"][1])
        self.assertEqual(params.deploy_bias, PARAM_BOUNDS["deploy_bias"][0])
        self.assertEqual(params.hq_attack_bias, BotParams().hq_attack_bias)

    def test_new_deathrattles_are_analyzed(self) -> None:
        self.assertEqual(analyze_card_effects(75).deathrattle_draw, 1)
        self.assertEqual(analyze_card_effects(76).deathrattle_ap, 1)

    def test_warp_prefers_timeline_with_playable_hand(self) -> None:
        game = Game()
        game.playerA.actionPoint = 99
        # 两张 C 时段牌和一张 A/B 时段牌
        game.playerA.handCards = [
            CardToHand(48), CardToHand(50), CardToHand(13),
        ]
        params = replace(
            BotParams(),
            timeline_bonus_a=0.0, timeline_bonus_b=0.0, timeline_bonus_c=0.0,
            warp_friendly_unit_weight=0.0, warp_enemy_unit_weight=0.0,
            warp_own_value_weight=0.0, warp_enemy_value_weight=0.0,
        )
        bot = SimpleBot(cast(Any, SimpleNamespace(game=game)), "A", params)
        self.assertGreater(
            bot.warp_timeline_score(2),
            bot.warp_timeline_score(0),
        )


if __name__ == "__main__":
    unittest.main()
