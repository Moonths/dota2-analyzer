"""位置判定: 英雄主位置优先，冲突时GPM仲裁"""
"""位置判定: 真实分路(已解析) > 英雄主位置 > GPM > 辅助装备 多级仲裁"""

from services.hero_position import HERO_PRIMARY, HERO_SECONDARY
import services.hero_position as hp_module

# 归一化：HERO_PRIMARY 里有人手写了 [pos, sec1, sec2] 格式，拆成 primary + merge 到 secondary
_primary: dict[int, int] = {}
_secondary: dict[int, list[int]] = dict(HERO_SECONDARY)
for k, v in HERO_PRIMARY.items():
    if isinstance(v, list):
        _primary[k] = v[0]
        if len(v) > 1:
            existing = _secondary.get(k, [])
            for s in v[1:]:
                if s not in existing:
                    existing.append(s)
            _secondary[k] = existing
    else:
        _primary[k] = v
POSITION_NAMES = {1: "Carry", 2: "Mid", 3: "Offlane", 4: "Soft Support", 5: "Hard Support"}
POSITION_LABELS = {1: "1号位", 2: "2号位", 3: "3号位", 4: "4号位", 5: "5号位"}
LANE_ROLE_NAMES = {1: "优势路", 2: "中路", 3: "劣势路", 4: "野区"}


def hero_primary(hero_id) -> int | None:
    """英雄主位置（HERO_PRIMARY 已归一化为 int，供其他模块复用）"""
    return _primary.get(hero_id)


def _plausible_positions(hero_id) -> set[int]:
    """英雄表里这个英雄可能打的所有位置"""
    return {_primary.get(hero_id)} | set(_secondary.get(hero_id, []))


def detect_positions(players: list[dict]) -> list[dict]:
    """为每个玩家分配 1-5 号位"""
    radiant = [p for p in players if p.get("isRadiant")]
    dire = [p for p in players if not p.get("isRadiant")]

    for team in [radiant, dire]:
        _assign_team(team)

    return players


