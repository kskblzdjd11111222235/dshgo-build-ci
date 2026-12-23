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
    src = src.replace(old_import, "import '../../state/agent_backend