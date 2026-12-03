"""最小冒烟测试: 应用能启动、关键路由有响应。不依赖网络和 .env, CI 和本地都能直接跑。

用法: cd backend && python smoke_test.py   (或仓库根目录 make check)
"""
from fastapi.testclient import TestClient

import main

with TestClient(main.app) as client:
    health = client.get("/api/health")
    assert health.status_code == 200 and health.json()["status"] == "ok", health.text

    quota = client.get("/api/quota").json()
    # 每日额度已取消, 这个端点只为兼容旧版小程序保留, 永远返回不限
    assert quota.get("unlimited") is True and quota["remaining"] > 0, quota

    assert client.get("/api/providers").status_code == 200

    # 没有缓存的比赛返回 404 而不是 500
    missing = client.get("/api/analysis/1/cache")
    assert missing.status_code == 404, missing.text

print("backend smoke ok")