def _assign_team(team: list[dict]):
    """为一个阵营的5个玩家分配位置"""
    for p in team:
        p["_pos"] = _primary.get(p.get("hero_id", 0))
        p["_done"] = False

    # 第零轮：replay 已解析时用真实分路 (lane_role) 锁定核心位。
    # 同一条分路上可能站着两个人 (辅助陪大哥走优势路 / 双人劣势路),
    # 只认英雄表允许打这个核心位的人; 都允许就按 "英雄主位置正好是这条分路 > GPM 高" 取一个。
    for lane in (1, 2, 3):
        cands = [
            p for p in team
            if p.get("lane_role") == lane and lane in _plausible_positions(p.get("hero_id", 0))
        ]
        if not cands:
            continue
        cands.sort(
            key=lambda p: (_primary.get(p.get("hero_id", 0)) == lane, p.get("gold_per_min", 0)),
            reverse=True,
        )
        p = cands[0]
        p["position"] = lane
        p["position_source"] = "分路"
        p["_done"] = True
        p["_pos"] = None

    taken = {p["position"] for p in team if p["_done"]}

    # 第一轮：无冲突直接分配（分路已占的位置不算空）
    for p in team:
        if p["_done"]:
            continue
        pos = p["_pos"]
        if pos is not None and pos not in taken:
            others = [o for o in team if o is not p and not o["_done"] and o.get("_pos") == pos]
            if not others:
                p["position"] = pos
                p["position_source"] = "英雄"
                p["_done"] = True
                taken.add(pos)

    # 第二轮：冲突解决——同位置多人
    claimed = {p["_pos"] for p in team if not p["_done"] and p["_pos"] is not None}
    for pos in sorted(claimed):
        fighters = [p for p in team if not p["_done"] and p["_pos"] == pos]
        if len(fighters) >= 2:
            # 核心位（1-3）：真实分路正好是这条路的优先, 其次 GPM 高者保留
            if pos <= 3:
                fighters.sort(
                    key=lambda x: (x.get("lane_role") == pos, x.get("gold_per_min", 0)),
                    reverse=True,
                )
            elif pos == 5:
                # 争 5 号位：更像辅助的当 5
                fighters.sort(key=_support_score, reverse=True)
            else:
                # 争 4 号位：更像辅助的该去 5（5 号位经济更少、买眼更多）
                fighters.sort(key=_support_score)
            winner = fighters[0]
            winner["position"] = pos
            winner["position_source"] = "英雄"
            winner["_done"] = True
            taken.add(pos)
            for f in fighters[1:]:
                f["_pos"] = None
        else:
            # 位置已被分路占走, 放弃英雄表的位置, 进入下一轮按次要位置/空位分配
            for f in fighters:
                f["_pos"] = None

    # 第三轮：未分配者→次要位置→剩余空位按GPM填
    undone = [p for p in team if not p["_done"]]
    free = sorted(set(range(1, 6)) - taken)

    # GPM排序（只用于未分配玩家）
    undone.sort(key=lambda x: x.get("gold_per_min", 0), reverse=True)

    for p in undone:
        secondary = _secondary.get(p.get("hero_id", 0), [])
        assigned = False
        for s in secondary:
            if s in free:
                p["position"] = s
                free.remove(s)
                assigned = True
                break
        if not assigned and free:
            # GPM高的拿高优先级空位
            p["position"] = free.pop(0)
            assigned = True
        if not assigned:
            p["position"] = 99
        p["position_source"] = "次要位置" if assigned and p["position"] in secondary else "空位"

    # 收尾一：全队没有核心英雄时, 纯辅助会被硬塞进 1-3 号位。
    # 这种情况下让经济最高的辅助去背核心位的锅, 真正的经济垫底者留在 4/5 号位,
    # 否则 AI 会按 carry 标准去嘲讽一个尽职尽责的 5 号位。
    for p in team:
        plausible = _plausible_positions(p.get("hero_id", 0))
        if p["position"] <= 3 and p["position_source"] == "空位" and not (plausible & {1, 2, 3}):
            richer = [
                o for o in team
                if o["position"] >= 4 and o.get("gold_per_min", 0) > p.get("gold_per_min", 0)
            ]
            if richer:
                o = max(richer, key=lambda x: x.get("gold_per_min", 0))
                p["position"], o["position"] = o["position"], p["position"]
                p["position_source"], o["position_source"] = o["position_source"], "空位"

    # 收尾二：4/5 号位按经济排 (放在最后, 收尾一的互换可能打破 4/5 顺序)。
    # 英雄表区分 4 和 5 本来就很弱, 位置被挤乱时 (核心英雄掉到 5 号位、
    # 低经济辅助占着 4 号位) 用 GPM 兜底: 钱多的当 4。
    pos4 = next((p for p in team if p.get("position") == 4), None)
    pos5 = next((p for p in team if p.get("position") == 5), None)
    if pos4 and pos5 and pos5.get("gold_per_min", 0) > pos4.get("gold_per_min", 0):
        pos4["position"], pos5["position"] = 5, 4
        pos4["position_source"], pos5["position_source"] = pos5["position_source"], pos4["position_source"]

    # 清理
    for p in team:
        pos = p.get("position", 99)
        p["position_name"] = POSITION_NAMES.get(pos, "Unknown")
        p["position_label"] = POSITION_LABELS.get(pos, "未知")
        p.pop("_pos", None)
        p.pop("_done", None)
SUPPORT_ITEMS = {
    "glimmer_cape", "force_staff", "mekansm", "guardian_greaves",
    "solar_crest", "lotus_orb", "pipe", "crimson_guard",
    "holy_locket", "spirit_vessel", "arcane_boots", "aether_lens",
    "urn_of_shadows", "medallion_of_courage", "buckler", "headdress",
    "ring_of_basilius", "vladsmir", "drum_of_endurance", "boots_of_bearing",
    "ward_observer", "ward_sentry",
}


def _support_score(p: dict) -> int:
    """评估玩家辅助倾向得分：0=纯核心, 10=纯辅助"""
    score = 0
    # 辅助装 + 眼
    purchase_log = p.get("purchase_log") or []
    bought_support = 0
    bought_wards = 0
    for entry in purchase_log:
        key = entry.get("key") if isinstance(entry, dict) else (entry[1] if isinstance(entry, (list, tuple)) and len(entry) > 1 else None)
        if not key:
            continue
        if key in SUPPORT_ITEMS:
            bought_support += 1
        if key in ("ward_observer", "ward_sentry"):
            bought_wards += 1
    # 眼: 买了3组以上→高分
    if bought_wards >= 6: score += 3
    elif bought_wards >= 4: score += 2
    elif bought_wards >= 2: score += 1
    if bought_support >= 3: score += 4
    elif bought_support >= 2: score += 3
    elif bought_support >= 1: score += 1
    # GPM
    gpm = p.get("gold_per_min", 0)
    if gpm < 350: score += 2
    elif gpm < 450: score += 1
    return score
