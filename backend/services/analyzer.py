"""AI 分析引擎 — 通过 openai/anthropic SDK 调用多模型，生成赛后复盘"""
import asyncio
import json
import re
from config import settings
from services.position_detector import detect_positions
from services.opendota import get_heroes, get_items, match_mode
from services.hero_cn import cn_name
from services.steam import rank_name

AI_TIMEOUT_SECONDS = 90
AI_MAX_ATTEMPTS = 2   # 输出不是合法 JSON 时重试一次
QUALIFIED_SCORE = 60   # is_qualified 不信 AI 的布尔值, 由 score 推导, 避免 65 分却 FAIL
MULTI_KILL_NAMES = {2: "双杀", 3: "三杀", 4: "四杀", 5: "五杀"}
LEAVER_NAMES = {1: "掉线", 2: "长时间掉线", 3: "放弃比赛", 4: "退出游戏", 5: "挂机"}
KEY_ITEMS = {
    "blink", "black_king_bar", "battle_fury", "radiance",
    "aghanims_scepter", "refresher", "divine_rapier",
    "glimmer_cape", "force_staff", "mekansm", "pipe",
    "crimson_guard", "guardian_greaves", "lotus_orb", "solar_crest",
    "blade_mail", "heart", "assault", "sheepstick", "nullifier",
    "orchid", "bloodthorn", "desolator", "monkey_king_bar", "butterfly",
    "silver_edge", "hurricane", "spirit_vessel", "holy_locket", "rod_of_atos",
}
LANE_ROLE_NAMES = {1: "优势路", 2: "中路", 3: "劣势路", 4: "野区"}

# ---- 分段基准表 (粗参照; 选手自带的"同英雄基准百分位"才是精确参照) ----
SKILL_BENCHMARKS = {
    "normal": {
        "label": "Normal (约2000 MMR以下)",
        "carry_gpm": 430, "carry_lh_per_min": 5.0,
        "mid_gpm": 420, "mid_kda_min": 2.0,
        "offlane_gpm": 380,
        "support_obs": 8, "support_sen": 4,
    },
    "high": {
        "label": "High (约2000-3700 MMR)",
        "carry_gpm": 500, "carry_lh_per_min": 6.0,
        "mid_gpm": 480, "mid_kda_min": 2.5,
        "offlane_gpm": 420,
        "support_obs": 12, "support_sen": 6,
    },
    "very_high": {
        "label": "Very High (约3700+ MMR)",
        "carry_gpm": 580, "carry_lh_per_min": 7.0,
        "mid_gpm": 550, "mid_kda_min": 3.0,
        "offlane_gpm": 480,
        "support_obs": 16, "support_sen": 8,
    },
}

SYSTEM_PROMPT = """你是一个 Dota 2 赛后分析师，风格毒舌又客观，幽默但不刻薄。
你的任务是根据提供的比赛数据，生成一场赛后复盘分析。

输出格式：纯 JSON，不要包含 markdown 代码块标记。结构如下：
{
  "mvp": {
    "player_id": "选手编号，例如 P6，必须原样使用数据里给出的编号",
    "reason": "为什么他是MVP（2-3句话，用比赛中的具体表现和真实数据说明，不要套话）"
  },
  "scapegoat": {
    "player_id": "选手编号",
    "reason": "为什么他是本场背锅侠（2-3句话，指出关键失误，语气可以戏谑但不能人身攻击）"
  },
  "position_evals": [
    {
      "player_id": "选手编号",
      "score": 85,
      "summary": "毒舌一句总结，用网络梗或游戏黑话包装。发挥好就夸出花，发挥差就阴阳怪气（例: '这影魔线上像个战神，团战像个超级兵'）",
      "highlights": ["亮点1", "亮点2"],
      "improvements": ["改进建议1", "改进建议2"]
    }
  ],
  "game_summary": "整场比赛的一句话总结（幽默风格）"
}

硬性规则：
1. 选手一律用 player_id（P1-P10）引用，不要写玩家名；英雄名和位置由系统补全，你不用输出。
2. position_evals 必须覆盖全部 10 名选手，每人一条，player_id 不能重复。
3. 数据红线：你写到的任何数字都必须来自给定数据，且含义不能错位（K/D/A 顺序是 击杀/死亡/助攻；GPM 不是总经济；"被击杀来源"是完成击杀的英雄，不等于单杀）。要说"全场最高/最低/第X"这类排名，必须先对比全部 10 人的同一项数据。数据里没有的东西不要编，不要虚构时间点、团战、对话或出装；比赛事件只能引用"比赛事件日志"里真实列出的。
4. 关键事件时间线由系统根据比赛真实日志单独生成，你不需要输出 timeline 字段。

评分与评选：
5. 评分锚点：90+ 该位置本场教科书级；75-89 达标且有亮点；60-74 及格；40-59 明显低于该位置要求；40 以下 关键失误直接葬送比赛。
6. 评分对象是"这个人有没有尽到该分段该位置的职责"，不是输赢本身：败方打出全场最高伤害的核心可以 80+，胜方躺赢混子可以 50-。禁止全队分数只由胜负决定。
7. 位置职责：1号位 看后期输出/补刀/经济转化；2号位 看前期节奏/等级/伤害；3号位 看线上压制/团战先手/塔伤；4号位 看游走/控制/关键团队装（微光、推推、笛子等）；5号位 看视野（插眼/真眼）/保人/团队装。
8. MVP：优先从胜方选贡献最大的人，不一定是数据最华丽的，但一定是最关键的；败方如有 carry 级表现（比如全场最高伤害加最高推塔）也可当选。理由必须点出具体数据。
9. 背锅侠：失误最致命的人，不一定是 KDA 最差的。优先从败方选，看谁在关键团战白给、谁经济垫底、谁该做的位置职责没做（辅助不插眼、核心不推塔、控不到盾）。有挂机/秒退/长时间掉线的选手，直接给 TA 并点名。MVP 和背锅侠不能是同一个人。
10. "同英雄基准百分位"是该选手某项数据在玩同一个英雄的玩家里超过了多少比例，是你评判"打得好不好"最可靠的参照，点评时优先引用它。

文案要求：
11. summary 一句话，20-45 字，必须带一个本场的具体梗或数据，不能写成放到任何一场都成立的话。
12. highlights 1-2 条，每条对应一个给定数据（百分位、伤害、控制、治疗、推塔、肉山、装备时机等）；确实没有亮点就给空数组。
13. improvements 1-3 条，要基于数据和位置职责给出可操作的建议（例如：辅助插眼远低于基准，就建议插眼位置和时机；核心塔伤为 0，就建议参团推塔；被同一个英雄多次击杀，就建议针对性出装或喊队友）。禁止"多打钱""少送""注意站位""保持状态"这种没有数据支撑的废话。90 分以上的选手可以给空数组。
14. 高分段（万古流芳及以上）评判更严苛；低分段（中军及以下）对操作少苛责、对意识多提醒。
15. 幽默毒舌，但不人身攻击：不涉及外貌、家人、地域、性别、疾病，也不要指控玩家开挂作弊。可以用 Dota 圈的梗（"斧王岛一日游""经济犯罪""送头""超级兵""开雾送"）。"""


