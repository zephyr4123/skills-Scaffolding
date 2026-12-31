# 模拟器进阶配方（按需翻阅）

本文件收纳 `SKILL.md` 主正文里提到、但不需要每轮都占满上下文的可复制脚本配方。

---

## 1. PIL 多屏拼图对比板 + 全分辨率局部放大

### 多屏横向对比板（一次读图看全貌）

把 2–6 张关键帧或改前改后截图拼成一张图，可选顶部标题，适合跨屏核对或交付证据：

```python
# python3 - "$OUT/board.jpg" "改前:$S/old.png" "改后:$S/new.png"
import os, sys
from PIL import Image, ImageDraw, ImageFont

out, *specs = sys.argv[1:]
h, pad, head = 960, 24, 60
font_candidates = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
)
font_path = next((p for p in font_candidates if os.path.exists(p)), None)
font = ImageFont.truetype(font_path, 28) if font_path else ImageFont.load_default()

items = []
for sp in specs:
    title, path = sp.split(":", 1) if ":" in sp else (os.path.basename(path := sp), sp)
    im = Image.open(path).convert("RGB")
    im = im.resize((int(im.width * h / im.height), h), Image.LANCZOS)
    items.append((title, im))

w = sum(im.width for _, im in items) + pad * (len(items) + 1)
board = Image.new("RGB", (w, h + head + pad), "white")
draw = ImageDraw.Draw(board)
x = pad
for title, im in items:
    draw.text((x, 16), title, fill="#1a1a1a", font=font)
    board.paste(im, (x, head))
    draw.rectangle([x - 1, head - 1, x + im.width, head + h], outline="#d4d4d4")
    x += im.width + pad
board.save(out, quality=88)
print(out, board.size)
```

### 全分辨率局部放大与清晰度对照（防缩略图缩放伪影误判）

当预览图 `s.png` 里怀疑出现模糊、锯齿或淡痕时，直接对全分辨率原图裁剪放大 2–3 倍并计算拉普拉斯方差对照：

```python
# python3 - "$S/old.png" "$S/new.png" "$S/zoom.png" 200 600 600 1000
import sys
from PIL import Image, ImageFilter, ImageStat

old_p, new_p, out_p, x0, y0, x1, y1 = sys.argv[1], sys.argv[2], sys.argv[3], *map(int, sys.argv[4:8])
lap = lambda im: ImageStat.Stat(im.convert("L").filter(
    ImageFilter.Kernel((3, 3), (0, -1, 0, -1, 4, -1, 0, -1, 0), 1, 128)
)).var[0]

o, n = Image.open(old_p).convert("RGB").crop((x0, y0, x1, y1)), Image.open(new_p).convert("RGB").crop((x0, y0, x1, y1))
print(f"清晰度方差: old={lap(o):.1f}  new={lap(n):.1f}  ratio={lap(n)/max(lap(o),1e-6):.2f}x")
zw, zh = o.width * 2, o.height * 2
c = Image.new("RGB", (zw * 2 + 20, zh), "white")
c.paste(o.resize((zw, zh), Image.NEAREST), (0, 0))
c.paste(n.resize((zw, zh), Image.NEAREST), (zw + 20, 0))
c.save(out_p)
```

---

## 2. APFS 零拷贝基线构建 + 双包秒切 A/B 对比

改 UI 或图片管线前，保留一份几乎不占磁盘空间的基线拷贝，方便同数据、同脚本秒切对比：

```bash
TMP=$(mktemp -d)
cp -Rc ios "$TMP/baseline"                                        # APFS 写时复制克隆，秒级完成
xcodebuild -workspace "$TMP/baseline/<App>.xcworkspace" -scheme <Scheme> \
  -configuration Debug -destination "id=$UDID" -derivedDataPath "$TMP/dd-old" \
  CODE_SIGNING_ALLOWED=NO COMPILER_INDEX_STORE_ENABLE=NO build > "$TMP/old.log" 2>&1
cp -Rc "$TMP/dd-old/Build/Products/Debug-iphonesimulator/<App>.app" "$TMP/old.app"

# 改完代码后编出 $TMP/new.app，再对同一套操作脚本轮换装包：
for ver in old new; do
  xcrun simctl terminate "$UDID" "$BID" 2>/dev/null || true
  xcrun simctl install "$UDID" "$TMP/$ver.app"
  # 跑同一套交互脚本并截 "$S/$ver-screen.png"
done
```

---

## 3. 编译期临时本地验证开关（绝不污染 git）

验证 Pro/付费墙、特定抽样率或异常分支时，临时注入 `UserDefaults` 读取开关，**编完立刻还原并核验工作区干净**：

