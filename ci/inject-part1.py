"""把「插件测试」工具台 + 对面开关小件注入 release 产物的 arm64 rootfs。

用法：
    python3 inject-rootfs.py <上游 runtime 产物目录> <tool-console 目录>

产物目录形如 runtime/out/arm64-v8a，下面有 assets/runtime/rootfs-*.tar.xz。
tool-console 目录里是 agent.mjs / log.mjs / mcp.mjs / selftest.mjs。

注意：不能往 .tar.xz 尾巴直接接流，xz 检查严格。
正确做法是解压、截掉 tar 末尾零块、追加成员、重压缩、回填 manifest。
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

# ---- 构建参数（build-vars.json 里同名字段会被 patch-fork.py 覆盖） ----
VERSION_SUFFIX = "+plugintest1"
AGENT_URL = "__AGENT_URL__"
PILLS_URL = "__PILLS_URL__"
SELFTEST_URL = "__SELFTEST_URL__"
MCP_URL = "__MCP_URL__"

TARGET_DIR = "opt/dsh-go/plugin-test/tool-console"
SCRIPTS = ("agent.mjs", "log.mjs", "mcp.mjs", "selftest.mjs")
BLOCK = 512
