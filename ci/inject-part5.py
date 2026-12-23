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
