"""
ArknightsVideoPipeline - 明日方舟视频处理流水线

CLI 入口点，委托给 arknights_video_pipeline.core.pipeline.main() 执行。

使用示例：
  python main.py video.mp4 --background-image bg.png
  python main.py video.mp4 -b bg.png --output-dir results --log-level DEBUG
  python main.py video.mp4 --style style2
  python main.py --init-config
"""

import importlib.util
import os
import sys
import time
import traceback

# 仅在包未安装时把 src 加入 Python 路径，支持"未 pip install -e ."直接运行。
# 已安装环境下不再前置 src：否则源码目录会覆盖已安装版本，掩盖安装/打包问题。
if importlib.util.find_spec("arknights_video_pipeline") is None:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from arknights_video_pipeline.core.pipeline import main

_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))


def _dump_unhandled_error(exc: BaseException) -> None:
    """把未处理异常的完整堆栈落到 output/，便于无控制台环境下排障"""
    try:
        error_dir = os.path.join(_PROJECT_ROOT, "output")
        os.makedirs(error_dir, exist_ok=True)
        error_path = os.path.join(
            error_dir, f"error_{time.strftime('%Y%m%d_%H%M%S')}.log"
        )
        with open(error_path, "w", encoding="utf-8") as f:
            f.write(f"异常类型: {type(exc).__name__}\n")
            f.write(f"异常消息: {exc}\n\n")
            f.write(traceback.format_exc())
        sys.stderr.write(f"详细堆栈已写入: {error_path}\n")
    except Exception:
        # 落盘失败不应掩盖原始错误，保持原有的单行 stderr 提示即可
        pass


def _run() -> int:
    """带顶层异常处理的入口包装"""
    try:
        main()
        return 0
    except SystemExit as exc:
        # argparse 等已通过 sys.exit 退出：透传退出码；
        # 裸 sys.exit()（code=None）表示成功，映射为 0 而非 1
        if isinstance(exc.code, int):
            return exc.code
        return 0 if exc.code is None else 1
    except KeyboardInterrupt:
        sys.stderr.write("\n用户中断执行\n")
        return 130
    except Exception as exc:
        # 默认只输出单行消息；设 AVP_DEBUG=1 同时输出完整堆栈便于定位。
        # 无论是否 DEBUG，都把堆栈落盘一份——GUI 打包/重定向场景下 stderr
        # 常常直接丢失，只留单行会让问题无法复现。
        if os.environ.get("AVP_DEBUG"):
            traceback.print_exc()
        _dump_unhandled_error(exc)
        sys.stderr.write(f"程序启动失败: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(_run())
