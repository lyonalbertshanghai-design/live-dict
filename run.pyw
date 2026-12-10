# 双击运行（pythonw，无命令行窗口）。
# 默认启动看门狗（livedict/supervisor.py）：它再启动词典本体，词典意外退出时自动重启；托盘里选“退出”才真正退出。
# --child：直接运行词典本体（看门狗用的就是这个）。
import sys

if "--child" in sys.argv:
    sys.argv.remove("--child")
    try:
        from livedict.app import main
    except BaseException:
        # 导入阶段就失败（例如开机时某个组件被系统拦截）：词典自己的日志还没建立，这里写进同一个日志文件
        import traceback
        from livedict.supervisor import log
        log("dictionary failed to start:\n" + traceback.format_exc())
        raise
    sys.exit(main())
else:
    from livedict.supervisor import run
    sys.exit(run())
