"""配置原子写与损坏恢复的回归用例

对应审查项：
- C-10：配置文件非原子写 + 损坏即拒启（GUI 退出码 2）
- C-18：原子写工具函数本身的行为
"""

from __future__ import annotations

import json

from arknights_video_pipeline.core.config import ConfigManager
from arknights_video_pipeline.core.utils import (
    atomic_write_json,
    atomic_write_text,
)


class TestAtomicWrite:
    """原子写工具的基本契约"""

    def test_atomic_write_text_creates_file_and_cleans_tmp(self, tmp_path) -> None:
        target = tmp_path / "sub" / "a.txt"
        atomic_write_text(str(target), "hello")
        assert target.read_text(encoding="utf-8") == "hello"
        # 临时文件必须被清理，否则会在输出目录留下 .tmp.<pid> 残留
        assert not list(target.parent.glob("*.tmp.*"))

    def test_atomic_write_json_roundtrip_with_cjk(self, tmp_path) -> None:
        target = tmp_path / "a.json"
        atomic_write_json(str(target), {"中文键": 1})
        assert json.loads(target.read_text(encoding="utf-8")) == {"中文键": 1}

    def test_atomic_write_json_overwrite_keeps_single_file(self, tmp_path) -> None:
        target = tmp_path / "a.json"
        atomic_write_json(str(target), {"v": 1})
        atomic_write_json(str(target), {"v": 2})
        assert json.loads(target.read_text(encoding="utf-8")) == {"v": 2}
        assert not list(tmp_path.glob("*.tmp.*"))


class TestCorruptConfigRecovery:
    """配置文件损坏时应备份并按默认值继续，而不是让程序无法启动"""

    def test_corrupt_pipeline_json_backed_up_and_defaults_used(self, tmp_path) -> None:
        cfg_dir = tmp_path / "config"
        cfg_dir.mkdir()
        (cfg_dir / "pipeline.json").write_text("{ this is not json", encoding="utf-8")

        mgr = ConfigManager(str(tmp_path))
        mgr.load_pipeline_config()

        # 回落到默认值（而不是抛 ConfigError 阻断启动）
        assert mgr.pipeline["copilot_backend"] == "recognition"
        # 原始内容被保留为 .corrupt.<时间戳>，可人工恢复
        backups = list(cfg_dir.glob("pipeline.json.corrupt.*"))
        assert len(backups) == 1
        assert backups[0].read_text(encoding="utf-8") == "{ this is not json"
        assert not (cfg_dir / "pipeline.json").exists()

    def test_save_keeps_previous_version_as_bak(self, tmp_path) -> None:
        cfg_dir = tmp_path / "config"
        cfg_dir.mkdir()
        (cfg_dir / "pipeline.json").write_text('{"log_level": "DEBUG"}', encoding="utf-8")

        mgr = ConfigManager(str(tmp_path))
        mgr.load_pipeline_config()
        mgr.save_pipeline_config()

        bak = cfg_dir / "pipeline.json.bak"
        assert bak.exists()
        assert json.loads(bak.read_text(encoding="utf-8"))["log_level"] == "DEBUG"
        # 保存后主文件仍可正常解析
        assert json.loads(
            (cfg_dir / "pipeline.json").read_text(encoding="utf-8")
        )["log_level"] == "DEBUG"
