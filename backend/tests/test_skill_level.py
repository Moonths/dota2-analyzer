"""顶部标签 (模式/分段) 的生成规则, 以及旧缓存结果的标签重算。

背景 (2026-12-28): 有用户反馈"我是传奇1, 却显示万古4"。顶部标签描述的是整局的
段位区间, 不是某个人的段位; 旧规则还会去掉最高/最低各 20%, 段位最低的那个人
直接从标签里消失, 被读成"我的段位被标错了"。

用法: cd backend && python -m unittest discover -s tests -t .
"""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from routers import analysis
from services.analyzer import (
    SKILL_LEVEL_VERSION,
    _rank_range,
    _skill_str,
    skill_level_label,
)


def _players(*ranks):
    return [{"rank_tier": r} for r in ranks]


class RankRangeTest(unittest.TestCase):
    def test_lowest_and_highest_players_are_kept(self):
        # 传奇1 和大多数人差一大截, 也不能被裁掉: 那正是被用户读成"我万古4"的场景
        self.assertEqual(_rank_range(_players(51, 64, 64, 64, 64, 64, 64, 65, 65, 62)), "传奇1~万古5")

    def test_everyone_same_rank_collapses_to_one(self):
        self.assertEqual(_rank_range(_players(64, 64, 64, 64)), "万古4")

    def test_unranked_players_are_ignored(self):
        self.assertEqual(_rank_range(_players(0, None, 52, 55)), "传奇2~传奇5")

    def test_no_known_rank_gives_empty(self):
        self.assertEqual(_rank_range(_players(0, None)), "")
        self.assertEqual(_rank_range([]), "")

    def test_short_names_and_immortal_has_no_star(self):
        self.assertEqual(_rank_range(_players(55, 75)), "传奇5~超凡5")
        self.assertEqual(_rank_range(_players(80, 80)), "不朽")
        self.assertEqual(_rank_range(_players(61, 80)), "万古1~不朽")

    def test_unknown_tier_is_ignored(self):
        self.assertEqual(_rank_range(_players(51, 99)), "")


class SkillLevelLabelTest(unittest.TestCase):
    def test_ranked_match_says_it_is_the_match_span(self):
        data = {"lobby_type": 7, "game_mode": 22, "players": _players(51, 64, 64, 64, 64, 64, 64, 65, 65, 62)}
        self.assertEqual(_skill_str(data), "天梯 · 本局 传奇1~万古5")
        self.assertEqual(skill_level_label(data), "天梯 · 本局 传奇1~万古5")

    def test_match_without_ranks_only_shows_mode(self):
        self.assertEqual(_skill_str({"lobby_type": 0, "game_mode": 22, "players": _players(0, 0)}), "普通匹配")

    def test_turbo_and_custom_lobby_do_not_show_rank(self):
        self.assertEqual(_skill_str({"lobby_type": 0, "game_mode": 23, "players": _players(64)}), "加速模式")
        self.assertEqual(_skill_str({"lobby_type": 1, "game_mode": 2, "players": _players(64)}), "自定义房间·队长模式")


class UpgradeSkillLevelTest(unittest.TestCase):
    def run_upgrade(self, result, raw_data=None, raw_raises=False):
        raw = AsyncMock(side_effect=RuntimeError("db down")) if raw_raises else AsyncMock(return_value=raw_data)
        cache_set = AsyncMock()
        update = AsyncMock()
        with (
            patch("routers.analysis.get_cached_raw_data", raw),
            patch("routers.analysis.cache_set_json", cache_set),
            patch("routers.analysis.update_cached_analysis_result", update),
        ):
            out = asyncio.run(analysis.upgrade_skill_level(1, result))
        return out, raw, cache_set, update

    def test_legacy_result_is_relabelled_from_raw_match_data(self):
        legacy = {"skill_level": "天梯 · 万古4", "timeline_source": "game_log"}
        out, raw, cache_set, update = self.run_upgrade(
            legacy, {"lobby_type": 7, "game_mode": 22, "players": _players(51, 64, 64, 64, 64)}
        )
        self.assertEqual(out["skill_level"], "天梯 · 本局 传奇1~万古4")
        self.assertEqual(out["skill_level_version"], SKILL_LEVEL_VERSION)
        raw.assert_awaited_once_with(1)
        cache_set.assert_awaited_once()
        update.assert_awaited_once()

    def test_current_result_is_left_alone(self):
        current = {"skill_level": "天梯 · 本局 传奇1~万古4", "skill_level_version": SKILL_LEVEL_VERSION}
        out, raw, cache_set, update = self.run_upgrade(current, {"players": []})
        self.assertEqual(out, current)
        raw.assert_not_awaited()
        update.assert_not_awaited()

    def test_missing_raw_data_keeps_old_label(self):
        legacy = {"skill_level": "天梯 · 万古4"}
        out, _, _, update = self.run_upgrade(legacy, None)
        self.assertEqual(out["skill_level"], "天梯 · 万古4")
        update.assert_not_awaited()

    def test_failure_does_not_break_the_response(self):
        legacy = {"skill_level": "天梯 · 万古4"}
        out, _, _, _ = self.run_upgrade(legacy, raw_raises=True)
        self.assertEqual(out["skill_level"], "天梯 · 万古4")


if __name__ == "__main__":
    unittest.main()
