#!/usr/bin/env bash
# 部署脚本 (.github/workflows/deploy.yml 里内嵌的那段) 的沙盒测试, 不碰任何服务器。
#
# 用假的 docker / sleep 顶在 PATH 前面, 记录每一次调用, 断言健康检查的行为:
# 前端容器刚 Started 时 nginx 可能还没监听, 必须轮询等待而不是只查一次
# (2026-12-25 只查了一次, 和 nginx 启动撞在同一秒, 误报 "frontend not serving")。
#
# 用法 (仓库根目录): bash scripts/deploy_sandbox.sh
# 依赖: git, bash 4+, 能 import yaml 的 python (默认用 backend/venv, 没有就退回 python3)
set -u
REPO=$(cd "$(dirname "$0")/.." && pwd)
WORK="${TMPDIR:-/tmp}/dota2_deploy_sandbox"
PY="$REPO/backend/venv/bin/python"
[ -x "$PY" ] || PY=python3
rm -rf "$WORK"; mkdir -p "$WORK/bin" "$WORK/remote"
FAKE_LOG="$WORK/calls.log"

"$PY" - "$REPO/.github/workflows/deploy.yml" "$WORK/script.sh" "$WORK/app" <<'PY'
import sys, yaml
doc = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
step = doc["jobs"]["deploy"]["steps"][0]
assert step["with"]["envs"] == "SERVICES"
script = step["with"]["script"].replace("cd /var/www/dota2-analyzer", "cd " + sys.argv[3])
open(sys.argv[2], "w", encoding="utf-8").write(script)
print("deploy.yml parses; script lines:", script.count("\n"))
PY

# 假 docker: 前端探活按 FAKE_FRONTEND_FAIL_TIMES 失败前 N 次, 其余调用直接成功
cat > "$WORK/bin/docker" <<EOF
#!/usr/bin/env bash
echo "docker \$*" >> "$FAKE_LOG"
case "\$*" in
  "compose exec -T frontend wget -qO- http://127.0.0.1/")
    n=\$(cat "$WORK/wget_count" 2>/dev/null || echo 0); n=\$((n+1)); echo \$n > "$WORK/wget_count"
    [ "\${FAKE_FRONTEND_FAIL_TIMES:-0}" -ge "\$n" ] && exit 1
    exit 0 ;;
  "compose exec -T backend python -c "*) [ "\${FAKE_FAIL_HEALTH:-0}" = 1 ] && exit 1; exit 0 ;;
  *) exit 0 ;;
esac
EOF
cat > "$WORK/bin/sleep" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "$WORK/bin/"*

# 一个裸仓库当 origin, upstream 推送, app 当服务器上的检出
git init -q --bare "$WORK/remote/repo.git"
git clone -q "$WORK/remote/repo.git" "$WORK/upstream" 2>/dev/null
(cd "$WORK/upstream" && git config user.email t@t && git config user.name t && mkdir -p backend frontend/src nginx \
  && echo v1 > backend/Dockerfile && echo v1 > frontend/Dockerfile && echo v1 > frontend/src/main.ts \
  && echo server > nginx/default.conf && echo compose > docker-compose.yml \
  && git add -A && git commit -qm init && git push -q origin HEAD:main)
git clone -q -b main "$WORK/remote/repo.git" "$WORK/app" 2>/dev/null

run_case() {  # name SERVICES files [ENV=VAL ...]
  local name="$1" services="$2" files="$3"; shift 3
  ( cd "$WORK/upstream" && [ -n "$files" ] && for f in $files; do echo "$RANDOM $(date +%s%N)" >> "$f"; done && git commit -qam "$name" && git push -q origin HEAD:main ) >/dev/null 2>&1
  : > "$FAKE_LOG"; rm -f "$WORK/wget_count"
  local out rc
  out=$(cd "$WORK" && env PATH="$WORK/bin:$PATH" SERVICES="$services" "$@" bash "$WORK/script.sh" 2>&1); rc=$?
  local wget_n; wget_n=$(grep -c "frontend wget" "$FAKE_LOG" || true)
  echo "=== $name -> exit $rc | frontend probes: $wget_n"
  echo "$out" | grep -E "services:|healthy|serving|reloaded$|deployed:|!!" | sed 's/^/     /'
  LAST_RC=$rc; LAST_WGET=$wget_n
}
expect() { # 期望退出码 期望前端探活次数
  if [ "$LAST_RC" = "$1" ] && [ "$LAST_WGET" = "$2" ]; then echo "     -> OK"
  else echo "     -> UNEXPECTED (exit $LAST_RC, probes $LAST_WGET; wanted $1 / $2)"; FAILED=1; fi
}

FAILED=0
run_case "frontend ready immediately"            auto "frontend/src/main.ts";                                expect 0 1
run_case "frontend ready on 3rd probe"          auto "frontend/src/main.ts" FAKE_FRONTEND_FAIL_TIMES=2;  expect 0 3
run_case "frontend never serves"                auto "frontend/src/main.ts" FAKE_FRONTEND_FAIL_TIMES=99; expect 1 15
run_case "backend health fails"                 auto "backend/Dockerfile" FAKE_FAIL_HEALTH=1;             expect 1 0
run_case "nginx config changed"                 auto "nginx/default.conf";                                 expect 0 1
run_case "manual all, no commit"                all  "";                                                   expect 0 1
echo; [ "$FAILED" = 0 ] && echo "ALL SANDBOX CASES BEHAVED AS EXPECTED" || echo "SOME CASES MISBEHAVED"
[ "$FAILED" = 0 ]
