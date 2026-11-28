"""
gui.components.settings_page - 设置页面

页面布局：页面头（标题 + 副标题）+ 卡片网格（宽屏双列 / 其余单列）。
卡片使用 ``surface_container_low`` + 1dp 描边（outlined 变体），
与主页 / 工具页 / 关于页保持同一套层级语言。

功能模块：
1. 外观（Appearance）：浅色 / 深色主题、动态色彩与种子色，即时生效；
2. 配置文件（Configuration files）：按类型选择并生成默认配置文件，
   与 CLI ``--init-config`` 行为一致，支持"全选"与"取消全选"。
3. 全局设置（Global）：Copilot 后端、MAA/Output 路径、识别参数与日志，
   这些控件由 MainWindow 共享读写，Home 页不再持有。

页面通过信号与 MainWindow 解耦：
- ``theme_change_requested(bool)``：请求切换主题（True=深色）；
- ``home_requested()``：请求返回主页。
"""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QBoxLayout,
    QDialog,
    QGridLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

# 复用 CLI 初始化入口（core.pipeline 的私有函数）：暂无公开等价物，
# ruff 默认规则不检查私有成员导入，故保留并注明原因
from arknights_video_pipeline.core.pipeline import _init_config
from arknights_video_pipeline.gui.components.material_card import MaterialCard
from arknights_video_pipeline.gui.components.material_checkbox import MaterialCheckBox
from arknights_video_pipeline.gui.components.material_color_picker import (
    ColorPickerDialog,
)
from arknights_video_pipeline.gui.components.page_header import PageHeader
from arknights_video_pipeline.gui.components.settings_row_builders import (
    FieldRow,
)
from arknights_video_pipeline.gui.i18n import i18n, tr
from arknights_video_pipeline.gui.theme import (
    BASELINE_SEED,
    Margin,
    MaterialColors,
    MaterialTypography,
    Space,
    WindowSizeClass,
    normalize_hex,
    set_text_color,
)
from arknights_video_pipeline.gui.theme.theme_controller import theme_controller


from arknights_video_pipeline.gui.components.settings_cards import (
    build_language_card,
    build_theme_card,
    build_config_card,
    build_advanced_toggle_card,
    build_advanced_card,
    build_performance_card,
    build_ffmpeg_card,
    build_track_card,
    build_formation_card,
    build_actions_card,
    build_compose_main_card,
)


