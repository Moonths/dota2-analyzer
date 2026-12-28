# Dota 2 AI 赛后复盘分析

## 项目概要
公开 Web 应用，娱乐性质的 Dota 2 比赛赛后复盘工具。输入玩家ID或比赛ID → AI 分析 → MVP/背锅侠/1-5号位评估/关键时间线。支持分享链接。Vue3 前端 + FastAPI 后端，Docker 部署到阿里云 ECS。

## 技术栈
- 前端: Vue 3 + TypeScript + Vite, Inter 字体
- 后端: Python 3.11 FastAPI, uvicorn
- AI: 可切换 OpenAI / DeepSeek / Claude, 通过 openai SDK + anthropic SDK
- 数据源: OpenDota API (免费, 无 key)
- 缓存: SQLite (aiosqlite) + Redis (可选)
- 部署: Docker Compose (Nginx + 前端 + 后端), 目标阿里云 ECS

## 目录结构
```
work/dota2-analyzer/
├── Makefile              # dev/dev-backend/dev-frontend/install/build
├── dev.sh                # 一键启动前后端
├── docker-compose.yml    # 生产部署编排
├── .env.example          # 环境变量模板
├── nginx/default.conf    # 反向代理
├── backend/
│   ├── main.py           # FastAPI 入口
│   ├── config.py         # pydantic-settings 配置
│   ├── requirements.txt  # fastapi, uvicorn, httpx, openai, anthropic, aiosqlite 等
│   ├── database/db.py    # SQLite 初始化 + 连接
│   ├── models/schemas.py # Pydantic 请求/响应模型
│   ├── routers/
│   │   ├── matches.py    # /api/players/{id}, /api/players/{id}/matches, /api/matches/{id}
│   │   ├── analysis.py   # /api/analyze (POST), /api/providers
│   │   └── share.py      # /api/share/{share_id}
│   └── services/
│       ├── opendota.py   # OpenDota API 客户端 (带重试)
│       ├── position_detector.py  # 1-5号位判定 (英雄主位置 > GPM > 辅助装)
│       ├── hero_position.py     # 127英雄主/次要位置映射表 (按hero_id升序)
│       ├── hero_cn.py           # 126英雄中英文名映射
│       └── analyzer.py          # AI分析引擎 (prompt构造+SDK调用+结果组装)
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── vite.config.ts     # /api 代理到 localhost:8000
    ├── index.html         # Inter 字体引入
    └── src/
        ├── main.ts, App.vue, style.css
        ├── router/index.ts   # /, /analysis/:matchId, /share/:shareId
        ├── api/index.ts      # API 客户端类型定义
        ├── views/
        │   ├── Home.vue      # 首页 (搜玩家/搜比赛, AI模型选择, 比赛列表)
        │   ├── Analysis.vue  # 分析结果页 (MVP/背锅侠, 阵营切换, 位置评估, 时间线)
        │   └── Share.vue     # 分享页 (同Analysis但只读)
        └── components/
            ├── PlayerCard.vue     # 玩家数据卡片
            ├── PositionEval.vue   # 位置评估卡片
            └── Timeline.vue       # 关键事件时间线
```

## 核心功能

### 位置判定 (position_detector.py)
四级仲裁: 真实分路 > 英雄主位置 > GPM > 辅助装备
0. replay 已解析时, 用 OpenDota 的 lane_role (1优势路/2中路/3劣势路) 锁定核心位:
   同一条分路上的多人只认英雄表允许打该核心位的, 都允许就按"主位置正好是这条分路 > GPM"取一个
1. 剩余玩家取英雄主位置, 无冲突直接分配
2. 同位置冲突: 核心位(1-3)分路吻合者 > GPM高者胜; 争 4 号位时更像辅助的去 5 号位
3. 未分配者→次要位置→按GPM填剩余空位; 纯辅助被塞进核心位时与经济更高的辅助互换
- 辅助得分: 购买辅助装(wand/glimmer/force等20件) + 真假眼(ward_observer/sentry) + GPM

