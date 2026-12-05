# 双击运行（pythonw，无命令行窗口）。
# 默认启动看门狗（livedict/supervisor.py）：它再启动词典本体，词典意外退出时自动重启；托盘里选“退出”才真正退出。
# --child：直接运行词典本体（看门狗用的就是这个）。
import sys

if "--child" in sys.argv:
    sys.argv.remove("--child")
    from livedict.app import main
    sys.exit(main())
else:
    from livedict.supervisor import run
    sys.exit(run())
