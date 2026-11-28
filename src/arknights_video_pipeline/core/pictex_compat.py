"""
pictex 兼容补丁：消除重复渲染时的字体加载与内存泄漏

背景
----
pictex 每次 ``render`` 都会新建 FontManager（重新从磁盘加载字体）与
HarfBuzzShaper（重新创建 hb 字体并缓存整份字体表数据），且
``TypefaceLoader._typefaces_loading_info`` 会永久持有所有加载过的
typeface。在 text_fit 的换行测量循环（逐字符试探渲染）中，
每次 render 固定泄漏约 8.8MB（CJK 字体表数据），数百次渲染即可
耗尽内存——表现为进程越来越慢直至卡死（甚至原生 Abort）。

本模块在导入时对 pictex 做两处最小补丁，渲染结果逐字节不变：
  1. ``TypefaceLoader.load_from_file`` 按文件路径缓存 typeface，
     同一字体文件全进程只加载一次；
  2. ``HarfBuzzShaper`` 的 hb 字体缓存提升为进程级共享（键为
     typeface 对象 + 字号；typeface 已按路径缓存，因此键稳定），
     避免每次 render 重复读取整份字体表。

补丁后测量循环不再累积内存（实测 100 次 render 内存增长
约 1770MB -> 15MB）。可变字体（Variable Font）的变体克隆仍会
随调用产生新 typeface，本项目使用的静态字体不受影响。

健壮性
------
补丁依赖 pictex 的内部符号（``pictex.text.*``）。这些符号属于实现细节，
跨大版本可能移动或改名。因此：
  - 导入失败时不抛异常，只关闭补丁并告警（渲染结果仍然正确，只是变慢）；
  - 版本主号不为 2 时告警一次，提示补丁可能失效；
  - 两个缓存都有容量上限，超出后整体清空（补丁只影响性能，清空安全）。
"""

from __future__ import annotations

import logging

__all__ = ["apply_pictex_patches"]

logger = logging.getLogger(__name__)

_patched = False
# 内部符号不可用时置 False，apply 直接跳过（不影响上层渲染）
_PATCH_AVAILABLE = True

# 缓存容量上限：超限后整体清空。补丁只影响性能、不影响渲染结果，
# 因此清空缓存是安全的（最坏情况只是重新加载一次字体表）。
_MAX_TYPEFACES = 64
_MAX_HB_FONTS = 512

_typeface_cache: dict[str, object] = {}
# value = (typeface 强引用, hb_font)：必须同时持有 typeface 引用，
# 否则对象被 GC 后 id 可能被新对象复用，导致命中陈旧缓存
_hb_font_cache: dict[tuple[int, float], tuple] = {}

try:
    from pictex.text.harfbuzz_shaper import HarfBuzzShaper
    from pictex.text.typeface_loader import TypefaceLoader

    _original_load_from_file = TypefaceLoader.load_from_file
    _original_get_or_create_hb_font = HarfBuzzShaper._get_or_create_hb_font
except (ImportError, AttributeError) as _patch_exc:  # pragma: no cover - 依赖版本异常路径
    _PATCH_AVAILABLE = False
    _original_load_from_file = None  # type: ignore[assignment]
    _original_get_or_create_hb_font = None  # type: ignore[assignment]
    logger.warning(
        "pictex 内部符号不可用，字体缓存补丁已跳过（渲染结果不受影响，"
        f"但重复渲染会更慢且更占内存）: {_patch_exc}"
    )


def _cached_load_from_file(filepath: str):
    if filepath not in _typeface_cache:
        if len(_typeface_cache) >= _MAX_TYPEFACES:
            _typeface_cache.clear()
            logger.debug("pictex typeface 缓存达到上限，已清空")
        _typeface_cache[filepath] = _original_load_from_file(filepath)
    return _typeface_cache[filepath]


def _shared_get_or_create_hb_font(self, font):
    typeface = font.getTypeface()
    key = (id(typeface), font.getSize())
    entry = _hb_font_cache.get(key)
    if entry is None:
        if len(_hb_font_cache) >= _MAX_HB_FONTS:
            _hb_font_cache.clear()
            logger.debug("pictex hb_font 缓存达到上限，已清空")
        entry = (typeface, _original_get_or_create_hb_font(self, font))
        _hb_font_cache[key] = entry
    return entry[1]


def _warn_on_unexpected_version() -> None:
    """版本主号不为 2 时告警一次（补丁依赖 2.x 内部实现）"""
    try:
        from importlib.metadata import PackageNotFoundError, version

        try:
            installed = version("pictex")
        except PackageNotFoundError:
            return
    except ImportError:  # pragma: no cover - Python 3.8- 兼容兜底
        return
    major = installed.split(".", 1)[0]
    if major != "2":
        logger.warning(
            f"pictex {installed} 不是 2.x，字体缓存补丁可能失效；"
            '建议 pip install "pictex>=2.0,<3"'
        )


def apply_pictex_patches() -> None:
    """应用字体缓存补丁（幂等，重复调用无副作用）"""
    global _patched
    if _patched or not _PATCH_AVAILABLE:
        return
    TypefaceLoader.load_from_file = staticmethod(_cached_load_from_file)
    HarfBuzzShaper._get_or_create_hb_font = _shared_get_or_create_hb_font
    _warn_on_unexpected_version()
    _patched = True


apply_pictex_patches()