def get_api_config(provider: str) -> tuple[str, str, str]:
    """返回 (api_key, api_base, default_model)"""
    configs = {
        "openai": (settings.openai_api_key, "https://api.openai.com/v1", "gpt-4o"),
        "deepseek": (settings.deepseek_api_key, "https://api.deepseek.com/v1", "deepseek-chat"),
        "claude": (settings.anthropic_api_key, "", "claude-sonnet-4-20250514"),
    }
    if provider not in configs:
        provider = settings.default_ai_provider
    return configs[provider]


def _fmt_time(sec) -> str:
    sec = int(sec or 0)
    return f"{sec // 60}:{sec % 60:02d}"


def _fmt_duration(sec) -> str:
    sec = int(sec or 0)
    return f"{sec // 60}分{sec % 60}秒"


def _join(parts: list) -> str:
    return " | ".join(str(x) for x in parts if x not in (None, ""))


def build_timeline(match_data: dict, heroes: dict[int, dict], max_events: int = 12) -> list[dict]:
    """从比赛真实日志 (objectives/teamfights/purchase_log) 生成关键事件时间线。

    数据全部来自 OpenDota 解析后的 replay 日志, 时间 100% 真实。
    未解析的比赛 (无 objectives) 会降级为只用一血时间 + 终局比分。
    """
    duration = match_data.get("duration", 0)
    players = match_data.get("players", [])
    events: list[dict] = []

    # 英雄中文名映射: player_slot -> 名字
    slot_hero = {}
    for p in players:
        hero = heroes.get(p.get("hero_id"), {})
        slot_hero[p.get("player_slot")] = cn_name(hero.get("localized_name", "")) or hero.get("localized_name") or "?"

    def _side(team) -> str:
        return {2: "天辉", 3: "夜魇"}.get(team, "")

    # ── 一血 (未解析的比赛也有 first_blood_time) ──
    fbt = match_data.get("first_blood_time")
    fb_desc = "一血诞生"
    if fbt:  # 0/None 说明数据缺失, 不生成假的一血事件
        best = None
        for p in players:
            for k in p.get("kills_log") or []:
                if best is None or abs(k.get("time", 0) - fbt) < abs(best[1] - fbt):
                    best = (p, k.get("time", 0), k.get("key", ""))
        if best and abs(best[1] - fbt) <= 5:
            killer = slot_hero.get(best[0].get("player_slot"), "?")
            fb_desc = f"一血！{killer} 拿下第一个人头"
        events.append({
            "time": fbt, "event_type": "first_blood",
            "description": fb_desc, "importance": "high",
        })

    # ── objectives: 推塔 / 兵营 / 肉山 / 不朽盾 ──
    # 实际数据格式: type=CHAT_MESSAGE_FIRSTBLOOD / building_kill / CHAT_MESSAGE_ROSHAN_KILL / CHAT_MESSAGE_AEGIS
    # building_kill 的 key 如 npc_dota_goodguys_tower1_bot / npc_dota_badguys_barracks / npc_dota_goodguys_fort
    roshan_n = 0
    tower_first = None
    barracks_events = []
    fort_events = []
    for o in match_data.get("objectives") or []:
        t = o.get("time", 0)
        typ = str(o.get("type") or "").lower()
        key = str(o.get("key") or "")
        if t > duration:
            continue
        if "firstblood" in typ:
            continue  # 上面已处理
        if "roshan" in typ:
            roshan_n += 1
            events.append({
                "time": t, "event_type": "roshan",
                "description": f"{_side(o.get('team'))}击杀肉山（第 {roshan_n} 次）",
                "importance": "high",
            })
        elif "aegis" in typ:
            holder = slot_hero.get(o.get("player_slot"))
            events.append({
                "time": t, "event_type": "aegis",
                "description": f"{holder or _side(o.get('team'))}拾取不朽之守护",
                "importance": "low",
            })
        elif "building" in typ or "tower" in typ:
            attacker_slot = o.get("player_slot") or o.get("slot") or 0
            attacker = "天辉" if attacker_slot < 128 else "夜魇"
            owner = "天辉" if "goodguys" in key else "夜魇"
            parts = key.replace("npc_dota_", "").split("_")
            if "tower" in key:
                pos = {"bot": "下路", "mid": "中路", "top": "上路"}.get(parts[-1], "")
                tier = ""
                for seg in parts:
                    if seg.startswith("tower"):
                        tier = {"tower1": "一塔", "tower2": "二塔", "tower3": "高地塔", "tower4": "高地塔"}.get(seg, "")
                desc = f"{attacker}拆掉{owner}{pos}{tier}"
                if tower_first is None or t < tower_first.get("time", t):
                    tower_first = {"time": t, "desc": f"首塔告破！{desc}"}
                elif tier == "高地塔":
                    barracks_events.append({"time": t, "desc": f"{attacker}攻上{owner}高地"})
            elif "barracks" in key:
                barracks_events.append({"time": t, "desc": f"{attacker}拆掉{owner}兵营"})
            elif "fort" in key:
                fort_events.append({"time": t, "desc": f"{attacker}摧毁{owner}基地"})

    if tower_first:
        events.append({
            "time": tower_first["time"], "event_type": "tower",
            "description": tower_first["desc"], "importance": "high",
        })
    for b in barracks_events[:2]:
        events.append({
            "time": b["time"], "event_type": "tower",
            "description": b["desc"], "importance": "high",
        })
    for f_ev in fort_events[:1]:
        events.append({
            "time": f_ev["time"], "event_type": "tower",
            "description": f_ev["desc"], "importance": "critical",
        })

    # ── teamfights: 总死亡 >= 4 的团战 ──
    fights = []
    for tf in match_data.get("teamfights") or []:
        tp = tf.get("players") or []
        if len(tp) < 10:
            continue
        r_deaths = sum(1 for x in tp[:5] if x.get("deaths"))
        d_deaths = sum(1 for x in tp[5:] if x.get("deaths"))
        total = r_deaths + d_deaths
        if total >= 4:
            fights.append((tf.get("start", 0), total, r_deaths, d_deaths))
    fights.sort(key=lambda x: -x[1])
    for start, total, rd, dd in fights[:4]:
        if rd == dd:
            desc = f"一波团战 {total} 人阵亡，双方互有折损（各 {rd} 人）"
        else:
            winner, loser = ("天辉", "夜魇") if rd < dd else ("夜魇", "天辉")
            desc = f"一波团战 {total} 人阵亡，{winner}赢下（{loser}阵亡 {max(rd, dd)} 人）"
        events.append({
            "time": start, "event_type": "teamfight",
            "description": desc,
            "importance": "critical" if total >= 6 else "high",
        })

    # ── 关键装备: 圣剑 / 刷新球 ──
    for p in players:
        for entry in p.get("purchase_log") or []:
            key = entry.get("key", "")
            if key == "divine_rapier":
                events.append({
                    "time": entry.get("time", 0), "event_type": "item",
                    "description": f"孤注一掷！{slot_hero.get(p.get('player_slot'), '?')} 购买圣剑",
                    "importance": "critical",
                })
            elif key == "refresher":
                events.append({
                    "time": entry.get("time", 0), "event_type": "item",
                    "description": f"{slot_hero.get(p.get('player_slot'), '?')} 购买刷新球",
                    "importance": "medium",
                })

    # ── 终局事件 (未解析比赛的兜底, 保证时间线不为空) ──
    if len(events) <= 1:
        rs, ds = match_data.get("radiant_score", 0), match_data.get("dire_score", 0)
        winner = "天辉" if match_data.get("radiant_win") else "夜魇"
        events.append({
            "time": max(duration - 30, 0), "event_type": "end",
            "description": f"{winner}拿下比赛，终局比分 {rs}:{ds}",
            "importance": "critical",
        })

    # 按重要度取前 N 条, 再按时间排序
    weight = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    events.sort(key=lambda e: (-weight.get(e["importance"], 0), e["time"]))
    events = events[:max_events]
    events.sort(key=lambda e: e["time"])
    return events


