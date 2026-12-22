#!/usr/bin/env python3
"""把工具台脚本和一个预设的自定义 ACP 代理塞进运行时镜像。

为什么不能简单地往 .tar.xz 末尾接一个流：tar 以两块 1024 字节的零块表示结束，
后面接的东西任何 tar 实现都会当成"归档外"直接忽略。所以只能：
  解压 → 去掉结尾零块 → 追加我们的成员 → 重新压回 xz。

只动一次，压缩用 xz 命令行（-T0 多线程），比 Python 的 lzma 快很多。

用法：
  python3 ci/inject-rootfs.py <runtime-out-dir> <tool-console-dir>
"""

import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time

# 脚本放在 opt/dsh-go 下面：它是 installler 升级时会整体替换的 ENGINE_PATHS 之一。
# 放 /root 里不会生效——升级只换引擎路径，用户家目录不重建。
TARGET_DIR = "opt/dsh-go/plugin-test"
SCRIPTS = ["agent.mjs", "mcp.mjs", "log.mjs"]
VERSION_SUFFIX = "+plugintest1"
BLOCK = 1024


def sha256_file(path, block=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(block), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_additions(tool_console_dir):
    buffer = io.BytesIO()
    content_bytes = 0
    counts = {"dir": 0, "file": 0, "symlink": 0}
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
        size = handle.seek(0, os.SEEK_END)
        keep = size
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
        # 对齐到整块
        keep -= keep % BLOCK
        handle.truncate(keep)
        return keep


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    out_dir, tool_console_dir = sys.argv[1], sys.argv[2]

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

        # 1) 解压
        with open(tar_path, "wb") as handle:
            subprocess.run(["xz", "-dc", "-T0", rootfs], stdout=handle, check=True)

        # 2) 去掉结尾零块，追加新成员
        kept = strip_trailing_zero_blocks(tar_path)
        with open(tar_path, "ab") as handle:
            handle.write(additions)
        tar_size = kept + len(additions)

        # 3) 重新压缩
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
    if not manifest["runtimeVersion"].endswith(VERSION_SUFFIX):
        manifest["runtimeVersion"] += VERSION_SUFFIX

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
