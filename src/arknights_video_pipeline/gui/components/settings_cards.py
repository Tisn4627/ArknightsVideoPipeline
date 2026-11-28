"""
gui.components.settings_cards - 设置页卡片构建

从 settings_page 拆出的卡片构建函数（原 11 个 ``_build_*`` 方法）。
拆分目的：settings_page 曾达 1900 行、单类承担 5 类职责，卡片构建与
状态管理/主题刷新/配置读写混在一起，任何新增字段都要在同一个文件里
反复穿梭。

约定：
- 每个函数接收 ``page: SettingsPage``，通过它读取配置状态、写入
  控件引用（``page._xxx``）与注册表；
- 控件引用写入 page 是既有契约（set_* 方法依赖这些属性），本次拆分
  只改变代码位置，不改变任何属性名或信号。
"""

from __future__ import annotations

import sys
from typing import Any, Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from arknights_video_pipeline.gui.components.file_selector import FileSelector
from arknights_video_pipeline.gui.components.material_button import MaterialButton
from arknights_video_pipeline.gui.components.material_card import MaterialCard
from arknights_video_pipeline.gui.components.material_checkbox import MaterialCheckBox
from arknights_video_pipeline.gui.components.material_color_picker import (
    ColorSwatchButton,
)
from arknights_video_pipeline.gui.components.material_combo import MaterialComboBox
from arknights_video_pipeline.gui.components.material_switch import MaterialSwitch
from arknights_video_pipeline.gui.components.settings_row_builders import (
    FieldRow,
    build_color_row,
    build_combo_row,
    build_float_row,
    build_int_row,
    build_nullable_int_row,
    build_path_row,
    build_range_row,
    build_string_row,
    build_switch_row,
    make_row,
)
from arknights_video_pipeline.gui.i18n import i18n, tr
from arknights_video_pipeline.gui.theme import (
    Space,
)


def build_language_card(page) -> MaterialCard:
    """语言切换卡片（置顶）：下拉选择界面语言，立即生效"""
    card = MaterialCard(tr("settings.language.title"))
    page._tr_labels.append((card.set_title, "settings.language.title"))

    page._lang_combo = MaterialComboBox(colors=page._colors)
    page._lang_combo.setObjectName("settingsField")
    for code, display_name in i18n().available_languages():
        page._lang_combo.addItem(display_name, code)
    page._lang_combo.currentIndexChanged.connect(page._on_language_changed)
    page._lang_row = make_row(
        "",
        page._lang_combo,
        colors=page._colors,
        desc=tr("settings.language.desc"),
        wide=True,
        # 窄窗下与其它字段行一致：说明在上、下拉框占满宽度
        field=True,
    )
    page._tr_labels.append((page._lang_row.set_desc, "settings.language.desc"))
    card.add_widget(page._lang_row.container)
    return card

def build_theme_card(page) -> MaterialCard:
    card = MaterialCard(tr("settings.appearance.title"))
    page._tr_labels.append((card.set_title, "settings.appearance.title"))
    # 让卡片内所有内容靠上对齐，避免外观标题与下方控件之间
    # 出现大片空白（双列网格中两卡片同高时尤为明显）。
    card.set_content_alignment(Qt.AlignmentFlag.AlignTop)

    # ── 深色主题 ─────────────────────────────────────
    page._theme_switch = MaterialSwitch(checked=page._is_dark, colors=page._colors)
    page._theme_switch.toggled.connect(page._on_theme_toggled)
    page._theme_row = make_row(
        tr("settings.appearance.label"),
        page._theme_switch,
        colors=page._colors,
        desc=tr("settings.appearance.desc"),
        max_width=80,
    )
    page._tr_labels.append((page._theme_row.set_label, "settings.appearance.label"))
    page._tr_labels.append((page._theme_row.set_desc, "settings.appearance.desc"))
    card.add_widget(page._theme_row.container)

    # ── 动态色彩（Material You）────────────────────────
    page._dynamic_switch = MaterialSwitch(
        checked=page._is_dynamic, colors=page._colors
    )
    page._dynamic_switch.toggled.connect(page._on_dynamic_color_toggled)
    page._dynamic_row = make_row(
        tr("settings.appearance.dynamic"),
        page._dynamic_switch,
        colors=page._colors,
        desc=tr("settings.appearance.dynamic_desc"),
        max_width=80,
    )
    page._tr_labels.append(
        (page._dynamic_row.set_label, "settings.appearance.dynamic")
    )
    page._tr_labels.append(
        (page._dynamic_row.set_desc, "settings.appearance.dynamic_desc")
    )
    card.add_widget(page._dynamic_row.container)

    # ── 种子色 ────────────────────────────────────────
    seed_control = QWidget()
    seed_control.setObjectName("transparentPane")
    seed_layout = QHBoxLayout(seed_control)
    seed_layout.setContentsMargins(0, 0, 0, 0)
    seed_layout.setSpacing(Space.M)
    seed_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    # 值 + 色块作为一个紧凑组靠右：色块右缘与上方开关右缘对齐
    seed_layout.addStretch(1)
    page._seed_value = QLabel(page._seed_color)
    page._seed_value.setFont(page._typo.body_medium)
    page._dim_labels.append(page._seed_value)
    seed_layout.addWidget(page._seed_value, 0)
    page._seed_swatch = ColorSwatchButton(page._seed_color, colors=page._colors)
    page._seed_swatch.setToolTip(tr("settings.appearance.seed_pick"))
    page._seed_swatch.clicked.connect(page._on_pick_seed_color)
    seed_layout.addWidget(page._seed_swatch, 0)

    page._seed_row = make_row(
        tr("settings.appearance.seed"),
        seed_control,
        colors=page._colors,
        max_width=160,
        wide=True,
        field=True,
        align_end=True,
    )
    page._tr_labels.append((page._seed_row.set_label, "settings.appearance.seed"))
    card.add_widget(page._seed_row.container)

    return card

