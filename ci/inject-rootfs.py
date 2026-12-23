#!/usr/bin/env python3
"""把工具台脚本塞进运行时镜像，顺便给 App 打三处源码补丁。

为什么不能简单地往 .tar.xz 末尾接一个流：tar 以两块 1024 字节的零块表示结束，
后面接的东西任何 tar 实现都会当成"归档外"直接忽略。所以只能：
  解压 → 去掉结尾零块 → 追加我们的成员 → 重新压回 xz。

脚本落在 opt/dsh-go/plugin-test/tool-console/：opt/dsh-go 是 installer 升级时
会整体替换的 ENGINE_PATHS 之一，所以升级也拿得到；放 /root 下无效，用户家目录不重建。

这个步骤在 Flutter 打包之前跑，所以顺手把源码补丁也在这里打：
  1) agent_model_sheet.dart：输入框下的「对面」「工具」两个小件
  2) agent_chat_screen.dart：footer 换 Row、「对面」模式给消息打隐形标记
  3) root_gate.dart：引擎随 App 启动自动拉起，就绪后自动重扫代理
内容从 CDN 取，避免在仓库里存两份。

用法：
  python3 ci/inject-rootfs.py <runtime-out-dir> <tool-console-dir>
"""

import hashlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

# 每次出新版只改 build-vars.json（几行），这个脚本不再动，省得回回重抄。
VARS = json.loads((pathlib.Path(__file__).with_name("build-vars.json")).read_text(encoding="utf-8"))

TARGET_DIR = "opt/dsh-go/plugin-test/tool-console"
SCRIPTS = ["agent.mjs", "mcp.mjs", "log.mjs"]
VERSION_SUFFIX = VARS["versionSuffix"]
BLOCK = 1024

AGENT_URL = VARS["agentUrl"]
PILLS_URL = VARS["pillsUrl"]

ROOT_GATE = "app/lib/ui/shell/root_gate.dart"
MODEL_SHEET = "app/lib/ui/chat/agent/agent_model_sheet.dart"
CHAT_SCREEN = "app/lib/ui/chat/agent_chat_screen.dart"
OLD_FOOTER = "footer: composerOpens ? const AgentComposerModelPill() : null,"
NEW_FOOTER = """footer: composerOpens
                        ? Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              const AgentComposerModelPill(),
                              const SizedBox(width: 6),
                              const AgentPeerSpeakPill(),
                              const SizedBox(width: 6),
                              AgentToolsPill(controller: _input),
                            ],
                          )
                        : null,"""
SEND_ANCHOR = "    setState(() => _drafts = const []);"
SEND_MARKER = ("    if (peerSpeakOn.value) sendText = '$peerSpeakMark$sendText';\n"
               "    setState(() => _drafts = const []);")


def fetch(url, dest):
    if "__" in url:
        print(f"[fetch] 跳过（URL 还没配置）：{dest}")
        return False
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    pathlib.Path(dest).write_bytes(data)
    print(f"[fetch] {os.path.basename(dest)} {len(data)} B")
    return True


