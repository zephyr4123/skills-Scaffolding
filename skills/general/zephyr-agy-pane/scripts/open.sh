#!/bin/bash
# 在当前 Rex pane 右边开一个 agy 对话。任务从标准输入读，agy 在项目的 worktree 里跑，读到的是上次提交的版本。
# 用法：open.sh <项目目录> <<'AGY_BRIEF' … AGY_BRIEF
set -euo pipefail
umask 077
: "${REX_BLOCK:?不在 Rex 终端里}"
proj=$(cd "${1:?用法：open.sh <项目目录>}" && pwd -P)
brief=$(cat)
[ -n "$brief" ] || { echo "任务是空的" >&2; exit 2; }

if sha=$(git -C "$proj" rev-parse --verify -q HEAD 2>/dev/null); then
  root=$(git -C "$proj" rev-parse --show-toplevel)
  # 每个项目固定一个位置，agy 只需信任一次
  dir="$HOME/.cache/zephyr-agy-pane/$(basename "$root")-$(printf %s "$root" | shasum | cut -c1-6)"
  g() { git -c core.hooksPath=/dev/null "$@"; }
  if [ -e "$dir/.git" ]; then
    # 这个目录只给 agy 读，里面的改动不保留
    g -C "$dir" checkout -q -f --detach "$sha"
    g -C "$dir" clean -fdq
  else
    g -C "$root" worktree prune
    g -C "$root" worktree add -q --detach "$dir" "$sha"
  fi
  echo "version=$(git -C "$root" log -1 --format='%h %s' "$sha")"
  echo "uncommitted=$(git -C "$root" status --porcelain | wc -l | tr -d ' ')"
else
  dir=$proj
  echo "version=没有 git 提交，agy 直接读原目录，会看到后续改动"
fi

echo "dir=$dir"
rex split -b "$REX_BLOCK" --split=right --focus=false --label agy -c "$dir" --json -- agy -i "$brief" |
  python3 -I -c 'import json,sys; print("block=" + json.load(sys.stdin)["block_ids"][0])'