def build_config_card(page) -> MaterialCard:
    card = MaterialCard(tr("settings.config.title"))
    page._tr_labels.append((card.set_title, "settings.config.title"))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)

    page._config_desc = QLabel(tr("settings.config.desc"))
    page._config_desc.setFont(page._typo.body_small)
    page._config_desc.setWordWrap(True)
    page._dim_labels.append(page._config_desc)
    page._tr_labels.append((page._config_desc.setText, "settings.config.desc"))
    layout.addWidget(page._config_desc)

    # 复选框网格（容器，以便在窄屏下重新排列为单列）
    page._config_checkboxes: dict[str, MaterialCheckBox] = {}
    page._checkbox_grid = QGridLayout()
    page._checkbox_grid.setHorizontalSpacing(Space.XL)
    page._checkbox_grid.setVerticalSpacing(Space.S)
    for key, title_key, filename in page.CONFIG_TYPES:
        # 传入当前主题 colors，避免 MaterialCheckBox 默认使用浅色
        # MaterialColors.light() 导致首次进入深色模式时 indicator
        # 保持白色的问题
        cb = MaterialCheckBox(tr(title_key), colors=page._colors)
        # 文件名放进 tooltip：完整 "标题 · path/to/file.json" 在窄卡片里
        # 会顶到卡片边缘，读起来也更噪声
        cb.setToolTip(filename)
        cb.toggled.connect(page._on_config_selection_changed)
        page._config_checkboxes[key] = cb
        page._checkbox_specs.append((cb, title_key, filename))
    page._reflow_checkbox_grid(two_col=False)
    layout.addLayout(page._checkbox_grid)

    # 动作区：状态文字在左，三个按钮在右并按 MD3 顺序排列：
    # 全选 → 取消全选（同为 text 次级操作）→ 生成默认配置（唯一 filled 主操作）。
    # 旧实现把批量操作与生成拆成两行，主操作孤立在下方；合并为一行后
    # 动作区遵循"次级操作在前、主操作最后"的卡片动作规范。
    page._action_buttons_container = QWidget()
    page._action_buttons_container.setObjectName("transparentPane")
    page._action_buttons_layout = QHBoxLayout(page._action_buttons_container)
    page._action_buttons_layout.setContentsMargins(0, 0, 0, 0)
    # MD3 按钮间距 8dp
    page._action_buttons_layout.setSpacing(Space.S)

    page._select_all_btn = MaterialButton(
        tr("settings.config.select_all"), variant=MaterialButton.VARIANT_TEXT
    )
    page._clear_btn = MaterialButton(
        tr("settings.config.clear_all"), variant=MaterialButton.VARIANT_TEXT
    )
    page._generate_btn = MaterialButton(
        tr("settings.config.generate"), variant=MaterialButton.VARIANT_FILLED
    )
    page._tr_labels.append((page._select_all_btn.setText, "settings.config.select_all"))
    page._tr_labels.append((page._clear_btn.setText, "settings.config.clear_all"))
    page._tr_labels.append((page._generate_btn.setText, "settings.config.generate"))
    page._select_all_btn.clicked.connect(page._on_select_all)
    page._clear_btn.clicked.connect(page._on_clear_all)
    page._generate_btn.clicked.connect(page._on_generate)

    page._config_status = QLabel("")
    page._config_status.setFont(page._typo.body_small)
    page._config_status.setWordWrap(True)
    # 状态文字占左侧剩余空间，按钮组整体右对齐
    page._action_buttons_layout.addWidget(page._config_status, 1)
    page._action_buttons_layout.addWidget(page._select_all_btn)
    page._action_buttons_layout.addWidget(page._clear_btn)
    page._action_buttons_layout.addWidget(page._generate_btn)
    layout.addWidget(page._action_buttons_container)

    card.add_layout(layout)
    page._update_config_actions_state()
    return card

def build_advanced_toggle_card(page) -> MaterialCard:
    """高级选项开关卡片：MaterialSwitch 控制高级设置项的显隐。

    开关打开时，``_collapsible_content`` 容器内的所有高级卡片立即显示；
    关闭时立即隐藏且不占用布局空间。开关状态持久化到 ``gui.json``。
    """
    card = MaterialCard(tr("settings.advanced_toggle.title"))
    page._tr_labels.append((card.set_title, "settings.advanced_toggle.title"))

    page._advanced_switch = MaterialSwitch(checked=False, colors=page._colors)
    page._advanced_switch.toggled.connect(page._on_advanced_toggled)
    page._advanced_row = make_row(
        tr("settings.advanced_toggle.label"),
        page._advanced_switch,
        colors=page._colors,
        desc=tr("settings.advanced_toggle.desc"),
        max_width=80,
    )
    page._tr_labels.append(
        (page._advanced_row.set_label, "settings.advanced_toggle.label")
    )
    page._tr_labels.append(
        (page._advanced_row.set_desc, "settings.advanced_toggle.desc")
    )
    card.add_widget(page._advanced_row.container)
    return card

