"""分享功能路由"""
import json
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from database.db import get_db
from routers.analysis import upgrade_skill_level

router = APIRouter(tags=["share"])


@router.get("/api/share/{share_id}")
async def get_shared_analysis(share_id: str):
    """通过分享ID获取已缓存的分析结果"""
    db = await get_db()
    async with db.execute(
        "SELECT match_id, analysis_result FROM match_analysis_cache WHERE share_id = ?",
        (share_id,)
    ) as cursor:
        row = await cursor.fetchone()
    await db.close()

    if not row:
        async with db.execute(
            "SELECT match_id, analysis_result FROM match_analyses WHERE share_id = ?",
            (share_id,)
        ) as cursor:
            row = await cursor.fetchone()
        await db.close()

    if not row:
        raise HTTPException(status_code=404, detail="分享不存在或已过期")

    result = json.loads(row["analysis_result"])
    # 旧结果的顶部标签是裁过两端、没写"本局"的旧格式, 按现行规则重算 (只换标签, 不调 AI)
    if row["match_id"] is not None:
        result = await upgrade_skill_level(int(row["match_id"]), result)
    return result
