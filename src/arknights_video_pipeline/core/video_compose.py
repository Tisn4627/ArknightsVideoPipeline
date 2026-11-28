"""
视频合成脚本 - style1 风格

使用movielite库将视频叠加到底板图片上
支持动态文本叠加：编队内容 + 操作内容，带淡入淡出效果
支持字幕自适应：根据视频尺寸自动计算最大字体大小

当前为 style1 风格配置，即默认的视频合成模式。
风格配置文件位于 config/video_compose/ 目录下，每个风格对应一个 JSON 文件。
"""

import json
import logging
import os

from movielite import VideoClip, ImageClip, TextClip, VideoWriter
from movielite.vfx import FadeIn, FadeOut
from pictex import Canvas, Shadow

from arknights_video_pipeline.core.exceptions import VideoValidationError
from arknights_video_pipeline.core.map_overlay import DEFAULT_MAP_OVERLAY_CONFIG
from arknights_video_pipeline.core.text_fit import (
    fit_actions_lines,
    measure_text_size,
    page_actions_lines,
)
from arknights_video_pipeline.core.utils import (
    PROJECT_ROOT, load_config, save_default_config, validate_video_file,
    resolve_font_path, load_formation_text, load_actions_text, get_switch_time,
)
from arknights_video_pipeline.core.video_compose_common import (
    close_clips,
    logger,
    resolve_video_source,
    load_text_overlay_inputs,
    prepare_output_path,
    parse_video_quality,
    run_writer,
)

# style1 风格默认配置（video_source/background_image/output_dir 由流水线运行时注入）
DEFAULT_CONFIG = {
    "output_width": 1920,
    "output_height": 1080,
    "video_scale": 0.85,
    "video_x": 272,
    "video_y": 47,
    "video_quality": "middle",
    "text_overlay": {
        "enabled": True,
        "font": "SOURCEHANSANSCN-HEAVY.OTF",
        "font_dir": "resource/font",
        "font_size": 25,
        "font_scale": 1,
        "text_x": 50,
        "text_y": 240,
        # Actions 文本显示范围限定（画布绝对坐标，null=不限）：
        # 文本块左上角固定为 (text_x, text_y)：
        # - max_text_right: 文本块右边界，超出部分自动换行（右侧不遮挡视频画面）
        # - max_text_bottom: 文本块下边界，仍超高时按操作从末尾截断
        #   （下侧不遮挡视频画面中的 Tips 提示字样）；截断后若操作均带
        #   video_time（识别时间扩展字段），自动分页：页内最后一个操作
        #   完成时切换到尚未进行的操作
        "max_text_right": 272,
        "max_text_bottom": 865,
        "fade_duration": 0.5,
        "shadow_enabled": True,
        "shadow_offset_x": 2,
        "shadow_offset_y": 2,
        "shadow_blur": 4,
        "shadow_color": "#000000",
        "text_color": "#FFFFFF",
        "subtitle_auto_fit": False,
        "auto_fit_min_font_size": 10,
        "auto_fit_max_font_size": 200,
        "auto_fit_available_width": None,
    },
    # 逐操作显示（地图操作序号 + 左侧面板当前操作高亮）
    # 前提：recognition 后端输出 video_time 扩展字段（with_video_time 配置）
    # 默认值详见 core/map_overlay.py DEFAULT_MAP_OVERLAY_CONFIG
    "map_overlay": dict(DEFAULT_MAP_OVERLAY_CONFIG),
}