def build_advanced_card(page) -> MaterialCard:
    """全局设置卡片：Copilot 后端 / Output 路径（始终可见）+ MAA 路径 /
    统一超时/重试（两后端共用）/ 识别参数 / 日志级别 / 日志文件 /
    子配置文件路径（高级开关打开后可见）。MAA 路径仅在识别后端为 maa 时显示。"""
    card = MaterialCard(tr("settings.global.title"))
    page._tr_labels.append((card.set_title, "settings.global.title"))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    # 描述文本
    page._advanced_desc = QLabel(tr("settings.global.desc"))
    page._advanced_desc.setFont(page._typo.body_small)
    page._advanced_desc.setWordWrap(True)
    page._dim_labels.append(page._advanced_desc)
    page._tr_labels.append((page._advanced_desc.setText, "settings.global.desc"))
    layout.addWidget(page._advanced_desc)

    # Copilot 后端选择：recognition（默认，纯 Python）/ maa（需安装 MAA）
    row = build_combo_row(
        tr("settings.global.backend"), ["recognition", "maa"],
        default="recognition", colors=page._colors,
        on_changed=page._on_copilot_backend_changed,
    )
    layout.addWidget(row.widget)
    page._pipeline_field_rows["copilot_backend"] = row
    page._tr_labels.append((row.set_label, "settings.global.backend"))

    # MAA 路径（左侧标签 + 无浮动标签的路径字段）：仅后端为 maa 时显示
    page._maa_selector = FileSelector(
        mode=FileSelector.MODE_DIRECTORY,
        label=tr("settings.global.maa_path"),
        placeholder=tr("settings.global.maa_path_placeholder"),
        show_label=False,
    )
    page._maa_row = make_row(
        tr("settings.global.maa_path"), page._maa_selector,
        colors=page._colors, expanding=True, field=True,
    )
    page._maa_row.container.setVisible(False)
    layout.addWidget(page._maa_row.container)

    # Output 路径
    page._output_selector = FileSelector(
        mode=FileSelector.MODE_DIRECTORY,
        label=tr("settings.global.output"),
        placeholder=tr("settings.global.output_placeholder"),
        show_label=False,
    )
    page._output_row = make_row(
        tr("settings.global.output"), page._output_selector,
        colors=page._colors, expanding=True, field=True,
    )
    layout.addWidget(page._output_row.container)
    # 注册 selector 行标签 / placeholder 重翻译
    page._tr_labels.append((page._maa_row.set_label, "settings.global.maa_path"))
    page._tr_labels.append((page._maa_selector.set_placeholder, "settings.global.maa_path_placeholder"))
    page._tr_labels.append((page._output_row.set_label, "settings.global.output"))
    page._tr_labels.append((page._output_selector.set_placeholder, "settings.global.output_placeholder"))

    # 将内部控件信号转发为公开信号，供 MainWindow 连接
    page._maa_selector.path_changed.connect(page.maa_path_changed)
    page._output_selector.path_changed.connect(page.output_dir_changed)

    card.add_layout(layout)

    # ── 高级字段容器（开关关闭时隐藏，不占用布局空间）──
    page._global_advanced_container = QWidget()
    page._global_advanced_container.setObjectName("transparentPane")
    adv_layout = QVBoxLayout(page._global_advanced_container)
    adv_layout.setContentsMargins(0, 0, 0, 0)
    adv_layout.setSpacing(Space.M)

    # 日志级别：左侧标签 + MD3 下拉框（自绘 chevron）
    page._log_level_combo = MaterialComboBox(colors=page._colors)
    page._log_level_combo.setObjectName("settingsField")
    page._log_level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
    page._log_level_row = make_row(
        tr("settings.global.log_level"), page._log_level_combo,
        colors=page._colors, wide=True, field=True,
    )
    page._tr_labels.append((page._log_level_row.set_label, "settings.global.log_level"))
    adv_layout.addWidget(page._log_level_row.container)

    page._log_level_combo.currentTextChanged.connect(page.log_level_changed)

    # 日志文件开关
    row = build_switch_row(
        tr("settings.global.log_to_file"), tr("settings.global.log_to_file_desc"),
        default=True, colors=page._colors,
        on_changed=page.log_to_file_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["log_to_file"] = row
    page._tr_labels.append((row.set_label, "settings.global.log_to_file"))
    page._tr_labels.append((row.set_desc, "settings.global.log_to_file_desc"))

    # 日志文件最大字节数
    row = build_int_row(
        tr("settings.global.log_max_bytes"), default=10485760,
        minimum=1024, maximum=1073741824, step=1024,
        colors=page._colors,
        on_changed=page.log_max_bytes_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["log_max_bytes"] = row
    page._tr_labels.append((row.set_label, "settings.global.log_max_bytes"))

    # 日志备份数
    row = build_int_row(
        tr("settings.global.log_backup_count"), default=3,
        minimum=0, maximum=100, step=1,
        colors=page._colors,
        on_changed=page.log_backup_count_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["log_backup_count"] = row
    page._tr_labels.append((row.set_label, "settings.global.log_backup_count"))

    # Copilot 超时（秒）：recognition/maa 两后端共用的统一超时
    # （默认值与 core/config.py PIPELINE_DEFAULTS 的 2400 统一）
    row = build_int_row(
        tr("settings.global.copilot_timeout"), default=2400,
        minimum=10, maximum=7200, step=10,
        colors=page._colors,
        on_changed=page.copilot_timeout_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["copilot_timeout_seconds"] = row
    page._tr_labels.append((row.set_label, "settings.global.copilot_timeout"))

    # Copilot 识别尝试次数（含首次）：recognition/maa 两后端共用。
    # 语义为"总尝试次数"（1=不重试）；minimum=1 与流水线的兜底语义对齐
    # （<1 时流水线按 1 次执行并告警）。
    row = build_int_row(
        tr("settings.global.copilot_retries"), default=1,
        minimum=1, maximum=10, step=1,
        colors=page._colors,
        on_changed=page.copilot_max_retries_changed.emit,
        desc=tr("settings.global.copilot_retries_desc"),
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["copilot_max_retries"] = row
    page._tr_labels.append((row.set_label, "settings.global.copilot_retries"))
    page._tr_labels.append(
        (row.set_desc, "settings.global.copilot_retries_desc")
    )

    # recognition 识别参数小节标题
    rec_title = QLabel(tr("settings.global.recognition_title"))
    # 卡片内小节标题统一 title_small（14/500）；卡片标题才是 title_medium
    rec_title.setFont(page._typo.title_small)
    rec_title.setStyleSheet("border: none; background: transparent;")
    adv_layout.addWidget(rec_title)
    page._tr_labels.append((rec_title.setText, "settings.global.recognition_title"))

    # OCR 来源：maamodel（默认，使用 MAA 模型）/ default
    row = build_combo_row(
        tr("settings.global.ocr_source"), ["maamodel", "default"],
        default="maamodel", colors=page._colors,
        on_changed=page.ocr_source_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["ocr_source"] = row
    page._tr_labels.append((row.set_label, "settings.global.ocr_source"))

    # 识别分辨率（宽x高）
    row = build_string_row(
        tr("settings.global.resolution"), default="1280x720",
        colors=page._colors,
        on_changed=page.resolution_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["resolution"] = row
    page._tr_labels.append((row.set_label, "settings.global.resolution"))

    # 关卡覆盖：空=自动识别，否则指定关卡 code/name/stageId
    row = build_string_row(
        tr("settings.global.stage_override"), default="",
        colors=page._colors,
        on_changed=page.stage_override_changed.emit,
        desc=tr("settings.global.stage_override_desc"),
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["stage_override"] = row
    page._tr_labels.append((row.set_label, "settings.global.stage_override"))
    page._tr_labels.append(
        (row.set_desc, "settings.global.stage_override_desc")
    )

    # 输出 video_time 扩展字段
    row = build_switch_row(
        tr("settings.global.with_video_time"),
        tr("settings.global.with_video_time_desc"),
        default=False, colors=page._colors,
        on_changed=page.with_video_time_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["with_video_time"] = row
    page._tr_labels.append((row.set_label, "settings.global.with_video_time"))
    page._tr_labels.append((row.set_desc, "settings.global.with_video_time_desc"))

    # 识别资源目录：空=用顶层 resource/
    row = build_path_row(
        tr("settings.global.resource_dir"), mode=FileSelector.MODE_DIRECTORY,
        colors=page._colors,
        on_changed=page.resource_dir_changed.emit,
    )
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["resource_dir"] = row
    page._tr_labels.append((row.set_label, "settings.global.resource_dir"))

    # Formation 配置文件路径
    row = build_path_row(
        tr("settings.global.formation_path"), mode=FileSelector.MODE_OPEN_FILE,
        colors=page._colors,
        on_changed=page.formation_path_changed.emit,
    )
    row.set_filter("JSON files (*.json);;All files (*.*)")
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["formation"] = row
    page._tr_labels.append((row.set_label, "settings.global.formation_path"))

    # Actions 配置文件路径
    row = build_path_row(
        tr("settings.global.actions_path"), mode=FileSelector.MODE_OPEN_FILE,
        colors=page._colors,
        on_changed=page.actions_path_changed.emit,
    )
    row.set_filter("JSON files (*.json);;All files (*.*)")
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["actions"] = row
    page._tr_labels.append((row.set_label, "settings.global.actions_path"))

    # Track 配置文件路径
    row = build_path_row(
        tr("settings.global.track_path"), mode=FileSelector.MODE_OPEN_FILE,
        colors=page._colors,
        on_changed=page.track_path_changed.emit,
    )
    row.set_filter("JSON files (*.json);;All files (*.*)")
    adv_layout.addWidget(row.widget)
    page._pipeline_field_rows["track"] = row
    page._tr_labels.append((row.set_label, "settings.global.track_path"))

    page._global_advanced_container.setVisible(False)
    card.add_widget(page._global_advanced_container)
    return card

def build_performance_card(page) -> MaterialCard:
    """性能配置卡片：多线程开关 + 最大并发数

    多线程开关启用后，批量处理将按 ``max_concurrent`` 上限并发派发
    PipelineWorker；关闭时保持完全串行（默认，避免 MAA 资源争用）。
    这两个控件由 SettingsPage 创建并通过公开信号/方法暴露，MainWindow
    连接到 ConfigProxy 写回，不在 Home 页持有，避免双源状态不同步。
    """
    card = MaterialCard(tr("settings.performance.title"))
    page._tr_labels.append((card.set_title, "settings.performance.title"))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    # 多线程开关行：左侧标题+说明，右侧 MaterialSwitch
    page._mt_switch = MaterialSwitch(checked=False, colors=page._colors)
    page._mt_switch.toggled.connect(page._on_multithreading_toggled)
    page._mt_row = make_row(
        tr("settings.performance.mt_label"), page._mt_switch,
        colors=page._colors, desc=tr("settings.performance.mt_desc"),
        max_width=80,
    )
    page._tr_labels.append((page._mt_row.set_label, "settings.performance.mt_label"))
    page._tr_labels.append((page._mt_row.set_desc, "settings.performance.mt_desc"))
    layout.addWidget(page._mt_row.container)

    # 最大并发数行：仅在多线程启用时可编辑；关闭时置灰
    page._conc_spin = QSpinBox()
    page._conc_spin.setObjectName("settingsField")
    page._conc_spin.setFont(page._typo.body_large)
    page._conc_spin.setRange(1, 16)
    page._conc_spin.setValue(1)
    page._conc_spin.setSingleStep(1)
    page._conc_spin.setEnabled(False)
    page._conc_spin.valueChanged.connect(page._on_max_concurrent_changed)
    page._conc_row = make_row(
        tr("settings.performance.max_concurrent"), page._conc_spin,
        colors=page._colors, max_width=160, wide=True, field=True,
        align_end=True,
    )
    page._tr_labels.append(
        (page._conc_row.set_label, "settings.performance.max_concurrent")
    )
    layout.addWidget(page._conc_row.container)

    card.add_layout(layout)
    return card

def build_ffmpeg_card(page) -> MaterialCard | None:
    """FFmpeg 路径配置卡片（仅 Windows）

    非 Windows 平台返回 None，不构建卡片。包含：
    - 启用自定义路径开关
    - FFmpeg 可执行文件所在目录选择器
    - "此功能仅支持 Windows 系统" 提示
    """
    if sys.platform != "win32":
        return None

    card = MaterialCard(tr("settings.ffmpeg.title"))
    page._tr_labels.append((card.set_title, "settings.ffmpeg.title"))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    # 描述 + Windows-only 提示
    page._ffmpeg_desc = QLabel(tr("settings.ffmpeg.desc"))
    page._ffmpeg_desc.setFont(page._typo.body_small)
    page._ffmpeg_desc.setWordWrap(True)
    page._dim_labels.append(page._ffmpeg_desc)
    layout.addWidget(page._ffmpeg_desc)
    page._tr_labels.append((page._ffmpeg_desc.setText, "settings.ffmpeg.desc"))

    page._ffmpeg_platform_hint = QLabel(tr("settings.ffmpeg.platform_hint"))
    page._ffmpeg_platform_hint.setFont(page._typo.body_small)
    page._ffmpeg_platform_hint.setWordWrap(True)
    page._dim_labels.append(page._ffmpeg_platform_hint)
    layout.addWidget(page._ffmpeg_platform_hint)
    page._tr_labels.append((page._ffmpeg_platform_hint.setText, "settings.ffmpeg.platform_hint"))

    # 启用开关行：左侧标题，右侧 MaterialSwitch
    page._ffmpeg_switch = MaterialSwitch(checked=False, colors=page._colors)
    page._ffmpeg_switch.toggled.connect(page._on_ffmpeg_custom_toggled)
    page._ffmpeg_row = make_row(
        tr("settings.ffmpeg.enable_label"), page._ffmpeg_switch,
        colors=page._colors, max_width=80,
    )
    page._tr_labels.append(
        (page._ffmpeg_row.set_label, "settings.ffmpeg.enable_label")
    )
    layout.addWidget(page._ffmpeg_row.container)

    # 路径选择器（目录模式，选择 ffmpeg.exe 所在目录）
    page._ffmpeg_selector = FileSelector(
        mode=FileSelector.MODE_DIRECTORY,
        label=tr("settings.ffmpeg.title"),
        placeholder=tr("settings.ffmpeg.placeholder"),
        show_label=False,
    )
    page._ffmpeg_selector.path_changed.connect(page._on_ffmpeg_path_changed)
    page._tr_labels.append((page._ffmpeg_selector.set_placeholder, "settings.ffmpeg.placeholder"))
    # 开关默认关闭时路径选择器禁用
    page._ffmpeg_selector.setEnabled(False)
    page._ffmpeg_path_row = make_row(
        tr("settings.ffmpeg.title"), page._ffmpeg_selector,
        colors=page._colors, expanding=True, field=True,
    )
    page._tr_labels.append(
        (page._ffmpeg_path_row.set_label, "settings.ffmpeg.title")
    )
    layout.addWidget(page._ffmpeg_path_row.container)

    card.add_layout(layout)
    return card

# ── 子配置卡片构建 ────────────────────────────────────

def build_track_card(page) -> MaterialCard:
    """Track 配置卡片：开始按钮识别相关参数（17 个字段）"""
    card = MaterialCard(tr("settings.track.title"))
    page._tr_labels.append((card.set_title, "settings.track.title"))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    desc = QLabel(tr("settings.track.desc"))
    desc.setFont(page._typo.body_medium)
    desc.setWordWrap(True)
    page._dim_labels.append(desc)
    layout.addWidget(desc)
    page._tr_labels.append((desc.setText, "settings.track.desc"))

    cn = "track"
    c = page._colors
    # 行注册闭包（控件加入 track 卡片主布局）
    add = page._make_row_registrar(layout, cn)

    add("track_mode", build_combo_row(
        tr("settings.track.track_mode"),
        items=["startbutton", "battlestart"],
        default="battlestart",
        colors=c,
        on_changed=page._on_track_mode_changed,
    ), "settings.track.track_mode")

    add("resource_dir", build_path_row(
        tr("settings.track.resource_dir"), mode=FileSelector.MODE_DIRECTORY, colors=c,
        on_changed=page._emit_sub(cn, "resource_dir")), "settings.track.resource_dir")
    add("match_threshold", build_float_row(
        tr("settings.track.match_threshold"), default=0.75, minimum=0.0, maximum=1.0,
        step=0.01, decimals=2, colors=c,
        on_changed=page._emit_sub(cn, "match_threshold")), "settings.track.match_threshold")
    add("scale_range", build_range_row(
        tr("settings.track.scale_range"), default_min=0.5, default_max=1.5,
        minimum=0.1, maximum=5.0, step=0.1, decimals=2, colors=c,
        on_changed=page._emit_sub(cn, "scale_range")), "settings.track.scale_range")
    add("scale_steps", build_int_row(
        tr("settings.track.scale_steps"), default=9, minimum=1, maximum=50, colors=c,
        on_changed=page._emit_sub(cn, "scale_steps")), "settings.track.scale_steps")
    add("detection_fps", build_int_row(
        tr("settings.track.detection_fps"), default=2, minimum=1, maximum=30, colors=c,
        on_changed=page._emit_sub(cn, "detection_fps")), "settings.track.detection_fps")
    add("detection_time_limit", build_int_row(
        tr("settings.track.detection_time_limit"), default=30, minimum=1, maximum=600, colors=c,
        on_changed=page._emit_sub(cn, "detection_time_limit")), "settings.track.detection_time_limit")
    add("auto_downscale", build_switch_row(
        tr("settings.track.auto_downscale"), default=True, colors=c,
        on_changed=page._emit_sub(cn, "auto_downscale")), "settings.track.auto_downscale")
    add("downscale_target_height", build_int_row(
        tr("settings.track.downscale_target_height"), default=720, minimum=240, maximum=2160, colors=c,
        on_changed=page._emit_sub(cn, "downscale_target_height")), "settings.track.downscale_target_height")
    add("min_consecutive_frames", build_int_row(
        tr("settings.track.min_consecutive_frames"), default=2, minimum=1, maximum=10, colors=c,
        on_changed=page._emit_sub(cn, "min_consecutive_frames")), "settings.track.min_consecutive_frames")
    add("use_grayscale", build_switch_row(
        tr("settings.track.use_grayscale"), default=True, colors=c,
        on_changed=page._emit_sub(cn, "use_grayscale")), "settings.track.use_grayscale")
    add("use_roi", build_switch_row(
        tr("settings.track.use_roi"), default=True, colors=c,
        on_changed=page._emit_sub(cn, "use_roi")), "settings.track.use_roi")
    add("roi_padding", build_int_row(
        tr("settings.track.roi_padding"), default=50, minimum=0, maximum=500, colors=c,
        on_changed=page._emit_sub(cn, "roi_padding")), "settings.track.roi_padding")
    add("roi_search_expand", build_float_row(
        tr("settings.track.roi_search_expand"), default=1.5, minimum=1.0, maximum=5.0,
        step=0.1, decimals=2, colors=c,
        on_changed=page._emit_sub(cn, "roi_search_expand")), "settings.track.roi_search_expand")
    add("early_stop_threshold", build_float_row(
        tr("settings.track.early_stop_threshold"), default=0.92, minimum=0.0, maximum=1.0,
        step=0.01, decimals=2, colors=c,
        on_changed=page._emit_sub(cn, "early_stop_threshold")), "settings.track.early_stop_threshold")
    add("max_workers", build_int_row(
        tr("settings.track.max_workers"), default=4, minimum=1, maximum=32, colors=c,
        on_changed=page._emit_sub(cn, "max_workers")), "settings.track.max_workers")
    add("debug_mode", build_switch_row(
        tr("settings.track.debug_mode"), default=True, colors=c,
        on_changed=page._emit_sub(cn, "debug_mode")), "settings.track.debug_mode")
    add("output_result", build_switch_row(
        tr("settings.track.output_result"), default=True, colors=c,
        on_changed=page._emit_sub(cn, "output_result")), "settings.track.output_result")

    # ── 进入战斗检测子区（track_mode=battlestart 时显示）──
    page._track_bs_section = QWidget()
    bs_layout = QVBoxLayout(page._track_bs_section)
    bs_layout.setContentsMargins(0, 0, 0, 0)
    bs_layout.setSpacing(Space.M)

    bs_title = page._make_section_title(tr("settings.track.battle_start.title"))
    bs_layout.addWidget(bs_title)
    page._tr_labels.append((bs_title.setText, "settings.track.battle_start.title"))

    # 行注册闭包（控件加入 battle_start 子区布局）
    add_bs = page._make_row_registrar(bs_layout, cn)

    add_bs("battle_start.time_limit", build_int_row(
        tr("settings.track.battle_start.time_limit"), default=30, minimum=1, maximum=600,
        colors=c,
        on_changed=page._emit_sub(cn, "battle_start.time_limit")),
        "settings.track.battle_start.time_limit")
    add_bs("battle_start.min_consecutive_frames", build_int_row(
        tr("settings.track.battle_start.min_consecutive_frames"), default=2, minimum=1, maximum=10,
        colors=c,
        on_changed=page._emit_sub(cn, "battle_start.min_consecutive_frames")),
        "settings.track.battle_start.min_consecutive_frames")
    add_bs("battle_start.debug_mode", build_switch_row(
        tr("settings.track.battle_start.debug_mode"), default=True, colors=c,
        on_changed=page._emit_sub(cn, "battle_start.debug_mode")),
        "settings.track.battle_start.debug_mode")

    layout.addWidget(page._track_bs_section)

    card.add_layout(layout)
    return card

def build_formation_card(page) -> MaterialCard:
    """Formation 配置卡片：编队文本显示选项（3 个布尔字段）"""
    card = MaterialCard(tr("settings.formation.title"))
    page._tr_labels.append((card.set_title, "settings.formation.title"))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    desc = QLabel(tr("settings.formation.desc"))
    desc.setFont(page._typo.body_medium)
    desc.setWordWrap(True)
    page._dim_labels.append(desc)
    layout.addWidget(desc)
    page._tr_labels.append((desc.setText, "settings.formation.desc"))

    cn = "formation"
    c = page._colors
    for field, label_key in [
        ("show_skill", "settings.formation.show_skill"),
        ("show_requirements", "settings.formation.show_requirements"),
        ("show_module", "settings.formation.show_module"),
    ]:
        row = build_switch_row(
            tr(label_key), default=False, colors=c,
            on_changed=page._emit_sub(cn, field))
        layout.addWidget(row.widget)
        page._register_sub_row(cn, field, row)
        page._tr_labels.append((row.set_label, label_key))

    card.add_layout(layout)
    return card

def build_actions_card(page) -> MaterialCard:
    """Actions 配置卡片：操作指令文本显示选项（8 个布尔字段）"""
    card = MaterialCard(tr("settings.actions.title"))
    page._tr_labels.append((card.set_title, "settings.actions.title"))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    desc = QLabel(tr("settings.actions.desc"))
    desc.setFont(page._typo.body_medium)
    desc.setWordWrap(True)
    page._dim_labels.append(desc)
    layout.addWidget(desc)
    page._tr_labels.append((desc.setText, "settings.actions.desc"))

    cn = "actions"
    c = page._colors
    for field, label_key, default in [
        ("show_skill", "settings.actions.show_skill", False),
        ("show_requirements", "settings.actions.show_requirements", False),
        ("show_module", "settings.actions.show_module", False),
        ("show_location", "settings.actions.show_location", False),
        ("show_direction", "settings.actions.show_direction", True),
        ("show_delay", "settings.actions.show_delay", False),
        ("show_conditions", "settings.actions.show_conditions", False),
        ("show_doc", "settings.actions.show_doc", False),
    ]:
        row = build_switch_row(
            tr(label_key), default=default, colors=c,
            on_changed=page._emit_sub(cn, field))
        layout.addWidget(row.widget)
        page._register_sub_row(cn, field, row)
        page._tr_labels.append((row.set_label, label_key))

    card.add_layout(layout)
    return card

def build_compose_main_card(page, style) -> MaterialCard:
    """Video Compose 主卡片：基础字段（始终可见）
    + 高级字段（字体/阴影/颜色等，开关打开后可见）。"""
    card = MaterialCard(tr("settings.compose.title", style=style))
    # 带 {style} 占位符：用 key=None + lambda 注册，_retranslate 时调用 setter()
    page._tr_labels.append((
        lambda s=style: card.set_title(tr("settings.compose.title", style=s)), None))
    layout = QVBoxLayout()
    layout.setSpacing(Space.M)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    desc = QLabel(tr("settings.compose.desc", style=style))
    desc.setFont(page._typo.body_medium)
    desc.setWordWrap(True)
    page._dim_labels.append(desc)
    layout.addWidget(desc)
    page._tr_labels.append((
        lambda s=style, w=desc: w.setText(tr("settings.compose.desc", style=s)), None))

    cn = style
    c = page._colors
    # 行注册闭包（控件加入 compose 卡片主布局）
    add = page._make_row_registrar(layout, cn)

    # 顶层字段
    add("output_width", build_int_row(
        tr("settings.compose.output_width"), default=1920, minimum=480, maximum=3840, colors=c,
        on_changed=page._emit_sub(cn, "output_width")), "settings.compose.output_width")
    add("output_height", build_int_row(
        tr("settings.compose.output_height"), default=1080, minimum=270, maximum=2160, colors=c,
        on_changed=page._emit_sub(cn, "output_height")), "settings.compose.output_height")

    if style == "style1":
        add("video_scale", build_float_row(
            tr("settings.compose.video_scale"), default=0.85, minimum=0.1, maximum=2.0,
            step=0.01, decimals=2, colors=c,
            on_changed=page._emit_sub(cn, "video_scale")), "settings.compose.video_scale")
        add("video_x", build_int_row(
            tr("settings.compose.video_x"), default=272, minimum=-1920, maximum=3840, colors=c,
            on_changed=page._emit_sub(cn, "video_x")), "settings.compose.video_x")
        add("video_y", build_int_row(
            tr("settings.compose.video_y"), default=47, minimum=-1080, maximum=2160, colors=c,
            on_changed=page._emit_sub(cn, "video_y")), "settings.compose.video_y")

    add("video_quality", build_combo_row(
        tr("settings.compose.video_quality"), items=["low", "middle", "high"], default="middle", colors=c,
        on_changed=page._emit_sub(cn, "video_quality")), "settings.compose.video_quality")

    # 文字叠加（text_overlay）子区域标题
    overlay_title = page._make_section_title(tr("settings.compose.overlay_title"))
    layout.addWidget(overlay_title)
    page._tr_labels.append((overlay_title.setText, "settings.compose.overlay_title"))

    tp = "text_overlay"
    add(f"{tp}.enabled", build_switch_row(
        tr("settings.compose.overlay_enabled"), default=True, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.enabled")), "settings.compose.overlay_enabled")
    add(f"{tp}.font_size", build_int_row(
        tr("settings.compose.font_size"), default=25 if style == "style1" else 45,
        minimum=8, maximum=300, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.font_size")), "settings.compose.font_size")
    add(f"{tp}.shadow_enabled", build_switch_row(
        tr("settings.compose.shadow_enabled"), default=True, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.shadow_enabled")), "settings.compose.shadow_enabled")

    if style == "style1":
        add(f"{tp}.text_x", build_int_row(
            tr("settings.compose.text_x"), default=50, minimum=-1920, maximum=3840, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.text_x")), "settings.compose.text_x")
        add(f"{tp}.text_y", build_int_row(
            tr("settings.compose.text_y"), default=240, minimum=-1080, maximum=2160, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.text_y")), "settings.compose.text_y")
        add(f"{tp}.subtitle_auto_fit", build_switch_row(
            tr("settings.compose.subtitle_auto_fit"), default=False, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.subtitle_auto_fit")), "settings.compose.subtitle_auto_fit")

    # 逐操作显示（map_overlay）子区域标题（仅 style1：地图操作序号 + 面板当前操作高亮）
    # 主区仅保留总开关；数字尺寸/字号/颜色与面板高亮等细项已迁至下方高级设置容器。
    if style == "style1":
        map_title = page._make_section_title(tr("settings.compose.map_overlay_title"))
        layout.addWidget(map_title)
        page._tr_labels.append((map_title.setText, "settings.compose.map_overlay_title"))

        mp = "map_overlay"
        add(f"{mp}.enabled", build_switch_row(
            tr("settings.compose.map_overlay_enabled"), default=False, colors=c,
            on_changed=page._emit_sub(cn, f"{mp}.enabled")), "settings.compose.map_overlay_enabled")

    card.add_layout(layout)

    # ── 高级字段容器（开关关闭时隐藏，不占用布局空间）──
    adv_container = QWidget()
    adv_container.setObjectName("transparentPane")
    adv_layout = QVBoxLayout(adv_container)
    adv_layout.setContentsMargins(0, 0, 0, 0)
    adv_layout.setSpacing(Space.M)

    # 行注册闭包（控件加入高级字段容器布局）
    add_adv = page._make_row_registrar(adv_layout, cn)

    # 高级字段按所属主分区加小标题：避免字体/阴影字段直接跟在
    # "逐操作显示"开关后面而看不出归属
    text_adv_title = page._make_section_title(
        tr("settings.compose.overlay_advanced_title")
    )
    adv_layout.addWidget(text_adv_title)
    page._tr_labels.append(
        (text_adv_title.setText, "settings.compose.overlay_advanced_title")
    )

    add_adv(f"{tp}.font", build_string_row(
        tr("settings.compose.font"), default="SOURCEHANSANSCN-HEAVY.OTF", colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.font")), "settings.compose.font")
    add_adv(f"{tp}.font_dir", build_path_row(
        tr("settings.compose.font_dir"), mode=FileSelector.MODE_DIRECTORY, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.font_dir")), "settings.compose.font_dir")
    add_adv(f"{tp}.font_scale", build_float_row(
        tr("settings.compose.font_scale"), default=1.0, minimum=0.1, maximum=5.0,
        step=0.1, decimals=2, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.font_scale")), "settings.compose.font_scale")
    add_adv(f"{tp}.fade_duration", build_float_row(
        tr("settings.compose.fade_duration"), default=0.5, minimum=0.0, maximum=5.0,
        step=0.1, decimals=2, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.fade_duration")), "settings.compose.fade_duration")
    add_adv(f"{tp}.shadow_offset_x", build_int_row(
        tr("settings.compose.shadow_offset_x"), default=2, minimum=-50, maximum=50, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.shadow_offset_x")), "settings.compose.shadow_offset_x")
    add_adv(f"{tp}.shadow_offset_y", build_int_row(
        tr("settings.compose.shadow_offset_y"), default=2, minimum=-50, maximum=50, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.shadow_offset_y")), "settings.compose.shadow_offset_y")
    add_adv(f"{tp}.shadow_blur", build_int_row(
        tr("settings.compose.shadow_blur"), default=4, minimum=0, maximum=50, colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.shadow_blur")), "settings.compose.shadow_blur")
    add_adv(f"{tp}.shadow_color", build_color_row(
        tr("settings.compose.shadow_color"), default="#000000", colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.shadow_color")), "settings.compose.shadow_color")
    add_adv(f"{tp}.text_color", build_color_row(
        tr("settings.compose.text_color"), default="#FFFFFF", colors=c,
        on_changed=page._emit_sub(cn, f"{tp}.text_color")), "settings.compose.text_color")

    if style == "style1":
        add_adv(f"{tp}.auto_fit_min_font_size", build_int_row(
            tr("settings.compose.auto_fit_min_font_size"), default=10, minimum=1, maximum=100, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.auto_fit_min_font_size")), "settings.compose.auto_fit_min_font_size")
        add_adv(f"{tp}.auto_fit_max_font_size", build_int_row(
            tr("settings.compose.auto_fit_max_font_size"), default=200, minimum=10, maximum=500, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.auto_fit_max_font_size")), "settings.compose.auto_fit_max_font_size")
        add_adv(f"{tp}.auto_fit_available_width", build_nullable_int_row(
            tr("settings.compose.auto_fit_available_width"), default=None,
            minimum=1, maximum=3840, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.auto_fit_available_width")), "settings.compose.auto_fit_available_width")
        # Actions 文本显示范围限定（null=不限）：文本块左上角固定为
        # (text_x, text_y)，右/下边界围成可显示区域——右边界控制换行，
        # 下边界控制截断（右侧不遮挡视频画面、下侧不遮挡 Tips）
        add_adv(f"{tp}.max_text_right", build_nullable_int_row(
            tr("settings.compose.max_text_right"), default=272,
            minimum=0, maximum=3840, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.max_text_right")), "settings.compose.max_text_right")
        add_adv(f"{tp}.max_text_bottom", build_nullable_int_row(
            tr("settings.compose.max_text_bottom"), default=865,
            minimum=0, maximum=2160, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.max_text_bottom")), "settings.compose.max_text_bottom")
    else:
        add_adv(f"{tp}.max_chars_per_line", build_int_row(
            tr("settings.compose.max_chars_per_line"), default=20, minimum=1, maximum=200, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.max_chars_per_line")), "settings.compose.max_chars_per_line")
        add_adv(f"{tp}.line_height", build_float_row(
            tr("settings.compose.line_height"), default=1.5, minimum=0.5, maximum=5.0,
            step=0.1, decimals=2, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.line_height")), "settings.compose.line_height")
        add_adv(f"{tp}.bottom_margin", build_int_row(
            tr("settings.compose.bottom_margin"), default=60, minimum=0, maximum=500, colors=c,
            on_changed=page._emit_sub(cn, f"{tp}.bottom_margin")), "settings.compose.bottom_margin")

    if style == "style1":
        map_adv_title = page._make_section_title(
            tr("settings.compose.map_overlay_advanced_title")
        )
        adv_layout.addWidget(map_adv_title)
        page._tr_labels.append(
            (map_adv_title.setText, "settings.compose.map_overlay_advanced_title")
        )

        # map_overlay 高级字段：数据驱动注册，字段清单与构建参数
        # 与原先的重复 add_adv 行逐一对应（行构建函数与键名完全一致）
        mp_fields: list[tuple[str, Callable[..., FieldRow], dict[str, Any]]] = [
            ("number_size_mode", build_combo_row, dict(
                label=tr("settings.compose.map_overlay_number_size_mode"),
                items=["approximate", "precise"], default="approximate")),
            ("resolution", build_string_row, dict(
                label=tr("settings.compose.map_overlay_resolution"),
                default="1280x720")),
            ("number_font_ratio", build_float_row, dict(
                label=tr("settings.compose.map_overlay_number_font_ratio"),
                default=0.5, minimum=0.1, maximum=1.0, step=0.05, decimals=2)),
            ("number_color", build_color_row, dict(
                label=tr("settings.compose.map_overlay_number_color"),
                default="#FFD700")),
            ("panel_highlight_enabled", build_switch_row, dict(
                label=tr("settings.compose.map_overlay_panel_highlight_enabled"),
                default=True)),
            ("panel_highlight_color", build_color_row, dict(
                label=tr("settings.compose.map_overlay_panel_highlight_color"),
                default="#FFD700")),
            ("number_shadow_enabled", build_switch_row, dict(
                label=tr("settings.compose.map_overlay_number_shadow_enabled"),
                default=True)),
            ("number_shadow_offset_x", build_int_row, dict(
                label=tr("settings.compose.map_overlay_number_shadow_offset_x"),
                default=2, minimum=-50, maximum=50)),
            ("number_shadow_offset_y", build_int_row, dict(
                label=tr("settings.compose.map_overlay_number_shadow_offset_y"),
                default=2, minimum=-50, maximum=50)),
            ("number_shadow_blur", build_int_row, dict(
                label=tr("settings.compose.map_overlay_number_shadow_blur"),
                default=4, minimum=0, maximum=50)),
            ("number_shadow_color", build_color_row, dict(
                label=tr("settings.compose.map_overlay_number_shadow_color"),
                default="#000000")),
            ("number_bg_enabled", build_switch_row, dict(
                label=tr("settings.compose.map_overlay_number_bg_enabled"),
                default=True)),
            ("number_bg_color", build_color_row, dict(
                label=tr("settings.compose.map_overlay_number_bg_color"),
                default="#000000")),
            ("number_bg_alpha", build_float_row, dict(
                label=tr("settings.compose.map_overlay_number_bg_alpha"),
                default=0.45, minimum=0.0, maximum=1.0, step=0.05, decimals=2)),
            ("number_padding", build_int_row, dict(
                label=tr("settings.compose.map_overlay_number_padding"),
                default=2, minimum=0, maximum=50)),
            ("number_min_font_size", build_int_row, dict(
                label=tr("settings.compose.map_overlay_number_min_font_size"),
                default=8, minimum=1, maximum=200)),
            ("panel_highlight_background", build_color_row, dict(
                label=tr("settings.compose.map_overlay_panel_highlight_background"),
                default="#000000")),
            ("panel_highlight_bg_alpha", build_float_row, dict(
                label=tr("settings.compose.map_overlay_panel_highlight_bg_alpha"),
                default=0.55, minimum=0.0, maximum=1.0, step=0.05, decimals=2)),
            ("panel_fade_duration", build_float_row, dict(
                label=tr("settings.compose.map_overlay_panel_fade_duration"),
                default=0.3, minimum=0.0, maximum=5.0, step=0.1, decimals=2)),
        ]
        for name, builder, kwargs in mp_fields:
            field_path = f"{mp}.{name}"
            kwargs["colors"] = c
            kwargs["on_changed"] = page._emit_sub(cn, field_path)
            add_adv(field_path, builder(**kwargs),
                    f"settings.compose.map_overlay_{name}")

    adv_container.setVisible(False)
    card.add_widget(adv_container)
    if style == "style1":
        page._compose_style1_advanced_container = adv_container
    else:
        page._compose_style2_advanced_container = adv_container
    return card
