# sim-lib.sh — 会话级 iOS 模拟器微助手（兼容 bash 与 zsh，不进业务代码仓）
#
# 用法：
#   1. 在会话临时目录拷贝一份（方便按当前 App 追加业务宏），或直接 source：
#        export UDID="<模拟器 UDID>"
#        export BID="<com.example.app>"
#        export S="$(mktemp -d)"
#        source /path/to/sim-lib.sh
#   2. 单回合组合调用：
#        mark; taptext 'Submit' && waitfor 'Done' 10; ui 30; new 'event_'; shot step-02
#   3. 下一回合用读图工具固定读取 "$S/s.png"（原图保留在 "$S/step-02.png"）。

UDID="${UDID:?请先设置 UDID}"
BID="${BID:?请先设置 BID}"
S="${S:?请先设置会话临时目录 S}"
mkdir -p "$S"

# iOS 27 等系统偶发 AXe 远程自动化会话超时，按 3/10/30s 指数退避重试
_axe_retry() {
  local out rc w
  for w in 0 3 10 30; do
    [ "$w" -gt 0 ] && sleep "$w"
    out=$("$@" 2>&1); rc=$?
    [ "$rc" -eq 0 ] && { printf '%s\n' "$out"; return 0; }
    printf '%s' "$out" | grep -q "Timed out creating the simulator remote automation session" || break
  done
  printf '%s\n' "$out" >&2
  return "$rc"
}

# 压平 AX 树为「类型 (cx,cy) 'label' val=... id=...」；半截 JSON 重试 3 次，失败返回 2
ui() {
  local raw k parsed
  for k in 1 2 3; do
    raw=$(_axe_retry axe describe-ui --udid "$UDID" 2>/dev/null) || { sleep 1; continue; }
    parsed=$(printf '%s' "$raw" | python3 -I -c '
import json, sys
d = json.load(sys.stdin)
limit = int(sys.argv[1]); rows = []
def w(n):
    t = n.get("type") or ""
    l = str(n.get("AXLabel") or "").strip()
    v = str(n.get("AXValue") or "").strip()
    u = str(n.get("AXUniqueId") or "").strip()
    f = n.get("frame") or {}
    if (l or v or u) and t != "Application" and f.get("width", 0) > 0:
        cx = round(f["x"] + f["width"] / 2); cy = round(f["y"] + f["height"] / 2)
        rows.append(f"{t:<12} ({cx:4},{cy:4}) {l[:70]!r}" + (f" val={v[:30]!r}" if v else "") + (f" id={u}" if u else ""))
    for c in n.get("children") or []: w(c)
for r in (d if isinstance(d, list) else [d]): w(r)
print("\n".join(rows[:limit]))
' "${1:-120}" 2>/dev/null) && { printf '%s\n' "$parsed"; return 0; }
    sleep 1
  done
  echo "!! describe-ui 解析失败" >&2
  return 2
}

# 点击三级升级：默认 → physical → touch --delay 0.1
tapxy() { _axe_retry axe tap -x "$1" -y "$2" --udid "$UDID" >/dev/null; }
tapphys() { _axe_retry axe tap -x "$1" -y "$2" --tap-style physical --udid "$UDID" >/dev/null; }
touchxy() { _axe_retry axe touch -x "$1" -y "$2" --down --up --delay "${3:-0.1}" --udid "$UDID" >/dev/null; }

# 按实时 AX 树匹配并点击：taptext <正则> [tap|phys|touch]
# 找不到直接返回 1，绝不盲点
taptext() {
  local mode="${2:-tap}" xy x y
  xy=$(ui 300 | grep -E "$1" | head -1 | sed -E 's/^[^()]*\( *(-?[0-9]+), *(-?[0-9]+)\).*/\1 \2/')
  [ -z "$xy" ] && { echo "!! 未找到: $1" >&2; return 1; }
  read -r x y <<< "$xy"
  case "$mode" in
    phys)  tapphys "$x" "$y" ;;
    touch) touchxy "$x" "$y" 0.1 ;;
    *)     tapxy "$x" "$y" ;;
  esac && echo "tap($mode) '$1' @ ($x,$y)"
}

# 轮询等到锚点出现：waitfor <正则> [超时秒数，默认 20]
waitfor() {
  local k
  for k in $(seq 1 "${2:-20}"); do
    ui 200 2>/dev/null | grep -qE "$1" && return 0
    sleep 1
  done
  echo "!! 超时未见: $1" >&2
  ui 20 >&2 || true
  return 1
}