class SettingsPage(QWidget):
    """设置页面：主题切换 + 配置文件生成，布局参考 Home 选项卡"""

    theme_change_requested = pyqtSignal(bool)  # True=深色
    home_requested = pyqtSignal()
    # 语言切换请求（参数：语言码 "zh-CN"/"en-US"）
    language_change_requested = pyqtSignal(str)
    # 配置文件重置完成信号（参数：成功生成的模块 key 列表）
    # MainWindow 监听后需重新加载磁盘配置并刷新 MAA/Output/Log level 等
    # 共享控件，确保关闭 GUI 时不会将重置前的旧值写回配置文件。
    config_reset = pyqtSignal(list)
    # 高级配置变更信号（供 MainWindow 连接到 ConfigProxy 写回）
    maa_path_changed = pyqtSignal(str)
    output_dir_changed = pyqtSignal(str)
    log_level_changed = pyqtSignal(str)
    # 性能配置变更信号（多线程开关 + 最大并发数）
    multithreading_changed = pyqtSignal(bool)
    max_concurrent_changed = pyqtSignal(int)
    # FFmpeg 路径配置变更信号（仅 Windows）
    ffmpeg_custom_changed = pyqtSignal(bool)
    ffmpeg_path_changed = pyqtSignal(str)
    # 新增 pipeline.json 字段变更信号
    log_to_file_changed = pyqtSignal(bool)
    log_max_bytes_changed = pyqtSignal(int)
    log_backup_count_changed = pyqtSignal(int)
    formation_path_changed = pyqtSignal(str)
    actions_path_changed = pyqtSignal(str)
    track_path_changed = pyqtSignal(str)
    # 子配置变更信号：(config_name, field_path, value)
    # config_name 为 "formation"/"actions"/"track"/"style1"/"style2"
    sub_config_changed = pyqtSignal(str, str, object)
    # Pipeline 配置变更信号（Copilot 后端 + recognition 识别参数）
    copilot_backend_changed = pyqtSignal(str)
    copilot_timeout_changed = pyqtSignal(int)
    copilot_max_retries_changed = pyqtSignal(int)
    ocr_source_changed = pyqtSignal(str)
    resolution_changed = pyqtSignal(str)
    stage_override_changed = pyqtSignal(str)
    with_video_time_changed = pyqtSignal(bool)
    resource_dir_changed = pyqtSignal(str)
    # 高级分区折叠状态变更信号（持久化到 gui.json）
    advanced_expanded_changed = pyqtSignal(bool)
    # 动态色彩（Material You）：开关与种子色（持久化到 gui.json）
    dynamic_color_changed = pyqtSignal(bool)
    seed_color_changed = pyqtSignal(str)

    # (module_key, 标题翻译 key, 文件名)
    CONFIG_TYPES: list[tuple[str, str, str]] = [
        ("pipeline", "settings.config_type.pipeline.title", "pipeline.json"),
        ("formation", "settings.config_type.formation.title", "formation.json"),
        ("actions", "settings.config_type.actions.title", "actions.json"),
        ("track", "settings.config_type.track.title", "track.json"),
        ("compose", "settings.config_type.compose.title", "video_compose/style1.json"),
        ("compose_style2", "settings.config_type.compose_style2.title", "video_compose/style2.json"),
        ("gui", "settings.config_type.gui.title", "gui.json"),
    ]

    def __init__(self, colors: MaterialColors | None = None,
                 is_dark: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsPage")
        # 显式开启 WA_StyledBackground，否则 QSS 中的 QWidget/QFrame 背景色
        # 不会被绘制到该页面上，导致页面与子卡片失去背景色（表现为透明或黑底）。
        # 主页 QWidget 默认携带此属性，故无需额外设置；为避免差异这里强制开启。
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 让页面宽度跟随外部 QScrollArea 视口（响应式所必需）：
        # 默认 sizeHint 可能被内部全宽按钮撑大，导致 QScrollArea 在窄窗口
        # 下出现横向裁切。这里 Preferred + horizontalStretch 让父级
        # 容器（QScrollArea）可以按视口宽度约束我们的宽度。
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self._colors = colors or theme_controller().colors()
        self._is_dark = is_dark
        self._typo = MaterialTypography()
        self._size_class = "expanded"
        # 配置复选框网格列数（页面宽 ≥640 时双列；卡片本身固定单列）
        self._checkbox_two_col: bool | None = None
        # 动态色彩（由 MainWindow 从 gui.json 回填）
        self._is_dynamic = True
        self._seed_color = BASELINE_SEED
        self._status_is_error = False
        # 配置文件卡的批量操作是否可用（运行流水线期间整体禁用）
        self._config_actions_enabled = True

        # 记录所有需要随主题刷新的辅助文本控件，便于统一更新颜色
        self._dim_labels: list[QLabel] = []
        # 子配置 FieldRow 注册表：(config_name, field_path) -> FieldRow
        self._sub_field_rows: dict[tuple[str, str], FieldRow] = {}
        # pipeline.json 新增字段的 FieldRow 注册表
        self._pipeline_field_rows: dict[str, FieldRow] = {}
        # 重翻译注册表：(setter, key_or_None)。key 为 str 时调用 setter(tr(key))；
        # key 为 None 时调用 setter()（setter 内部自行调用 tr，用于带占位符的文本）
        self._tr_labels: list[tuple[Callable[[str], None] | Callable[[], None], str | None]] = []
        # 配置文件复选框注册表：(checkbox, title_key, filename)，重翻译时重建 "标题 · 文件名"
        self._checkbox_specs: list[tuple[MaterialCheckBox, str, str]] = []

        self._build_ui()
        self._apply_colors()
        # 语言切换时刷新所有静态文本
        i18n().language_changed.connect(self._retranslate)
        # 订阅主题：字段行 / 卡片 / 辅助文字配色自动跟随
        theme_controller().theme_changed.connect(self.set_colors)

    # ── UI 构建 ──────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(
            Margin.EXPANDED, Margin.EXPANDED, Margin.EXPANDED, Margin.EXPANDED
        )
        root.setSpacing(Space.XXL)
        root.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Hero 区域（参考 Home：大标题 + 副标题 + 主按钮）
        root.addWidget(self._build_hero())

        # 始终可见卡片
        self._language_card = self._build_language_card()
        self._appearance_card = self._build_theme_card()
        self._config_card = self._build_config_card()
        self._advanced_card = self._build_advanced_card()
        self._ffmpeg_card = self._build_ffmpeg_card()  # 非 Windows 返回 None
        self._compose_style1_main_card = self._build_compose_main_card("style1")
        self._compose_style2_main_card = self._build_compose_main_card("style2")

        # 高级选项开关卡片（控制下方高级设置项的显隐）
        self._advanced_toggle_card = self._build_advanced_toggle_card()

        # 高级设置内容容器（开关关闭时隐藏，不占用布局空间）
        # 仅包含独立的 Track / Formation / Actions / Performance 卡片
        # 全局设置与 VideoCompose 的高级字段已内嵌到各自卡片中
        self._collapsible_content = QWidget()
        self._collapsible_content.setObjectName("transparentPane")
        collapsible_layout = QVBoxLayout(self._collapsible_content)
        collapsible_layout.setContentsMargins(0, 0, 0, 0)
        collapsible_layout.setSpacing(Space.XL)
        self._track_card = self._build_track_card()
        self._formation_card = self._build_formation_card()
        self._actions_card = self._build_actions_card()
        self._performance_card = self._build_performance_card()
        for card in (
            self._track_card, self._formation_card, self._actions_card,
            self._performance_card,
        ):
            if card is not None:
                collapsible_layout.addWidget(card)
        self._collapsible_content.setVisible(False)  # 默认收起

        # 卡片网格（宽屏双列 / 窄屏单列，由 _apply_grid_layout 统一排布）
        self._cards_grid = QGridLayout()
        self._cards_grid.setContentsMargins(0, 0, 0, 0)
        self._cards_grid.setSpacing(Space.XL)
        self._cards_grid.setColumnStretch(0, 1)
        self._cards_container = QWidget()
        self._cards_container.setObjectName("transparentPane")
        self._cards_container.setLayout(self._cards_grid)
        # 卡片宿主（QVBoxLayout: 卡片 + 底部 stretch）：
        # 卡片按列宽填满，同时保持顶部对齐而不是被拉伸到行高
        self._card_hosts: dict[int, QWidget] = {}
        root.addWidget(self._cards_container)
        self._apply_grid_layout()
        self._sync_checkbox_columns()

    def _sync_checkbox_columns(self) -> None:
        """配置复选框网格列数：页面足够宽时 2 列，否则单列

        设置页卡片本身固定单列（表单字段需要宽度）；复选框没有输入框，
        在宽卡片中双列排布可以缩短配置文件卡片的高度。
        """
        two = self.width() >= 640
        if two == self._checkbox_two_col:
            return
        self._checkbox_two_col = two
        self._reflow_checkbox_grid(two_col=two)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_checkbox_columns()

    def _make_section_title(self, text: str) -> QLabel:
        """卡片内小节标题（14/500，随主题刷新颜色）

        字体与字距走 QFont 而不是 widget 级 stylesheet：``_apply_colors``
        刷新 ``_dim_labels`` 时只重设 color，不会把 500 字重和字距覆盖掉。
        """
        label = QLabel(text)
        # title_small 自带 MD3 字距（0.1px），不再叠加手写的 0.5px
        label.setFont(self._typo.font("title_small"))
        label.setWordWrap(True)
        self._dim_labels.append(label)
        return label

    def _build_hero(self) -> QWidget:
        """页面头（与主页 / 工具页 / 关于页共用 PageHeader）"""
        self._header = PageHeader(
            tr("settings.hero_title"), tr("settings.subtitle"), colors=self._colors
        )
        self._tr_labels.append((self._header.set_title, "settings.hero_title"))
        self._tr_labels.append((self._header.set_subtitle, "settings.subtitle"))
        return self._header

    def _build_language_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_language_card。"""
        return build_language_card(self)

    def _build_theme_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_theme_card。"""
        return build_theme_card(self)

    def _build_config_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_config_card。"""
        return build_config_card(self)

    def _build_advanced_toggle_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_advanced_toggle_card。"""
        return build_advanced_toggle_card(self)

    def _build_advanced_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_advanced_card。"""
        return build_advanced_card(self)

    def _build_performance_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_performance_card。"""
        return build_performance_card(self)

    def _build_ffmpeg_card(self) -> MaterialCard | None:
        """卡片构建实现见 settings_cards.build_ffmpeg_card。"""
        return build_ffmpeg_card(self)

    def _emit_sub(self, config_name: str, field_path: str) -> Callable:
        """创建子配置变更回调，发射 sub_config_changed 信号"""
        def _emit(value: Any) -> None:
            self.sub_config_changed.emit(config_name, field_path, value)
        return _emit

    def _register_sub_row(self, config_name: str, field_path: str,
                          row: FieldRow) -> FieldRow:
        """注册子配置 FieldRow 到注册表，返回 row 以便链式调用"""
        self._sub_field_rows[(config_name, field_path)] = row
        return row

    def _make_row_registrar(self, layout: QBoxLayout,
                            config_name: str) -> Callable[[str, FieldRow, str], None]:
        """生成参数化行注册闭包，统一 add / add_bs / add_adv 重复写法。

        返回的闭包执行三件事：控件加入指定布局、登记到子配置行注册表、
        挂接重翻译条目。track / compose 各卡片（含 battle_start 子区与
        高级字段容器）均复用本工厂。
        """
        def register(field_path: str, row: FieldRow, label_key: str) -> None:
            layout.addWidget(row.widget)
            self._register_sub_row(config_name, field_path, row)
            self._tr_labels.append((row.set_label, label_key))
        return register

    def _on_track_mode_changed(self, mode: str) -> None:
        """识别模式切换：同步进入战斗检测子区显隐，并广播配置变更"""
        self.sub_config_changed.emit("track", "track_mode", mode)
        section = getattr(self, "_track_bs_section", None)
        if section is not None:
            section.setVisible(mode == "battlestart")

    def _build_track_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_track_card。"""
        return build_track_card(self)

    def _build_formation_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_formation_card。"""
        return build_formation_card(self)

    def _build_actions_card(self) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_actions_card。"""
        return build_actions_card(self)

    def _build_compose_main_card(self, style: str) -> MaterialCard:
        """卡片构建实现见 settings_cards.build_compose_main_card。"""
        return build_compose_main_card(self, style)

    def _card_host(self, card: QWidget) -> QWidget:
        """把卡片包进"卡片 + 底部伸缩"的宿主，按内容宽度填满并顶部对齐

        宿主垂直方向 Fixed：行高取卡片自身 sizeHint，避免 QGridLayout
        把多余高度分给某一行而在卡片下方形成异常空白。
        """
        host = self._card_hosts.get(id(card))
        if host is None:
            host = QWidget(self._cards_container)
            host.setObjectName("transparentPane")
            # 垂直 Fixed：行高取卡片自身的 sizeHint，避免 QGridLayout 把
            # 多出来的高度分配给某一行，在短卡片下方形成异常空白
            host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            host_layout = QVBoxLayout(host)
            host_layout.setContentsMargins(0, 0, 0, 0)
            host_layout.setSpacing(0)
            host_layout.addWidget(card)
            host_layout.addStretch(1)
            self._card_hosts[id(card)] = host
        return host

    def _apply_grid_layout(self) -> None:
        """设置页卡片固定单列

        设置项是表单而不是仪表盘：双列会把字段控件压到约 194dp，长文件名
        与路径被截断；同一行两张卡的高度差异还会让下一张通栏卡从较高卡片
        底部开始，看起来"卡片不对齐"。单列后所有卡片等宽，控件宽度足够，
        卡片之间只按顺序排列。
        """
        for i in reversed(range(self._cards_grid.count())):
            item = self._cards_grid.itemAt(i)
            if item and item.widget():
                self._cards_grid.removeWidget(item.widget())

        self._cards_grid.setColumnStretch(0, 1)
        r = 0
        for card in (
            self._language_card,
            self._appearance_card,
            self._advanced_card,
            self._ffmpeg_card,
            self._config_card,
            self._compose_style1_main_card,
            self._compose_style2_main_card,
            self._advanced_toggle_card,
            self._collapsible_content,
        ):
            if card is None:
                continue
            self._cards_grid.addWidget(
                self._card_host(card), r, 0, Qt.AlignmentFlag.AlignTop
            )
            r += 1

    def _reflow_checkbox_grid(self, two_col: bool) -> None:
        """根据可用宽度决定复选框网格是 1 列还是 2 列（统一列宽）"""
        for i in reversed(range(self._checkbox_grid.count())):
            item = self._checkbox_grid.itemAt(i)
            if item and item.widget():
                self._checkbox_grid.removeWidget(item.widget())
        cols = 2 if two_col else 1
        max_w = max(
            (cb.sizeHint().width() for cb in self._config_checkboxes.values()),
            default=0,
        )
        for i, cb in enumerate(self._config_checkboxes.values()):
            self._checkbox_grid.addWidget(
                cb, i // cols, i % cols,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            )
        for column in range(self._checkbox_grid.columnCount()):
            self._checkbox_grid.setColumnMinimumWidth(column, 0)
            self._checkbox_grid.setColumnStretch(column, 0)
        for column in range(cols):
            self._checkbox_grid.setColumnMinimumWidth(column, max_w)
        self._checkbox_grid.setColumnStretch(cols, 1)

    def _reflow_button_rows(self, vertical: bool) -> None:
        """窄屏下将动作区改为垂直堆叠：状态文本在上、按钮在右

        MD3 卡片动作区保持单行：次级操作在前，filled 主操作最后。
        """
        layout = getattr(self, "_action_buttons_layout", None)
        if layout is None:
            return
        widgets = (
            self._config_status,
            self._select_all_btn,
            self._clear_btn,
            self._generate_btn,
        )
        # 清空所有 item（含 widget 与 stretch），避免多次切换后残留
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)

        if vertical:
            layout.setDirection(QBoxLayout.Direction.TopToBottom)
            layout.addWidget(self._config_status)
            for button in widgets[1:]:
                layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignRight)
        else:
            layout.setDirection(QBoxLayout.Direction.LeftToRight)
            layout.addWidget(self._config_status, 1)
            for button in widgets[1:]:
                layout.addWidget(button)

    # ── 事件处理 ──────────────────────────────────────────

    def _on_language_changed(self, index: int) -> None:
        """语言下拉框变更：发射 language_change_requested 信号供 MainWindow 处理"""
        code = self._lang_combo.itemData(index)
        if code:
            self.language_change_requested.emit(code)

    def set_language(self, lang: str) -> None:
        """程序化设置下拉框选中项（阻塞信号，避免触发 language_change_requested 回写）

        供 MainWindow 在初始化或配置重置后同步下拉框状态。
        """
        idx = self._lang_combo.findData(lang)
        if idx >= 0:
            self._lang_combo.blockSignals(True)
            self._lang_combo.setCurrentIndex(idx)
            self._lang_combo.blockSignals(False)

    def _retranslate(self) -> None:
        """语言切换时刷新所有已注册的静态文本"""
        for setter, key in self._tr_labels:
            if key is None:
                setter()
            else:
                setter(tr(key))
        for cb, title_key, filename in self._checkbox_specs:
            cb.setText(tr(title_key))
            cb.setToolTip(filename)
        # 文案变长/变短后列宽会失效：按当前页宽重算 1/2 列与列最小宽度
        two = self.width() >= 640
        self._checkbox_two_col = two
        self._reflow_checkbox_grid(two_col=two)
        # 生成状态是按旧语言写入的动态文本，切换语言后清掉避免中英混排
        if getattr(self, "_config_status", None) is not None:
            self._config_status.clear()

    def _on_theme_toggled(self, dark: bool) -> None:
        self._is_dark = dark
        self.theme_change_requested.emit(dark)

    def _on_advanced_toggled(self, enabled: bool) -> None:
        # 开关切换时立即显示/隐藏所有高级设置容器：
        # 1. 全局设置卡片内的高级字段（日志/子配置路径）
        # 2. VideoCompose style1/style2 卡片内的高级字段（字体/阴影/颜色）
        # 3. 独立的 Track/Formation/Actions/Performance 卡片
        self._global_advanced_container.setVisible(enabled)
        self._compose_style1_advanced_container.setVisible(enabled)
        self._compose_style2_advanced_container.setVisible(enabled)
        self._collapsible_content.setVisible(enabled)
        self.advanced_expanded_changed.emit(enabled)

    def set_advanced_expanded(self, expanded: bool) -> None:
        """程序化设置开关状态（阻塞信号，避免触发 advanced_expanded_changed 回写）"""
        self._advanced_switch.blockSignals(True)
        try:
            self._advanced_switch.set_checked(expanded)
        finally:
            self._advanced_switch.blockSignals(False)
        # set_checked 不触发 toggled，需手动同步所有高级容器显隐
        self._global_advanced_container.setVisible(expanded)
        self._compose_style1_advanced_container.setVisible(expanded)
        self._compose_style2_advanced_container.setVisible(expanded)
        self._collapsible_content.setVisible(expanded)

    def _on_multithreading_toggled(self, enabled: bool) -> None:
        # 开关切换时同步并发数输入框的可用态：关闭时置灰
        self._conc_spin.setEnabled(enabled)
        self.multithreading_changed.emit(enabled)

    def _on_max_concurrent_changed(self, value: int) -> None:
        self.max_concurrent_changed.emit(value)

    def _on_copilot_backend_changed(self, backend: str) -> None:
        """Copilot 后端切换：转发信号并同步 MAA 路径行显隐（仅 maa 后端显示）"""
        self.copilot_backend_changed.emit(backend)
        self._maa_row.container.setVisible(backend == "maa")

    def _on_ffmpeg_custom_toggled(self, enabled: bool) -> None:
        # 开关切换时同步路径选择器可用态
        if getattr(self, "_ffmpeg_selector", None) is not None:
            self._ffmpeg_selector.setEnabled(enabled)
        self.ffmpeg_custom_changed.emit(enabled)

    def _on_ffmpeg_path_changed(self, path: str) -> None:
        self.ffmpeg_path_changed.emit(path)

    def _on_config_selection_changed(self, _checked: bool = False) -> None:
        """单个复选框变化：清掉过期的生成状态并刷新批量按钮可用态"""
        if getattr(self, "_config_status", None) is not None:
            self._config_status.clear()
        self._update_config_actions_state()

    def _update_config_actions_state(self) -> None:
        """按选中数量与运行态同步三个按钮

        - 全选：已全选时禁用（避免无意义的可点状态）
        - 清空：一个都未选时禁用
        - 生成：未选任何配置时禁用（代替点击后才报错）
        """
        if not hasattr(self, "_select_all_btn"):
            return
        enabled = getattr(self, "_config_actions_enabled", True)
        total = len(self._config_checkboxes)
        checked = sum(1 for cb in self._config_checkboxes.values() if cb.isChecked())
        self._select_all_btn.setEnabled(enabled and checked < total)
        self._clear_btn.setEnabled(enabled and checked > 0)
        self._generate_btn.setEnabled(enabled and checked > 0)

    def set_config_enabled(self, enabled: bool) -> None:
        """运行流水线期间禁用配置文件卡的整个批量操作区"""
        self._config_actions_enabled = bool(enabled)
        for cb in self._config_checkboxes.values():
            cb.setEnabled(self._config_actions_enabled)
        self._update_config_actions_state()

    def _on_select_all(self) -> None:
        if not self._config_actions_enabled:
            return
        for cb in self._config_checkboxes.values():
            cb.setChecked(True)
        self._config_status.clear()
        self._update_config_actions_state()

    def _on_clear_all(self) -> None:
        if not self._config_actions_enabled:
            return
        for cb in self._config_checkboxes.values():
            cb.setChecked(False)
        self._config_status.clear()
        self._update_config_actions_state()

    def _on_generate(self) -> None:
        if not self._config_actions_enabled:
            return
        selected = [k for k, cb in self._config_checkboxes.items() if cb.isChecked()]
        if not selected:
            self._set_status(tr("settings.config.status_none_selected"), error=True)
            return

        generated: list[str] = []
        failed: list[str] = []
        for key in selected:
            try:
                # _init_config 仅对未知模块抛 ValueError；此处 key 均来自
                # CONFIG_TYPES，合法。返回值是成功生成的文件路径列表；
                # 空列表表示导入失败被跳过。
                result = _init_config(key)
                if result:
                    generated.append(key)
                else:
                    failed.append(tr("settings.config.load_failed", key=key))
            except ValueError:
                failed.append(key)
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{key} ({exc})")

        if generated and not failed:
            self._set_status(
                tr("settings.config.status_generated", n=len(generated)), error=False
            )
            # 通知 MainWindow 重新加载磁盘配置并刷新 UI，避免 closeEvent
            # 中 save_all() 将重置前的旧值写回磁盘（撤销重置）。
            self.config_reset.emit(generated)
        elif generated and failed:
            self._set_status(
                tr("settings.config.status_partial",
                   generated=len(generated), failed=', '.join(failed)),
                error=True
            )
            # 部分成功：对已成功生成的配置同样需要刷新内存状态
            self.config_reset.emit(generated)
        else:
            self._set_status(
                tr("settings.config.status_all_failed", failed=', '.join(failed)),
                error=True
            )

    def _set_status(self, text: str, error: bool = False) -> None:
        self._status_is_error = error
        color = self._colors.error if error else self._colors.on_surface_variant
        self._config_status.setText(text)
        set_text_color(self._config_status, color)

    # ── 主题与状态同步 ────────────────────────────────────

    def set_colors(self, colors: MaterialColors) -> None:
        """主题切换时刷新页面所有颜色相关样式"""
        self._colors = colors
        self._theme_switch.set_colors(colors)
        self._dynamic_switch.set_colors(colors)
        self._seed_swatch.set_colors(colors)
        self._advanced_switch.set_colors(colors)
        self._mt_switch.set_colors(colors)
        if getattr(self, "_ffmpeg_switch", None) is not None:
            self._ffmpeg_switch.set_colors(colors)
        # 刷新所有子配置 FieldRow 的颜色
        for row in self._sub_field_rows.values():
            row.set_colors(colors)
        for row in self._pipeline_field_rows.values():
            row.set_colors(colors)
        self._apply_colors()
        # 状态文本颜色随主题刷新
        if self._config_status.text():
            color = self._colors.error if self._status_is_error else self._colors.on_surface_variant
            set_text_color(self._config_status, color)

    @property
    def colors(self) -> MaterialColors:
        """当前主题颜色（只读访问，修复 M12：避免外部直接访问 _colors 私有属性）"""
        return self._colors

    def set_dark(self, dark: bool) -> None:
        """同步开关状态（不发射信号，避免回环）"""
        self._is_dark = dark
        self._theme_switch.blockSignals(True)
        self._theme_switch.set_checked(dark)
        self._theme_switch.blockSignals(False)

    # ── 动态色彩（Material You）──────────────────────────

    def is_dynamic_color(self) -> bool:
        """当前动态色彩开关状态"""
        return self._is_dynamic

    def set_dynamic_color(self, enabled: bool) -> None:
        """同步动态色彩开关（不发射信号，避免回写配置）"""
        self._is_dynamic = bool(enabled)
        self._dynamic_switch.blockSignals(True)
        self._dynamic_switch.set_checked(bool(enabled))
        self._dynamic_switch.blockSignals(False)
        # 动态色彩关闭时种子色不参与推导，置灰但保留用户选择
        self._seed_swatch.setEnabled(bool(enabled))
        self._seed_value.setEnabled(bool(enabled))

    def seed_color(self) -> str:
        """当前种子色"""
        return self._seed_color

    def set_seed_color(self, color: str) -> None:
        """同步种子色（非法值忽略）"""
        try:
            normalized = normalize_hex(color)
        except ValueError:
            return
        self._seed_color = normalized
        self._seed_value.setText(normalized)
        self._seed_swatch.set_color(normalized)

    def _on_dynamic_color_toggled(self, enabled: bool) -> None:
        self._is_dynamic = enabled
        self._seed_swatch.setEnabled(enabled)
        self._seed_value.setEnabled(enabled)
        self.dynamic_color_changed.emit(enabled)

    def _on_pick_seed_color(self) -> None:
        dialog = ColorPickerDialog(
            initial=self._seed_color, colors=self._colors, parent=self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            text = dialog.get_color()
            if text:
                self.set_seed_color(text)
                self.seed_color_changed.emit(self._seed_color)

    # ── 高级配置控件公开访问 ────────────────────────────────

    def set_maa_path(self, path: str) -> None:
        """设置 MAA 路径（阻塞信号，避免触发 maa_path_changed 回写）"""
        self._maa_selector.set_path(path, block_signal=True)

    def set_output_dir(self, path: str) -> None:
        """设置 Output 路径（阻塞信号，避免触发 output_dir_changed 回写）"""
        self._output_selector.set_path(path, block_signal=True)

    def set_log_level(self, level: str) -> None:
        """设置日志级别（阻塞信号，避免触发 log_level_changed 回写）"""
        self._log_level_combo.blockSignals(True)
        try:
            index = self._log_level_combo.findText(level)
            if index >= 0:
                self._log_level_combo.setCurrentIndex(index)
        finally:
            self._log_level_combo.blockSignals(False)

    def set_advanced_enabled(self, enabled: bool) -> None:
        """启用/禁用所有高级配置控件（MAA/Output/Log level + 新增字段）"""
        self._maa_selector.setEnabled(enabled)
        self._output_selector.setEnabled(enabled)
        self._log_level_combo.setEnabled(enabled)
        for row in self._pipeline_field_rows.values():
            row.set_enabled(enabled)

    # ── 新增 pipeline.json 字段公开访问 ────────────────────

    def set_log_to_file(self, enabled: bool) -> None:
        row = self._pipeline_field_rows.get("log_to_file")
        if row:
            row.set_value(bool(enabled), block_signal=True)

    def set_log_max_bytes(self, value: int) -> None:
        row = self._pipeline_field_rows.get("log_max_bytes")
        if row:
            row.set_value(int(value), block_signal=True)

    def set_log_backup_count(self, value: int) -> None:
        row = self._pipeline_field_rows.get("log_backup_count")
        if row:
            row.set_value(int(value), block_signal=True)

    def set_formation_path(self, path: str) -> None:
        row = self._pipeline_field_rows.get("formation")
        if row:
            row.set_value(path or "", block_signal=True)

    def set_actions_path(self, path: str) -> None:
        row = self._pipeline_field_rows.get("actions")
        if row:
            row.set_value(path or "", block_signal=True)

    def set_track_path(self, path: str) -> None:
        row = self._pipeline_field_rows.get("track")
        if row:
            row.set_value(path or "", block_signal=True)

    # ── Pipeline 配置控件公开访问（Copilot 后端 + recognition 参数） ──

    def set_copilot_backend(self, backend: str) -> None:
        row = self._pipeline_field_rows.get("copilot_backend")
        if row:
            row.set_value(backend, block_signal=True)
        # 同步 MAA 路径行显隐（仅 maa 后端显示）
        self._maa_row.container.setVisible(backend == "maa")

    def set_copilot_timeout(self, value: int) -> None:
        row = self._pipeline_field_rows.get("copilot_timeout_seconds")
        if row:
            row.set_value(int(value), block_signal=True)

    def set_copilot_max_retries(self, value: int) -> None:
        row = self._pipeline_field_rows.get("copilot_max_retries")
        if row:
            row.set_value(int(value), block_signal=True)

    def set_ocr_source(self, value: str) -> None:
        row = self._pipeline_field_rows.get("ocr_source")
        if row:
            row.set_value(value, block_signal=True)

    def set_resolution(self, value: str) -> None:
        row = self._pipeline_field_rows.get("resolution")
        if row:
            row.set_value(value or "", block_signal=True)

    def set_stage_override(self, value: str) -> None:
        row = self._pipeline_field_rows.get("stage_override")
        if row:
            row.set_value(value or "", block_signal=True)

    def set_with_video_time(self, enabled: bool) -> None:
        row = self._pipeline_field_rows.get("with_video_time")
        if row:
            row.set_value(bool(enabled), block_signal=True)

    def set_resource_dir(self, path: str) -> None:
        row = self._pipeline_field_rows.get("resource_dir")
        if row:
            row.set_value(path or "", block_signal=True)

    # ── 子配置控件公开访问 ────────────────────────────────

    def load_sub_config_values(self, config_proxy: Any) -> None:
        """从 ConfigProxy 加载所有子配置值到 UI 控件（阻塞信号避免回写）"""
        for (config_name, field_path), row in self._sub_field_rows.items():
            value = config_proxy.get_sub(config_name, field_path)
            row.set_value(value, block_signal=True)
        # 同步识别模式相关的子区显隐
        mode = config_proxy.get_sub("track", "track_mode")
        section = getattr(self, "_track_bs_section", None)
        if section is not None:
            section.setVisible(mode == "battlestart")

    def set_sub_config_enabled(self, enabled: bool) -> None:
        """启用/禁用所有子配置控件（流水线运行期间调用）"""
        for row in self._sub_field_rows.values():
            row.set_enabled(enabled)

    # ── 性能配置控件公开访问 ────────────────────────────────

    def set_multithreading(self, enabled: bool) -> None:
        """设置多线程开关状态（阻塞信号，避免触发 multithreading_changed 回写）

        同步联动并发数输入框的可用态，与 _on_multithreading_toggled 行为一致。
        """
        self._mt_switch.blockSignals(True)
        try:
            self._mt_switch.set_checked(bool(enabled))
        finally:
            self._mt_switch.blockSignals(False)
        # set_checked 不触发 toggled，需手动同步输入框可用态
        self._conc_spin.setEnabled(bool(enabled))

    def set_max_concurrent(self, value: int) -> None:
        """设置最大并发数（阻塞信号，避免触发 max_concurrent_changed 回写）"""
        self._conc_spin.blockSignals(True)
        try:
            self._conc_spin.setValue(int(value))
        finally:
            self._conc_spin.blockSignals(False)

    def set_performance_enabled(self, enabled: bool) -> None:
        """启用/禁用性能配置控件（多线程开关/最大并发数）

        流水线运行期间调用以禁止修改并发参数（运行中改变不会影响已派发的批次）。
        """
        self._mt_switch.setEnabled(enabled)
        # 并发数输入框需同时受多线程开关状态约束：仅当开关启用且非运行态时可编辑
        self._conc_spin.setEnabled(enabled and self._mt_switch.is_checked())

    # ── FFmpeg 配置控件公开访问 ──────────────────────────

    def set_ffmpeg_custom(self, enabled: bool) -> None:
        """设置 FFmpeg 自定义开关状态（阻塞信号，避免触发回写）"""
        if getattr(self, "_ffmpeg_switch", None) is None:
            return  # 非 Windows 无此控件
        self._ffmpeg_switch.blockSignals(True)
        try:
            self._ffmpeg_switch.set_checked(bool(enabled))
        finally:
            self._ffmpeg_switch.blockSignals(False)
        # set_checked 不触发 toggled，需手动同步路径选择器可用态
        if getattr(self, "_ffmpeg_selector", None) is not None:
            self._ffmpeg_selector.setEnabled(bool(enabled))

    def set_ffmpeg_path(self, path: str) -> None:
        """设置 FFmpeg 路径（阻塞信号，避免触发回写）"""
        if getattr(self, "_ffmpeg_selector", None) is None:
            return
        self._ffmpeg_selector.set_path(path, block_signal=True)

    def set_ffmpeg_enabled(self, enabled: bool) -> None:
        """启用/禁用 FFmpeg 配置控件（流水线运行期间调用）"""
        if getattr(self, "_ffmpeg_switch", None) is None:
            return
        self._ffmpeg_switch.setEnabled(enabled)
        if getattr(self, "_ffmpeg_selector", None) is not None:
            self._ffmpeg_selector.setEnabled(
                enabled and self._ffmpeg_switch.is_checked()
            )

    def _apply_colors(self) -> None:
        # 注意：不要在此调用 self.setStyleSheet()，否则会覆盖整棵 widget tree
        # 的全局 QSS，导致 MaterialCard（白底圆角）与 MaterialButton 失去样式。
        # 页面整体背景由 QPalette::Window 统一绘制；
        # 辅助文本颜色走 QPalette（逐只 setStyleSheet 是主题切换的卡顿源之一）
        dim = self._colors.on_surface_variant
        for w in self._dim_labels:
            set_text_color(w, dim)
        # 同步刷新"重置配置文件"卡片内的复选框配色：MaterialCheckBox 在
        # 初始化时使用默认浅色主题（indicator fill = surface = 白），若不在
        # 主题切换时显式调用 set_colors()，深色模式下 indicator 会保持白色
        # 矩形块，与深色背景形成刺眼对比。
        for cb in getattr(self, "_config_checkboxes", {}).values():
            cb.set_colors(self._colors)
        # 高级卡片内 MAA / Output 文件选择器：同步主题色到
        # 内联样式（输入框 + 浏览按钮），确保与主页 Video/Background 一致
        for selector in (getattr(self, "_maa_selector", None),
                         getattr(self, "_output_selector", None)):
            if selector is not None:
                selector.set_colors(self._colors)
        # FFmpeg 卡片内文件选择器：同步主题色
        if getattr(self, "_ffmpeg_selector", None) is not None:
            self._ffmpeg_selector.set_colors(self._colors)
        # 同步刷新卡片背景色：MaterialCard 使用 paintEvent 自绘圆角背景，
        # 卡片背景由 CardFrame 自订阅主题信号；按钮为自绘组件，同样自动跟随，
        # 因此这里不再枚举卡片与按钮（历史实现每次新增卡片都要往清单里加一行）

    # ── 响应式 ────────────────────────────────────────────

    def set_size_class(self, size_class: str) -> None:
        """按 MD3 窗口尺寸类别调整页边距、卡片列数与控件排布

        断点由 ``WindowSizeClass`` 统一提供（600 / 840），不再使用
        480 / 720 / 1000 三个页面私有魔数——否则窗口与页面各自判定，
        会出现"导航已收起、卡片还是双列"的错位。
        """
        if size_class == getattr(self, "_size_class", None):
            return
        self._size_class = size_class

        margin = Margin.page(size_class)
        root_layout = self.layout()
        if isinstance(root_layout, QVBoxLayout):
            root_layout.setContentsMargins(margin, margin, margin, margin)

        self._sync_checkbox_columns()
        self._reflow_button_rows(vertical=size_class == WindowSizeClass.COMPACT)

        header = getattr(self, "_header", None)
        if header is not None:
            header.set_size_class(size_class)

