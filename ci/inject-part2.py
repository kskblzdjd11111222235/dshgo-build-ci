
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
    if not url:
        print(f"[fetch] 跳过（未配置）：{dest}")
        return False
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
