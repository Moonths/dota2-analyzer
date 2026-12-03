"""比赛相关路由"""
import asyncio
from fastapi import APIRouter, HTTPException
from services.opendota import (
    friendly_error,
    get_player,
    get_player_matches,
    get_match,
    get_heroes,
    match_mode,
)
from services.hero_cn import cn_name

router = APIRouter(prefix="/api", tags=["matches"])


async def _player_name(player_id: int) -> str:
    """玩家名只是展示用, 拿不到就回退成 ID, 不能拖垮整个比赛列表"""
    try:
        profile = await get_player(player_id)
        return (profile.get("profile") or {}).get("personaname") or str(player_id)
    except Exception:
        return str(player_id)


@router.get("/players/{player_id}")
async def get_player_info(player_id: int):
    """获取玩家档案"""
    try:
        profile = await get_player(player_id)
        return {"profile": profile}
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"无法获取玩家信息: {friendly_error(e)}")


@router.get("/players/{player_id}/matches")
async def get_player_recent_matches(player_id: int, limit: int = 20):
    """获取玩家最近比赛"""
    try:
        # 比赛列表和玩家名并发拉, OpenDota 慢的时候少等一倍
        matches, player_name = await asyncio.gather(
            get_player_matches(player_id, limit), _player_name(player_id)
        )
        heroes = await get_heroes()

        result = []
        for m in matches:
            hero_id = m.get("hero_id", 0)
            hero = heroes.get(hero_id, {})
            en_name = hero.get("localized_name", "")
            mode_label, _ = match_mode(m.get("lobby_type"), m.get("game_mode"))
            result.append({
                "match_id": m.get("match_id"),
                "hero_name": cn_name(en_name) or f"Hero_{hero_id}",
                "hero_icon": f"/hero-img/{hero.get('name', 'unknown').replace('npc_dota_hero_', '')}.png",
                "kills": m.get("kills", 0),
                "deaths": m.get("deaths", 0),
                "assists": m.get("assists", 0),
                "is_win": m.get("radiant_win") if not (m.get("player_slot", 0) & 128) else not m.get("radiant_win"),
                "duration": m.get("duration", 0),
                "start_time": m.get("start_time", 0),
                "skill": m.get("skill"),
                # 加速模式 lobby_type 也是 0, 只看 lobby 会把它当成普通匹配
                "game_mode": m.get("game_mode"),
                "lobby_type": m.get("lobby_type"),
                "mode_label": mode_label,
            })

        return {
            "player_name": player_name,
            "matches": result,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取比赛列表失败: {friendly_error(e)}")


@router.get("/matches/{match_id}")
async def get_match_info(match_id: int):
    """获取比赛基本信息 (不包含AI分析)"""
    try:
        data = await get_match(match_id)
        heroes = await get_heroes()

        players = []
        for p in data.get("players", []):
            hero = heroes.get(p.get("hero_id"), {})
            en_name = hero.get("localized_name", "")
            players.append({
                "player_name": p.get("personaname", str(p.get("account_id", "Unknown"))),
                "hero_name": cn_name(en_name) or f"Hero_{p.get('hero_id')}",
                "hero_icon": f"/hero-img/{hero.get('name', 'unknown').replace('npc_dota_hero_', '')}.png",
                "kills": p.get("kills", 0),
                "deaths": p.get("deaths", 0),
                "assists": p.get("assists", 0),
                "gpm": p.get("gold_per_min", 0),
                "xpm": p.get("xp_per_min", 0),
                "is_winner": p.get("isRadiant") == data.get("radiant_win"),
            })

        return {
            "match_id": match_id,
            "radiant_win": data.get("radiant_win"),
            "duration": data.get("duration", 0),
            "skill": data.get("skill"),
            "avg_mmr": data.get("avg_mmr"),
            "radiant_score": data.get("radiant_score", 0),
            "dire_score": data.get("dire_score", 0),
            "players": players,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取比赛信息失败: {friendly_error(e)}")
