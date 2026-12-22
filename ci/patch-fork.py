#!/usr/bin/env python3
"""把上游源码改成「插件测试」：换名字、换图标、去 AI 入口、内置工具台。

用法：python3 ci/patch-fork.py <上游仓库根目录>
只在构建时生效，不改上游仓库。
"""
import pathlib
import sys

from PIL import Image, ImageDraw

APP_NAME = '插件测试'
CONSOLE_DIR = '/opt/dsh-go/plugin-test/tool-console'

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'dsh-go').resolve()
gradle = root / 'app/android/app/build.gradle.kts'
text = gradle.read_text(encoding='utf-8')

# 1) 启动器名字：正式名和 --side 名都换成「插件测试」
for old in ('else -> "DSH Go"', 'sideBuild -> "DSH Go 测试"'):
    new = f'else -> "{APP_NAME}"' if old.startswith('else') else f'sideBuild -> "{APP_NAME}"'
    if old in text:
        text = text.replace(old, new)
gradle.write_text(text, encoding='utf-8')
assert APP_NAME in text, '名字没替换成功'
print('label ->', APP_NAME)

# 2) 图标：透明底主图 → 各密度 mipmap
icon_path = root.parent / 'assets/icon-src.png'
if not icon_path.exists():
    icon_path = root / 'ci/icon-src.png'
art = Image.open(icon_path).convert('RGBA')
print('icon ->', icon_path, art.size)

res = root / 'app/android/app/src/main/res'
densities = {'mdpi': 1, 'hdpi': 1.5, 'xhdpi': 2, 'xxhdpi': 3, 'xxxhdpi': 4}
for name, factor in densities.items():
    folder = res / f'mipmap-{name}'
    folder.mkdir(parents=True, exist_ok=True)

    size = int(48 * factor)                      # 传统方图
    square = art.resize((size, size), Image.LANCZOS)
    square.save(folder / 'ic_launcher.png')

    circular = Image.new('RGBA', (size, size), (0, 0, 0, 0))   # 圆形版
    mask = Image.new('L', (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    circular.paste(square, (0, 0), mask)
    circular.save(folder / 'ic_launcher_round.png')

    canvas = int(108 * factor)                   # 自适应前景：主体占 66%
    inner = int(canvas * 0.66)
    scaled = art.resize((inner, inner), Image.LANCZOS)
    foreground = Image.new('RGBA', (canvas, canvas), (0, 0, 0, 0))
    foreground.paste(scaled, ((canvas - inner) // 2, (canvas - inner) // 2), scaled)
    foreground.save(folder / 'ic_launcher_foreground.png')

    # 主题变体（frost / ink / night）一并替换，免得切换主题又变回鲸鱼
    for variant in ('frost', 'ink', 'night'):
        square.save(folder / f'ic_launcher_{variant}.png')
        foreground.save(folder / f'ic_launcher_{variant}_foreground.png')

print('icons ->', ', '.join(densities))

# 3) 去掉 AI 入口：设置首页的「服务商」那一行（模型账号/额度都在它后面）
#    只删这一块，Agents/权限/个性化保留，页面本身还在，深链和插件面板不受影响。
settings_screen = root / 'app/lib/ui/settings/settings_screen.dart'
if settings_screen.exists():
    screen = settings_screen.read_text(encoding='utf-8')
    providers_tile = """            SettingsTile(
              icon: AppIcons.providers,
              tint: SettingsHues.ai,
              spot: SettingsIndex.entry(SettingsPageId.models),
              onTap: () => _push(context, const ProvidersPage()),
            ),
"""
    if providers_tile in screen:
        screen = screen.replace(providers_tile, '')
        settings_screen.write_text(screen, encoding='utf-8')
        print('ai-entry -> 设置首页已移除「服务商」入口')
    elif 'AppIcons.providers' not in screen:
        print('ai-entry -> 已经是移除状态，跳过')
    else:
        raise SystemExit('ai-entry: 源码结构和预期不符，拒绝继续打包')

# 4) 内置「工具台」代理：直接改 bridge 的 custom-acp.js，让它在列表里永远多一行。
#    放在这里是刻意的——用户目录 /root 在升级时不会被重建（installer 只换 ENGINE_PATHS），
#    靠往镜像里塞 ~/.dsh-go/agents/custom-acp.json 是进不去的。
custom_acp = root / 'runtime/bridge/dsh-go-bridge/lib/agents/custom-acp.js'
if custom_acp.exists():
    js = custom_acp.read_text(encoding='utf-8')
    anchor = '  list() {\n    return this.#run(async () => [...await this.#read()]);\n  }'
    builtin = (
        "  list() {\n"
        "    // 插件测试版：内置「工具台」（不接模型，自己发命令去调插件工具）。\n"
        "    return this.#run(async () => [...await this.#read(), BUILTIN_CONSOLES[0]]);\n"
        "  }"
    )
    if 'BUILTIN_CONSOLES' in js:
        print('builtin-agent -> 已经打过补丁，跳过')
    elif anchor in js:
        head = (
            f"// 插件测试版内置代理：脚本随运行时下发在 {CONSOLE_DIR}/。\n"
            "const BUILTIN_CONSOLES = [{\n"
            "  key: 'custom-console',\n"
            "  label: '工具台',\n"
            "  command: '/opt/node/bin/node',\n"
            f"  args: ['{CONSOLE_DIR}/agent.mjs'],\n"
            "}];\n"
        )
        marker = "export const customAgentRow"
        js = js.replace(marker, head + marker, 1)
        js = js.replace(anchor, builtin, 1)
        custom_acp.write_text(js, encoding='utf-8')
        print('builtin-agent -> 已内置「工具台」 ->', CONSOLE_DIR)
    else:
        raise SystemExit('builtin-agent: custom-acp.js 结构和预期不符，拒绝继续打包')
