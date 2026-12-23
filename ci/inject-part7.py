"] = tar_size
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
