#!/usr/bin/env bash
# 跨平台版 Run-Unity.ps1：macOS / Linux 下以批处理方式跑 Unity 任务。
#
# 用法：
#   Tools/run-unity.sh edittests
#   Tools/run-unity.sh playtests
#   Tools/run-unity.sh visualtests
#   Tools/run-unity.sh setup
#   Tools/run-unity.sh build
#
# 环境变量：
#   UNITY_EDITOR  显式指定 Unity 可执行文件路径
#   UNITY_VERSION 默认 2022.3.62f3c1
set -euo pipefail

TASK="${1:-setup}"
VERSION="${UNITY_VERSION:-2022.3.62f3c1}"
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACTS="$PROJECT_ROOT/Artifacts"
TIMEOUT_SECONDS="${TIMEOUT_SECONDS:-900}"

find_editor() {
  if [[ -n "${UNITY_EDITOR:-}" ]]; then
    printf '%s\n' "$UNITY_EDITOR"
    return
  fi
  # 国际版：.../<version>/Editor/Unity.app；中国版：.../<version>/Unity.app
  local candidates=(
    "/Applications/Unity/Hub/Editor/$VERSION/Editor/Unity.app/Contents/MacOS/Unity"
    "/Applications/Unity/Hub/Editor/$VERSION/Unity.app/Contents/MacOS/Unity"
    "$HOME/Applications/Unity/Hub/Editor/$VERSION/Unity.app/Contents/MacOS/Unity"
  )
  for path in "${candidates[@]}"; do
    [[ -x "$path" ]] && { printf '%s\n' "$path"; return; }
  done
  printf 'Unity 编辑器未找到（版本 %s）。设置 UNITY_EDITOR 环境变量指向可执行文件。\n' "$VERSION" >&2
  exit 1
}

EDITOR="$(find_editor)"
mkdir -p "$ARTIFACTS"

LOG="$ARTIFACTS/unity-$TASK.log"
RESULT=""
ARGS=(-batchmode -silent-crashes -projectPath "$PROJECT_ROOT" -logFile "$LOG")

case "$TASK" in
  setup)       ARGS+=(-quit -executeMethod MotionBeat.Editor.ProjectSetup.Generate) ;;
  build)       ARGS+=(-quit -executeMethod MotionBeat.Editor.ProjectSetup.BuildWindows) ;;
  edittests)   ARGS+=(-nographics -runTests -testPlatform EditMode) ;;
  playtests)   ARGS+=(-nographics -runTests -testPlatform PlayMode -testFilter MotionBeat.Tests.WorkflowPlayTests) ;;
  visualtests) ARGS+=(-runTests -testPlatform PlayMode -testFilter MotionBeat.Tests.VisualSmokeTests) ;;
  *) printf '未知任务：%s\n' "$TASK" >&2; exit 2 ;;
esac

# 项目已被另一个 Unity 实例打开时，批处理会失败；先探测锁文件。
if [[ -e "$PROJECT_ROOT/Temp/UnityLockfile" ]]; then
  # 崩溃或强杀会留下 0 字节的残留锁；只有确实有进程占用时才拒绝执行。
  if pgrep -f "Unity.*-projectPath $PROJECT_ROOT" >/dev/null 2>&1; then
    printf '工程已被 Unity 打开，请先关闭该编辑器再重试。\n' >&2
    exit 1
  fi
  printf '清理残留锁文件（没有活动的 Unity 进程）\n'
  rm -f "$PROJECT_ROOT/Temp/UnityLockfile"
fi

if [[ "$TASK" != "setup" && "$TASK" != "build" ]]; then
  case "$TASK" in
    edittests)   RESULT="$ARTIFACTS/editmode-results.xml" ;;
    playtests)   RESULT="$ARTIFACTS/playmode-results.xml" ;;
    visualtests) RESULT="$ARTIFACTS/visual-results.xml" ;;
  esac
  rm -f "$RESULT"
  ARGS+=(-testResults "$RESULT")
fi

started=$(date +%s)
printf 'Unity 任务：%s\n编辑器：%s\n日志：%s\n' "$TASK" "$EDITOR" "$LOG"
if command -v gtimeout >/dev/null 2>&1; then
  gtimeout "$TIMEOUT_SECONDS" "$EDITOR" "${ARGS[@]}"
elif command -v timeout >/dev/null 2>&1; then
  timeout "$TIMEOUT_SECONDS" "$EDITOR" "${ARGS[@]}"
else
  "$EDITOR" "${ARGS[@]}" & pid=$!
  ( sleep "$TIMEOUT_SECONDS"; kill "$pid" 2>/dev/null ) & watchdog=$!
  wait "$pid"; status=$?
  kill "$watchdog" 2>/dev/null || true
  exit $status
fi
status=$?
printf 'Unity 退出码：%s，耗时 %ss\n' "$status" "$(( $(date +%s) - started ))"

if [[ -n "$RESULT" ]]; then
  if [[ ! -f "$RESULT" ]]; then
    printf '未生成测试报告：%s\n' "$RESULT" >&2
    exit 1
  fi
  python3 - "$RESULT" <<'PY'
import sys, xml.etree.ElementTree as ET
root = ET.parse(sys.argv[1]).getroot()
run = root if root.tag == 'test-run' else root.find('test-run')
print(f"用例 {run.get('total')}，通过 {run.get('passed')}，失败 {run.get('failed')}，结果 {run.get('result')}")
sys.exit(0 if run.get('result') == 'Passed' and int(run.get('failed')) == 0 else 1)
PY
fi
