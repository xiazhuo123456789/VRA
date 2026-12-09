#!/usr/bin/env bash
# video-teardown 环境体检 / 安装（macOS · Linux）
# 用法：
#   bash install.sh                 只体检，缺什么告诉你，不动你的系统
#   bash install.sh --install-deps  缺的东西自动装（moodreel + 渲染依赖）
#
# 这个脚本只装开源依赖，不打包它们的源码。

set -u
INSTALL=0
[ "${1:-}" = "--install-deps" ] && INSTALL=1

MOODREEL_DIR="${MOODREEL_HOME:-$HOME/.moodreel}"
MOODREEL_REPO="https://github.com/gnipbao/moodreel.git"

ok()   { printf "  \033[32m✓\033[0m %-12s %s\n" "$1" "$2"; }
bad()  { printf "  \033[31m✗\033[0m %-12s %s\n" "$1" "$2"; }
note() { printf "    %s\n" "$1"; }

FAIL=0
echo
echo "video-teardown 环境体检"
echo "------------------------"

# 1 python
PY=""
for c in python3.12 python3.11 python3 python; do
  if command -v "$c" >/dev/null 2>&1; then
    v=$("$c" -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null)
    major=${v%%.*}; minor=${v##*.}
    if [ "${major:-0}" -ge 3 ] && [ "${minor:-0}" -ge 11 ]; then PY="$c"; ok python "$c ($v)"; break; fi
  fi
done
if [ -z "$PY" ]; then
  bad python "需要 3.11 或更高"
  note "macOS: brew install python@3.12"
  note "Ubuntu/Debian: sudo apt install python3.12 python3.12-venv"
  FAIL=1
fi

# 2 ffmpeg
if command -v ffmpeg >/dev/null 2>&1; then
  ok ffmpeg "$(ffmpeg -version 2>/dev/null | head -1 | awk '{print $3}')"
else
  bad ffmpeg "没找到"
  note "macOS: brew install ffmpeg"
  note "Ubuntu/Debian: sudo apt install ffmpeg"
  FAIL=1
fi

# 3 node
if command -v node >/dev/null 2>&1; then
  nv=$(node -v)
  nmajor=$(echo "$nv" | sed 's/v\([0-9]*\).*/\1/')
  if [ "${nmajor:-0}" -ge 18 ]; then ok node "$nv"; else bad node "$nv 太旧，要 18 或更高"; FAIL=1; fi
else
  bad node "没找到"
  note "装一个 18 以上的 LTS：https://nodejs.org"
  FAIL=1
fi

# 4 moodreel
MR=""
if [ -x "$MOODREEL_DIR/.venv/bin/moodreel" ]; then
  MR="$MOODREEL_DIR/.venv/bin/moodreel"
  ok moodreel "$MOODREEL_DIR"
elif [ -d "$MOODREEL_DIR/moodreel" ]; then
  MR="$MOODREEL_DIR/.venv/bin/python"
  ok moodreel "$MOODREEL_DIR（源码在，venv 在）"
elif command -v moodreel >/dev/null 2>&1; then
  MR="$(command -v moodreel)"
  ok moodreel "$MR"
else
  bad moodreel "没找到（技能会退化成只出粗扫数表）"
  note "要装的话：bash install.sh --install-deps"
  note "或手动：git clone $MOODREEL_REPO $MOODREEL_DIR"
  FAIL=1
fi

# 5 渲染依赖
if [ -d "$MOODREEL_DIR/node_modules/three" ]; then
  ok 渲染依赖 "$MOODREEL_DIR/node_modules"
else
  bad 渲染依赖 "three / puppeteer 没装（渲染静帧会失败）"
  note "要装的话：bash install.sh --install-deps"
  FAIL=1
fi

echo
if [ "$FAIL" -eq 1 ] && [ "$INSTALL" -eq 0 ]; then
  echo "上面标 ✗ 的是系统级依赖，需要你自己装（脚本不碰你的系统）。"
  echo "moodreel 和渲染依赖可以让脚本装：bash install.sh --install-deps"
  exit 1
fi

if [ "$INSTALL" -eq 1 ]; then
  echo "开始装 moodreel 与渲染依赖…"
  if [ -z "$PY" ]; then echo "python 都没装，后面做不了。先装 python 再来。"; exit 1; fi
  if [ ! -d "$MOODREEL_DIR/moodreel" ]; then
    echo "[1/3] 克隆 moodreel 到 $MOODREEL_DIR"
    git clone --depth 1 "$MOODREEL_REPO" "$MOODREEL_DIR" || exit 1
  else
    echo "[1/3] moodreel 已存在，跳过克隆"
  fi
  echo "[2/3] 建虚拟环境并安装 python 依赖（约 1–2 分钟）"
  "$PY" -m venv "$MOODREEL_DIR/.venv" || exit 1
  "$MOODREEL_DIR/.venv/bin/pip" install -q --upgrade pip
  "$MOODREEL_DIR/.venv/bin/pip" install -q -e "$MOODREEL_DIR" || exit 1
  echo "[3/3] 装渲染依赖（会下载 Chromium，约 150MB，3–6 分钟）"
  ( cd "$MOODREEL_DIR" && npm install --no-audit --no-fund ) || exit 1
  echo
  echo "装完了。跑一遍体检确认："
  echo "  bash install.sh"
fi

echo
echo "下一步：把一条 8 秒的片子放好，然后说「拆解视频」。"