def _assign_pids(players: list[dict]) -> None:
    """给选手编号: 天辉 P1-P5、夜魇 P6-P10 (按位置排序)。

    AI 用编号引用选手, 玩家名可能为空/重复/带表情, 不适合做匹配键。
    """
    for team, offset in ((True, 1), (False, 6)):
        members = sorted(
            [p for p in players if bool(p.get("isRadiant")) == team],
            key=lambda x: x.get("position", 99),
        )
        for i, p in enumerate(members):
            p["pid"] = f"P{i + offset}"


# 顶部标签里用的短段位名: 标签空间有限, "万古流芳4" 写成 "万古4" (玩家平时也这么说)
RANK_SHORT_NAMES = {
    1: "先锋", 2: "卫士", 3: "中军", 4: "统帅",
    5: "传奇", 6: "万古", 7: "超凡", 8: "不朽",
}
# 顶部标签生成规则的版本号: 规则变了就 +1, 读缓存时会据此用原始比赛数据重算旧结果的标签
SKILL_LEVEL_VERSION = 2


def _rank_short(rank_tier) -> str | None:
    if not rank_tier:
        return None
    tier, star = divmod(int(rank_tier), 10)
    name = RANK_SHORT_NAMES.get(tier)
    if not name:
        return None
    return name if tier >= 8 else f"{name}{star}"


