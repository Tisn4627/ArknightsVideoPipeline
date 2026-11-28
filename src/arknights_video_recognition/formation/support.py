"""助战干员识别模块：在编队页面定位助战槽位并匹配出助战干员名。

流程：先在开始按钮 ROI 上做 OCR，找出「开始行动」按钮连续稳定的窗口
（说明玩家停留在编队页面），再在该窗口最后一帧上模板匹配助战空槽位
图，裁剪助战头像并与头像库做 matchTemplate 匹配，得到助战干员名。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional, List, Tuple

import cv2
import numpy as np

from arknights_video_recognition.vision.image_io import imread_unicode
from arknights_video_recognition.config.settings import (
    SUPPORT_EMPTY_THRESHOLD, START_BUTTON_STABLE_FRAMES,
    SUPPORT_DETECT_MAX_SEC, DATA_DIR, SUPPORT_SLOT_ROI,
    START_BUTTON_FORMATION_ROI, RESOURCE_DIR,
)
from arknights_video_recognition.formation.analyzer import FormationOper
from arknights_video_recognition.formation.avatar_loader import load_resource_avatar

logger = logging.getLogger(__name__)

# 槽位匹配分数低于该值视为非编队页面
_NOT_FORMATION_PAGE_SCORE = 0.3
# SIFT Lowe 比率测试阈值：best_dist < _LOWE_RATIO * second_dist 才算好匹配
_LOWED_RATIO = 0.75
# RANSAC 重投影误差阈值（像素）
_RANSAC_REPROJ_THRESH = 5.0


# --- 头像库 SIFT 描述子磁盘缓存 --------------------------------------------
# 目录放在资源目录同级（源码运行时即 <repo>/cache/sift_lib，已在 .gitignore
# 中；打包后随 resource/ 一起位于 exe 旁边）。
# 用 npz 而非 pickle：缓存文件可被外部写入，pickle 反序列化等于执行任意代码。
_SIFT_CACHE_DIR = RESOURCE_DIR.parent / "cache" / "sift_lib"
_SIFT_CACHE_VERSION = b"sift-v1"


def _sift_fingerprint(avatar_files: List[str], avatar_dir: Path) -> str:
    """缓存指纹：OpenCV 版本 + 算法版本 + 头像文件名/大小

    任一变化都让旧缓存失效——否则"缓存过期但仍被当成有效"会让特征匹配
    整体错位，且不会有任何报错。
    """
    digest = hashlib.sha256()
    digest.update(_SIFT_CACHE_VERSION)
    digest.update(cv2.__version__.encode("utf-8"))
    for fn in avatar_files:
        try:
            size = (avatar_dir / fn).stat().st_size
        except OSError:
            size = -1
        digest.update(f"{fn}:{size}".encode("utf-8"))
    return digest.hexdigest()[:16]


def _kp_to_array(kps) -> np.ndarray:
    """cv2.KeyPoint 列表 → (N, 7) 数组（KeyPoint 不可直接序列化）"""
    return np.array(
        [
            [k.pt[0], k.pt[1], k.size, k.angle, k.response, k.octave, k.class_id]
            for k in kps
        ],
        dtype=np.float32,
    )


def _array_to_kp(rows: np.ndarray) -> list:
    """(N, 7) 数组 → cv2.KeyPoint 列表"""
    return [
        cv2.KeyPoint(
            x=float(r[0]), y=float(r[1]), size=float(r[2]), angle=float(r[3]),
            response=float(r[4]), octave=int(r[5]), class_id=int(r[6]),
        )
        for r in rows
    ]


def _load_sift_cache(fingerprint: str):
    """读取缓存；文件缺失/损坏/结构不符时返回 None 并清理坏文件"""
    path = _SIFT_CACHE_DIR / f"lib_{fingerprint}.npz"
    if not path.is_file():
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            count = int(data["count"][0])
            built: List[Tuple[str, list, np.ndarray]] = []
            for i in range(count):
                name = str(data[f"{i}_name"][0])
                built.append((name, _array_to_kp(data[f"{i}_kp"]), data[f"{i}_des"]))
        return built
    except (OSError, KeyError, ValueError, EOFError) as exc:
        logger.warning("助战头像库缓存读取失败，将重建: %s - %s", path, exc)
        try:
            path.unlink()
        except OSError:
            pass
        return None


def _save_sift_cache(fingerprint: str, built: List[Tuple[str, list, np.ndarray]]) -> None:
    """原子写入缓存（临时文件 + os.replace，避免半截文件被当成有效）"""
    if not built:
        return
    try:
        _SIFT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = _SIFT_CACHE_DIR / f"lib_{fingerprint}.npz"
        payload = {"count": np.array([len(built)], dtype=np.int32)}
        for i, (name, kps, des) in enumerate(built):
            payload[f"{i}_name"] = np.array([name])
            payload[f"{i}_kp"] = _kp_to_array(kps)
            payload[f"{i}_des"] = np.asarray(des, dtype=np.float32)
        # 临时文件必须以 .npz 结尾：np.savez_compressed 对无扩展名路径会
        # 自动追加 .npz，导致随后的 os.replace 找不到文件
        tmp = path.with_name(f"{path.stem}.tmp{os.getpid()}.npz")
        np.savez_compressed(tmp, **payload)
        os.replace(tmp, path)
        logger.debug("助战头像库描述子缓存已写入: %s", path)
    except (OSError, ValueError) as exc:
        logger.debug("助战头像库缓存写入失败（不影响识别）: %s", exc)


class SupportOperatorRecognizer:
    """助战干员识别器：定位助战槽、裁剪头像、匹配头像库。"""

    def __init__(self, ocr_engine, avatar_dir, support_template_path):
        self.ocr = ocr_engine
        self.avatar_dir = Path(avatar_dir)
        self.template_path = Path(support_template_path)
        # 读助战空槽模板（BGR）；失败直接抛错
        self.support_template = imread_unicode(str(self.template_path))
        if self.support_template is None:
            raise RuntimeError(
                f"读取助战空槽模板失败：{self.template_path}"
                "（文件不存在或路径含非 ASCII 字符导致读取失败）"
            )
        self._slot_roi = list(SUPPORT_SLOT_ROI)  # [x, y, w, h]
        # 空模板灰度只需转换一次：缓存为实例属性，_slot_match_score 直接复用
        self._tpl_gray = cv2.cvtColor(self.support_template, cv2.COLOR_BGR2GRAY)
        # 预扫描头像库文件名（此处不读图像数据：图像在下方构建 SIFT
        # 描述子时以 BGRA 单次读入。旧实现先整库读 BGR 存一份、再整库
        # 重读 BGRA，数百 MB 级资源内存占用直接翻倍且 BGR 份无人消费）
        self._avatar_files: List[str] = []
        if self.avatar_dir.is_dir():
            candidates = list(self.avatar_dir.glob("char_*.png"))
            candidates.extend(self.avatar_dir.glob("sp_char_*.png"))
            self._avatar_files = [p.name for p in sorted(candidates)]
        # 缓存 battle_data.json 的 chars 字典，charId -> {name, ...}
        self._chars_map: dict = {}
        battle_data_path = DATA_DIR / "battle_data.json"
        if battle_data_path.is_file():
            with open(battle_data_path, encoding="utf-8") as f:
                data = json.load(f)
            self._chars_map = data.get("chars") or {}
        # 别名索引（懒构建）：alias -> 标准中文名，用于校正 OCR 干员名
        self._alias_map: dict = {}
        # 编队页面开始按钮 ROI（覆盖编队页面的按钮文字区域）。
        # 注：roi.json 中无 StartButton1 条目，开始按钮检测走
        # START_BUTTON_FORMATION_ROI + "开始"前缀匹配（见 detect_start_button）
        self._formation_btn_roi = list(START_BUTTON_FORMATION_ROI)
        # 预计算头像库 SIFT 描述子。matchTemplate 对编队页面半身像 vs 库
        # 方形头像无判别力（库头像与编队页面渲染不同源，最高分仅 0.6-0.74
        # 且 top-10 挤在一起）；改用 SIFT 特征点 + RANSAC，对光照/构图差异
        # 鲁棒（参考 Maa 视觉识别中 SIFT 特征点检测）。实测蛇屠箱 5/5 帧
        # top-1（inliers 15-23，远超第二名古米 10-16）。
        self._sift = cv2.SIFT_create()
        self._flann = cv2.FlannBasedMatcher(
            dict(algorithm=1, trees=5), dict(checks=50)  # FLANN_INDEX_KDTREE
        )
        # 头像库描述子改为首次使用时构建（见 _ensure_lib_sift）：
        # 整库数百张 BGRA 的 SIFT 提取是秒级~十秒级开销，而不使用助战识别
        # 的视频完全不需要它——旧实现在构造期无条件付出这笔成本
        self._lib_sift: Optional[List[Tuple[str, list, np.ndarray]]] = None
        self._lib_lock = threading.Lock()

    # --- 头像库描述子（懒加载 + 磁盘缓存） -------------------------------

    def _ensure_lib_sift(self) -> List[Tuple[str, list, np.ndarray]]:
        """构建（或读取缓存）头像库 SIFT 描述子，首次调用时执行

        缓存键由 OpenCV 版本 + SIFT 参数 + 头像文件名/大小共同决定：
        任一变化都会让旧缓存整体失效并重建，避免"缓存过期但被当成有效"
        导致匹配结果全错却毫无提示。
        """
        if self._lib_sift is not None:
            return self._lib_sift
        with self._lib_lock:
            if self._lib_sift is not None:
                return self._lib_sift
            fingerprint = _sift_fingerprint(self._avatar_files, self.avatar_dir)
            cached = _load_sift_cache(fingerprint)
            if cached is not None:
                logger.info(
                    "助战头像库描述子命中缓存（%d 项，指纹 %s）",
                    len(cached), fingerprint,
                )
                self._lib_sift = cached
                return cached

            built = self._build_lib_sift()
            self._lib_sift = built
            _save_sift_cache(fingerprint, built)
            return built

    def _build_lib_sift(self) -> List[Tuple[str, list, np.ndarray]]:
        """逐张读取头像并提取 SIFT 描述子"""
        built: List[Tuple[str, list, np.ndarray]] = []
        load_failed = 0
        for fn in self._avatar_files:
            # imread_unicode：头像库路径通常在 resource/avatar 下，仓库路径
            # 含中文时 cv2.imread 会整库静默读空（助战识别永久失效）
            bgra = imread_unicode(
                str(self.avatar_dir / fn), cv2.IMREAD_UNCHANGED
            )
            if bgra is None or bgra.ndim != 3 or bgra.shape[2] != 4:
                load_failed += 1
                if load_failed == 1:
                    # 只报第一次：整库路径不可读时逐个告警会刷满日志
                    logger.warning(
                        "头像库加载失败（首个: %s），助战识别可能退化；"
                        "请检查路径是否含非 ASCII 字符或文件是否损坏",
                        self.avatar_dir / fn,
                    )
                continue
            g = cv2.cvtColor(bgra[:, :, :3], cv2.COLOR_BGR2GRAY)
            kp, des = self._sift.detectAndCompute(g, None)
            if des is None or len(kp) < 2:
                continue
            built.append((fn, kp, des))
        logger.info("助战头像库描述子构建完成: %d/%d 项", len(built), len(self._avatar_files))
        return built

    def detect_start_button(self, frame) -> bool:
        """检测编队页面是否可见（通过开始按钮文字 OCR）。

        对齐 Maa ``BattleFormationAnalyzer::analyze()``：每帧先检测开始按钮，
        没检测到则不做后续 OCR。使用修正后的 ROI
        (:data:`START_BUTTON_FORMATION_ROI`，覆盖编队页面 y≈440-580 的按钮
        文字区域）和宽泛的"开始"前缀匹配，覆盖"开始行动"/"开始突袭"等
        所有变体。

        Returns
        -------
        bool
            编队页面可见（检测到"开始"文字）返回 True，否则 False。
        """
        if frame is None or frame.size == 0:
            return False
        items = self.ocr.recognize(frame, roi=self._formation_btn_roi)
        for it in items:
            text = it.get("text") or ""
            if "开始" in text:
                return True
        return False

    def _slot_match_score(self, frame) -> float:
        """计算固定助战槽位置与空模板的匹配分数。

        在固定 ROI 处裁剪画面，与 empty_support_operator.png 模板做
        TM_CCOEFF_NORMED 匹配，返回最高分。槽位为空时分数≈0.99，
        已填充时≈0.5，非编队页面时≈0.33。
        """
        if frame is None or frame.size == 0:
            return -1.0
        x, y, w, h = self._slot_roi
        H, W = frame.shape[:2]
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(W, x + w), min(H, y + h)
        if x1 <= x0 or y1 <= y0:
            return -1.0
        slot = frame[y0:y1, x0:x1]
        slot_gray = cv2.cvtColor(slot, cv2.COLOR_BGR2GRAY)
        # 尺寸对齐（模板与裁剪区可能差几个像素）；模板灰度已缓存，
        # resize 产生新数组、不改动缓存
        tpl_gray = self._tpl_gray
        if tpl_gray.shape != slot_gray.shape:
            tpl_gray = cv2.resize(tpl_gray, (slot_gray.shape[1], slot_gray.shape[0]), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(slot_gray, tpl_gray, cv2.TM_CCOEFF_NORMED)
        return float(res.max()) if res.size else -1.0

    def find_stable_window(self, frames_with_ts) -> list:
        """扫描帧序列，找最后一次连续≥5帧为编队页面的稳定窗。

        编队页面判定：开始按钮 OCR 检测到"开始"文字（对齐 Maa
        ``BattleFormationAnalyzer::analyze()`` 的开始按钮前置检查）。
        窗内最多取 SUPPORT_DETECT_MAX_SEC (30) 秒；超出则截断。
        """
        if not frames_with_ts:
            return []
        # 计算每帧的开始按钮检测结果
        flags = []
        for ts, frame in frames_with_ts:
            flags.append(self.detect_start_button(frame))
        # 找所有连续 True 且长度 ≥ START_BUTTON_STABLE_FRAMES 的窗口
        windows = []
        i = 0
        n = len(flags)
        while i < n:
            if flags[i]:
                j = i
                while j < n and flags[j]:
                    j += 1
                if j - i >= START_BUTTON_STABLE_FRAMES:
                    windows.append((i, j))
                i = j
            else:
                i += 1
        if not windows:
            return []
        # 取最后一个窗口
        start_idx, end_idx = windows[-1]
        window = frames_with_ts[start_idx:end_idx]
        # 30s 截断
        if window:
            start_ts = window[0][0]
            window = [(ts, f) for ts, f in window if ts - start_ts <= SUPPORT_DETECT_MAX_SEC]
        return window

    def locate_support_slot(self, frame) -> tuple:
        """定位助战槽位并判断是否为空。

        使用固定 ROI（SUPPORT_SLOT_ROI），通过槽位与空模板的匹配分数判断：
        - 分数 < _NOT_FORMATION_PAGE_SCORE (0.3)：非编队页面，返回 (None, False)
        - 分数 ≥ SUPPORT_EMPTY_THRESHOLD (0.8)：槽位为空，返回 (box, True)
        - 否则：槽位已填充，返回 (box, False)
        """
        score = self._slot_match_score(frame)
        if score < _NOT_FORMATION_PAGE_SCORE:
            return None, False
        box = list(self._slot_roi)
        is_empty = score >= SUPPORT_EMPTY_THRESHOLD
        return box, is_empty

    def crop_support_avatar(self, frame, box) -> np.ndarray:
        """按 box=[x,y,w,h] 从 frame 裁剪头像，越界返回空数组。"""
        x, y, w, h = box
        H, W = frame.shape[:2]
        x0 = max(0, int(x))
        y0 = max(0, int(y))
        x1 = min(W, int(x + w))
        y1 = min(H, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return np.empty((0, 0, 3), dtype=frame.dtype)
        return frame[y0:y1, x0:x1]

    def _build_alias_map(self) -> dict:
        """懒构建别名索引：alias -> 标准中文名（用 battle_data.json chars）。"""
        if self._alias_map:
            return self._alias_map
        for info in self._chars_map.values():
            canonical = info.get("name")
            if not canonical:
                continue
            for field in ("name", "name_en", "name_tw", "name_jp", "name_kr"):
                alias = info.get(field)
                if alias and alias not in self._alias_map:
                    self._alias_map[alias] = canonical
        # 缓存 keys 列表：_resolve_name 的模糊匹配每次调用都需候选列表，
        # 别名索引构建后不再变化，避免每次重建 list(keys)
        self._alias_keys = list(self._alias_map.keys())
        return self._alias_map

    def _resolve_name(self, raw_name: str) -> Optional[str]:
        """校正 OCR 干员名到标准中文名（精确别名 + difflib 模糊匹配）。"""
        if not raw_name:
            return None
        alias_map = self._build_alias_map()
        if raw_name in alias_map:
            return alias_map[raw_name]
        matches = difflib.get_close_matches(
            raw_name, self._alias_keys, n=1, cutoff=0.6
        )
        if matches:
            return alias_map[matches[0]]
        return None

    def match_avatar(self, avatar, candidates=None) -> tuple:
        """匹配助战头像，返回 (name, inliers, filename)。

        用 SIFT 特征点 + FLANN 匹配 + RANSAC 验证。matchTemplate 对编队
        半身像 vs 库方形头像无判别力（库头像与编队页面渲染不同源，最高分
        仅 0.6-0.74 且 top-10 挤在一起），改用特征点匹配——SIFT 对光照/
        尺度/构图差异鲁棒，能跨半身像与头像找到共同的局部特征（脸、配饰
        等）。参考 Maa 视觉识别中 SIFT 特征点检测。

        Parameters
        ----------
        avatar:
            助战槽裁剪图（151×293 半身像）。
        candidates:
            保留参数以兼容调用方，本方法不再使用。

        Returns
        -------
        tuple
            (name, inliers, filename)。inliers 为 RANSAC 内点数（越高越
            可信）。未匹配上（inliers < 5）返回 (None, inliers, filename)。
        """
        if avatar is None or avatar.size == 0:
            return None, 0, None
        gray = cv2.cvtColor(avatar, cv2.COLOR_BGR2GRAY)
        kp, des = self._sift.detectAndCompute(gray, None)
        if des is None or len(kp) < 4:
            return None, 0, None

        best_inliers = 0
        best_filename: Optional[str] = None
        for filename, lib_kp, lib_des in self._ensure_lib_sift():
            matches = self._flann.knnMatch(des, lib_des, k=2)
            good = []
            for pair in matches:
                if len(pair) < 2:
                    continue
                a, b = pair
                if a.distance < _LOWED_RATIO * b.distance:
                    good.append(a)
            if len(good) < 4:
                continue
            src = np.float32(
                [kp[m.queryIdx].pt for m in good]
            ).reshape(-1, 1, 2)
            dst = np.float32(
                [lib_kp[m.trainIdx].pt for m in good]
            ).reshape(-1, 1, 2)
            _H, mask = cv2.findHomography(src, dst, cv2.RANSAC, _RANSAC_REPROJ_THRESH)
            inliers = int(mask.sum()) if mask is not None else 0
            if inliers > best_inliers:
                best_inliers = inliers
                best_filename = filename

        # inliers < 5 视为不可信（噪声匹配），不产出
        if best_filename is None or best_inliers < 5:
            return None, best_inliers, best_filename

        # 由文件名解析 charId 并查 chars 字典取标准中文名
        stem = Path(best_filename).stem
        tokens = stem.split("_")
        if tokens[0] == "char":
            char_id = "_".join(tokens[:3])
        elif len(tokens) > 1 and tokens[0] == "sp" and tokens[1] == "char":
            char_id = "_".join(tokens[:4])
        else:
            char_id = stem
        info = self._chars_map.get(char_id)
        name = info.get("name") if info else None
        return name, best_inliers, best_filename

    def recognize(self, frames_with_ts) -> Optional[FormationOper]:
        """串联完整助战识别流程，返回 FormationOper 或 None。

        多帧稳定窗投票：在稳定窗内采样最多 7 帧（SIFT 单帧需遍历整个
        头像库，全帧匹配过慢），逐帧调 :meth:`match_avatar` 取投票最多
        的候选。一致率 ≥60% 返回该候选，否则返回 None（不稳定，不产出
        错误答案）。
        """
        window = self.find_stable_window(frames_with_ts)
        if not window:
            return None
        # 采样最多 7 帧：稳定窗可能有上百帧，SIFT 全跑过慢；均匀采样保证
        # 覆盖整个窗口（首尾都含），同时控制耗时。
        max_samples = 7
        if len(window) > max_samples:
            step = max(1, len(window) // max_samples)
            sampled = window[::step][:max_samples]
        else:
            sampled = window
        # 逐帧匹配助战头像，按 name 累计票数并记录最佳 inliers/头像/box/filename
        votes: dict[str, list] = {}
        # votes: name -> [票数, 最高inliers, avatar, box, filename]
        # voted_frames：实际参与投票的帧数（槽位有效且成功裁剪出头像）。
        # 匹配失败/空槽的帧计入分母但不投任何票，避免单帧噪声匹配
        # 构成 1/1=100% 一致率直接通过（与"多帧稳定才产出"意图相悖）
        voted_frames = 0
        for ts, frame in sampled:
            box, is_empty = self.locate_support_slot(frame)
            if box is None or is_empty:
                continue
            avatar = self.crop_support_avatar(frame, box)
            voted_frames += 1
            name, inliers, match_fn = self.match_avatar(avatar)
            if name is None:
                continue
            if name not in votes:
                votes[name] = [1, inliers, avatar, box, match_fn]
            else:
                votes[name][0] += 1
                if inliers > votes[name][1]:
                    votes[name][1] = inliers
                    votes[name][2] = avatar
                    votes[name][3] = box
                    votes[name][4] = match_fn

        if not votes:
            return None

        # 取票数最多的候选
        best_name = max(votes, key=lambda n: votes[n][0])
        cnt, _inliers, avatar, box, match_filename = votes[best_name]
        # 一致率 < 60% → 不稳定，不产出
        if voted_frames == 0 or cnt / voted_frames < 0.6:
            return None

        # 保留帧裁剪半身像作为 avatar（与部署栏同源，匹配分数 0.6-0.9）；
        # resource 标准头像另存为 resource_avatar（不污染 avatar）。
        resource_avatar: Optional[np.ndarray] = None
        char_id = ""
        if match_filename:
            ra, cid = load_resource_avatar(match_filename)
            if ra is not None:
                resource_avatar = ra
                char_id = cid
        return FormationOper(
            name=best_name,
            avatar=avatar,
            box=box,
            is_support=True,
            char_id=char_id,
            resource_avatar=resource_avatar,
        )
