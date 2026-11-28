"""统一图像读取工具

`cv2.imread` 在 Windows 上把路径交给 C 运行时的窄字符接口，路径含非 ASCII
字符（中文用户名、中文安装目录）时直接返回 None，且不抛异常。项目里多处
模板/头像加载因此静默失败、识别结果退化而没有任何线索。

本模块用 ``np.fromfile`` + ``cv2.imdecode`` 绕过路径编码问题。
"""

from __future__ import annotations

import logging

import cv2
import numpy as np

logger = logging.getLogger(__name__)


def imread_unicode(path: str, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    """读取图像文件，支持非 ASCII 路径

    Args:
        path: 图像文件路径（允许含中文/日文等非 ASCII 字符）
        flags: 与 ``cv2.imread`` 相同的读取标志，默认 ``IMREAD_COLOR``

    Returns:
        图像数组；文件不存在、为空或无法解码时返回 None（与 cv2.imread 一致）
    """
    try:
        buf = np.fromfile(str(path), dtype=np.uint8)
    except (OSError, ValueError) as exc:
        logger.debug("读取图像文件失败: %s - %s", path, exc)
        return None
    if buf.size == 0:
        logger.debug("图像文件为空: %s", path)
        return None
    try:
        return cv2.imdecode(buf, flags)
    except cv2.error as exc:
        logger.debug("图像解码失败: %s - %s", path, exc)
        return None