def _rank_range(players: list[dict]) -> str:
    """本局有已知段位的选手, 最低~最高。

    不裁两端。以前去掉最高/最低各 20% "让标题短而准", 结果一局里段位最低的那个人
    从标签里消失, 用户把它读成"我的段位被标成了别人的段位"。
    注意 rank_tier 是 OpenDota 现查的选手最新段位, 不是打这场比赛时的段位。
    """
    tiers = sorted(p.get("rank_tier") for p in players if p.get("rank_tier"))
    if not tiers:
        return ""
    lo, hi = _rank_short(tiers[0]), _rank_short(tiers[-1])
    if not lo or not hi:
        return ""
    return lo if lo == hi else f"{lo}~{hi}"


def _party_text(players: list[dict]) -> str:
    groups: dict[int, list[str]] = {}
    for p in players:
        if p.get("party_id"):
            groups.setdefault(p["party_id"], []).append(p.get("pid", "?"))
    groups = [g for g in groups.values() if len(g) >= 2]
    return " / ".join("、".join(g) for g in groups) or "无"


def _leaver_text(p: dict) -> str:
    status = p.get("leaver_status")
    label = LEAVER_NAMES.get(status) if status else None
    if not label and p.get("abandons"):
        label = "放弃比赛"
    return label or ""


def _percentile_text(p: dict) -> str:
    """同英雄基准百分位 (解析前后都有), 选对点评最有用的几项"""
    bm = p.get("benchmarks") or {}
    wanted = [
        ("gold_per_min", "GPM"), ("last_hits_per_min", "补刀"),
        ("hero_damage_per_min", "英雄伤害"), ("hero_healing_per_min", "治疗"),
        ("tower_damage", "建筑伤害"),
    ]
    parts = []
    for key, label in wanted:
        pct = (bm.get(key) or {}).get("pct")
        if pct is None:
            continue
        # 治疗为 0 时百分位没有意义 (同英雄大家都是 0), 不给 AI 递误导素材
        if key == "hero_healing_per_min" and not p.get("hero_healing"):
            continue
        parts.append(f"{label} {round(pct * 100)}%")
    return " · ".join(parts)


def _killed_by_text(p: dict, hero_by_name: dict) -> str:
    kb = p.get("killed_by") or {}
    pairs = sorted(
        ((hero_by_name.get(k, k.replace("npc_dota_hero_", "")), n) for k, n in kb.items() if n),
        key=lambda x: -x[1],
    )[:3]
    return "、".join(f"{h}×{n}" for h, n in pairs)


def _items_text(p: dict, items: dict) -> str:
    ids = [p.get(f"item_{i}") for i in range(6)] + [p.get("item_neutral")]
    names = [items[i].get("dname") or items[i].get("name") for i in ids if i and i in items]
    return ", ".join(n for n in names if n)


def _key_items_text(p: dict, items_by_name: dict) -> str:
    bought = []
    for entry in p.get("purchase_log") or []:
        key = entry.get("key", "")
        if key in KEY_ITEMS:
            label = (items_by_name.get(key) or {}).get("dname") or key.replace("_", " ")
            bought.append(f"{label}@{entry.get('time', 0) // 60}分钟")
    return ", ".join(bought[:8])


def _streak_text(p: dict) -> str:
    parts = []
    max_streak = max((int(k) for k in (p.get("kill_streaks") or {}).keys()), default=0)
    if max_streak >= 4:
        parts.append(f"最高连杀 {max_streak}")
    for k, n in (p.get("multi_kills") or {}).items():
        label = MULTI_KILL_NAMES.get(int(k))
        if label:
            parts.append(f"{label}×{n}")
    return " / ".join(parts)


