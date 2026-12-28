"""比赛分析相关路由"""
import asyncio
import json
import uuid

import httpx
from fastapi import APIRouter, HTTPException, Query

from config import settings
from database.db import (
    get_cached_analysis_by_match,
    get_cached_raw_data,
    get_db,
    is_valid_analysis,
    save_match_analysis_cache,
    update_cached_analysis_result,
)
from models.schemas import AnalyzeRequest
from services.analyzer import SKILL_LEVEL_VERSION, analyze_match, skill_level_label
from services.cache import (
    CacheLockTimeout,
    cache_get_json,
    cache_set_json,
    resource_lock,
)
from services.opendota import (
    MatchNotRequestable,
    friendly_error,
    get_match,
    get_match_or_request,
    is_parse_accepted,
    request_parse,
)

router = APIRouter(prefix="/api", tags=["analysis"])

ANALYSIS_LOCK_TTL = 180
ANALYSIS_LOCK_WAIT_SECONDS = 90.0
PARSE_WAIT_ROUNDS = 8   # 解析轮询次数
PARSE_WAIT_INTERVAL = 5  # 每轮间隔秒数

CACHE_HINT = "本场已有分析结果，直接为你呈现"

# OpenDota 拒绝受理: 它没有这场比赛。普通自定义房间是 Valve 不对第三方公开,
# 录像还在也解析不了, 所以别把原因说成"录像过期"
NOT_REQUESTABLE_DETAIL = (
    "查不到这场比赛，OpenDota 没有它的数据。普通自定义房间（朋友开黑、约战内战）的数据 "
    "Valve 不对外公开，录像还在也解析不了；天梯、普通匹配、加速模式可以分析。也请核对一下比赛 ID。"
)
# 解析请求已受理, 但等了一会儿还没解析完
PARSE_PENDING_DETAIL = "OpenDota 正在解析这场比赛的录像，通常需要几分钟，稍后再试即可"


def _analysis_cache_key(match_id: int) -> str:
    # v2: timeline 改为真实比赛日志生成, 旧缓存 (AI 编造时间) 全部失效
    return f"dota2:analysis:v2:{match_id}"


async def _ensure_parsed(match_id: int, match_data: dict) -> dict:
    """objectives 为空说明 replay 未解析 (关键事件日志需要解析后才有)。

    触发 OpenDota 后台解析并轮询, 超时就用现有数据降级 (只有一血+终局)。
    轮询中单次失败 (限速/瞬时 5xx) 不放弃, 继续下一轮。
    """
    if match_data.get("objectives") or match_data.get("teamfights"):
        return match_data
    submitted = is_parse_accepted(await request_parse(match_id))
    if not submitted:
        # 提交失败重试一次 (限速常见)
        await asyncio.sleep(3)
        submitted = is_parse_accepted(await request_parse(match_id))
    print(f"[analyze] match {match_id} parse submitted={submitted}", flush=True)
    for i in range(PARSE_WAIT_ROUNDS):
        await asyncio.sleep(PARSE_WAIT_INTERVAL)
        try:
            # 轻量轮询: 内部重试降为 1 次, 避免限速时单轮拖太久
            fresh = await get_match(match_id, retries=1)
        except Exception as e:
            print(f"[analyze] match {match_id} poll {i + 1} failed: {type(e).__name__}", flush=True)
            continue
        if fresh.get("objectives") or fresh.get("teamfights"):
            print(f"[analyze] match {match_id} parsed after {(i + 1) * PARSE_WAIT_INTERVAL}s", flush=True)
            return fresh
    print(f"[analyze] match {match_id} parse not ready, fallback to basic data", flush=True)
    return match_data


def _with_share_url(result: dict) -> dict:
    if result.get("share_id") and not result.get("share_url"):
        result["share_url"] = f"{settings.share_base_url}/share/{result['share_id']}"
    return result


def _mark_cached(result: dict, source: str) -> dict:
    out = dict(result)
    out["cached"] = True
    out["cache_source"] = source
    out["message"] = CACHE_HINT
    return _with_share_url(out)


def _mark_fresh(result: dict) -> dict:
    out = dict(result)
    out["cached"] = False
    out["cache_source"] = "fresh"
    out["message"] = "分析完成"
    return _with_share_url(out)


