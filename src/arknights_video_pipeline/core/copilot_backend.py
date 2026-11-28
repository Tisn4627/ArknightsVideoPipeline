"""
core.copilot_backend - 视频转 copilot JSON 的后端抽象层

支持多种识别后端（Recognition / MAA），通过配置切换。
见 docs/merge_plan.md §4。

新增后端只需实现 ``CopilotBackend`` 协议寄存器注册，不必改工厂分支。
"""

from __future__ import annotations

from typing import Callable, Protocol, runtime_checkable


@runtime_checkable
class CopilotBackend(Protocol):
    """视频 → Maa copilot 作业 JSON 文件 的统一后端接口。"""

    name: str  # 后端标识，如 "recognition" / "maa"

    def recognize(
        self,
        video_path: str,
        output_dir: str,
        config: dict,
        timeout: float | None = None,
    ) -> str:
        """执行识别，返回生成的 copilot JSON 文件绝对路径。

        Args:
            video_path: 输入视频路径
            output_dir: 输出目录
            config: 后端相关子配置
            timeout: 超时秒数（None 表示不限）

        Returns:
            生成的 copilot JSON 文件绝对路径
        """
        ...


# 后端工厂注册表：name -> 惰性工厂。
# 工厂内部才 import 具体实现，避免顶层导入 onnxruntime / MAA 等重依赖
# （CLI --init-config、仅使用 maa 后端的场景不需要加载识别栈）。
_BACKEND_FACTORIES: dict[str, Callable[[dict], CopilotBackend]] = {}


def register_backend(
    name: str, factory: Callable[[dict], CopilotBackend]
) -> None:
    """注册后端工厂（同名重复注册会被覆盖，便于测试替换）"""
    _BACKEND_FACTORIES[name] = factory


def get_backend_names() -> tuple[str, ...]:
    """已注册的后端标识（顺序即注册顺序）"""
    return tuple(_BACKEND_FACTORIES)


def _create_recognition(config: dict) -> CopilotBackend:
    from arknights_video_pipeline.core.recognition_backend import (
        RecognitionBackend,
    )

    return RecognitionBackend(config)


def _create_maa(config: dict) -> CopilotBackend:
    from arknights_video_pipeline.core.maa_backend import MAABackend

    return MAABackend(config)


register_backend("recognition", _create_recognition)
register_backend("maa", _create_maa)


def create_backend(backend_name: str, config: dict) -> CopilotBackend:
    """根据配置创建后端实例。

    Args:
        backend_name: 后端标识（"recognition" / "maa"）
        config: 后端初始化配置

    Raises:
        ValueError: 未知的后端标识
    """
    factory = _BACKEND_FACTORIES.get(backend_name)
    if factory is None:
        raise ValueError(
            f"未知的 copilot 后端: {backend_name} "
            f"（可选: {' / '.join(_BACKEND_FACTORIES)}）"
        )
    return factory(config)