def _player_block(p: dict, overview: dict, heroes: dict[int, dict], items: dict,
                  hero_by_name: dict, items_by_name: dict) -> list[str]:
    hero = heroes.get(p.get("hero_id"), {})
    hero_name = cn_name(hero.get("localized_name", "")) or f"Hero_{p.get('hero_id')}"
    name = p.get("personaname") or "未公开"
    won = bool(p.get("isRadiant")) == bool(overview.get("radiant_win"))
    kda = f"{p.get('kills', 0)}/{p.get('deaths', 0)}/{p.get('assists', 0)}"

    head = [p.get("pid", "?"), p.get("position_label", "未知"), p.get("position_name", ""),
            hero_name, f"选手: {name}"]
    rank = rank_name(p.get("rank_tier"))
    if rank:
        head.append(f"段位 {rank}")
    head.append("胜方" if won else "败方")
    leaver = _leaver_text(p)
    if leaver:
        head.append(f"⚠ 中途{leaver}")
    lines = ["### " + " · ".join(str(x) for x in head if x)]

    lines.append("  " + _join([
        f"K/D/A: {kda}",
        f"GPM {p.get('gold_per_min', 0)}",
        f"XPM {p.get('xp_per_min', 0)}",
        f"总经济 {p.get('net_worth', 0)}",
        f"等级 {p.get('level')}",
        f"补刀/反补 {p.get('last_hits', 0)}/{p.get('denies', 0)}",
    ]))
    lines.append("  " + _join([
        f"英雄伤害 {p.get('hero_damage', 0)}",
        f"建筑伤害 {p.get('tower_damage', 0)}",
        f"治疗 {p.get('hero_healing', 0)}",
        f"眩晕 {round(p['stuns'], 1)} 秒" if p.get("stuns") is not None else None,
        f"参团率 {round(p['teamfight_participation'] * 100)}%" if p.get("teamfight_participation") is not None else None,
    ]))

    # 以下字段只有 replay 解析后才有
    extra = _join([
        f"假眼/真眼 {p.get('obs_placed', 0)}/{p.get('sen_placed', 0)}" if p.get("obs_placed") is not None else None,
        f"叠野 {p['camps_stacked']}" if p.get("camps_stacked") is not None else None,
        f"买活 {p['buyback_count']} 次" if p.get("buyback_count") is not None else None,
        f"累计阵亡 {p['life_state_dead']} 秒" if p.get("life_state_dead") is not None else None,
        f"推塔 {p['tower_kills']}" if p.get("tower_kills") is not None else None,
        f"肉山 {p['roshan_kills']}" if p.get("roshan_kills") is not None else None,
        f"对线补刀效率 {p['lane_efficiency_pct']}%" if p.get("lane_efficiency_pct") is not None else None,
    ])
    if extra:
        lines.append("  " + extra)

    streak = _streak_text(p)
    if streak:
        lines.append(f"  连杀记录: {streak}")

    pct = _percentile_text(p)
    if pct:
        lines.append(f"  同英雄基准百分位: {pct}")

    killed_by = _killed_by_text(p, hero_by_name)
    if killed_by:
        lines.append(f"  被击杀来源 (完成击杀的英雄, 前3): {killed_by}")

    lane = p.get("lane_role")
    if lane:
        lines.append(f"  分路: {LANE_ROLE_NAMES.get(lane, lane)}  (位置判定来源: {p.get('position_source', '英雄表')})")

    key_items = _key_items_text(p, items_by_name)
    if key_items:
        lines.append(f"  关键装备: {key_items}")

    final_items = _items_text(p, items)
    extras = []
    if p.get("aghanims_scepter"):
        extras.append("A杖")
    if p.get("aghanims_shard"):
        extras.append("魔晶")
    if final_items or extras:
        lines.append("  终局装备: " + ", ".join(x for x in [final_items] + extras if x))
    return lines


