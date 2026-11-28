"""
core.exceptions - 统一异常层次结构

为流水线各环节定义明确的异常类型，便于精确捕获和处理。
"""


class PipelineError(Exception):
    """流水线基础异常"""

    def __init__(self, message: str, step_name: str = "") -> None:
        self.step_name = step_name
        super().__init__(message)


class PipelineStepError(PipelineError):
    """单个步骤执行失败

    ``cause`` 保留被包装的原始异常：步骤层为统一错误处理会把各种异常
    收敛成 PipelineStepError（便于 CLI 单点捕获），但排障时需要原始类型
    才能区分"超时/配置错/数据错"。``to_dict`` 供报告序列化使用。
    """

    def __init__(
        self,
        message: str,
        step_name: str = "",
        step_index: int = -1,
        cause: Exception | None = None,
    ) -> None:
        self.step_index = step_index
        self.cause = cause
        self.message = message
        super().__init__(message, step_name)

    def __str__(self) -> str:
        if self.cause is None:
            return self.message
        cause_text = str(self.cause)
        # 包装时 message 通常就是 str(cause)，此时不重复拼接
        if cause_text and cause_text != self.message:
            return f"{self.message} (cause: {type(self.cause).__name__}: {cause_text})"
        return f"{self.message} (cause: {type(self.cause).__name__})"

    def to_dict(self) -> dict:
        """序列化为报告友好的字典（含原始异常类型，便于事后排障）"""
        return {
            "error": self.message,
            "step": self.step_name,
            "step_index": self.step_index,
            "cause_type": type(self.cause).__name__ if self.cause else None,
            "cause": str(self.cause) if self.cause else None,
        }


class VideoValidationError(PipelineError):
    """视频文件验证失败（不存在、为空、格式不支持等）"""
    pass


class ImageValidationError(PipelineError):
    """图片文件验证失败（不存在、为空、格式不支持等）"""
    pass


class MAARecognitionError(PipelineError):
    """MAA识别引擎调用失败"""
    pass


class CopilotBackendError(PipelineError):
    """视频转 copilot 后端（recognition / maa）调用失败

    retryable=False 表示配置/环境类错误（如 MAA 路径缺失、资源不存在），
    重试无意义，流水线应直接失败；默认 True（识别执行类失败可重试）。
    """

    def __init__(
        self,
        message: str,
        step_name: str = "",
        retryable: bool = True,
    ) -> None:
        self.retryable = retryable
        super().__init__(message, step_name)


class ConfigError(PipelineError):
    """配置文件加载或校验失败"""
    pass
