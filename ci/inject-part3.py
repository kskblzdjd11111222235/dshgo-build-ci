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
                