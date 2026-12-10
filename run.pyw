# 双击运行（pythonw，无命令行窗口）。
# 默认启动看门狗（livedict/supervisor.py）：它再启动词典本体，词典意外退出时自动重启；托盘里选“退出”才真正退出。
# --child：直接运行词典本体（看门狗用的就是这个）。
# --show：开始菜单/桌面快捷方式用；开机自启不带它，安静地在托盘里运行。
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
    from livedict.supervisor import detach_from_job, run
    if detach_from_job(sys.argv):                 # 从终端/编辑器等启动时先脱离它们的作业对象，关掉它们不会连带关掉词典
        sys.exit(0)
    sys.exit(run(show="--show" in sys.argv))      # 快捷方式带 --show：启动后（或已在运行时）弹出查词窗口