async def upgrade_skill_level(match_id: int, result: dict) -> dict:
    """旧缓存的顶部标签是按旧规则生成的 (裁掉两端、没写"本局")。

    规则版本不同就用缓存的原始比赛数据重算一次: 只换标签, 不重新调 AI;
    结果写回 Redis 和 SQLite, 之后不再重算。失败不影响返回, 只是标签维持原样。
    """
    if result.get("skill_level_version") == SKILL_LEVEL_VERSION:
        return result
    try:
        raw_data = await get_cached_raw_data(match_id)
        if not raw_data:
            return result
        result["skill_level"] = skill_level_label(raw_data)
        result["skill_level_version"] = SKILL_LEVEL_VERSION
        await cache_set_json(_analysis_cache_key(match_id), result)
        await update_cached_analysis_result(match_id, result)
    except Exception as e:
        print(f"[analyze] match {match_id} skill_level upgrade failed: {type(e).__name__}: {e}", flush=True)
    return result


async def _load_cached_analysis(match_id: int) -> tuple[dict | None, str | None]:
    """按 Redis -> SQLite 顺序读取共享缓存。

    旧版本结果 (AI 编造时间线) 与降级结果 (解析失败, 只有一血+终局)
    都视为无缓存, 下次请求会重新分析。
    """
    cache_key = _analysis_cache_key(match_id)
    redis_cached = await cache_get_json(cache_key)
    if is_valid_analysis(redis_cached):
        return await upgrade_skill_level(match_id, redis_cached), "redis"

    db_cached = await get_cached_analysis_by_match(match_id)
    if is_valid_analysis(db_cached):
        await cache_set_json(cache_key, db_cached)
        return await upgrade_skill_level(match_id, db_cached), "database"
    return None, None


@router.get("/quota")
async def get_quota(openid: str = Query(default="anonymous")):
    """兼容旧版小程序: 每日分析额度已取消, 永远返回"不限"。

    旧客户端拿 remaining <= 0 判断是否弹"次数用完", 所以给一个足够大的数,
    等小程序发版后这个接口就没人调了。
    """
    unlimited = 9999
    return {
        "limit": None,
        "used": 0,
        "remaining": unlimited,
        "unlimited": True,
        # 保留旧字段，方便小程序过渡。
        "analysis_limit": None,
        "analysis_remaining": unlimited,
        "smurf_limit": None,
        "smurf_remaining": unlimited,
    }


@router.get("/analysis/{match_id}/cache")
async def get_cached_match_analysis(match_id: int):
    """只读查询已有比赛分析。"""
    cached, source = await _load_cached_analysis(match_id)
    if not cached:
        raise HTTPException(status_code=404, detail="暂无该比赛的缓存分析")
    return _mark_cached(cached, source or "database")


