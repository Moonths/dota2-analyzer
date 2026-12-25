"""OpenDota API 客户端"""
import asyncio
import random
import time
import httpx
from typing import Optional

BASE_URL = "https://api.opendota.com/api"
HEADERS = {
    "User-Agent": "Dota2Analyzer/1.0 (contact@example.com)",
    "Accept": "application/json",
}
# 英雄/物品常量几乎不变, 进程内缓存一天, 省下每次分析都打 OpenDota 的配额
CONSTANTS_TTL_SECONDS = 24 * 3600
_constants_cache: dict[str, tuple[float, object]] = {}

TRANSIENT_STATUS_CODES = {
    429,
    500,
    502,
    503,
    504,
    520,
    521,
    522,
    523,
    524,
    525,
    527,
    530,
}


async def _request(
    url: str,
    params: dict = None,
    retries: int = 2,
    timeout: float = 30.0,
) -> dict | list:
    """带重试的请求，429 和 Cloudflare/上游 5xx 都按瞬时错误处理。"""
    last_err = None
    for attempt in range(retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(url, params=params, headers=HEADERS)
                resp.raise_for_status()
                return resp.json()
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            if status in TRANSIENT_STATUS_CODES:
                last_err = e
                if attempt < retries:
                    delay = min(1.5 * (2 ** attempt), 8.0) + random.uniform(0, 0.4)
                    await asyncio.sleep(delay)
                    continue
            raise
        except (httpx.ConnectError, httpx.ReadError, httpx.TimeoutException) as e:
            last_err = e
            if attempt < retries:
                delay = min(1.5 * (2 ** attempt), 8.0) + random.uniform(0, 0.4)
                await asyncio.sleep(delay)
                continue
            raise
    raise last_err


async def _cached_constants(name: str, loader) -> dict:
    hit = _constants_cache.get(name)
    if hit and time.monotonic() - hit[0] < CONSTANTS_TTL_SECONDS:
        return hit[1]
    data = await loader()
    if data:
        _constants_cache[name] = (time.monotonic(), data)
    return data


def friendly_error(e: Exception) -> str:
    """给用户看的错误说明。超时类异常 str() 是空的, 原样拼出来就成了"失败: "。"""
    if isinstance(e, httpx.TimeoutException):
        return "OpenDota 响应超时，请稍后再试"
    return str(e) or type(e).__name__


async def get_match(match_id: int, retries: int = 3) -> dict:
    """获取单场比赛完整数据 (retries 可降为 0/1 用于轮询场景)"""
    return await _request(f"{BASE_URL}/matches/{match_id}", retries=retries, timeout=20.0)


class MatchNotRequestable(Exception):
    """OpenDota 没有这场比赛, 并且拒绝受理解析请求 (POST /request 返回 400)。

    OpenDota 只能补解析它库里已有的比赛: Steam 的 GetMatchDetails 接口已失效,
    OpenDota 不再按比赛 ID 去 Steam 拉新比赛。普通自定义房间 (没有联赛凭证的
    约战/内战) Valve 不对第三方公开, 进不了它的库, 所以对这类比赛是永久拒绝;
    比赛 ID 写错也是同样的响应, 两者从 OpenDota 这边分不出来。
    """

    def __init__(self, match_id: int):
        super().__init__(f"OpenDota 没有比赛 {match_id} 的数据, 拒绝受理解析请求")
        self.match_id = match_id


async def get_match_or_request(match_id: int, wait_rounds: int = 10, interval: float = 5.0) -> Optional[dict]:
    """拉比赛详情; OpenDota 没有 (404) 时提交一次解析请求并轮询。

    返回 None: 请求已受理, 但等了 wait_rounds 轮还没解析完 (稍后重试即可)。
    抛 MatchNotRequestable: OpenDota 拒绝受理, 这场比赛它拿不到。
    抛 httpx.HTTPStatusError: 限流 (429) 或上游故障 (5xx)。
    """
    try:
        return await get_match(match_id)
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 404:
            raise
    resp = await request_parse(match_id)
    if resp is not None:
        if resp.status_code in TRANSIENT_STATUS_CODES:
            resp.raise_for_status()
        if resp.status_code not in (200, 201, 202):
            raise MatchNotRequestable(match_id)
    # 网络异常 (resp is None) 时也照常轮询, 说不定之前已经有人提交过
    for _ in range(wait_rounds):
        await asyncio.sleep(interval)
        try:
            return await get_match(match_id, retries=1)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                continue
            raise
        except Exception:
            continue
    return None


# ── 模式识别 ──
# 只按 lobby_type 判断会把加速模式 (lobby_type=0) 当成普通匹配, 所以先看 game_mode
GAME_MODE_NAMES = {
    0: "未知模式", 1: "中路大战", 2: "队长模式", 3: "随机征召", 4: "单选阵营",
    5: "全随机", 7: "全随机挑战", 8: "中路1v1", 9: "全阵营选择", 12: "破泺之战",
    15: "突变", 16: "人机合作", 17: "人机对战", 18: "活动模式", 19: "全随机死亡竞赛",
    20: "中路单挑", 21: "全阵营征召", 22: "全阵营选择", 23: "加速模式", 24: "突变",
}
LOBBY_TYPE_NAMES = {
    -1: "未知", 0: "普通匹配", 1: "自定义房间", 2: "锦标赛", 3: "教程",
    4: "人机合作", 5: "天梯组排", 6: "天梯单排", 7: "天梯", 8: "中路1v1", 9: "Battle Cup",
    10: "人机对战", 11: "观战", 12: "活动模式", 13: "试炼", 14: "新手", 15: "精选对局",
}


def match_mode(lobby_type, game_mode) -> tuple[str, str]:
    """返回 (给用户看的模式标签, 给 AI 看的模式说明)。

    优先级: 加速模式 > 自定义房间 > 非全阵营选择的游戏模式名 > 大厅类型。
    """
    lobby_type = lobby_type if isinstance(lobby_type, int) else 0
    game_mode = game_mode if isinstance(game_mode, int) else 0
    mode_name = GAME_MODE_NAMES.get(game_mode, "其他模式")

    if game_mode == 23:
        return "加速模式", (
            "加速模式 (Turbo): 一局通常 10-20 分钟, 金币和经验获取大幅加快, "
            "GPM/XPM/伤害普遍比普通模式高出一截, 没有 MMR 评价。"
            "评判时按加速模式的标准, 不要拿普通模式的时长和基准去苛责。"
        )
    if lobby_type == 1:
        return f"自定义房间·{mode_name}", (
            "自定义房间 (约战/内战): 朋友之间组织的比赛, 没有匹配机制, 选手段位可能差距很大, "
            "对低段位选手宽容一些。"
        )
    if game_mode not in (9, 22):
        return mode_name, f"游戏模式: {mode_name} (非全阵营选择, 英雄池和规则与常规不同)"
    if lobby_type == 7:
        return "天梯", "天梯排位"
    if lobby_type == 4:
        return "人机合作", "人机合作 (打电脑)"
    if lobby_type == 2:
        return "锦标赛", "锦标赛/联赛房间"
    label = LOBBY_TYPE_NAMES.get(lobby_type, "普通匹配")
    return label, f"{label} (非排位)"


def is_parse_accepted(resp: Optional[httpx.Response]) -> bool:
    """POST /request 是否受理 (网络异常时 resp 为 None, 算没受理)。"""
    return resp is not None and resp.status_code in (200, 201, 202)


async def request_parse(match_id: int) -> Optional[httpx.Response]:
    """提交 replay 解析任务 (objectives/teamfights 等日志数据需要解析后才有)。

    正确端点是 POST /request/{match_id} (免费档消耗 10 个限速单位), 解析异步进行。
    返回 OpenDota 的响应: 2xx 表示已受理, 400 表示它没有这场比赛 (见 MatchNotRequestable);
    网络异常返回 None。调用方用 is_parse_accepted 判断是否受理。
    """
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            return await client.post(
                f"{BASE_URL}/request/{match_id}", headers=HEADERS
            )
    except Exception:
        return None


async def get_player(player_id: int) -> dict:
    """获取玩家档案"""
    return await _request(f"{BASE_URL}/players/{player_id}")


async def get_player_matches(player_id: int, limit: int = 20) -> list[dict]:
    """获取玩家最近比赛列表"""
    return await _request(f"{BASE_URL}/players/{player_id}/matches", {"limit": limit})


async def get_player_wl(player_id: int) -> dict:
    """获取玩家账号总胜负场次 {"win": W, "lose": L} (OpenDota 返回单元素列表)"""
    data = await _request(f"{BASE_URL}/players/{player_id}/wl")
    if isinstance(data, list):
        data = data[0] if data else {}
    return data if isinstance(data, dict) else {}


async def get_player_ratings(player_id: int) -> list[dict]:
    """获取玩家历史段位记录。

    OpenDota 从 2025-12 起在处理排位赛时记录每位玩家的当时段位,
    每条记录: {"time": "2025-12-12T15:57:04.125Z", "rank_tier": 23}。
    时间戳与比赛结束时刻对齐 (与 STRATZ 同源)。
    限制: 无法回填 2025-12 之前的比赛; 不朽/排行榜玩家返回空数组。
    """
    return await _request(f"{BASE_URL}/players/{player_id}/ratings")


async def get_player_matches_full(
    player_id: int, limit: int = 100, project: list[str] | None = None
) -> list[dict]:
    """获取玩家比赛列表，可指定 project 字段扩展返回（如 rank_tier / start_time）。"""
    params: dict = {"limit": limit}
    if project:
        # OpenDota 接受多次同名 project 参数
        params["project"] = project
    return await _request(f"{BASE_URL}/players/{player_id}/matches", params)


async def get_heroes() -> dict[int, dict]:
    """获取英雄列表 {id: {name, localized_name, ...}}"""
    async def _load():
        heroes = await _request(f"{BASE_URL}/heroes")
        return {h["id"]: h for h in heroes}
    return await _cached_constants("heroes", _load)


async def get_items() -> dict[int, dict]:
    """获取物品常量 {id: {name, dname, cost, ...}} (终局装备 item_N 是数字 id, 要靠它翻译)"""
    async def _load():
        items = await _request(f"{BASE_URL}/constants/items")
        values = items.values() if isinstance(items, dict) else items
        return {v["id"]: v for v in values if isinstance(v, dict) and "id" in v}
    return await _cached_constants("items", _load)


async def get_benchmarks(hero_id: int) -> Optional[dict]:
    """获取指定英雄在各分段的基准数据"""
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(
            f"{BASE_URL}/benchmarks",
            params={"hero_id": hero_id},
            headers=HEADERS,
        )
        if resp.status_code == 200:
            return resp.json()
        return None


def parse_match_overview(data: dict) -> dict:
    """从比赛原始数据中提取关键概览"""
    players = data.get("players", [])
    radiant_win = data.get("radiant_win", False)
    duration = data.get("duration", 0)
    skill = data.get("skill")
    avg_mmr = data.get("avg_mmr")

    return {
        "match_id": data.get("match_id"),
        "radiant_win": radiant_win,
        "duration": duration,
        "skill": skill,
        "avg_mmr": avg_mmr,
        "radiant_score": data.get("radiant_score", 0),
        "dire_score": data.get("dire_score", 0),
        "radiant_team": data.get("radiant_team", {}).get("name", "Radiant"),
        "dire_team": data.get("dire_team", {}).get("name", "Dire"),
    }