# 确定性慢速翻屏（替代高惯性 swipe）：drag_scroll [up|down] [屏宽] [屏高]
drag_scroll() {
  local dir="${1:-up}" w="${2:-402}" h="${3:-874}" x y1 y2
  x=$(( w / 2 ))
  if [ "$dir" = "down" ]; then
    y1=$(( h * 24 / 100 )); y2=$(( h * 68 / 100 ))
  else
    y1=$(( h * 68 / 100 )); y2=$(( h * 24 / 100 ))
  fi
  _axe_retry axe drag --start-x "$x" --start-y "$y1" --end-x "$x" --end-y "$y2" \
    --duration 1.0 --steps 40 --udid "$UDID" >/dev/null
}

# 通过系统剪贴板 + Cmd+V 粘贴非 ASCII / 中文 / 小数文本（需先确认焦点已起）
paste_text() {
  printf '%s' "$1" | xcrun simctl pbcopy "$UDID"
  _axe_retry axe key-combo --modifiers 227 --key 25 --udid "$UDID" >/dev/null
}

# 原图留档 + 固定路径缩略预览：shot <相对名> [最大边，默认 800]
shot() {
  mkdir -p "$(dirname "$S/$1.png")"
  xcrun simctl io "$UDID" screenshot "$S/$1.png" >/dev/null 2>&1
  sips -Z "${2:-800}" "$S/$1.png" --out "$S/s.png" >/dev/null
  echo "$S/s.png"
}

# 带文件日志启动（跨回合安全：不绑定终端信号，run_command 退出不会杀 App）
# 设 SIMCTL_CHILD_NSUnbufferedIO=YES 避免重定向到文件时 4KB 块缓冲导致尾部日志延迟；
# stdout 与 stderr 分开落盘，避免双 FD 同写一文件互相覆盖。
claunch() {
  : > "$S/console.out.log"; : > "$S/console.err.log"
  printf '1 1\n' > "$S/.mark"
  SIMCTL_CHILD_NSUnbufferedIO=YES xcrun simctl launch \
    --terminate-running-process \
    --stdout="$S/console.out.log" \
    --stderr="$S/console.err.log" \
    "$UDID" "$BID" "$@" >/dev/null
}

# 跨回合增量日志：动作前 mark，动作后 new [正则]（同时覆盖 stdout 与 stderr）
mark() {
  local o e
  o=$(( $(wc -l < "$S/console.out.log" 2>/dev/null || echo 0) + 1 ))
  e=$(( $(wc -l < "$S/console.err.log" 2>/dev/null || echo 0) + 1 ))
  printf '%s %s\n' "$o" "$e" > "$S/.mark"
}

new() {
  local o=1 e=1
  [ -f "$S/.mark" ] && read -r o e < "$S/.mark"
  {
    tail -n +"$o" "$S/console.out.log" 2>/dev/null
    tail -n +"$e" "$S/console.err.log" 2>/dev/null
  } | grep -aE "${1:-.}"
}

# 直读 App 沙箱 UserDefaults plist（用 plistlib 通吃 Date/Data，避免 plutil -convert json 报错）
# 可选传键名关键字：prefs [key子串]
prefs() {
  local data plist
  data=$(xcrun simctl get_app_container "$UDID" "$BID" data) || return 1
  plist="$data/Library/Preferences/$BID.plist"
  [ -f "$plist" ] || { echo "!! 无 plist: $plist" >&2; return 1; }
  python3 -I - "$plist" "${1:-}" <<'PY'
import json, plistlib, sys
p, flt = sys.argv[1], sys.argv[2].lower()
with open(p, "rb") as f:
    d = plistlib.load(f)
if flt and isinstance(d, dict):
    d = {k: v for k, v in d.items() if flt in str(k).lower()}
def enc(o):
    if hasattr(o, "isoformat"):
        return o.isoformat()
    if isinstance(o, bytes):
        try:
            s = o.decode("utf-8")
            if len(s) <= 200 and s.isprintable():
                return s
        except UnicodeDecodeError:
            pass
        return f"<bytes:{len(o)}>"
    return str(o)
print(json.dumps(d, ensure_ascii=False, indent=2, default=enc))
PY
}