@router.post("/analyze")
async def analyze_match_endpoint(req: AnalyzeRequest):
    cache_key = _analysis_cache_key(req.match_id)

    cached, source = await _load_cached_analysis(req.match_id)
    if cached:
        return _mark_cached(cached, source or "database")

    try:
        async with resource_lock(
            f"analysis:{req.match_id}",
            ttl=ANALYSIS_LOCK_TTL,
            wait_timeout=ANALYSIS_LOCK_WAIT_SECONDS,
        ):
            # 拿到锁后必须再查一次，避免两个请求同时通过首轮缓存检查。
            cached, source = await _load_cached_analysis(req.match_id)
            if cached:
                return _mark_cached(cached, source or "database")

            try:
                match_data = await get_match_or_request(req.match_id)
            except MatchNotRequestable:
                raise HTTPException(status_code=404, detail=NOT_REQUESTABLE_DETAIL)
            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                if status in (502, 503, 504, 520, 521, 522, 523, 524, 525):
                    raise HTTPException(
                        status_code=502,
                        detail="OpenDota 暂时不可用，请稍后再试",
                    )
                if status == 429:
                    raise HTTPException(
                        status_code=503,
                        detail="OpenDota 请求过于频繁，请稍后再试",
                    )
                raise HTTPException(status_code=500, detail=f"无法获取比赛数据: {friendly_error(e)}")
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"无法获取比赛数据: {friendly_error(e)}")
            # None: 解析请求已被 OpenDota 受理, 但 50 秒内还没解析完, 不是比赛不存在
            if not match_data:
                raise HTTPException(status_code=409, detail=PARSE_PENDING_DETAIL)

            if not match_data.get("players"):
                raise HTTPException(status_code=404, detail="比赛数据为空或尚未解析")

            # replay 未解析时触发解析, 拿真实事件日志 (objectives/teamfights)
            match_data = await _ensure_parsed(req.match_id, match_data)

            provider = req.provider or settings.default_ai_provider

            try:
                result = await analyze_match(match_data, provider=provider, model=req.model)
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"AI 分析失败: {str(e)}")

            # replay 没解析成功 -> 时间线只有一血+终局的降级结果:
            # 标记 degraded, 不写 SQLite 永久缓存, Redis 只存 10 分钟,
            # OpenDota 恢复后重新分析即可拿到完整真实时间线
            degraded = not (match_data.get("objectives") or match_data.get("teamfights"))
            result["degraded"] = degraded

            share_id = uuid.uuid4().hex[:12]
            result["share_id"] = share_id
            result["match_id"] = req.match_id
            result["provider"] = provider
            result["model"] = result["model"] or req.model or provider
            result["share_url"] = f"{settings.share_base_url}/share/{share_id}"

            if not degraded:
                player_names = json.dumps([c["player_name"] for c in result.get("player_cards", [])])
                hero_names = json.dumps([c["hero_name"] for c in result.get("player_cards", [])])
                analysis_result_json = json.dumps(result, ensure_ascii=False)
                raw_data_json = json.dumps(match_data, ensure_ascii=False)

                db = await get_db()
                try:
                    # 旧表仅用于旧分享链接兜底; 同一比赛重新分析时覆盖旧行, 避免主键冲突
                    await db.execute(
                        """INSERT OR REPLACE INTO match_analyses
                           (id, match_id, share_id, provider, model, raw_data,
                            analysis_result, player_names, hero_names,
                            skill_level, avg_mmr, radiant_win, duration, openid)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '')""",
                        (
                            f"{req.match_id}_{provider}",
                            req.match_id,
                            share_id,
                            provider,
                            result["model"],
                            raw_data_json,
                            analysis_result_json,
                            player_names,
                            hero_names,
                            result.get("skill_level", ""),
                            result.get("avg_mmr"),
                            result.get("radiant_win", False),
                            result.get("duration", 0),
                        ),
                    )
                    await save_match_analysis_cache(
                        db,
                        match_id=req.match_id,
                        share_id=share_id,
                        provider=provider,
                        model=result["model"],
                        raw_data=raw_data_json,
                        analysis_result=analysis_result_json,
                        player_names=player_names,
                        hero_names=hero_names,
                        skill_level=result.get("skill_level", ""),
                        avg_mmr=result.get("avg_mmr"),
                        radiant_win=result.get("radiant_win", False),
                        duration=result.get("duration", 0),
                        openid="",
                    )
                    await db.commit()
                finally:
                    await db.close()

            # 完整结果永久缓存; 降级结果只缓存 10 分钟, 之后重新分析
            if degraded:
                await cache_set_json(cache_key, result, ttl=600)
            else:
                await cache_set_json(cache_key, result)
            return _mark_fresh(result)
    except CacheLockTimeout:
        cached, source = await _load_cached_analysis(req.match_id)
        if cached:
            return _mark_cached(cached, source or "database")
        raise HTTPException(
            status_code=503,
            detail="该比赛正在被其他用户分析，请稍后再试",
        )


@router.get("/providers")
async def list_providers():
    providers = []
    if settings.openai_api_key:
        providers.append({"id": "openai", "name": "OpenAI", "models": ["gpt-4o", "gpt-4o-mini"]})
    if settings.deepseek_api_key:
        providers.append({"id": "deepseek", "name": "DeepSeek", "models": ["deepseek-chat"]})
    if settings.anthropic_api_key:
        providers.append({"id": "claude", "name": "Claude", "models": ["claude-sonnet-4-20250514", "claude-3-5-sonnet-20241022"]})
    return {"providers": providers}