```bash
F="Sources/Config/FeatureFlags.swift"
cp "$F" "$TMP/FeatureFlags.bak"
trap 'cp "$TMP/FeatureFlags.bak" "$F"' EXIT

# 仅在本次本地构建中允许通过启动参数 -E2EForcePro YES 覆盖开关
sed -i '' 's/return account.isPro/return account.isPro || UserDefaults.standard.bool(forKey: "E2EForcePro")/' "$F"
xcodebuild -workspace <App>.xcworkspace -scheme <Scheme> \
  -configuration Debug -destination "id=$UDID" -derivedDataPath "$DD" \
  CODE_SIGNING_ALLOWED=NO build > "$TMP/build.log" 2>&1

cp "$TMP/FeatureFlags.bak" "$F"
git diff --quiet -- "$F" && echo "源码已还原干净"

# 运行时按需切换，无需重编：
xcrun simctl launch "$UDID" "$BID" -E2EForcePro YES
```

---

## 4. 零源码改动模拟器网络探针（`DYLD_INSERT_LIBRARIES`）

当 `CFNetwork` 系统日志把 URL 路径脱敏成 `<private>`，或要精确证明某几个接口在首启流程中调用次数为 0 时，可在临时目录编译一个只用于模拟器的轻量 `.dylib`：

```objc
// $TMP/netprobe.m — 记录每个 URLSessionTask 的 HTTP 方法与路径（不落盘敏感查询参数）
#import <Foundation/Foundation.h>
#import <objc/runtime.h>

static void swizzleResume(Class c) {
    Method m = class_getInstanceMethod(c, @selector(resume));
    if (!m) return;
    IMP old = method_getImplementation(m);
    method_setImplementation(m, imp_implementationWithBlock(^(NSURLSessionTask *t) {
        NSURL *u = t.originalRequest.URL;
        const char *out = getenv("NETPROBE_OUT");
        if (u && out) {
            NSString *line = [NSString stringWithFormat:@"%@ %@://%@%@\n",
                              t.originalRequest.HTTPMethod ?: @"GET", u.scheme, u.host, u.path];
            FILE *f = fopen(out, "a");
            if (f) { fputs(line.UTF8String, f); fclose(f); }
        }
        ((void (*)(id, SEL))old)(t, @selector(resume));
    }));
}

__attribute__((constructor)) static void startProbe(void) {
    NSURLSessionTask *t = [[NSURLSession sharedSession] dataTaskWithURL:[NSURL URLWithString:@"http://localhost"]];
    Class c = [t class];
    while (c && class_getInstanceMethod(c, @selector(resume)) == class_getInstanceMethod([c superclass], @selector(resume))) {
        c = [c superclass];
    }
    swizzleResume(c);
    [t cancel];
}
```

编译并注入启动（零业务源码改动，退出后即失效）：

```bash
xcrun -sdk iphonesimulator clang -arch arm64 -mios-simulator-version-min=16.0 \
  -dynamiclib -fobjc-arc -framework Foundation "$TMP/netprobe.m" -o "$TMP/netprobe.dylib"
codesign -s - "$TMP/netprobe.dylib"

: > "$TMP/net.log"
SIMCTL_CHILD_NETPROBE_OUT="$TMP/net.log" \
SIMCTL_CHILD_DYLD_INSERT_LIBRARIES="$TMP/netprobe.dylib" \
xcrun simctl launch "$UDID" "$BID"
```

---

## 5. AX 缺失元素倍率换算 + RTL 镜像坐标 + 手势死区探针

### 现场测精确缩放倍率（系统弹窗 / 纯图网格等不在 AX 树时）

```bash
xcrun simctl io "$UDID" screenshot "$S/raw.png" >/dev/null 2>&1
PX_W=$(sips -g pixelWidth "$S/raw.png" | awk '/pixelWidth/{print $2}')
AX_W=$(axe describe-ui --udid "$UDID" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); r=d[0] if isinstance(d,list) else d; print(r["frame"]["width"])')
echo "pixelWidth=$PX_W  axWidth=$AX_W  scale=$(python3 -I -c "print(round($PX_W / $AX_W, 3))")"
# 将裸帧中量到的像素点 (px, py) 除以 scale 即为精确 AX point；RTL 兜底固定坐标再按 axWidth - x 翻转
```

### 手势死区探针（验证边缘与中心滚动是否均生效）

```bash
# 对同一滚动页在左边缘 (x=18)、中心 (x=200)、右边缘 (x=384) 分别发 drag，检查锚点 y 位移
for x in 18 200 384; do
  y0=$(ui 120 | grep -E "Heading|StaticText" | head -1 | sed -E 's/^[^()]*\( *-?[0-9]+, *(-?[0-9]+)\).*/\1/')
  axe drag --start-x "$x" --start-y 620 --end-x "$x" --end-y 320 --duration 0.8 --steps 30 --udid "$UDID" >/dev/null
  sleep 0.8
  y1=$(ui 120 | grep -E "Heading|StaticText" | head -1 | sed -E 's/^[^()]*\( *-?[0-9]+, *(-?[0-9]+)\).*/\1/')
  echo "probe x=$x: y0=$y0 -> y1=$y1 (delta=$((y1 - y0)))"
  axe drag --start-x 200 --start-y 320 --end-x 200 --end-y 620 --duration 0.8 --steps 30 --udid "$UDID" >/dev/null
  sleep 0.8
done
```
