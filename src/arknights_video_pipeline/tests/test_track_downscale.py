"""track 步骤降分辨率判定的回归用例

对应审查项：
- V-1：battlestart 模式不需要模板尺度，不应触发全片转码
- V-2：视频高度等于目标高度时再转码是 720→720 的无效重编码
"""

from __future__ import annotations

from unittest import mock

from arknights_video_pipeline.core import track_startbutton as ts


class _FakeCapture:
    """最小 VideoCapture 替身：只需回答宽高查询"""

    def __init__(self, width: int, height: int) -> None:
        self._width = width
        self._height = height
        self.released = False

    def isOpened(self) -> bool:
        return True

    def get(self, prop: int) -> float:
        if prop == ts.cv2.CAP_PROP_FRAME_WIDTH:
            return float(self._width)
        if prop == ts.cv2.CAP_PROP_FRAME_HEIGHT:
            return float(self._height)
        return 0.0

    def release(self) -> None:
        self.released = True


class TestDownscaleDecision:
    def test_equal_height_skips_transcode(self) -> None:
        """高度等于目标值（720 → 720）时不应转码"""
        with mock.patch.object(
            ts.cv2, "VideoCapture", return_value=_FakeCapture(1280, 720)
        ):
            path, ratio, was_downscaled = ts.downscale_video("v.mp4", 720)

        assert path == "v.mp4"
        assert ratio == 1.0
        assert was_downscaled is False

    def test_zero_metadata_skips_transcode(self) -> None:
        """元数据缺失（0×0）时跳过，避免除零与异常尺寸"""
        with mock.patch.object(
            ts.cv2, "VideoCapture", return_value=_FakeCapture(0, 0)
        ):
            path, ratio, was_downscaled = ts.downscale_video("v.mp4", 720)

        assert (path, ratio, was_downscaled) == ("v.mp4", 1.0, False)


class TestBattleStartSkipsTranscode:
    def test_battlestart_mode_does_not_call_downscale(self) -> None:
        """battlestart 模式全程不应触碰 downscale_video"""
        calls: list[tuple] = []

        def _fake_downscale(*args):
            calls.append(args)
            return "downscaled.mp4", 0.5, True

        with mock.patch.object(
            ts, "_resolve_track_mode", return_value=ts.TRACK_MODE_BATTLESTART
        ), mock.patch.object(ts, "downscale_video", side_effect=_fake_downscale), \
                mock.patch.object(ts, "_track_element_inner", return_value={"ok": True}):
            result = ts.track_element({"video_source": "v.mp4"})

        assert result == {"ok": True}
        assert calls == []