def compute_auto_fit_font_size(texts, font_path, available_width, text_config, available_height=None):
    """计算字幕自适应字体大小

    使用二分查找算法，在可用宽度和高度内找到最大字体大小，
    使所有文本行均不超出可用区域。编队文本和操作文本
    使用统一的字体大小（取两者中需要更小字体的值）。

    算法流程：
      1. 设定字体大小搜索范围 [min_size, max_size]
      2. 对每个候选字体大小，渲染所有文本行获取实际像素宽度
      3. 同时检查完整多行文本的渲染高度是否超出可用高度
      4. 若所有文本行宽度均 <= 可用宽度且高度未超出，尝试更大的字体
      5. 若任一文本行超出可用宽度或高度超出，尝试更小的字体
      6. 返回满足条件的最大字体大小

    Args:
        texts: 需要适配的文本列表（如 [编队文本, 操作文本]）
        font_path: 字体文件绝对路径
        available_width: 可用像素宽度
        text_config: 文本叠加配置
        available_height: 可用像素高度（None 时不检查高度）

    Returns:
        自适应后的字体大小（像素）
    """
    min_size = text_config.get("auto_fit_min_font_size", 10)
    max_size = text_config.get("auto_fit_max_font_size", 200)

    # 收集所有文本的各行（多行文本需逐行检查宽度）
    all_lines = []
    for text in texts:
        if text:
            for line in text.split("\n"):
                line = line.strip()
                if line:
                    all_lines.append(line)

    if not all_lines:
        return text_config.get("font_size", 25)

    # 预构建 Canvas 模板，二分查找中仅复用 font_size 变化（L5 优化：避免重复创建）
    # 注意：pictex Canvas 是链式 API，font_size() 返回新实例，
    # 因此无法完全避免创建，但提取基础配置减少重复工作
    # 8 位 RGBA 十六进制 #00000000 = alpha 0（透明背景）
    base_canvas_kwargs = {
        "font_family": font_path,
        "background_color": "#00000000",
        "padding": 10,
    }

    # 二分查找最大字体大小
    lo, hi = min_size, max_size
    best_size = min_size

    while lo <= hi:
        mid = (lo + hi) // 2

        canvas = (
            Canvas()
            .font_family(base_canvas_kwargs["font_family"])
            .font_size(mid)
            .background_color(base_canvas_kwargs["background_color"])
            .padding(base_canvas_kwargs["padding"])
        )

        fits = True
        for line in all_lines:
            # 用 text_fit 的轻量测量替代 Canvas.render：跳过光栅化，
            # 宽高与 render 逐像素一致但快约 12 倍，二分循环里收益明显
            line_width, _ = measure_text_size(
                line, font_path, mid, base_canvas_kwargs["padding"]
            )
            if line_width > available_width:
                fits = False
                break

        # 检查完整多行文本的渲染高度是否超出可用高度
        if fits and available_height is not None:
            for text in texts:
                if text and text.strip():
                    _, full_height = measure_text_size(
                        text, font_path, mid, base_canvas_kwargs["padding"]
                    )
                    if full_height > available_height:
                        fits = False
                        break

        if fits:
            best_size = mid
            lo = mid + 1
        else:
            hi = mid - 1

    return best_size


def create_text_clip(text, start, duration, text_config, project_root):
    """
    创建带阴影和淡入淡出效果的TextClip

    Args:
        text: 文本内容
        start: 开始时间(秒)
        duration: 持续时间(秒)
        text_config: 文本叠加配置
        project_root: 项目根目录

    Returns:
        TextClip实例
    """
    font_path = resolve_font_path(
        text_config.get("font", "SOURCEHANSANSCN-HEAVY.OTF"),
        os.path.join(project_root, text_config.get("font_dir", "resource/font"))
    )

    font_size = text_config.get("font_size", 25)
    font_scale = text_config.get("font_scale", 1)
    effective_size = font_size * font_scale
    fade_duration = text_config.get("fade_duration", 0.5)
    text_color = text_config.get("text_color", "#FFFFFF")

    # 构建pictex Canvas
    canvas = Canvas().font_family(font_path).font_size(effective_size).color(text_color)

    # 阴影效果（pictex 2.x 用 text_shadows(Shadow(...)) 替代 0.x 的 add_shadow(...)）
    if text_config.get("shadow_enabled", True):
        canvas = canvas.text_shadows(
            Shadow(
                offset=(text_config.get("shadow_offset_x", 2), text_config.get("shadow_offset_y", 2)),
                blur_radius=text_config.get("shadow_blur", 4),
                color=text_config.get("shadow_color", "#000000"),
            )
        )

    # padding=10 与 map_overlay._PANEL_PADDING / text_fit.PANEL_PADDING
    # 三处必须逐值一致，否则面板高亮与主文本错位产生残影；调整需同步
    canvas = canvas.background_color("#00000000").padding(10)

    # 创建TextClip
    clip = TextClip(text, start=start, duration=duration, canvas=canvas)

    # 设置位置（默认值与 DEFAULT_CONFIG 中的 text_x=50、text_y=240 保持一致）
    text_x = text_config.get("text_x", 50)
    text_y = text_config.get("text_y", 240)
    clip.set_position((text_x, text_y))

    # 淡入淡出效果
    if fade_duration > 0:
        actual_fade_in = min(fade_duration, duration / 2)
        actual_fade_out = min(fade_duration, duration / 2)
        clip.add_effect(FadeIn(actual_fade_in))
        clip.add_effect(FadeOut(actual_fade_out))

    return clip


