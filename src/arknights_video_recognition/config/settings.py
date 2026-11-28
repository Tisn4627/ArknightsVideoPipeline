"""项目全局资源路径与配置常量。

资源目录布局（``RESOURCE_DIR`` 下）::

    resource/
        tile/levels.json            # 标准 Arknights-Tile-Pos 地图数据
        onnx/*.onnx                 # skill_ready_cls / deploy_direction_cls / operators_det
        ocr/maa/det/                # PaddleOCR 检测模型（Maa 版本）
        ocr/maa/rec/                # PaddleOCR 识别模型（Maa 版本）
        data/battle_data.json       # 干员头像 / 战斗元数据
        data/ocr_config.json        # OCR 等价类
        template/empty.png          # 头像占位模板
        config/roi.json             # 提取出的 ROI 任务定义

默认资源目录为项目根目录下的 ``resource`` 文件夹，
可通过环境变量 ``AVR_RESOURCE_DIR`` 覆盖。
"""

import os
from pathlib import Path

# --- Project / resource root ----------------------------------------------


def _detect_resource_dir() -> Path:
    """按优先级定位识别资源目录

    1. 环境变量 ``AVR_RESOURCE_DIR``（打包/嵌入运行时的唯一可靠入口）；
    2. 从本文件向上逐级探测含 ``resource/config/roi.json`` 的目录
       （源码仓库布局）；
    3. 向上逐级探测"存在 resource 目录但哨兵文件缺失"的布局，
       让 :func:`check_resource` 能给出具体缺什么的提示；
    4. 当前工作目录下的 ``resource/``（兜底）。

    旧实现固定取 ``parents[3]``，只在"<repo>/src/<pkg>/config/"这一种布局下
    成立：PyInstaller 单文件、zipapp 或任何目录层级调整都会指错，而错误
    表现为"资源缺失"，很难定位到路径推导本身。
    """
    env_value = os.environ.get("AVR_RESOURCE_DIR", "").strip()
    if env_value:
        return Path(env_value).resolve()

    here = Path(__file__).resolve()
    sentinel = Path("config") / "roi.json"
    for parent in here.parents:
        candidate = parent / "resource"
        if (candidate / sentinel).is_file():
            return candidate
    for parent in here.parents:
        candidate = parent / "resource"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "resource"


RESOURCE_DIR = _detect_resource_dir()

# 兼容保留：部分脚本可能引用，语义为"资源目录的上一级"
_PROJECT_ROOT = RESOURCE_DIR.parent

# --- Common path constants -------------------------------------------------

TILE_DIR = RESOURCE_DIR / "tile"
ONNX_DIR = RESOURCE_DIR / "onnx"
OCR_MAA_DIR = RESOURCE_DIR / "ocr" / "maa"
DATA_DIR = RESOURCE_DIR / "data"
TEMPLATE_DIR = RESOURCE_DIR / "template"
CONFIG_DIR = RESOURCE_DIR / "config"

# --- 助战干员识别相关路径与参数 --------------------------------------------

AVATAR_DIR = RESOURCE_DIR / "avatar"
SUPPORT_TEMPLATE = TEMPLATE_DIR / "empty_support_operator.png"
SUPPORT_MATCH_THRESHOLD = 0.6        # 助战头像匹配最低相似度
SUPPORT_EMPTY_THRESHOLD = 0.8        # 助战槽位判空最低相似度
START_BUTTON_STABLE_FRAMES = 5       # 开始按钮稳定所需连续帧数
SUPPORT_DETECT_MAX_SEC = 30.0        # 助战识别最长检测时间（秒）
SUPPORT_SLOT_ROI = [1027, 71, 151, 293]  # 助战槽位固定位置（720p），经 formation_test.mp4 模板匹配确认

# 编队页面开始按钮 ROI（720p）。
# 诊断确认：编队页面的"开始行动"按钮在 y≈440-580 处（非 StartButton1 的 y=625），
# StartButton1 ROI [1010,625,260,61] 在编队页面 OCR 返回空。
# 此 ROI 覆盖编队页面的按钮文字区域，用于检测编队页面是否可见。
START_BUTTON_FORMATION_ROI = [1020, 440, 200, 140]