def build_match_context(match_data: dict, heroes: dict[int, dict], items: dict | None = None) -> str:
    """把比赛原始数据构建成 AI 可理解的文本上下文"""
    items = items or {}
    players = detect_positions(match_data.get("players", []))
    _assign_pids(players)
    overview = match_data
    duration_min = (overview.get("duration", 0) or 0) // 60
    skill_level = _skill_str(overview)
    benchmark = _get_benchmark(overview)
    hero_by_name = {h.get("name"): cn_name(h.get("localized_name", "")) for h in heroes.values()}
    items_by_name = {v.get("name"): v for v in items.values()}
    radiant = [p for p in players if p.get("isRadiant")]
    dire = [p for p in players if not p.get("isRadiant")]
    radiant_win = bool(overview.get("radiant_win"))
    leavers = [p for p in players if _leaver_text(p)]

    lines = []
    mode_label, mode_note = match_mode(overview.get("lobby_type"), overview.get("game_mode"))
    lines.append("## 比赛概览")
    lines.append(f"- 比赛ID: {overview.get('match_id')}")
    lines.append(f"- 模式: {mode_label}。{mode_note}")
    lines.append(f"- 时长: {_fmt_duration(overview.get('duration'))}")
    lines.append(f"- 分段: {skill_level}")
    lines.append(f"- 比分: 天辉 {overview.get('radiant_score', '?')} : 夜魇 {overview.get('dire_score', '?')}")
    lines.append(f"- 胜方: {'天辉' if radiant_win else '夜魇'}")
    fbt = overview.get("first_blood_time")
    if fbt is not None:
        lines.append(f"- 一血时间: {_fmt_time(fbt)}")
    lines.append(f"- 开黑: 天辉 {_party_text(radiant)} | 夜魇 {_party_text(dire)}")
    if leavers:
        lines.append("- ⚠ 中途离场: " + "、".join(
            f"{p.get('pid')}({cn_name((heroes.get(p.get('hero_id')) or {}).get('localized_name', ''))}, {_leaver_text(p)})"
            for p in leavers))

    lines.append("\n## 评判参照")
    # 普通模式的分段基准 (Carry GPM 500 之类) 对加速模式完全是误导, 加速局只看同英雄百分位
    if overview.get("game_mode") != 23:
        lines.append(f"- 分段粗基准 ({benchmark['label']}): Carry GPM {benchmark['carry_gpm']} / 正补每分钟 {benchmark['carry_lh_per_min']} | Mid GPM {benchmark['mid_gpm']} | Offlane GPM {benchmark['offlane_gpm']} | 辅助插眼 {benchmark['support_obs']} 假眼 / {benchmark['support_sen']} 真眼")
    lines.append("- 每位选手的\"同英雄基准百分位\"是精确参照: 50% 即超过一半玩同一英雄的玩家, 90% 即顶尖水平。")
    if not (overview.get("objectives") or overview.get("teamfights")):
        lines.append("- 注意: 本场 replay 尚未解析, 没有分路/插眼/出装/击杀来源等细项, 也不要编造这些; 点评只基于给出的数据。")

    for team_name, team_players, won in (("天辉", radiant, radiant_win), ("夜魇", dire, not radiant_win)):
        lines.append(f"\n## {team_name}阵容 ({'胜' if won else '败'})")
        for p in sorted(team_players, key=lambda x: x.get("pid", "")):
            lines.extend(_player_block(p, overview, heroes, items, hero_by_name, items_by_name))

    # 比赛真实事件日志 (点评时引用, 时间真实可信)
    timeline = build_timeline(match_data, heroes)
    if timeline:
        lines.append("\n## 比赛事件日志 (真实数据, 时间准确)")
        for ev in timeline:
            lines.append(f"- [{_fmt_time(ev['time'])}] {ev['description']}")

    return "\n".join(lines)


def _skill_str(data: dict) -> str:
    """比赛页顶部那个模式/分段标签。

    段位部分是"本局"的区间, 描述整局的分段, 不是某个人的段位 (后端也不知道看的人是哪位)。
    """
    skill = data.get("skill")
    avg_mmr = data.get("avg_mmr")
    mode_label, _ = match_mode(data.get("lobby_type"), data.get("game_mode"))
    if mode_label in ("加速模式",) or data.get("lobby_type") == 1:
        # 加速/自定义房间没有分段概念, 不再拼段位
        return mode_label
    base = mode_label
    if avg_mmr:
        base += f" avg {avg_mmr}"
    elif skill:
        base += f" ({ {1: 'Normal', 2: 'High', 3: 'Very High'}.get(skill) })"
    rank_range = _rank_range(data.get("players", []))
    return f"{base} · 本局 {rank_range}" if rank_range else base


def skill_level_label(match_data: dict) -> str:
    """按现行规则给一场比赛算顶部标签 (读缓存时用它重算旧结果的标签)。"""
    return _skill_str(match_data)


