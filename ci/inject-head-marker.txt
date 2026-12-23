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
SCRIPTS = ["agent.mjs", "mcp.mjs", "log.mjs", "selftest.mjs"]
VERSION_SUFFIX = VARS["versionSuffix"]
BLOCK = 1024

AGENT_URL = VARS["agentUrl"]
PILLS_URL = VARS["pillsUrl"]
SELFTEST_URL = VARS.get("selftestUrl", "")
MCP_URL = VARS.get("mcpUrl", "")
