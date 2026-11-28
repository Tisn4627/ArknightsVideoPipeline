"""
core.types - 类型定义与数据结构

使用 dataclass 定义流水线中各步骤的输入/输出数据结构，
提供类型注解增强代码可读性和 IDE 支持。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any


class StepStatus(enum.Enum):
    """步骤执行状态"""
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class VideoInfo:
    """视频文件元信息"""
    width: int
    height: int
    duration: float
    file_path: str = ""
    file_size: int = 0

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}"


@dataclass
class StepResult:
    """单个步骤执行结果

    状态流转约束（见 mark_* 方法）：PENDING/RUNNING → SUCCESS/FAILED/SKIPPED。
    终态之间不允许互相改写，避免"失败被后续误标为成功"之类的静默错误。
    """
    name: str
    description: str
    status: StepStatus = StepStatus.PENDING
    elapsed: float = 0.0
    error: str | None = None
    output_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    # 用户显式 --skip-step 导致的跳过（区别于取消导致的跳过）。
    # 原先 run() 用 description 文案比较来区分，改文案就会改变判定结果。
    skipped_by_user: bool = False

    _TERMINAL_STATUSES = (StepStatus.SUCCESS, StepStatus.FAILED, StepStatus.SKIPPED)

    def _ensure_transition(self, target: StepStatus) -> bool:
        """校验状态流转合法性；返回 True 表示是幂等重复设置，调用方可直接返回"""
        if self.status == target:
            return True
        if self.status in self._TERMINAL_STATUSES:
            raise ValueError(
                f"步骤 {self.name} 已处于终态 {self.status.value}，"
                f"不能再变更为 {target.value}"
            )
        return False

    def mark_running(self) -> None:
        self.status = StepStatus.RUNNING

    def mark_success(self, output_files: list[str] | None = None) -> None:
        if self._ensure_transition(StepStatus.SUCCESS):
            return
        self.status = StepStatus.SUCCESS
        if output_files:
            self.output_files = output_files

    def mark_failed(self, error: str) -> None:
        if self._ensure_transition(StepStatus.FAILED):
            return
        self.status = StepStatus.FAILED
        self.error = error

    def mark_skipped(self, reason: str = "") -> None:
        if self._ensure_transition(StepStatus.SKIPPED):
            return
        self.status = StepStatus.SKIPPED
        if reason:
            self.warnings.append(reason)

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)


@dataclass
class PipelineReport:
    """流水线完整处理报告"""
    video_path: str
    video_name: str
    output_dir: str
    pipeline_status: StepStatus = StepStatus.PENDING
    total_elapsed: float = 0.0
    timestamp: str = ""
    steps: list[StepResult] = field(default_factory=list)
    output_files: dict[str, str | None] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """序列化为可JSON化的字典"""
        return {
            "video_path": self.video_path,
            "video_name": self.video_name,
            "output_dir": self.output_dir,
            "pipeline_status": self.pipeline_status.value,
            "total_elapsed": self.total_elapsed,
            "timestamp": self.timestamp,
            "steps": [
                {
                    "name": s.name,
                    "description": s.description,
                    "status": s.status.value,
                    "elapsed": s.elapsed,
                    "error": s.error,
                    "output_files": s.output_files,
                    "warnings": s.warnings,
                    "metadata": s.metadata,
                    # 区分"用户显式跳过"与"取消/失败导致的跳过"
                    "skipped_by_user": s.skipped_by_user,
                }
                for s in self.steps
            ],
            "output_files": self.output_files,
            "warnings": self.warnings,
        }
