#!/usr/bin/env python3
"""把上游源码改成「插件测试」：换名字、换图标。

用法：python3 ci/patch-fork.py <上游仓库根目录>
只在构建时生效，不改上游仓库。
"""
import base64
import pathlib
import sys

from PIL import Image, ImageDraw

APP_NAME = '插件测试'

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'dsh-go').resolve()
gradle = root / 'app/android/app/build.gradle.kts'
text = gradle.read_text(encoding='utf-8')

for old in ('else -> "DSH Go"', 'sideBuild -> "DSH Go 测试"'):
    if old in text:
        new = ('else -> ' if old.startswith('else') else 'sideBuild -> ') + f'"{APP_NAME}"'
        text = text.replace(old, new)
gradle.write_text(text, encoding='utf-8')
assert APP_NAME in text, '名字没替换成功'
print('label ->', APP_NAME)

icon_path = root.parent / 'assets/icon.b64'
if not icon_path.exists():
    icon_path = root / 'ci/icon.b64'
icon_bytes = base64.b64decode(icon_path.read_text())
tmp = root.parent / 'icon-src.png'
tmp.write_bytes(icon_bytes)
art = Image.open(tmp).convert('RGBA')

res = root / 'app/android/app/src/main/res'
densities = {'mdpi': 1, 'hdpi': 1.5, 'xhdpi': 2, 'xxhdpi': 3, 'xxxhdpi': 4}
for name, factor in densities.items():
    folder = res / f'mipmap-{name}'
    folder.mkdir(parents=True, exist_ok=True)

    size = int(48 * factor)
    square = art.resize((size, size), Image.LANCZOS)
    square.save(folder / 'ic_launcher.png')

    circular = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    mask = Image.new('L', (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    circular.paste(square, (0, 0), mask)
    circular.save(folder / 'ic_launcher_round.png')

    canvas = int(108 * factor)
    inner = int(canvas * 0.66)
    scaled = art.resize((inner, inner), Image.LANCZOS)
    foreground = Image.new('RGBA', (canvas, canvas), (0, 0, 0, 0))
    foreground.paste(scaled, ((canvas - inner) // 2, (canvas - inner) // 2), scaled)
    foreground.save(folder / 'ic_launcher_foreground.png')

    for variant in ('frost', 'ink', 'night'):
        square.save(folder / f'ic_launcher_{variant}.png')
        foreground.save(folder / f'ic_launcher_{variant}_foreground.png')

print('icons ->', ', '.join(densities))
