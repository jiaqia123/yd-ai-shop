"""开发环境启动脚本

帮了两个环境的忙（都是本机特有的坑，生产环境直接 `uvicorn main:app` 即可）：

一、临时目录
    当前机器上临时目录（/tmp、/var/tmp、TMPDIR）的**删除**被安全策略拦住了，
    Python 的 tempfile 在选目录时会"建一个文件再删掉"来探测可写性，
    删除被拒 → 判定"没有可用的临时目录" → qiniu SDK 一导入就抛
    FileNotFoundError，整个 app 起不来。
    这里先把 tempfile.tempdir 定死到项目内的 .tmp/，gettempdir() 就直接返回它、
    不再做探测，问题绕过去了。

二、不用 uvicorn.run()
    本机这套 uvicorn（0.52.4）里，`uvicorn.run("main:app", ...)` 会卡在应用加载阶段：
    进程活着、端口不监听、日志一行都不打，看起来像"启动成功但访问不了"。
    改成显式三步 —— 先 `Config(...).load()` 把应用真正导进来，
    再 `Server(cfg)`，最后 `asyncio.run(server.serve())` —— 就正常了。
    实测 `uvicorn.run()` / `Server.run()` 都会卡，只有这个组合稳定。

用法（在 backend 目录下）：
    python scripts/dev_server.py
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
TMP_DIR = BACKEND_DIR.parent / ".tmp"

# 注意别写成 TMP_DIR.mkdir(exist_ok=True)：
# 本机沙箱给 mkdir 套了一层 shim，目录已存在时 exist_ok 不被尊重，直接 EEXIST。
# 先 exists() 判一下最稳。
if not TMP_DIR.is_dir():
    TMP_DIR.mkdir()

# 关键：直接给定，跳过 _get_default_tempdir() 的可写性探测
tempfile.tempdir = str(TMP_DIR)

# 让 uvicorn 能 import 到 main
sys.path.insert(0, str(BACKEND_DIR))

HOST = "127.0.0.1"
PORT = int(os.getenv("YD_SHOP_PORT", "8000"))


def main() -> None:
    import uvicorn

    config = uvicorn.Config("main:app", host=HOST, port=PORT, log_level="info")
    # 提前把应用加载好。这一步放在 serve() 之前，是绕开卡死的必要条件
    config.load()
    server = uvicorn.Server(config)
    print(f"[dev] http://{HOST}:{PORT}/       前台商城")
    print(f"[dev] http://{HOST}:{PORT}/admin/ 运营后台")
    print(f"[dev] http://{HOST}:{PORT}/docs   接口文档")
    asyncio.run(server.serve())


if __name__ == "__main__":
    main()
