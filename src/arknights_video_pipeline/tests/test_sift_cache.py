"""助战头像库 SIFT 描述子缓存的回归用例

对应重构项：SIFT 库懒加载 + 描述子落盘缓存（带版本/参数指纹）。

这些用例只验证"序列化往返"与"指纹失效"两件事——真正的匹配正确性
需要真实视频才能验证，不在单测范围内。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from arknights_video_recognition.formation import support as support_mod


class TestKeyPointSerialization:
    def test_roundtrip_preserves_fields(self) -> None:
        kps = [
            cv2.KeyPoint(x=12.5, y=34.25, size=7.0, angle=90.0,
                         response=0.5, octave=1, class_id=0),
            cv2.KeyPoint(x=0.0, y=0.0, size=1.0, angle=-1.0,
                         response=0.0, octave=0, class_id=0),
        ]
        arr = support_mod._kp_to_array(kps)
        assert arr.shape == (2, 7)

        back = support_mod._array_to_kp(arr)
        assert len(back) == 2
        for src, dst in zip(kps, back):
            assert dst.pt == src.pt
            assert dst.size == src.size
            assert dst.angle == src.angle
            assert dst.octave == src.octave


class TestFingerprint:
    def test_changes_when_file_size_changes(self, tmp_path: Path) -> None:
        (tmp_path / "char_1.png").write_bytes(b"1234")
        fp_before = support_mod._sift_fingerprint(["char_1.png"], tmp_path)

        (tmp_path / "char_1.png").write_bytes(b"12345")
        fp_after = support_mod._sift_fingerprint(["char_1.png"], tmp_path)

        assert fp_before != fp_after

    def test_stable_for_same_input(self, tmp_path: Path) -> None:
        (tmp_path / "char_1.png").write_bytes(b"1234")
        assert support_mod._sift_fingerprint(["char_1.png"], tmp_path) == \
            support_mod._sift_fingerprint(["char_1.png"], tmp_path)


class TestDiskCache:
    def test_save_then_load_roundtrip(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(support_mod, "_SIFT_CACHE_DIR", tmp_path / "sift")

        kps = [cv2.KeyPoint(x=1.0, y=2.0, size=3.0)]
        des = np.arange(128, dtype=np.float32).reshape(1, 128)
        built = [("char_1.png", kps, des)]

        support_mod._save_sift_cache("fpread", built)
        loaded = support_mod._load_sift_cache("fpread")

        assert loaded is not None
        name, loaded_kps, loaded_des = loaded[0]
        assert name == "char_1.png"
        assert loaded_kps[0].pt == (1.0, 2.0)
        assert loaded_des.shape == (1, 128)
        assert float(loaded_des[0, 5]) == 5.0

    def test_corrupt_cache_returns_none_and_removes_file(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr(support_mod, "_SIFT_CACHE_DIR", tmp_path / "sift")
        (tmp_path / "sift").mkdir(parents=True)
        bad = tmp_path / "sift" / "lib_bad.npz"
        bad.write_bytes(b"not a npz")

        assert support_mod._load_sift_cache("bad") is None
        # 坏文件必须被清掉，否则每次启动都会重复读取失败
        assert not bad.exists()

    def test_missing_cache_returns_none(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(support_mod, "_SIFT_CACHE_DIR", tmp_path / "sift")
        assert support_mod._load_sift_cache("nope") is None