### AI 分析 (analyzer.py)
- System prompt 定义分析师角色 (毒舌幽默) + 评分锚点 + 数据红线 (禁止编造数字/事件)
- 上下文按阵营分组, 每位选手一个稳定编号 (天辉 P1-P5 / 夜魇 P6-P10), AI 用编号引用选手, 不再靠玩家名模糊匹配
- 选手数据: K/D/A、GPM/XPM、总经济、补刀、伤害/治疗/眩晕、参团率、插眼、叠野、买活、连杀、
  同英雄基准百分位 (OpenDota benchmarks.pct)、被击杀来源、分路、关键装备时机、终局装备、段位、开黑/掉线
- 要求 AI 输出 JSON: mvp, scapegoat, position_evals×10(每人一条), game_summary; OpenAI/DeepSeek 走 JSON mode
- is_qualified 由 score >= 60 推导, 不信 AI 的布尔值; 输出不是合法 JSON 时重试一次
- SDK 用 AsyncOpenAI / AsyncAnthropic, 不阻塞事件循环

### 缓存与额度
- 同一比赛只分析一次: Redis -> match_analysis_cache 共享缓存, 比赛级分布式锁防并发重复分析
- 旧版结果 (AI 编造时间线) 与降级结果不算有效缓存, 重新分析后会覆盖占位的旧行
- 每日分析额度已取消; /api/quota 仅为兼容旧版小程序保留, 永远返回"不限"

### 游戏模式 (opendota.match_mode)
- 模式标签先看 game_mode 再看 lobby_type: 加速模式 lobby_type=0, 只看 lobby 会被当成普通匹配
- 加速模式: OpenDota 收录但不一定自动解析, 分析时会提交解析 (通常几秒完成); AI 上下文会说明是加速局并跳过普通模式基准表
- 自定义房间 (约战内战): 普通的自定义房间 Valve 不对第三方公开 (不进 Steam 比赛历史, OpenDota 也拿不到),
  录像还在也分析不了; 只有带联赛凭证的房间 OpenDota 才有数据
- OpenDota 库里已有但没解析的比赛: get_match_or_request 在 404 时自动提交 POST /request 并轮询
  (分析接口等 50 秒, 约战挂比赛等 30 秒)。被拒 (400, 它没有这场比赛) 抛 MatchNotRequestable, 接口回 404 说明原因;
  已受理但没等到回 409, 提示稍后再试
- Steam 的 GetMatchDetails 接口已失效 (Valve 对所有 ID 返回 500), OpenDota 不再按比赛 ID 去 Steam 拉新比赛,
  所以 POST /request 只对它库里已有的比赛有效
- OpenDota 的 /players/{id}/matches 是否及时因账号而异, 和我们后端无关: 个别长期没人刷新的号列表会落后
  (2026-12-25 实测一个账号停在 5 周前, 而它的 recentMatches 和单场接口已有新比赛); 常玩的号一般是新的
- 比赛列表每项带 game_mode / lobby_type / mode_label, 非天梯/普通的模式前端显示标签

### 段位 (rank_tier) 与顶部标签 (skill_level)
- 段位不是我们判定的: 数值来自 OpenDota 的 rank_tier (档位*10+星), services.steam.rank_name 翻译成中文
- OpenDota 返回比赛时, 把每个选手的 rank_tier 现查现填成"该选手最新已知段位" (odota/core buildMatch.ts 里
  LEFT JOIN rank_tier), 不是打这场比赛时的段位; 同一场比赛不同时间去拉, 段位可能不一样 (2026-12-28 实测一场
  8 月的比赛, 10 人里 5 人与当时不同)。我们缓存的 raw_data 是首次分析那一刻的快照
- 顶部标签描述的是整局: "天梯 · 本局 传奇1~万古5" = 有已知段位的选手最低~最高, 不裁两端, 也不是看的人自己的段位。
  旧规则去掉最高/最低各 20%, 段位最低的那个人从标签里消失, 被用户读成"我传奇1 却显示万古4"
- 标签规则带版本号 skill_level_version: 版本不同的旧缓存结果, 读取时用缓存的 raw_data 重算标签 (只换标签, 不调 AI),
  写回 Redis + SQLite (routers/analysis.upgrade_skill_level, 分析和分享两个入口都走)
- 个人页的段位是 OpenDota /players/{id} 的 rank_tier, 同样是"最新已知"; 绑定后每 24h 重读一次

### 前端交互
- 首页: 玩家ID搜索(有 localStorage 缓存) 或直接输入比赛ID
- AI 模型可切换 (DeepSeek 默认)
- 分析结果页: 天辉/夜魇双阵营 tab 切换, 每方5个位置评估卡片
- 分享链接: 12位 share_id, 存 SQLite, 可分享
- 响应式: 480px 断点适配手机