# --- 部署栏识别相关参数（对齐 Maa BattleOpersFlag） ---
BATTLE_OPERS_FLAG_TEMPLATE = TEMPLATE_DIR / "BattleOpersFlag.png"
# BattleOpersFlag ROI（720p，来自 Maa tasks.json）
DEPLOYMENT_FLAG_ROI = [35, 588, 1245, 18]
# 模板匹配阈值（Maa templThreshold）
# 0.6：0.65 在部署动画过渡帧漏检严重（实测 ts=42.4 仅检出 2/5 槽位），
# 降至 0.6 提高召回率。虚假检测通过 NMS_DIST=80 过滤（slot 间距约 119px）。
DEPLOYMENT_FLAG_THRESHOLD = 0.6
# NMS 去重最小间距（像素）
# 80：slot 间距约 119px，NMS_DIST=80 合并间距<80 的虚假检测（如 1069/1113），
# 同时保留真实 slot。原 30 无法过滤 thr=0.6 引入的近距离虚假检测。
DEPLOYMENT_FLAG_NMS_DIST = 80
# 部署栏头像 rectMove（相对 flag 左上角）
# 对齐 Maa deployment_analyze：avatar_rect = flag.move(click_move).move(avatar_move)
#   click_move = BattleOperClickRange.rectMove = [-45, 6, 75, 120]
#   avatar_move = BattleOperAvatar.rectMove    = [7, 32, 60, 60]
#   合计 = [-45+7, 6+32, 60, 60] = [-38, 38, 60, 60]
DEPLOYMENT_AVATAR_MOVE = [-38, 38, 60, 60]
# 部署栏脸部子区 rectMove [15, 15, 30, 30]（相对 60×60 头像左上角）
DEPLOYMENT_FACE_MOVE = [15, 15, 30, 30]
# 部署栏↔编队匹配阈值（对齐 Maa BattleAvatarDataForFormation templThreshold=0.6）
# Maa BestMatcher: MatchMethod::Ccoeff → TM_CCOEFF_NORMED（Matcher.cpp:188）
DEPLOYMENT_MATCH_THRESHOLD = 0.6
# 部署栏↔部署栏匹配阈值（对齐 Maa BattleAvatarDataForVideo templThreshold=0.6）
# 同结构 60×60 直接 matchTemplate，无裁剪/缩放，同干员帧间分数 0.8+，用 0.6 安全。
DEPLOYMENT_NAME_MATCH_THRESHOLD = 0.6
# --- 干员职业表（用于 avatar 匹配 role 过滤，对齐 Maa BattleData.get_role） ---
CHAR_ROLE_TABLE_PATH = DATA_DIR / "char_roles.json"
# --- 干员稀有度表（用于部署栏匹配的尺度范围，对齐 Maa BattleData.get_rarity） ---
# Maa analyze_deployment: scale_ends = get_rarity(name)==1 ? 200 : 125
# battle_data.json 中 rarity 为整数（1=小车，2-6=普通干员）
BATTLE_DATA_PATH = DATA_DIR / "battle_data.json"

# --- 战斗按钮检测参数（对齐 Maa BattleHasStarted / BattleSpeedButton） ---
# Maa 用二值化阈值法（非模板），在固定 ROI 上统计亮像素数。
# pause 按钮：BattleHasStarted 任务，roi=[1178,33,53,39], specialParams=[235, 200]
BATTLE_PAUSE_ROI = [1178, 33, 53, 39]
BATTLE_PAUSE_VALUE_THR = 235
BATTLE_PAUSE_COUNT_THR = 200
# speed 按钮：BattleSpeedButton 任务，roi=[1069,22,55,59], specialParams=[245, 160]
BATTLE_SPEED_ROI = [1069, 22, 55, 59]
BATTLE_SPEED_VALUE_THR = 245
BATTLE_SPEED_COUNT_THR = 160

# --- 职业识别参数（对齐 Maa BattleOperRole） ---
# 9 个职业图标模板目录（已下载至 resource/template/Battle/OperRole/）
BATTLE_OPER_ROLE_DIR = TEMPLATE_DIR / "Battle" / "OperRole"
# BattleOperRoleRange.rectMove = [-41, 6, 31, 25]（相对 flag 左上角）
BATTLE_OPER_ROLE_RECT_MOVE = [-41, 6, 31, 25]
# BattleOperRole.templThreshold = 0.65
BATTLE_OPER_ROLE_THRESHOLD = 0.65

# --- Default parameters ----------------------------------------------------

DEFAULT_RESOLUTION = (1280, 720)
DEFAULT_OCR_SOURCE = "maamodel"
MINIMUM_REQUIRED = "v4.0.0"

# Names of the ONNX models required by the battle recognition pipeline.
_REQUIRED_ONNX_MODELS = (
    "skill_ready_cls.onnx",
    "deploy_direction_cls.onnx",
    "operators_det.onnx",
)


class ResourceMissingError(Exception):
    """当必需的资源文件不在 RESOURCE_DIR 中时抛出。"""


def check_resource():
    """校验所有必需的资源文件是否存在。

    检查 ``tile/levels.json``、三个 ONNX 模型以及
    ``data/battle_data.json``。若有缺失文件则抛出
    :class:`ResourceMissingError`，列出全部缺失项并提示运行
    ``scripts/update_resources.py``。
    """
    missing = []

    expected = [
        TILE_DIR / "levels.json",
        DATA_DIR / "battle_data.json",
        # roi.json 是所有 ROI 查询的前置数据：缺失时各识别器只会在运行期
        # 抛裸 FileNotFoundError，定位成本远高于启动即失败
        CONFIG_DIR / "roi.json",
    ]
    expected.extend(ONNX_DIR / name for name in _REQUIRED_ONNX_MODELS)

    for path in expected:
        if not path.is_file():
            missing.append(str(path))

    if missing:
        detail = "\n  - ".join(missing)
        raise ResourceMissingError(
            "Required resource file(s) missing under "
            f"{RESOURCE_DIR}:\n  - {detail}\n"
            "排查建议：\n"
            "  1) 源码运行：确认仓库根目录下存在 resource/（应含 "
            "tile/、onnx/、data/、config/、template/、avatar/）；\n"
            "  2) 目录布局不同：设置环境变量 AVR_RESOURCE_DIR 指向 resource/ "
            "的绝对路径后重试；\n"
            "  3) 资源确实缺失：运行 script/update_resources.py 从上游 "
            "Maa / Arknights-Tile-Pos 同步（ONNX 与模板需手动复制）。"
        )

    # --- 助战干员识别所需资源校验 ---
    if not SUPPORT_TEMPLATE.is_file():
        raise ResourceMissingError(f"助战空模板缺失：{SUPPORT_TEMPLATE}")
    if not AVATAR_DIR.is_dir() or not any(AVATAR_DIR.iterdir()):
        raise ResourceMissingError(f"干员头像目录缺失或为空：{AVATAR_DIR}")