def sha256_file(path, block=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(block), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_upstream(start):
    """产物目录往上，找到带 app/lib 的那一层（上游源码根）。"""
    probe = pathlib.Path(start).resolve()
    for cand in [probe, *probe.parents]:
        if (cand / CHAT_SCREEN).exists() and (cand / MODEL_SHEET).exists():
            return str(cand)
    raise SystemExit(f"[dart] 从 {start} 往上找不到上游源码根")


def patch_dart(repo, tool_console_dir):
    """把两个小件补进 Dart 源码；顺手把新的工具台脚本换掉 tc/agent.mjs。"""
    agent_dest = os.path.join(tool_console_dir, "agent.mjs")
    fetch(AGENT_URL, agent_dest)

    pills = pathlib.Path(tool_console_dir).with_name("console_pills.dart.txt")
    if not fetch(PILLS_URL, str(pills)):
        print("[dart] 没有 pills 片段，跳过 UI 小件")
        return

    model_sheet = pathlib.Path(repo) / MODEL_SHEET
    sheet = model_sheet.read_text(encoding="utf-8")
    if "AgentPeerSpeakPill" in sheet:
        print("[dart] 已经加过小件，跳过")
        return
    if "import 'dart:convert';" not in sheet:
        sheet = sheet.replace("import 'dart:async';", "import 'dart:async';\nimport 'dart:convert';", 1)
    if "guest_fs.dart" not in sheet:
        anchor_import = "import '../../../feel/feel.dart';"
        if anchor_import not in sheet:
            raise SystemExit("[dart] agent_model_sheet.dart 导入锚点缺失")
        sheet = sheet.replace(anchor_import, "import '../../../share_code/guest_fs.dart';\n" + anchor_import, 1)
    sheet = sheet.rstrip("\n") + "\n\n" + pills.read_text(encoding="utf-8")
    model_sheet.write_text(sheet, encoding="utf-8")

    chat_path = pathlib.Path(repo) / CHAT_SCREEN
    chat = chat_path.read_text(encoding="utf-8")
    if "AgentPeerSpeakPill" in chat:
        print("[dart] 输入框小件已经挂过，跳过")
    elif OLD_FOOTER in chat:
        chat = chat.replace(OLD_FOOTER, NEW_FOOTER, 1)
        if SEND_ANCHOR not in chat:
            raise SystemExit("[dart] 找不到发送分支，拒绝继续打包")
        chat = chat.replace(SEND_ANCHOR, SEND_MARKER, 1)
        chat_path.write_text(chat, encoding="utf-8")
        print("[dart] 已挂上「对面」开关与工具弹窗，并对对面身份打隐形标记")
    else:
        raise SystemExit("[dart] footer 结构和预期不符，拒绝继续打包")


def patch_root_gate(repo):
    """让引擎随 App 启动自动拉起，并在引擎就绪时自动重扫代理，省掉手动重启。"""
    path = pathlib.Path(repo) / ROOT_GATE
    src = path.read_text(encoding="utf-8")
    if "插件测试版：引擎" in src:
        print("[gate] 已经改过，跳过")
        return

    old_auto = ("    final settings = ref.read(settingsProvider);\n"
                "    if (!settings.autoStartLocal) return;\n"
                "    final status = ref.read(localRuntimeProvider).status;\n")
    if old_auto not in src:
        raise SystemExit("[gate] 自动启动锚点缺失，拒绝继续打包")
    new_auto = ("    final status = ref.read(localRuntimeProvider).status;\n"
                "    // 插件测试版：引擎是这个包唯一的东西，只要有得装就每次启动都拉起来，\n"
                "    // 不看「自动起本机引擎」开关（低内存/省电策略下它是关的）。\n"
                "    final wantsStart = status.phase == RuntimePhase.installed ||\n"
                "        (status.phase == RuntimePhase.error && status.failure?.kind == FailureKind.killed);\n")
    src = src.replace(old_auto, new_auto, 1)

    old_if = ("    if (EngineControl.startsAtLaunch(status)) {\n"
              "      unawaited(ref.read(localRuntimeProvider.notifier).start());\n"
              "    }\n")
    new_if = ("    if (wantsStart && EngineControl.shouldAutoStart(status)) {\n"
              "      unawaited(ref.read(localRuntimeProvider.notifier).start());\n"
              "    }\n")
    if old_if not in src:
        raise SystemExit("[gate] 启动判定锚点缺失，拒绝继续打包")
    src = src.replace(old_if, new_if, 1)

    # 引擎起来时重扫代理清单：工具台不用手动重启才出现
    old_up = ("        if (next == RuntimePhase.running) {\n"
              "          _publishDiagnostics();\n")
    new_up = ("        if (next == RuntimePhase.running) {\n"
              "          _publishDiagnostics();\n"
              "          // 插件测试版：引擎一上来就把代理清单重扫一遍。\n"
              "          unawaited(ref.read(agentBackendsScanProvider.notifier).rescan());\n")
    if old_up not in src:
        raise SystemExit("[gate] 引擎就绪钩子缺失，拒绝继续打包")
    src = src.replace(old_up, new_up, 1)

    old_import = "import '../../state/engine_control.dart';"
    if old_import not in src:
        raise SystemExit("[gate] 导入锚点缺失，拒绝继续打包")
    src = src.replace(old_import, "import '../../state/agent_backends_scan_state.dart';\n" + old_import, 1)

    path.write_text(src, encoding="utf-8")
    print("[gate] 引擎自动启动 + 就绪后重扫代理，已挂上")


def build_additions(tool_console_dir):
    buffer = io.BytesIO()
    content_bytes = 0
    counts = {"dir": 0, "file": 0, "symlink": 0}
    parent = os.path.dirname(TARGET_DIR)
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.GNU_FORMAT) as tar:
        def add_dir(name):
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            tar.addfile(info)
            counts["dir"] += 1

        def add_file(name, data, mode=0o644):
            nonlocal content_bytes
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            tar.addfile(info, io.BytesIO(data))
            content_bytes += len(data)
            counts["file"] += 1

        add_dir(parent)
        add_dir(TARGET_DIR)
        for name in SCRIPTS:
            with open(os.path.join(tool_console_dir, name), "rb") as handle:
                add_file(f"{TARGET_DIR}/{name}", handle.read())

    blob = buffer.getvalue()
    while blob.endswith(b"\0" * BLOCK):
        blob = blob[: -BLOCK]
    return blob, content_bytes, counts