def _read_copilot_json(input_json: str) -> dict | None:
    """读取 copilot JSON；失败时告警并返回 None（调用方降级跳过对应功能）"""
    try:
        with open(input_json, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"读取 copilot JSON 失败: {exc}")
        return None


def _probe_native_size(video_source: str) -> tuple[int, int] | None:
    """ffprobe 获取视频原生分辨率；失败时告警并返回 None"""
    try:
        info = validate_video_file(video_source)
        return (info["width"], info["height"])
    except VideoValidationError as exc:
        logger.warning(f"无法获取视频原生分辨率: {exc}")
        return None


def compose_video(config):
    """根据配置合成视频"""
    # 用户手改 style1.json 时可能缺键：以默认值兜底，避免 KeyError 直接失败。
    # 用新字典而非原地 update，避免污染调用方（批量处理会复用同一 config）
    config = {**DEFAULT_CONFIG, **config}
    output_size = (config["output_width"], config["output_height"])

    # 解析相对路径为基于项目根目录的绝对路径
    # background_image 和 video_source 由流水线运行时注入，
    # 独立运行时需在配置文件中指定
    background_image = config.get("background_image")
    if not background_image:
        raise ValueError(
            "缺少 background_image 配置项。"
            "请通过流水线运行（python main.py video.mp4 -b bg.png），"
            "或在配置文件中指定 background_image"
        )
    if not os.path.isabs(background_image):
        background_image = os.path.join(PROJECT_ROOT, background_image)

    video_source = resolve_video_source(config.get("video_source"))

    # 加载视频素材（先加载视频以获取 duration，再据此设置背景板时长，
    # 避免 ImageClip 先以 duration=0 构造后依赖 set_duration 动态修改的风险）
    logger.info(f"加载视频素材: {video_source}")
    video = VideoClip(video_source, start=0)

    if not video.duration or video.duration <= 0:
        raise ValueError(
            f"无法获取视频时长 (video.duration={video.duration})，"
            f"视频可能已损坏或 movielite 未能正确加载"
        )

    # 设置视频缩放比例
    logger.info(f"设置视频缩放比例: {config['video_scale']}")
    video.set_scale(config["video_scale"])

    # 设置视频位置
    logger.info(f"设置视频位置: X={config['video_x']}, Y={config['video_y']}")
    video.set_position((config["video_x"], config["video_y"]))

    # 加载底板图片（在获取视频时长后构造，直接传入正确 duration）
    logger.info(f"加载底板图片: {background_image}")
    background = ImageClip(
        background_image,
        start=0,
        duration=video.duration,
    )
    background.set_size(width=output_size[0], height=output_size[1])

    # 收集所有clip
    clips = [background, video]
    try:

        # 计算视频文件名信息
        video_basename = os.path.splitext(os.path.basename(video_source))[0]

        # 文本叠加
        text_config = config.get("text_overlay", {})
        if text_config.get("enabled", True):
            # 浅拷贝避免字幕自适应修改 font_size/font_scale 时污染传入的 config 字典
            # （批量处理多个视频时，第二个视频会复用第一个视频修改后的 font_size）
            text_config = dict(text_config)
            logger.info("--- 动态文本叠加 ---")

            inputs = load_text_overlay_inputs(text_config, video_basename)
            input_json = inputs["input_json"]
            track_result = inputs["track_result"]
            formation_config = inputs["formation_config"]
            actions_config = inputs["actions_config"]

            # 共享输入一次加载：copilot JSON、actions 配置、视频原生分辨率。
            # 范围限定 / 逐操作显示 / 字幕自适应多处复用，避免各分支
            # 重复读盘与重复 ffprobe（原实现最多读 2 次 JSON、2 次 ffprobe）
            need_range_limit = (
                text_config.get("max_text_right") is not None
                or text_config.get("max_text_bottom") is not None
            )
            need_map_overlay = config.get("map_overlay", {}).get("enabled", False)
            input_data = (
                _read_copilot_json(input_json)
                if (need_range_limit or need_map_overlay) else None
            )
            actions_cfg = (
                load_config(inputs["actions_config"], {})
                if (need_range_limit or need_map_overlay) else {}
            )
            native_size = (
                _probe_native_size(video_source)
                if (
                    need_map_overlay
                    or text_config.get("subtitle_auto_fit", False)
                ) else None
            )

            # 获取切换时间点
            switch_time = get_switch_time(track_result)
            video_duration = video.duration
            logger.info(f"  编队文本显示: 0s -> {switch_time:.2f}s")
            logger.info(f"  操作文本显示: {switch_time:.2f}s -> {video_duration:.2f}s")

            # 生成编队文本和操作文本
            formation_text = load_formation_text(input_json, formation_config)
            actions_text = load_actions_text(input_json, actions_config)

            # 字幕自适应：根据视频尺寸自动计算最大字体大小
            if text_config.get("subtitle_auto_fit", False):
                font_path = resolve_font_path(
                    text_config.get("font", "SOURCEHANSANSCN-HEAVY.OTF"),
                    os.path.join(PROJECT_ROOT, text_config.get("font_dir", "resource/font"))
                )

                # 视频显示区域 = 原生分辨率 × video_scale。旧实现用输出尺寸
                # × scale，仅当原生分辨率恰好等于输出尺寸时才正确；非
                # 1920x1080 输入会基于错误的可用空间计算字号
                if native_size is not None and native_size[0] > 0 and native_size[1] > 0:
                    native_w, native_h = native_size
                else:
                    native_w, native_h = output_size

                # 计算字幕可用宽度
                available_width = text_config.get("auto_fit_available_width")
                if available_width is None:
                    # 自动计算：根据视频区域和字幕位置推断可用宽度
                    video_width = int(native_w * config["video_scale"])
                    text_x = text_config.get("text_x", 50)

                    if text_x < config["video_x"]:
                        # 字幕在视频左侧区域
                        available_width = config["video_x"]
                    elif text_x >= config["video_x"] + video_width:
                        # 字幕在视频右侧区域
                        available_width = output_size[0] - text_x
                    else:
                        # 字幕与视频区域重叠，使用视频左侧或右侧中较大的区域
                        left_area = config["video_x"]
                        right_area = output_size[0] - config["video_x"] - video_width
                        available_width = max(left_area, right_area)

                    # 限制可用宽度不超过输出宽度的 40%
                    available_width = min(available_width, int(output_size[0] * 0.4))

                # 计算可用高度：底板高度减去视频区域高度
                video_height = int(native_h * config["video_scale"])
                available_height = output_size[1] - config["video_y"] - video_height

                auto_font_size = compute_auto_fit_font_size(
                    [formation_text, actions_text],
                    font_path,
                    available_width,
                    text_config,
                    available_height=available_height,
                )
                logger.info(
                    f"  字幕自适应: 可用宽度={available_width}px, "
                    f"可用高度={available_height}px, 计算字体大小={auto_font_size}"
                )

                # 覆盖 font_size 配置，font_scale 保持为 1
                # （text_config 已在文本叠加分支入口浅拷贝，此处直接修改副本）
                text_config["font_size"] = auto_font_size
                text_config["font_scale"] = 1

            # Actions 显示范围限定：超宽行自动换行 + 按操作从末尾截断；
            # 截断后若操作均带 video_time，则自动分页——页内最后一个操作
            # 完成（到达其 video_time）时切换到尚未进行的操作
            # （与 GUI 文本范围预览共用 core.text_fit，保证预览与合成逐字一致）
            actions_fitted_lines = None
            actions_line_groups = None
            actions_pages = None
            max_text_right = text_config.get("max_text_right")
            max_text_bottom = text_config.get("max_text_bottom")
            # 文本块锚点固定为 text_x / text_y（合成、预览、地图高亮共用，
            # 保证三者渲染位置严格一致）
            actions_anchor = (
                float(text_config.get("text_x", 50)),
                float(text_config.get("text_y", 240)),
            )
            if max_text_right is not None or max_text_bottom is not None:
                # input_data 已在共享输入加载处一次性读取
                if input_data:
                    from arknights_video_pipeline.core.actions_to_text import (
                        format_actions_lines,
                    )

                    fit_font_path = resolve_font_path(
                        text_config.get("font", "SOURCEHANSANSCN-HEAVY.OTF"),
                        os.path.join(
                            PROJECT_ROOT, text_config.get("font_dir", "resource/font")
                        ),
                    )
                    raw_actions_lines = format_actions_lines(input_data, actions_cfg)
                    actions_fitted_lines, actions_line_groups, dropped_count = (
                        fit_actions_lines(
                            raw_actions_lines,
                            fit_font_path, text_config,
                            max_text_right, max_text_bottom,
                            text_config.get("text_x", 50), text_config.get("text_y", 240),
                        )
                    )
                    # 分页切换需 video_time 扩展字段（全部缺失时保持单页静态显示；
                    # 部分缺失（SpeedUp/SkillDaemon 等合成动作恒无该字段）由
                    # page_actions_lines 内部回退补全，不影响分页）
                    actions = (input_data or {}).get("actions", [])
                    video_times = [a.get("video_time") for a in actions]
                    if any(isinstance(v, (int, float)) for v in video_times):
                        actions_pages = page_actions_lines(
                            raw_actions_lines,
                            fit_font_path, text_config,
                            max_text_right, max_text_bottom,
                            text_config.get("text_x", 50), text_config.get("text_y", 240),
                            video_times, switch_time, video.duration,
                        )
                    if actions_pages:
                        # 分页生效：主文本按页切换显示，不再使用单页静态文本
                        actions_fitted_lines = None
                        actions_line_groups = None
                        actions_text = "\n".join(actions_pages[0].lines)
                        logger.info(
                            f"  Actions 分页显示: 共 {len(actions_pages)} 页，"
                            f"页内最后一个操作完成时按 video_time 切换到尚未进行的操作"
                        )
                    else:
                        actions_text = "\n".join(actions_fitted_lines)
                        if dropped_count:
                            logger.info(
                                f"  Actions 文本范围限定: 自动换行 + 截断 {dropped_count} 个操作"
                            )
                        else:
                            logger.info("  Actions 文本范围限定: 已自动换行适配边界")

            # 生成编队文本
            if formation_text:
                formation_duration = switch_time
                if formation_duration > 0:
                    formation_clip = create_text_clip(
                        formation_text, 0, formation_duration, text_config, PROJECT_ROOT
                    )
                    clips.append(formation_clip)
                    logger.info(f"  编队文本已加载 ({len(formation_text)}字符)")
            else:
                logger.info("  编队文本为空，跳过")

            # 生成操作文本
            if actions_text:
                if actions_pages:
                    # 分页显示：每页一个 TextClip，在页尾操作 video_time 处切换
                    for i, page in enumerate(actions_pages, 1):
                        page_duration = page.t_end - page.t_start
                        if page_duration <= 0:
                            continue
                        page_clip = create_text_clip(
                            "\n".join(page.lines),
                            page.t_start, page_duration, text_config, PROJECT_ROOT,
                        )
                        # 文本块锚点固定为 text_x / text_y（与 fit_actions_lines 一致）
                        page_clip.set_position(actions_anchor)
                        clips.append(page_clip)
                        logger.info(
                            f"  操作文本已加载 (第 {i}/{len(actions_pages)} 页, "
                            f"{len(page.lines)} 行, {page.t_start:.2f}s -> {page.t_end:.2f}s)"
                        )
                else:
                    actions_duration = video_duration - switch_time
                    if actions_duration > 0:
                        actions_clip = create_text_clip(
                            actions_text, switch_time, actions_duration, text_config, PROJECT_ROOT
                        )
                        # 文本块锚点固定为 text_x / text_y（与 fit_actions_lines 一致）
                        actions_clip.set_position(actions_anchor)
                        clips.append(actions_clip)
                        logger.info(f"  操作文本已加载 ({len(actions_text)}字符)")
            else:
                logger.info("  操作文本为空，跳过")

            # 逐操作显示：地图操作序号 + 左侧面板高亮"下一个将要执行"的操作行
            # （需 copilot JSON 含 video_time 扩展字段，缺失时降级为静态文本）
            map_cfg = config.get("map_overlay", {})
            if map_cfg.get("enabled", False):
                logger.info("--- 逐操作显示 ---")
                from arknights_video_pipeline.core.map_overlay import (
                    has_video_time, load_level, build_map_overlay_clips,
                )
                from arknights_video_pipeline.core.actions_to_text import format_actions_lines

                # input_data / actions_cfg / 原生分辨率已在共享输入加载处一次获取
                actions = (input_data or {}).get("actions", [])
                if not has_video_time(actions):
                    logger.warning(
                        "copilot JSON 未包含 video_time 扩展字段，跳过逐操作显示。"
                        "请开启 识别设置 -> 输出 video_time 扩展字段 后重新识别"
                    )
                elif actions:
                    # 面板逐行文本：优先复用范围限定后的拟合行（与主操作文本块逐字一致，
                    # 换行展开后每操作对应多行）；分页显示时逐页构建（pages 参数）；
                    # 未配置范围限定时回退到原始逐操作行
                    if actions_pages is not None:
                        lines = format_actions_lines(input_data, actions_cfg)
                        line_groups = None
                        overlay_pages = actions_pages
                    elif actions_fitted_lines is not None:
                        lines = actions_fitted_lines
                        line_groups = actions_line_groups
                        overlay_pages = None
                    else:
                        lines = format_actions_lines(input_data, actions_cfg)
                        line_groups = None
                        overlay_pages = None

                    level = load_level((input_data or {}).get("stage_name", ""))

                    # 视频原生分辨率（识别坐标 -> 视频坐标等比映射所需），
                    # 共享输入加载处已探测；缺失时按识别分辨率直接映射
                    video_native_size = native_size

                    map_font_path = resolve_font_path(
                        text_config.get("font", "SOURCEHANSANSCN-HEAVY.OTF"),
                        os.path.join(PROJECT_ROOT, text_config.get("font_dir", "resource/font")),
                    )

                    overlay_clips = build_map_overlay_clips(
                        actions, lines, level, switch_time, video.duration,
                        config["video_scale"], config["video_x"], config["video_y"],
                        video_native_size, map_cfg, text_config, map_font_path,
                        line_groups=line_groups, pages=overlay_pages,
                    )
                    clips.extend(overlay_clips)
                    logger.info(f"  逐操作显示已加载 ({len(overlay_clips)} 个叠加片段)")
                logger.info("--- 逐操作显示配置完成 ---")

            logger.info("--- 文本叠加配置完成 ---")
        else:
            logger.info("动态文本叠加已禁用")

    except BaseException:
        # 异常发生在 clip 创建之后、run_writer 之前时，clip 尚未交给
        # writer 释放，会泄漏解码器与文件句柄（批量处理会逐个累积）
        close_clips(clips)
        raise
    # 构建输出路径（支持用户配置的 output_dir，由 pipeline 注入）
    _, output_path = prepare_output_path(video_basename, config)

    # 解析视频质量
    quality_str = config.get("video_quality", "middle")
    video_quality = parse_video_quality(quality_str)
    logger.info(f"视频质量预设: {quality_str}")

    # 创建输出
    logger.info(f"输出分辨率: {output_size[0]}x{output_size[1]}")
    logger.info(f"输出文件: {output_path}")
    writer = VideoWriter(
        output_path,
        fps=video.fps,
        size=output_size,
        duration=video.duration
    )
    writer.add_clips(clips)
    # 将所有 clip（含 TextClip：formation_clip / actions_clip）传递给 run_writer，
    # 确保异常时所有 clip 资源（不仅限于 background 和 video）均被释放
    run_writer(writer, video_quality, *clips)
    logger.info("视频合成完成!")
    return output_path


def main():
    """独立运行视频合成（style1 风格）"""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    config_path = os.path.join(PROJECT_ROOT, "config", "video_compose", "style1.json")

    if not os.path.exists(config_path):
        save_default_config(config_path, DEFAULT_CONFIG)
        logger.info(f"已生成默认配置文件: {config_path}")

    config = load_config(
        config_path, DEFAULT_CONFIG, deep_merge_keys=["text_overlay", "map_overlay"]
    )
    compose_video(config)


if __name__ == "__main__":
    main()
