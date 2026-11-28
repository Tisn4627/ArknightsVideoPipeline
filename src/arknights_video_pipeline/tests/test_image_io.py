"""非 ASCII 路径图像读取的回归用例

对应审查项 R-13：cv2.imread 在 Windows 上无法读取含中文的路径，
会导致模板/头像静默加载失败。
"""

from __future__ import annotations

import cv2
import numpy as np

from arknights_video_recognition.vision.image_io import imread_unicode


def _write_png(path) -> np.ndarray:
    img = np.zeros((4, 5, 3), dtype=np.uint8)
    img[:, :] = (10, 20, 30)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    path.write_bytes(buf.tobytes())
    return img


def test_reads_non_ascii_path(tmp_path) -> None:
    """路径含中文时仍能读到图像，且内容与写入一致"""
    target_dir = tmp_path / "中文目录"
    target_dir.mkdir()
    target = target_dir / "头像.png"
    expected = _write_png(target)

    got = imread_unicode(str(target))

    assert got is not None
    assert got.shape == expected.shape
    assert int(got[0, 0, 0]) == int(expected[0, 0, 0])


def test_missing_file_returns_none(tmp_path) -> None:
    """文件不存在时返回 None（与 cv2.imread 一致），不抛异常"""
    assert imread_unicode(str(tmp_path / "不存在.png")) is None


def test_empty_file_returns_none(tmp_path) -> None:
    """空文件返回 None，避免 np.fromfile 得到 0 长度后 imdecode 报错"""
    target = tmp_path / "empty.png"
    target.write_bytes(b"")
    assert imread_unicode(str(target)) is None