## 已知限制
- OpenDota 未解析的比赛 (/matches/{id} 没有 objectives/teamfights) 不含 lane_role、插眼、眩晕等字段,
  位置判定回退到英雄表, AI 上下文也相应变薄; 解析后 (~147 个字段) 这些都有
- replay 解析最多等 40 秒, 超时就用现有数据降级 (时间线只有一血+终局), 结果标记 degraded, 不写永久缓存
- OpenDota 偶发 522 Cloudflare 超时 (已加重试+友好提示)
- 普通自定义房间 (约战内战) 分析不了: Valve 不公开数据, OpenDota 拿不到, 与录像是否过期无关
  (2026-12-25 实测, 回归测试见 backend/tests/test_match_request.py); 约战的"挂比赛"对这类房间同样不成立
- HERO_POSITION 已按当前版本手动校准过一轮 (67 个英雄), 版本更替后仍可能漂移; 有分路数据时以分路为准
- 取消每日额度后没有调用频率限制, 只靠比赛级缓存去重; 如遇刷量需要再加 per-IP 限流

## 开发命令
```bash
make install    # 创建 venv + pip install + npm install
make dev        # 一键启动 (backend :8000 + frontend :5173)
make dev-backend  # 仅后端
make dev-frontend # 仅前端
make build       # 仅构建前端
make check       # 和 CI 同一套检查 (后端编译+冒烟+单元测试 / Web 类型检查+构建 / 小程序构建), 发 PR 前先跑
```

## 部署
```bash
cp .env.example .env && vim .env   # 填入 API Key
docker-compose up -d               # 默认暴露 8080 端口
```

### PR 检查 (.github/workflows/ci.yml)
- 开 PR 到 main 时触发, 只构建不部署: Backend (pip install + compileall + smoke_test.py + unittest + compose 文件校验)、
  Web frontend (npm ci + vue-tsc + vite build)、Miniapp (npm ci + build:mp-weixin), 三个 job 并行
- 要让它真正挡住合并, 需要在仓库 Settings → Branches 给 main 开分支保护, 勾选 Require status checks 并选中这三个 job 名
- 直接 push 到 main 不会跑 CI, 只走部署

### 自动部署 (.github/workflows/deploy.yml)
- push 到 main 自动触发, 按 pull 下来改动的目录决定重建哪些服务:
  `backend/**` → backend; `frontend/**`、`nginx/**` → frontend (nginx 配置是挂载的, 改了会重载); `docker-compose.yml` → 两个都重建
- 构建发生在 ECS 上 (git merge --ff-only + docker compose build), 不需要镜像仓库; 用的 secrets 还是 ECS_HOST / ECS_USER / ECS_KEY
- 顺序先 backend 再 frontend, 各自带健康检查 (backend 等 /api/health 最多 60 秒, frontend 请求首页); 失败即中止并打印上一个 commit 便于回滚
- Actions 页面可以手动触发 (auto / backend / frontend / all), 比如改了服务器上的 .env 后想强制重建
- 健康检查都是轮询 (backend 最多 60 秒, frontend 最多 30 秒): 容器 Started 不代表已经在监听。
  改这段脚本后先跑 `bash scripts/deploy_sandbox.sh` (假 docker, 不碰服务器) 验证重建范围和健康检查
- 小程序不走这里: `npm run build:mp-weixin` 后用微信开发者工具上传 (或 miniprogram-ci, 需要在微信公众平台生成上传密钥)

### 小程序服务器域名
小程序通过 `https://maojike.me/dota-api` 访问后端，上线前需在微信公众平台：

- `request合法域名` 添加 `https://maojike.me`
- `downloadFile合法域名` 添加 `https://maojike.me`（英雄头像走同一域名）

若仍报 `url not in domain list`，先检查这两项，以及是否误上传了 `dist/dev` 构建产物。

## 当前状态 (2026-08-05)
- 前端: UI 已通过 finesse 优化 (tinted neutral palette, 去 AI tell, 响应式)
- 后端: 所有接口正常, 位置判定逻辑完成
- 待办: 小程序发版移除额度弹窗 (旧版客户端会看到"还剩 9999 次"的过渡提示)
