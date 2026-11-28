"""
core.recognition_backend - Recognition 后端（默认）

用随仓库分发的 arknights_video_recognition 代码完成视频转 copilot JSON。
代码位于 src/arknights_video_recognition/（vendor，原为 git 子模块）。

资源目录优先级（必须在 import arknights_video_recognition.* 之前确定）：
  1. 配置 recognition.resource_dir（recognize() 内应用）
  2. 环境变量 AVR_RESOURCE_DIR
  3. 默认 <项目根>/resource/（识别资源并入顶层 resource/）
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
from pathlib import Path

from arknights_video_pipeline.core.exceptions import CopilotBackendError
# 项目根统一定义在 utils（pyproject.toml 向上查找 + 固定层级回退），
# 避免两套项目根推导并存漂移
from arknights_video_pipeline.core.utils import PROJECT_ROOT as _PROJECT_ROOT_STR

# === 关键：在 import arknights_video_recognition 之前设置资源目录 ===
# 识别资源（avatar/config/data/ocr/onnx/template/tile）并入父项目顶层 resource/。
# 此处仅设置默认值；配置层的 resource_dir 覆盖在 recognize() 内、首次导入前应用。
_PROJECT_ROOT = Path(_PROJECT_ROOT_STR)
_DEFAULT_RESOURCE_DIR = _PROJECT_ROOT / "resource"
_SRC_DIR = _PROJECT_ROOT / "src"

logger = logging.getLogger(__name__)

if "AVR_RESOURCE_DIR" not in os.environ:
    os.environ["AVR_RESOURCE_DIR"] = str(_DEFAULT_RESOURCE_DIR)

# 确保 vendor 的识别代码可导入（editable 安装则无需）
# 代码包位于 src/arknights_video_recognition（与父项目包平级共存于 src/）
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))


def _resolve_resource_dir(resource_dir: str | None) -> str | None:
    """解析识别资源目录：相对路径基于项目根目录解析（与 track 资源目录一致）"""
    if not resource_dir:
        return None
    path = Path(resource_dir)
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    return str(path.resolve())


def _import_recognition_pipeline(resource_dir: str | None = None):
    """按需导入 Recognition 主流水线（首次导入前应用配置级资源目录覆盖）

    延迟导入使本模块在识别代码缺失或 onnxruntime 未安装时仍可被导入
    （工厂/测试环境不强制依赖 Recognition）。
    """
    resolved = _resolve_resource_dir(resource_dir)
    if resolved:
        os.environ["AVR_RESOURCE_DIR"] = resolved

    from arknights_video_recognition.config.settings import ResourceMissingError
    from arknights_video_recognition.pipeline import (
        StageNotRecognizedError,
        VideoRecognitionPipeline,
    )

    return VideoRecognitionPipeline, StageNotRecognizedError, ResourceMissingError


def _normalize_copilot(job: dict) -> dict:
    """薄归一化层：补齐字段默认值，兼容下游 formation/actions 文本提取。

    与 MAA 后端输出保持一致的约定字段（见 docs/merge_plan.md §5.2）：
    - opers 补默认 skill=1 / skill_usage=0
    - 保证 minimum_required / groups / actions / opers 字段存在
    - 不强行添加 kills/costs（保持 Recognition 语义）
    """
    # opers: 补默认 skill / skill_usage（与 build_copilot_json 行为对齐）
    for oper in job.get("opers", []):
        oper.setdefault("skill", 1)
        oper.setdefault("skill_usage", 0)
    # 保证关键字段存在
    job.setdefault("minimum_required", "v4.0.0")
    job.setdefault("groups", [])
    job.setdefault("actions", [])
    job.setdefault("opers", [])
    return job


class _WorkerState:
    """单次识别任务的结果槽（闭包持有，避免跨任务共享可变状态）

    旧实现把结果写入 backend 实例属性：同一实例在视频 A 超时后改调
    视频 B 时，新任务与仍在运行的旧任务线程会并发写同一结果槽，
    旧视频结果可能覆盖新视频结果。改为每次启动识别时创建独立的
    state 对象并由闭包捕获，线程只写自己的 state，天然隔离。
    """

    __slots__ = ("job", "error")

    def __init__(self) -> None:
        self.job: dict = {}
        self.error: BaseException | None = None


class RecognitionBackend:
    """视频转 copilot JSON 的 Recognition 后端。"""

    name = "recognition"

    def __init__(self, config: dict):
        self._config = config or {}
        # 超时后仍在后台运行的识别线程及结果槽（见 recognize 的"续等"机制）。
        # 键为视频绝对路径：同视频复用（续等），不同视频各自登记，避免
        # 旧实现的单槽在批量场景下被覆盖后线程静默累积（每线程一套 ONNX 会话）。
        self._workers: dict[str, tuple[threading.Thread, _WorkerState]] = {}
        self._workers_lock = threading.Lock()
        # 最近一次任务的镜像（诊断与既有测试读取这两个私有属性）
        self._worker: threading.Thread | None = None
        self._worker_video: str | None = None
        self._worker_state: _WorkerState | None = None

    def close(self) -> None:
        """尽力收拢仍在后台运行的识别线程（不强制终止）

        识别线程是 daemon，进程退出不会阻塞；这里只做一次短等待并汇总
        告警，让"超时后仍有识别在跑"这件事在日志里可见。
        """
        with self._workers_lock:
            alive = [
                (key, worker)
                for key, (worker, _state) in self._workers.items()
                if worker.is_alive()
            ]
        for key, worker in alive:
            worker.join(0.1)
            if worker.is_alive():
                logger.warning(
                    f"识别线程仍在后台运行（{os.path.basename(key)}），"
                    "其产物可能稍后写入 cache/ 目录"
                )
        with self._workers_lock:
            self._workers.clear()
        self._worker = None
        self._worker_video = None
        self._worker_state = None

    def __del__(self) -> None:  # pragma: no cover - 解释器退出路径
        try:
            self.close()
        except Exception:
            pass

    def recognize(
        self,
        video_path: str,
        output_dir: str,
        config: dict,
        timeout: float | None = None,
    ) -> str:
        cfg = {**self._config, **(config or {})}
        ocr_source = cfg.get("ocr_source", "maamodel")
        resolution_str = cfg.get("resolution", "1280x720")
        stage_override = cfg.get("stage_override") or None
        with_video_time = bool(cfg.get("with_video_time", False))
        resource_dir = cfg.get("resource_dir") or None

        # 解析分辨率 "WxH" -> (W, H)
        try:
            w, h = (int(x) for x in str(resolution_str).lower().split("x"))
            resolution = (w, h)
        except (ValueError, AttributeError):
            resolution = (1280, 720)

        # 首次导入前应用配置级资源目录覆盖（优先级最高）。导入幂等
        # （模块缓存），续等路径也需异常类用于结果分类。
        VideoRecognitionPipeline, StageNotRecognizedError, ResourceMissingError = (
            _import_recognition_pipeline(resource_dir)
        )

        # 超时重试的"续等"机制：上一次 recognize() 超时后，后台识别线程
        # 仍在运行。此时重试不应重新启动识别——否则两个线程并行争抢 CPU
        # （各自更慢、更易连锁超时）、重复劳动、并发写同一输出文件——而是
        # 继续等待同一线程的进度并复用其结果（修复：超时重试 = 续等）。
        #
        # 线程按视频路径登记：同视频续等，不同视频各自独立。旧实现用单槽，
        # 处理下一个视频时会把仍在跑的旧线程从槽里挤掉，导致线程静默累积
        # （每个线程一整套 ONNX 会话，数百 MB + 全部 CPU 线程）。
        video_key = os.path.abspath(video_path)
        resumable_worker: threading.Thread | None = None
        resumable_state: _WorkerState | None = None
        stale_alive: list[str] = []
        with self._workers_lock:
            entry = self._workers.get(video_key)
            if entry is not None and entry[0].is_alive():
                resumable_worker, resumable_state = entry
            else:
                # 清理已结束的登记，并记录仍在跑的其它视频（仅告警，不 kill：
                # 它们可能已经跑到一半，成果仍可通过 cache/ 复用）
                for key in list(self._workers):
                    if not self._workers[key][0].is_alive():
                        self._workers.pop(key, None)
                stale_alive = [
                    key for key, (worker, _state) in self._workers.items()
                    if worker.is_alive()
                ]

        if resumable_worker is not None:
            worker = resumable_worker
            state = resumable_state  # type: ignore[assignment]
            worker.join(timeout)
            if worker.is_alive():
                raise TimeoutError(
                    f"Recognition 识别超时（>{timeout}s），后台识别仍在继续，"
                    "下次重试将续等该识别的进度而非重新开始"
                )
        else:
            for old_key in stale_alive:
                logger.warning(
                    "上一个识别任务仍在后台运行（%s），本次将并行执行，"
                    "CPU/内存占用可能升高",
                    os.path.basename(old_key),
                )

            # VideoRecognitionPipeline 构造时自动调用 check_resource() 校验资源
            pipe = VideoRecognitionPipeline(
                ocr_source=ocr_source,
                resolution=resolution,
            )

            # run() 返回 dict，需落盘为 JSON 文件以匹配流水线"文件路径"接口。
            # 识别在 daemon 线程中执行，超时为"中断式"：到点立即失败返回，
            # 而非等识别跑完再事后判定（旧实现会白等约 20 分钟再丢弃慢而
            # 成功的结果，并触发无意义重试）。超时后线程仍在后台继续跑完，
            # 其产物（cache/MaaAI_*.json）可通过 --copilot-json 复用。
            state = _WorkerState()

            def _run() -> None:
                try:
                    state.job = pipe.run(
                        video_path=video_path,
                        stage_override=stage_override,
                        output_path=None,  # 由本适配层统一控制输出路径
                        with_video_time=with_video_time,
                    )
                # 线程内异常全部捕获后重抛：超时/重试语义由外层流水线处理
                except Exception as exc:  # noqa: BLE001 - 线程异常传播必须全量捕获
                    state.error = exc

            worker = threading.Thread(
                target=_run,
                daemon=True,
                name=f"recognition-{Path(video_path).stem}",
            )
            with self._workers_lock:
                self._workers[video_key] = (worker, state)
            # 兼容镜像：诊断与既有测试读取这两个私有属性
            self._worker = worker
            self._worker_video = video_key
            self._worker_state = state
            worker.start()
            worker.join(timeout)

            if worker.is_alive():
                raise TimeoutError(
                    f"Recognition 识别超时（>{timeout}s），已中止等待；"
                    "后台识别仍在继续，完成后可复用 cache/ 下产物"
                )

        # 线程已结束：取出结果并清理登记，防止下一次调用误入"续等"分支
        job_dict = state.job
        error = state.error
        with self._workers_lock:
            self._workers.pop(video_key, None)
        self._worker = None
        self._worker_video = None
        self._worker_state = None

        if error is not None:
            if isinstance(error, StageNotRecognizedError):
                raise error
            if isinstance(error, ResourceMissingError):
                # 资源缺失是环境类错误，重试必然同样失败：与 MAA 后端的
                # retryable=False 约定对齐（旧实现包装为 RuntimeError 会被
                # 流水线重试，白白浪费数轮识别时间）
                raise CopilotBackendError(
                    f"Recognition 资源缺失: {error}\n"
                    "请检查顶层 resource/ 目录（识别资源已随仓库分发，不应缺失）",
                    retryable=False,
                ) from error
            raise error

        # 归一化：补齐 opers 默认值，确保与 MAA 后端输出一致（见 docs/merge_plan.md §5）
        if not isinstance(job_dict, dict):
            # 管线异常返回 None/其他类型时给出明确错误，避免在
            # _normalize_copilot 内部抛裸 AttributeError 误导排障
            raise RuntimeError(
                f"Recognition 返回了非法结果: {job_dict!r}"
            )
        job_dict = _normalize_copilot(job_dict)

        # 落盘
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        video_stem = Path(video_path).stem
        out_path = out_dir / f"recognition_copilot_{video_stem}.json"
        out_path.write_text(
            json.dumps(job_dict, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return str(out_path.resolve())