def _get_benchmark(data: dict) -> dict:
    labels = {1: "normal", 2: "high", 3: "very_high"}
    key = labels.get(data.get("skill"))
    if not key:
        # 天梯赛 skill 常为空, 用选手段位中位数估: 4 统帅 / 6 万古流芳 为分界
        tiers = sorted(t // 10 for t in (p.get("rank_tier") for p in data.get("players", [])) if t)
        median = tiers[len(tiers) // 2] if tiers else 0
        key = "very_high" if median >= 6 else "high" if median >= 4 else "normal"
    return SKILL_BENCHMARKS.get(key, SKILL_BENCHMARKS["high"])


def _parse_ai_json(content: str) -> dict:
    """清理 markdown 包裹并解析 JSON, 结构不对当解析失败 (触发重试)"""
    content = (content or "").strip()
    if content.startswith("```"):
        content = content.split("\n", 1)[-1]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()
    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            raise ValueError(f"AI 返回格式无法解析: {content[:300]}")
        result = json.loads(match.group())
    if not isinstance(result, dict) or not isinstance(result.get("mvp"), dict) \
            or not isinstance(result.get("scapegoat"), dict) \
            or not isinstance(result.get("position_evals"), list):
        raise ValueError("AI 返回缺少 mvp/scapegoat/position_evals")
    return result


async def _call_ai(provider: str, api_key: str, api_base: str, model: str, user_prompt: str) -> str:
    """调用模型拿原始文本。必须用异步 SDK: 同步 SDK 跑在 async 路由里会卡死整个事件循环。"""
    if provider == "claude":
        import anthropic
        client = anthropic.AsyncAnthropic(api_key=api_key, timeout=AI_TIMEOUT_SECONDS)
        message = await client.messages.create(
            model=model,
            max_tokens=4096,
            temperature=0.8,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return message.content[0].text or ""

    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=api_key, base_url=api_base, timeout=AI_TIMEOUT_SECONDS)
    response = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.8,
        max_tokens=8192,
        # OpenAI / DeepSeek 都支持 JSON mode, 从源头消灭 markdown 包裹和半截 JSON
        response_format={"type": "json_object"},
    )
    return response.choices[0].message.content or ""


async def analyze_match(match_data: dict, provider: str = "deepseek", model: str | None = None) -> dict:
    """核心分析函数: 用 AI 分析比赛"""
    api_key, api_base, default_model = get_api_config(provider)
    if not model:
        model = default_model

    heroes, items = await asyncio.gather(get_heroes(), get_items())
    context = build_match_context(match_data, heroes, items)

    user_prompt = f"请分析以下 Dota 2 比赛:\n\n{context}"

    ai_result = None
    last_err: Exception | None = None
    for attempt in range(AI_MAX_ATTEMPTS):
        content = await _call_ai(provider, api_key, api_base, model, user_prompt)
        if not content:
            last_err = ValueError(f"AI 返回空内容。model={model}")
            continue
        try:
            ai_result = _parse_ai_json(content)
            break
        except (ValueError, json.JSONDecodeError) as e:
            last_err = e
            print(f"[analyze] AI output unparsable (attempt {attempt + 1}/{AI_MAX_ATTEMPTS}): {e}", flush=True)
    if ai_result is None:
        raise last_err or ValueError(f"AI 分析失败。model={model}")

    # 组装最终结果
    players = detect_positions(match_data.get("players", []))
    _assign_pids(players)
    overview = match_data

    player_cards = _build_player_cards(players, heroes, overview)
    radiant_players = [c for c in player_cards if c["is_radiant"]]
    dire_players = [c for c in player_cards if not c["is_radiant"]]

    def _impact(c: dict) -> float:
        return float(c["hero_damage"] or 0) + float(c["tower_damage"] or 0)

    def _ratio(c: dict) -> float:
        k, d, a = (float(x) for x in c["kda"].split("/"))
        return (k * 2 + a) / max(d, 1)

    def _find_card(entry: dict, exclude: set) -> dict | None:
        """按 编号 > 英雄名 > 玩家名 匹配 player_card; exclude 是已选中的编号"""
        def ok(c: dict) -> bool:
            return c["pid"] not in exclude

        pid = str(entry.get("player_id") or "").strip().upper()
        if pid:
            for c in player_cards:
                if ok(c) and c["pid"] == pid:
                    return c
        hero = (entry.get("hero_name") or "").strip()
        if hero:
            for c in player_cards:
                if ok(c) and c["hero_name"] == hero:
                    return c
        name = (entry.get("player_name") or "").strip()
        if name:
            nl = name.lower()
            for c in player_cards:
                cn = c["player_name"].strip().lower()
                if ok(c) and (cn == nl or name in c["player_name"] or c["player_name"] in name):
                    return c
        return None

    def _fallback_mvp() -> dict:
        winners = [c for c in player_cards if c["is_winner"]] or player_cards
        return max(winners, key=_impact)

    def _fallback_scapegoat(mvp: dict) -> dict:
        losers = [c for c in player_cards if not c["is_winner"] and c["pid"] != mvp["pid"]]
        if not losers:
            losers = [c for c in player_cards if c["pid"] != mvp["pid"]]
        return min(losers, key=_ratio)

    def _data_reason(c: dict) -> str:
        return f"{c['hero_name']} 本场 K/D/A {c['kda']}，GPM {c['gpm']}，英雄伤害 {c['hero_damage']}，建筑伤害 {c['tower_damage']}。"

    mvp_entry = ai_result["mvp"]
    sg_entry = ai_result["scapegoat"]
    mvp_card = _find_card(mvp_entry, set()) or _fallback_mvp()
    sg_card = _find_card(sg_entry, {mvp_card["pid"]}) or _fallback_scapegoat(mvp_card)
    if sg_card["pid"] == mvp_card["pid"]:
        sg_card = _fallback_scapegoat(mvp_card)

    # timeline 用真实比赛日志生成 (AI 不再生成, 避免时间/事件编造)
    real_timeline = build_timeline(match_data, heroes)

    # 校正 AI 返回的 position_evals：与 player_cards 严格一一对应。
    # 匹配不上的点评宁可丢弃，也不能错挂到其他英雄上，
    # 否则前端渲染时会出现英雄数据和评论对不上的情况。
    def _norm(s) -> str:
        return "".join((s or "").lower().split())

    _evals = [e for e in (ai_result.get("position_evals") or []) if isinstance(e, dict)]
    _eval_used = [False] * len(_evals)
    _assigned: dict[str, dict] = {}  # pid -> 校正后的点评

    def _bind(pe: dict, c: dict) -> None:
        pe["pid"] = c["pid"]
        pe["position"] = c["position"]
        pe["position_name"] = c.get("position_name", "")
        pe["player_name"] = c["player_name"]
        pe["hero_name"] = c["hero_name"]
        pe["account_id"] = c["account_id"]
        pe["is_radiant"] = c["is_radiant"]
        try:
            pe["score"] = max(0, min(100, int(round(float(pe.get("score", 50))))))
        except (TypeError, ValueError):
            pe["score"] = 50
        pe["is_qualified"] = pe["score"] >= QUALIFIED_SCORE
        pe["summary"] = str(pe.get("summary") or "").strip()
        pe["highlights"] = [str(x) for x in (pe.get("highlights") or []) if str(x).strip()]
        pe["improvements"] = [str(x) for x in (pe.get("improvements") or []) if str(x).strip()]
        _assigned[c["pid"]] = pe

    def _bind_round(match_fn) -> None:
        for ei, pe in enumerate(_evals):
            if _eval_used[ei]:
                continue
            for c in player_cards:
                if c["pid"] in _assigned:
                    continue
                if match_fn(pe, c):
                    _bind(pe, c)
                    _eval_used[ei] = True
                    break

    _bind_round(lambda pe, c: str(pe.get("player_id") or "").strip().upper() == c["pid"])
    _bind_round(lambda pe, c: (lambda n, cn: bool(n) and (n == cn or n in cn or cn in n))(_norm(pe.get("player_name")), _norm(c["player_name"])))
    _bind_round(lambda pe, c: (lambda h, ch: bool(h) and (h == ch or h in ch or ch in h))(_norm(pe.get("hero_name")), _norm(c["hero_name"])))
    # 第四轮：按 position 兜底（AI 拿不准编号时位置通常没错，但仅在同阵营该位置剩余卡片唯一时才认领）
    for ei, pe in enumerate(_evals):
        if _eval_used[ei]:
            continue
        want_pos = pe.get("position")
        candidates = [c for c in player_cards if c["pid"] not in _assigned and c["position"] == want_pos]
        if len(candidates) == 1:
            _bind(pe, candidates[0])
            _eval_used[ei] = True

    # 没被 AI 点评到的选手补一条占位，保证每张卡都有点评且两个阵营数量正确
    for c in player_cards:
        if c["pid"] not in _assigned:
            _assigned[c["pid"]] = {
                "pid": c["pid"],
                "position": c["position"],
                "position_name": c.get("position_name", ""),
                "player_name": c["player_name"],
                "hero_name": c["hero_name"],
                "account_id": c["account_id"],
                "is_radiant": c["is_radiant"],
                "is_qualified": False,
                "score": 50,
                "summary": "本场存在感稀薄，判官翻遍卷宗也没找到属于他的那一页。数据在上，各位自行断案。",
                "highlights": [],
                "improvements": [],
            }

    # 按 (天辉优先, 位置升序) 排序，确保与 player_cards/radiant_players/dire_players 顺序一致
    _corrected_evals = list(_assigned.values())
    _corrected_evals.sort(key=lambda e: (not e.get("is_radiant", False), e.get("position", 99)))
    ai_result["position_evals"] = _corrected_evals

    return {
        "mvp": {**mvp_card, "reason": str(mvp_entry.get("reason") or "").strip() or _data_reason(mvp_card)},
        "scapegoat": {**sg_card, "reason": str(sg_entry.get("reason") or "").strip() or _data_reason(sg_card)},
        "position_evals": ai_result["position_evals"],
        "timeline": real_timeline,
        "timeline_source": "game_log",
        "player_cards": player_cards,
        "radiant_players": radiant_players,
        "dire_players": dire_players,
        "game_summary": str(ai_result.get("game_summary") or "").strip(),
        "radiant_win": overview.get("radiant_win", False),
        "duration": overview.get("duration", 0),
        "skill_level": _skill_str(overview),
        "skill_level_version": SKILL_LEVEL_VERSION,
        "avg_mmr": overview.get("avg_mmr"),
        "model": model,
    }


def _build_player_cards(players: list[dict], heroes: dict[int, dict], overview: dict) -> list[dict]:
    """构建玩家数据卡片"""
    cards = []
    radiant_win = overview.get("radiant_win", False)
    for p in sorted(players, key=lambda x: x.get("position", 99)):
        hero = heroes.get(p.get("hero_id"), {})
        en_name = hero.get("localized_name", "")
        is_radiant = bool(p.get("isRadiant"))
        cards.append({
            "pid": p.get("pid", ""),
            "player_name": p.get("personaname") or str(p.get("account_id", "Unknown")),
            "hero_name": cn_name(en_name) or f"Hero_{p.get('hero_id')}",
            "hero_icon": f"/hero-img/{hero.get('name', 'unknown').replace('npc_dota_hero_', '')}.png",
            "position": p.get("position", 0),
            "position_name": p.get("position_name", ""),
            "is_radiant": is_radiant,
            "kda": f"{p.get('kills',0)}/{p.get('deaths',0)}/{p.get('assists',0)}",
            "gpm": p.get("gold_per_min", 0),
            "xpm": p.get("xp_per_min", 0),
            "net_worth": p.get("net_worth", 0),
            "last_hits": p.get("last_hits", 0),
            "hero_damage": p.get("hero_damage", 0),
            "tower_damage": p.get("tower_damage", 0),
            "obs_placed": p.get("obs_placed", 0),
            "sen_placed": p.get("sen_placed", 0),
            "account_id": p.get("account_id", 0),
            "is_winner": is_radiant == bool(radiant_win),
        })
    return cards
