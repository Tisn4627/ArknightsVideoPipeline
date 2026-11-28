"""识别资源目录探测的回归用例

对应重构项：settings.py 不再依赖 ``parents[3]`` 固定层级，改为
env → 向上探测哨兵文件 → 向上探测目录 → cwd 的逐级策略。
"""

from __future__ import annotations

from pathlib import Path

from arknights_video_recognition.config import settings as settings_mod


class TestDetectResourceDir:
    def test_env_override_wins(self, tmp_path: Path, monkeypatch) -> None:
        custom = tmp_path / "my_resource"
        custom.mkdir()
        monkeypatch.setenv("AVR_RESOURCE_DIR", str(custom))

        assert settings_mod._detect_resource_dir() == custom.resolve()

    def test_env_override_is_stripped(self, tmp_path: Path, monkeypatch) -> None:
        custom = tmp_path / "res"
        custom.mkdir()
        monkeypatch.setenv("AVR_RESOURCE_DIR", f"  {custom}  ")

        assert settings_mod._detect_resource_dir() == custom.resolve()

    def test_default_points_to_existing_resource_with_sentinel(self, monkeypatch) -> None:
        """移除 env 后应仍能定位到仓库内的 resource/（含 config/roi.json）"""
        monkeypatch.delenv("AVR_RESOURCE_DIR", raising=False)

        detected = settings_mod._detect_resource_dir()

        assert detected.name == "resource"
        assert (detected / "config" / "roi.json").is_file()

    def test_empty_env_falls_back(self, monkeypatch) -> None:
        monkeypatch.setenv("AVR_RESOURCE_DIR", "   ")
        detected = settings_mod._detect_resource_dir()
        # 空字符串不应被当成路径，仍走自动探测
        assert detected.name == "resource"
