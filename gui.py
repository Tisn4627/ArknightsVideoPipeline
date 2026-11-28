"""
ArknightsVideoPipeline - GUI 入口

启动 Material Design 3 风格的图形用户界面。
"""

import logging
import os
import sys
import threading

# 仅在包未安装时把 src 加入 Python 路径，支持未 pip install -e . 直接运行。
# 已安装环境下不再前置 src，避免源码目录覆盖已安装版本。
import importlib.util

if importlib.util.find_spec("arknights_video_pipeline") is None:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from arknights_video_pipeline.core.exceptions import ConfigError

logger = logging.getLogger(__name__)


def _show_startup_error(title: str, text: str) -> None:
    """在无 QApplication 时通过 stderr 输出错误，并尝试弹出消息框"""
    sys.stderr.write(f"[{title}] {text}\n")
    try:
        from PyQt6.QtWidgets import QApplication, QMessageBox
        QApplication.instance() or QApplication(sys.argv)
        # QMessageBox.critical 自带模态事件循环，弹窗关闭后直接返回；
        # 不能再调用 app.exec()——此时已无任何窗口，事件循环启动后
        # 永远等不到 quitOnLastWindowClosed，进程会假死只能任务管理器杀
        QMessageBox.critical(None, title, text)
    except Exception as exc:
        # PyQt6 未安装或无法初始化：弹窗失败原因保留在 stderr，
        # 不再静默吞掉（原信息现场丢失导致排障困难）
        sys.stderr.write(f"[{title}] 弹出错误消息框失败: {exc}\n")


def _install_excepthook() -> None:
    """安装全局异常钩子，把"槽函数里抛异常"落到日志文件

    PyQt 的槽函数异常默认只打到 stderr：打包为 --noconsole 后 stderr
    无处可去，用户看到的是"点了没反应"，日志里也没有任何记录。这里
    把主线程与子线程的未捕获异常统一交给 pipeline logger（若尚未配置
    handler，logging 会走 lastResort 输出到 stderr，不会丢）。
    """

    def _handle(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logger.critical(
            "未捕获异常", exc_info=(exc_type, exc_value, exc_tb)
        )

    sys.excepthook = _handle

    def _thread_handle(args) -> None:
        if issubclass(args.exc_type, SystemExit):
            return
        logger.critical(
            "子线程未捕获异常",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    threading.excepthook = _thread_handle


def main() -> int:
    try:
        # QApplication 本身在下方不直接用，但这里的导入是"PyQt6 可加载"的
        # 早期探测点：缺依赖时能在启动阶段给出准确提示
        from PyQt6.QtWidgets import QApplication  # noqa: F401
        from arknights_video_pipeline.gui.app import create_application
        from arknights_video_pipeline.gui.main_window import MainWindow
        from arknights_video_pipeline.service import ConfigProxy
    except ImportError as exc:
        # 依据缺失模块名区分提示：项目自身模块导入失败提示排查安装
        # 完整性，第三方依赖（PyQt6 等）缺失提示安装依赖——统一提示
        # 重装依赖会误导排障方向
        missing = exc.name or ""
        if missing.startswith("arknights_video_pipeline"):
            _show_startup_error(
                "启动错误",
                f"项目模块加载失败: {exc}\n请检查安装完整性或重新安装本程序。",
            )
        else:
            _show_startup_error(
                "依赖缺失",
                f"无法加载必要的依赖: {exc}\n请通过 pip install -r requirements.txt 安装依赖。",
            )
        return 1

    try:
        # 必须用局部变量持有 QApplication 引用：PyQt6 中若无 Python 引用，
        # create_application 返回后对象立即被析构，后续构造任何 QWidget
        # 都会触发 "QWidget: Must construct a QApplication before a QWidget"
        # 的 qFatal 直接 abort（进程退出码 0xC0000409）。
        app = create_application(sys.argv)
        config_proxy = ConfigProxy()
        window = MainWindow(config_proxy)
        window.show()
        return app.exec()
    except ConfigError as exc:
        _show_startup_error(
            "配置错误",
            f"配置文件加载失败: {exc}\n"
            "请检查配置文件（默认 config/pipeline.json）是否正确；"
            "损坏的文件会被备份为 *.corrupt.<时间戳> 并按默认值启动。",
        )
        return 2
    except FileNotFoundError as exc:
        _show_startup_error("文件缺失", f"必要的文件不存在: {exc}")
        return 3
    except Exception as exc:
        _show_startup_error("启动失败", f"GUI 启动遇到未知错误: {exc}")
        return 1


if __name__ == "__main__":
    # 全局异常钩子必须在 main() 之前安装：启动期与槽函数异常同样需要落日志
    _install_excepthook()
    _exit_code = 0
    try:
        _exit_code = main() or 0
    except SystemExit as exc:
        # 与 main.py 入口语义对齐：裸 sys.exit()（code=None）表示
        # 成功，映射为 0 而非 1
        if isinstance(exc.code, int):
            _exit_code = exc.code
        else:
            _exit_code = 0 if exc.code is None else 1
    for _s in (sys.stdout, sys.stderr):
        if _s is not None:
            try:
                _s.flush()
            except Exception:
                pass
    # os._exit 会跳过 atexit，必须显式关闭日志系统，
    # 否则 RotatingFileHandler 缓冲区内容会丢失
    try:
        logging.shutdown()
    except Exception:
        pass
    # 有意使用 os._exit 立即退出：绕过 Python 关机序列中残留的
    # 非 daemon 线程/Qt 对象析构崩溃（GUI 退出阶段的已知问题源）。
    # stdout/stderr 与日志已在上方手工 flush，其余 atexit 清理被跳过是
    # 接受的代价
    os._exit(_exit_code)
