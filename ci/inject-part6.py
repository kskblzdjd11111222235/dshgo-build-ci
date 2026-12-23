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