def strip_trailing_zero_blocks(path):
    """把 tar 结尾的零块截掉，返回截掉之后的长度。"""
    with open(path, "r+b") as handle:
        keep = handle.seek(0, os.SEEK_END)
        chunk = BLOCK * 16
        while keep > 0:
            start = max(0, keep - chunk)
            handle.seek(start)
            data = handle.read(keep - start)
            stripped = data.rstrip(b"\0")
            if stripped:
                keep = start + len(stripped)
                break
            keep = start
        keep -= keep % BLOCK
        handle.truncate(keep)
        return keep


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    out_dir, tool_console_dir = sys.argv[1], sys.argv[2]

    # 从产物目录往上找上游源码根：CI 里是 <checkout>/dsh-go，本地可能是 src/
    repo = find_upstream(out_dir)
    patch_dart(repo, tool_console_dir)
    patch_root_gate(repo)

    assets = os.path.join(out_dir, "assets", "runtime")
    manifest_path = os.path.join(assets, "manifest.json")
    with open(manifest_path, encoding="utf-8") as handle:
        manifest = json.load(handle)

    rootfs = os.path.join(assets, manifest["rootfs"])
    before = os.path.getsize(rootfs)
    started = time.time()

    additions, content_bytes, counts = build_additions(tool_console_dir)

    with tempfile.TemporaryDirectory(dir=os.path.dirname(rootfs) or ".") as work:
        tar_path = os.path.join(work, "rootfs.tar")
        xz_path = os.path.join(work, "rootfs-new.tar.xz")

        with open(tar_path, "wb") as handle:
            subprocess.run(["xz", "-dc", "-T0", rootfs], stdout=handle, check=True)

        kept = strip_trailing_zero_blocks(tar_path)
        with open(tar_path, "ab") as handle:
            handle.write(additions)
        tar_size = kept + len(additions)

        with open(xz_path, "wb") as handle:
            subprocess.run(["xz", "-zc", "-T0", "-6", tar_path], stdout=handle, check=True)

        tar_digest = sha256_file(tar_path)
        os.replace(xz_path, rootfs)

    file_digest = sha256_file(rootfs)

    manifest["rootfsSha256"] = file_digest
    manifest["rootfsBytes"] = os.path.getsize(rootfs)
    manifest["tarBytes"] = tar_size
    manifest["tarSha256"] = tar_digest
    manifest["uncompressedBytes"] = manifest.get("uncompressedBytes", 0) + content_bytes
    entries = dict(manifest.get("entries") or {})
    for kind, value in counts.items():
        entries[kind] = entries.get(kind, 0) + value
    manifest["entries"] = entries

    # 版本号必须变：installer 用 runtimeVersion 判断"已是最新"，
    # 不变就完全跳过解包，塞进去的文件永远到不了手机。
    base = manifest["runtimeVersion"].split("+")[0]
    if not base.endswith(VERSION_SUFFIX):
        manifest["runtimeVersion"] = base + VERSION_SUFFIX

    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    spent = int(time.time() - started)
    print(f"[inject] rootfs {before} -> {manifest['rootfsBytes']} 字节，耗时 {spent}s")
    print(f"[inject] 新增：{TARGET_DIR} 下 {len(SCRIPTS)} 个脚本；"
          f"entries dir+{counts['dir']} file+{counts['file']}")
    print(f"[inject] runtimeVersion={manifest['runtimeVersion']}")
    print(f"[inject] rootfsSha256={manifest['rootfsSha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
