#!/usr/bin/env bash
# 自动部署: 轮询 promise/main → 验证(pytest + tsc + build) → 通过才重启 → 健康检查;
# 验证失败则回滚代码到合并前版本且不重启(旧进程继续服务), 全部记入 logs/auto_deploy.log。
#
# 触发: systemd timer (trading-auto-deploy.timer, 每5分钟)
# 手动: bash scripts/auto_deploy.sh                      # 仅当 promise/main 有新提交时执行
#       AUTO_DEPLOY_FORCE=1 bash scripts/auto_deploy.sh  # 跳过"有无更新"检查, 强制走验证+重启
set -uo pipefail

REPO="/root/workspace/TradingSystem"
LOG="$REPO/logs/auto_deploy.log"
LOCK="/tmp/trading-auto-deploy.lock"
REMOTE="promise"
BRANCH="main"
VENV_PY="$REPO/.venv/bin/python"

mkdir -p "$REPO/logs"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }

# 防并发: 上一轮未结束时直接跳过
exec 200>"$LOCK"
if ! flock -n 200; then
  exit 0
fi

cd "$REPO" || { log "无法进入仓库目录 $REPO"; exit 1; }

FORCE="${AUTO_DEPLOY_FORCE:-0}"

# 1) 拉取远程引用
if ! git fetch "$REMOTE" >/dev/null 2>&1; then
  log "git fetch $REMOTE 失败(网络/SSH), 本轮跳过"
  exit 0
fi

OLD_HEAD="$(git rev-parse HEAD)"
NEW_REV="$(git rev-parse "$REMOTE/$BRANCH" 2>/dev/null)"

if [ "$FORCE" != "1" ]; then
  [ "$OLD_HEAD" = "$NEW_REV" ] && exit 0        # 无更新: 静默退出
  if ! git merge-base --is-ancestor "$OLD_HEAD" "$NEW_REV"; then
    log "promise/main 与本地分叉(非 fast-forward), 需人工处理, 本轮跳过"
    exit 1
  fi
fi

log "检测到更新: $OLD_HEAD -> $NEW_REV (强制=$FORCE)"

# 2) 工作区必须干净(只检查已跟踪文件; 未跟踪的临时脚本不影响)
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "工作区存在未提交改动, 跳过自动部署"
  exit 1
fi

# 3) fast-forward 合并
if ! git merge --ff-only "$REMOTE/$BRANCH" >>"$LOG" 2>&1; then
  log "fast-forward 合并失败, 跳过"
  exit 1
fi

# 4) 验证: 任一失败 → 回滚到 OLD_HEAD, 不重启(旧进程继续服务)
FAIL=""
log "开始验证新版本..."
if ! (cd "$REPO/backend" && VALUE_NO_PREWARM=1 "$VENV_PY" -m pytest tests/ -q -p no:cacheprovider) >>"$LOG" 2>&1; then
  FAIL="backend pytest"
fi
if [ -z "$FAIL" ] && ! (cd "$REPO/frontend" && npx tsc --noEmit) >>"$LOG" 2>&1; then
  FAIL="frontend tsc"
fi
if [ -z "$FAIL" ] && ! (cd "$REPO/frontend" && npm run build) >>"$LOG" 2>&1; then
  FAIL="frontend build"
fi

if [ -n "$FAIL" ]; then
  log "验证失败: $FAIL → 回滚代码到 $OLD_HEAD, 不重启(旧进程继续服务)"
  git reset --hard "$OLD_HEAD" >>"$LOG" 2>&1
  exit 1
fi
log "验证通过: pytest + tsc + build"

# 5) 重启前后端(停 → 等端口释放 → 起)
log "重启 trading-backend + trading-frontend..."
systemctl stop trading-backend trading-frontend >>"$LOG" 2>&1
for _ in $(seq 1 15); do
  b=$(ss -tln 2>/dev/null | grep -c ':8001 ')
  f=$(ss -tln 2>/dev/null | grep -c ':5174 ')
  if [ "$b" = "0" ] && [ "$f" = "0" ]; then break; fi
  sleep 1
done
systemctl start trading-backend trading-frontend >>"$LOG" 2>&1

# 6) 健康检查(轮询最多 180s; 前端重启需重新 build)
OK=0
for _ in $(seq 1 36); do
  bh=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8001/api/health 2>/dev/null)
  fh=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:5174/ 2>/dev/null)
  if [ "$bh" = "200" ] && [ "$fh" = "200" ]; then OK=1; break; fi
  sleep 5
done

if [ "$OK" = "1" ]; then
  log "部署成功: $NEW_REV 已上线, 健康检查通过(backend+frontend 200)"
  exit 0
fi

log "健康检查失败! 回滚代码到 $OLD_HEAD 并重启恢复"
git reset --hard "$OLD_HEAD" >>"$LOG" 2>&1
systemctl restart trading-backend trading-frontend >>"$LOG" 2>&1
log "已回滚到 $OLD_HEAD 并重启, 请人工检查"
exit 1
