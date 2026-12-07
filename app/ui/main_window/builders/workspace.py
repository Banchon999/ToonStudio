from PySide6 import QtCore, QtWidgets
from PySide6.QtCore import QSettings
from PySide6.QtGui import QIntValidator

from app.ui.dayu_widgets import dayu_theme
from app.ui.dayu_widgets.browser import MDragFileButton
from app.ui.dayu_widgets.button_group import MPushButtonGroup, MToolButtonGroup
from app.ui.dayu_widgets.check_box import MCheckBox
from app.ui.dayu_widgets.combo_box import MComboBox, MFontComboBox
from app.ui.dayu_widgets.divider import MDivider
from app.ui.dayu_widgets.label import MLabel
from app.ui.dayu_widgets.line_edit import MLineEdit
from app.ui.dayu_widgets.loading import MLoading
from app.ui.dayu_widgets.progress_bar import MProgressBar
from app.ui.dayu_widgets.push_button import MPushButton
from app.ui.dayu_widgets.radio_button import MRadioButton
from app.ui.dayu_widgets.slider import MSlider
from app.ui.dayu_widgets.text_edit import MTextEdit
from app.ui.dayu_widgets.tool_button import MToolButton
from app.ui.file_tree_panel import FileTreePanel
from app.ui.font_picker import PickerFontComboBox
from app.ui.layers_panel import LayersPanel
from app.ui.search_replace_panel import SearchReplacePanel
from app.ui.main_window.constants import supported_source_languages, supported_target_languages
from app.ui.main_window.editor_chrome import EditorStatusBar, GlossaryPeekPanel, style_step_buttons
from app.ui.dayu_widgets.qt import MIcon


class WorkspaceMixin:
    def _create_main_content(self):
        content_widget = QtWidgets.QWidget()

        header_layout = QtWidgets.QHBoxLayout()

        self.undo_tool_group = MToolButtonGroup(orientation=QtCore.Qt.Horizontal, exclusive=True)
        undo_tools = [
            {"svg": "undo.svg", "checkable": False, "tooltip": self.tr("Undo")},
            {"svg": "redo.svg", "checkable": False, "tooltip": self.tr("Redo")},
        ]
        self.undo_tool_group.set_button_list(undo_tools)

        button_config_list = [
            {"text": self.tr("Detect"), "dayu_type": MPushButton.DefaultType, "enabled": False},
            {"text": self.tr("Recognize"), "dayu_type": MPushButton.DefaultType, "enabled": False},
            {"text": self.tr("Translate"), "dayu_type": MPushButton.DefaultType, "enabled": False},
            {"text": self.tr("Segment"), "dayu_type": MPushButton.DefaultType, "enabled": False},
            {"text": self.tr("Clean"), "dayu_type": MPushButton.DefaultType, "enabled": False},
            {"text": self.tr("Render"), "dayu_type": MPushButton.DefaultType, "enabled": False},
        ]

        self.hbutton_group = MPushButtonGroup()
        self.hbutton_group.set_dayu_size(dayu_theme.small)
        self.hbutton_group.set_button_list(button_config_list)
        self.hbutton_group.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        for button in self.hbutton_group.get_button_group().buttons():
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        self.progress_bar = MProgressBar().auto_color()
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)

        self.loading = MLoading().small()
        self.loading.setVisible(False)

        self.manual_radio = MRadioButton(self.tr("Manual"))
        self.manual_radio.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        self.automatic_radio = MRadioButton(self.tr("Automatic"))
        self.automatic_radio.setChecked(True)
        self.automatic_radio.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        # Smart Workflow: every step across all pages in the user's order,
        # skipping what a page already has (app/controllers/smart_workflow.py).
        self.smart_radio = MRadioButton(self.tr("Smart"))
        self.smart_radio.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.smart_radio.setToolTip(self.tr(
            "Run each step on every page, in the order you set, and skip the steps "
            "a page already has — your edits are never redone."))
        self.smart_settings_button = MToolButton().svg("smart-workflow.svg").icon_only()
        self.smart_settings_button.setToolTip(self.tr("Choose the Smart Workflow steps and their order"))
        self.smart_settings_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        self.webtoon_toggle = MToolButton()
        self.webtoon_toggle.set_dayu_svg("webtoon-toggle.svg")
        self.webtoon_toggle.huge()
        self.webtoon_toggle.setCheckable(True)
        self.webtoon_toggle.setToolTip(
            self.tr("Toggle Webtoon Mode. " "For comics that are read in long vertical strips")
        )
        self.webtoon_toggle.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        self.translate_button = MPushButton(self.tr("Translate All"))
        self.translate_button.setEnabled(True)
        self.translate_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.cancel_button = MPushButton(self.tr("Cancel"))
        self.cancel_button.setEnabled(True)
        self.cancel_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        # Many chapters, one after another (app/ui/chapter_queue_dialog.py).
        # Icon-only: a text button made the window's minimum width exceed
        # 1280 px (tests/test_editor_layout.py).
        self.chapter_queue_button = MToolButton().svg("chapter-queue.svg").icon_only()
        self.chapter_queue_button.setToolTip(self.tr(
            "Chapter Queue: translate many chapters one after another and come back to "
            "a project per chapter"))
        self.chapter_queue_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.batch_report_button = MPushButton(self.tr("Report"))
        self.batch_report_button.setEnabled(False)
        self.batch_report_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        self.layers_button = MToolButton().svg("layers.svg").icon_only()
        self.layers_button.setCheckable(True)
        self.layers_button.setToolTip(self.tr("Show the Layers panel"))
        self.layers_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        self.file_tree_button = MToolButton().svg("folder-open.svg").icon_only()
        self.file_tree_button.setCheckable(True)
        self.file_tree_button.setToolTip(self.tr("Group the pages by the folder they came from"))
        self.file_tree_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        # Top bar: the pipeline as a step bar (each step shows whether this
        # page has been through it), then mode and the batch run.
        style_step_buttons(self.hbutton_group)
        self.hbutton_group.setObjectName("toonStepBar")
        self.translate_button.set_dayu_type(MPushButton.PrimaryType)
        self.translate_button.setIcon(MIcon("run.svg", dayu_theme.on_primary_color))
        self.translate_button.setObjectName("toonRunButton")
        mode_switch = QtWidgets.QWidget()
        mode_switch.setObjectName("toonModeSwitch")
        mode_layout = QtWidgets.QHBoxLayout(mode_switch)
        mode_layout.setContentsMargins(8, 2, 8, 2)
        mode_layout.setSpacing(10)
        mode_layout.addWidget(self.manual_radio)
        mode_layout.addWidget(self.automatic_radio)
        mode_layout.addWidget(self.smart_radio)
        mode_layout.addWidget(self.smart_settings_button)

        header_layout.setContentsMargins(12, 6, 12, 6)
        header_layout.setSpacing(8)
        header_layout.addWidget(self.hbutton_group)
        header_layout.addWidget(self.loading)
        header_layout.addStretch()
        header_layout.addWidget(mode_switch)
        header_layout.addWidget(self.translate_button)
        header_layout.addWidget(self.cancel_button)
        header_layout.addWidget(self.chapter_queue_button)
        # Window ▾: show/hide each panel, or put them all back (Photoshop's Window menu).
        self.window_menu_button = MToolButton().svg("panels.svg").icon_only()
        self.window_menu_button.setToolTip(self.tr("Panels: show, hide or reset the panel windows"))
        self.window_menu_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.window_menu_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        header_layout.addWidget(self.window_menu_button)
        header_layout.addWidget(self.batch_report_button)

        self.search_panel = SearchReplacePanel(self)
        self.search_panel.setVisible(False)

        left_layout = QtWidgets.QVBoxLayout()
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.image_card_layout = QtWidgets.QVBoxLayout()
        self.image_card_layout.addStretch(1)

        self.page_list.setLayout(self.image_card_layout)

        self.file_tree_panel = FileTreePanel()
        self.file_tree_panel.setVisible(False)

        # The Layers panel lives in the inspector's Layers tab (below); the
        # layers button switches to that tab.
        self.layers_panel = LayersPanel()

        # Pages and the folder tree share the column; a splitter lets
        # whichever the user is working in take the space.
        left_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        left_splitter.addWidget(self.file_tree_panel)
        left_splitter.addWidget(self.page_list)
        left_splitter.setStretchFactor(0, 2)
        left_splitter.setStretchFactor(1, 2)

        left_layout.addWidget(left_splitter)
        left_layout.addWidget(self.search_panel)
        left_widget = QtWidgets.QWidget()
        left_widget.setLayout(left_layout)

        self.central_stack = QtWidgets.QStackedWidget()

        self.drag_browser = MDragFileButton(text=self.tr("Click or drag files here"), multiple=True)
        self.drag_browser.set_dayu_svg("attachment_line.svg")
        self.drag_browser.set_dayu_filters(
            [
                ".png",
                ".jpg",
                ".jpeg",
                ".webp",
                ".bmp",
                ".avif",
                ".zip",
                ".cbz",
                ".cbr",
                ".cb7",
                ".cbt",
                ".pdf",
                ".epub",
                ".ctpr",
                ".psd",
            ]
        )
        self.drag_browser.setToolTip(
            self.tr("Import Images, PDFs, Epubs or Comic Book Archive Files(cbr, cbz, etc)")
        )
        self.central_stack.addWidget(self.drag_browser)
        self.central_stack.addWidget(self.image_viewer)

        central_widget = QtWidgets.QWidget()
        central_layout = QtWidgets.QVBoxLayout(central_widget)
        central_layout.addWidget(self.central_stack)
        central_layout.setContentsMargins(10, 10, 10, 10)

        input_layout = QtWidgets.QHBoxLayout()

        s_combo_text_layout = QtWidgets.QVBoxLayout()
        self.s_combo = MComboBox().medium()
        self.s_combo.addItems([self.tr(lang) for lang in supported_source_languages])
        self.s_combo.setToolTip(self.tr("Source Language"))
        s_combo_text_layout.addWidget(self.s_combo)
        self.s_text_edit = MTextEdit()
        self.s_text_edit.setFixedHeight(120)
        s_combo_text_layout.addWidget(self.s_text_edit)
        input_layout.addLayout(s_combo_text_layout)

        t_combo_text_layout = QtWidgets.QVBoxLayout()
        self.t_combo = MComboBox().medium()
        self.t_combo.addItems([self.tr(lang) for lang in supported_target_languages])
        self.t_combo.setToolTip(self.tr("Target Language"))
        t_combo_text_layout.addWidget(self.t_combo)
        self.t_text_edit = MTextEdit()
        self.t_text_edit.setFixedHeight(120)
        t_combo_text_layout.addWidget(self.t_text_edit)
        input_layout.addLayout(t_combo_text_layout)

        text_render_layout = QtWidgets.QVBoxLayout()

        # The arrow opens the Photoshop-style font menu (app/ui/font_picker.py).
        self.font_dropdown = PickerFontComboBox().small()
        self.font_dropdown.setToolTip(self.tr("Font"))

        # Favourite fonts: a star that adds/removes the current font, and a
        # dropdown that jumps straight to one — so the handful you use are not
        # buried in the full system list every time.
        self.font_favourite_toggle = QtWidgets.QToolButton()
        self.font_favourite_toggle.setCheckable(True)
        self.font_favourite_toggle.setText("☆")  # ☆, becomes ★ when on
        self.font_favourite_toggle.setToolTip(self.tr("Add this font to favourites"))
        self.font_favourite_toggle.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.font_favourites_button = QtWidgets.QToolButton()
        self.font_favourites_button.setText("★▾")  # ★▾
        self.font_favourites_button.setToolTip(self.tr("Pick a favourite font"))
        self.font_favourites_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.font_favourites_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.font_favourites_menu = QtWidgets.QMenu(self.font_favourites_button)
        self.font_favourites_button.setMenu(self.font_favourites_menu)

        self.font_size_dropdown = MComboBox().small()
        self.font_size_dropdown.setToolTip(self.tr("Font Size"))
        self.font_size_dropdown.addItems(
            ["4", "6", "8", "9", "10", "11", "12", "14", "16", "18", "20", "22", "24", "28", "32", "36", "48", "72"]
        )
        self.font_size_dropdown.setCurrentText("12")
        self.font_size_dropdown.setFixedWidth(60)
        self.font_size_dropdown.set_editable(True)

        self.line_spacing_dropdown = MComboBox().small()
        self.line_spacing_dropdown.setToolTip(self.tr("Line Spacing"))
        self.line_spacing_dropdown.addItems(["1.0", "1.1", "1.2", "1.3", "1.4", "1.5"])
        self.line_spacing_dropdown.setFixedWidth(60)
        self.line_spacing_dropdown.set_editable(True)

        self.letter_spacing_dropdown = MComboBox().small()
        self.letter_spacing_dropdown.setToolTip(self.tr("Letter Spacing"))
        self.letter_spacing_dropdown.addItems(["0", "0.5", "1", "1.5", "2", "3", "4", "-0.5", "-1"])
        self.letter_spacing_dropdown.setFixedWidth(60)
        self.letter_spacing_dropdown.set_editable(True)

        self.horizontal_scale_dropdown = MComboBox().small()
        self.horizontal_scale_dropdown.setToolTip(self.tr(
            "Horizontal Scale (%): below 100 condenses the letters, so more fits on a line"))
        self.horizontal_scale_dropdown.addItems(["100", "95", "90", "85", "80", "75", "110", "120"])
        self.horizontal_scale_dropdown.setFixedWidth(60)
        self.horizontal_scale_dropdown.set_editable(True)

        self.font_dropdown.setMinimumWidth(120)

        settings = QSettings("ComicLabs", "ComicTranslate")
        settings.beginGroup("text_rendering")
        dflt_clr = settings.value("color", "#000000")
        dflt_outline_check = settings.value("outline", True, type=bool)
        settings.endGroup()

        self.block_font_color_button = QtWidgets.QPushButton()
        self.block_font_color_button.setToolTip(self.tr("Font Color"))
        self.block_font_color_button.setFixedSize(30, 30)
        self.block_font_color_button.setStyleSheet(f"background-color: {dflt_clr}; border: none; border-radius: 5px;")
        self.block_font_color_button.setProperty("selected_color", dflt_clr)

        self.alignment_tool_group = MToolButtonGroup(orientation=QtCore.Qt.Horizontal, exclusive=True)
        alignment_tools = [
            {"svg": "tabler--align-left.svg", "checkable": True, "tooltip": "Align Left"},
            {"svg": "tabler--align-center.svg", "checkable": True, "tooltip": "Align Center"},
            {"svg": "tabler--align-right.svg", "checkable": True, "tooltip": "Align Right"},
            {"svg": "tabler--align-justified.svg", "checkable": True, "tooltip": "Justify"},
        ]
        self.alignment_tool_group.set_button_list(alignment_tools)
        self.alignment_tool_group.set_dayu_checked(1)

        self.bold_button = self.create_tool_button(svg="bold.svg", checkable=True)
        self.bold_button.setToolTip(self.tr("Bold"))
        self.italic_button = self.create_tool_button(svg="italic.svg", checkable=True)
        self.italic_button.setToolTip(self.tr("Italic"))
        self.underline_button = self.create_tool_button(svg="underline.svg", checkable=True)
        self.underline_button.setToolTip(self.tr("Underline"))



        self.outline_checkbox = MCheckBox(self.tr("Outline"))
        self.outline_checkbox.setChecked(dflt_outline_check)

        self.outline_font_color_button = QtWidgets.QPushButton()
        self.outline_font_color_button.setToolTip(self.tr("Outline Color"))
        self.outline_font_color_button.setFixedSize(30, 30)
        self.outline_font_color_button.setStyleSheet("background-color: white; border: none; border-radius: 5px;")
        self.outline_font_color_button.setProperty("selected_color", "#ffffff")

        self.outline_width_dropdown = MComboBox().small()
        self.outline_width_dropdown.setFixedWidth(60)
        self.outline_width_dropdown.setToolTip(self.tr("Outline Width"))
        self.outline_width_dropdown.addItems(
            ["0.5", "0.75", "1.0", "1.15", "1.3", "1.4", "1.5", "2.0", "2.5", "3.0"]
        )
        self.outline_width_dropdown.set_editable(True)

        self.stroke_layers_button = MPushButton(self.tr("+ Strokes")).small()
        self.stroke_layers_button.setToolTip(self.tr(
            "Stack extra strokes outside the outline, e.g. white then black."
        ))



        self.shadow_checkbox = MCheckBox(self.tr("Shadow"))

        self.shadow_color_button = QtWidgets.QPushButton()
        self.shadow_color_button.setToolTip(self.tr("Shadow Color"))
        self.shadow_color_button.setFixedSize(30, 30)
        self.shadow_color_button.setStyleSheet("background-color: #000000; border: none; border-radius: 5px;")
        self.shadow_color_button.setProperty("selected_color", "#000000")

        self.shadow_offset_x_dropdown = MComboBox().small()
        self.shadow_offset_x_dropdown.setToolTip(self.tr("Shadow Offset X"))
        self.shadow_offset_x_dropdown.addItems(["0", "1", "2", "3", "4", "6", "8", "-2", "-4"])
        self.shadow_offset_x_dropdown.setCurrentText("4")
        self.shadow_offset_x_dropdown.setFixedWidth(60)
        self.shadow_offset_x_dropdown.set_editable(True)

        self.shadow_offset_y_dropdown = MComboBox().small()
        self.shadow_offset_y_dropdown.setToolTip(self.tr("Shadow Offset Y"))
        self.shadow_offset_y_dropdown.addItems(["0", "1", "2", "3", "4", "6", "8", "-2", "-4"])
        self.shadow_offset_y_dropdown.setCurrentText("4")
        self.shadow_offset_y_dropdown.setFixedWidth(60)
        self.shadow_offset_y_dropdown.set_editable(True)

        self.shadow_blur_dropdown = MComboBox().small()
        self.shadow_blur_dropdown.setToolTip(self.tr("Shadow Blur"))
        self.shadow_blur_dropdown.addItems(["0", "2", "4", "6", "8", "12", "16", "24"])
        self.shadow_blur_dropdown.setCurrentText("0")
        self.shadow_blur_dropdown.setFixedWidth(60)
        self.shadow_blur_dropdown.set_editable(True)

        self.shadow_opacity_dropdown = MComboBox().small()
        self.shadow_opacity_dropdown.setToolTip(self.tr("Shadow Opacity (%)"))
        self.shadow_opacity_dropdown.addItems(["100", "80", "63", "50", "35", "20"])
        self.shadow_opacity_dropdown.setCurrentText("63")
        self.shadow_opacity_dropdown.setFixedWidth(60)
        self.shadow_opacity_dropdown.set_editable(True)



        self.gradient_checkbox = MCheckBox(self.tr("Gradient"))
        self.gradient_checkbox.setToolTip(self.tr(
            "Fade the fill from the text colour to a second one, across the whole text."
        ))

        self.gradient_color_button = QtWidgets.QPushButton()
        self.gradient_color_button.setToolTip(self.tr("Gradient End Color"))
        self.gradient_color_button.setFixedSize(30, 30)
        self.gradient_color_button.setStyleSheet("background-color: #ffffff; border: none; border-radius: 5px;")
        self.gradient_color_button.setProperty("selected_color", "#ffffff")

        self.gradient_angle_dropdown = MComboBox().small()
        self.gradient_angle_dropdown.setToolTip(self.tr("Gradient Angle"))
        self.gradient_angle_dropdown.addItems(["0", "45", "90", "135", "180", "225", "270", "315"])
        self.gradient_angle_dropdown.setCurrentText("90")
        self.gradient_angle_dropdown.setFixedWidth(60)
        self.gradient_angle_dropdown.set_editable(True)

        curve_label = MLabel(self.tr("Curve"))
        curve_label.setToolTip(self.tr(
            "Bend the baseline into an arc: positive arches up, negative sags."
        ))
        self.curvature_dropdown = MComboBox().small()
        self.curvature_dropdown.setToolTip(self.tr("Text Curve"))
        self.curvature_dropdown.addItems(
            ["-100", "-75", "-50", "-25", "0", "25", "50", "75", "100"]
        )
        self.curvature_dropdown.setCurrentText("0")
        self.curvature_dropdown.setFixedWidth(60)
        self.curvature_dropdown.set_editable(True)

        self.perspective_button = MPushButton(self.tr("Perspective")).small()
        self.perspective_button.setCheckable(True)
        self.perspective_button.setToolTip(self.tr(
            "Drag a corner handle to move that corner on its own, or an edge handle to skew."
        ))
        self.reset_transform_button = MPushButton(self.tr("Reset")).small()
        self.reset_transform_button.setToolTip(self.tr("Remove the perspective and skew from the selected text."))

        self.warp_style_combo = MComboBox().small()
        self.warp_style_combo.setToolTip(self.tr("Warp Style"))
        for label, key in (
            (self.tr("Arc"), "arc"), (self.tr("Arch"), "arch"), (self.tr("Bulge"), "bulge"),
            (self.tr("Flag"), "flag"), (self.tr("Wave"), "wave"), (self.tr("Rise"), "rise"),
        ):
            self.warp_style_combo.addItem(label, key)
        self.warp_style_combo.setFixedWidth(96)


        style_label = MLabel(self.tr("Style"))
        self.style_preset_combo = MComboBox().small()
        self.style_preset_combo.setToolTip(self.tr(
            "Apply a saved text style to the selected text: font, colours, strokes, shadow and warp."
        ))
        self.style_preset_combo.setMinimumWidth(140)
        self.save_style_button = MPushButton(self.tr("Save…")).small()
        self.save_style_button.setToolTip(self.tr("Save the selected text's look as a new style."))
        self.delete_style_button = MPushButton(self.tr("Delete")).small()
        self.delete_style_button.setToolTip(self.tr("Delete the chosen style (built-in styles cannot be deleted)."))

        self._build_character_panel(text_render_layout, style_label, curve_label)

        self.pan_button = self.create_tool_button(svg="pan_tool.svg", checkable=True)
        self.pan_button.setToolTip(self.tr("Pan Image"))
        self.pan_button.clicked.connect(self.toggle_pan_tool)
        self.tool_buttons["pan"] = self.pan_button

        # One click to give the line to the other gender: ครับ↔ค่ะ, ผม↔ฉัน
        # (modules/utils/thai_particles.swap_gender).
        self.swap_particles_button = MPushButton("ครับ ⇄ ค่ะ").small()
        self.swap_particles_button.setToolTip(self.tr(
            "Say this line as the other gender: swaps ครับ/ค่ะ, นะครับ/นะคะ and ผม/ฉัน/ดิฉัน "
            "in the translation (Thai)"
        ))
        self.set_all_button = MPushButton(self.tr("Set for all"))
        self.set_all_button.setToolTip(
            self.tr("Sets the Source and Target Language on the current page for all pages")
        )


        self.box_button = self.create_tool_button(svg="select.svg", checkable=True)
        self.box_button.setToolTip(self.tr("Draw or Select Text Boxes"))
        self.box_button.clicked.connect(self.toggle_box_tool)
        self.tool_buttons["box"] = self.box_button

        self.type_text_button = self.create_tool_button(svg="type-text.svg", checkable=True)
        self.type_text_button.setToolTip(
            self.tr("Type your own text: click on the page to place a text box and start typing")
        )
        self.type_text_button.clicked.connect(self.toggle_type_text_tool)
        self.tool_buttons["type"] = self.type_text_button

        self.delete_button = self.create_tool_button(svg="trash_line.svg", checkable=False)
        self.delete_button.setToolTip(self.tr("Delete Selected Box"))

        self.clear_rectangles_button = self.create_tool_button(svg="clear-outlined.svg")
        self.clear_rectangles_button.setToolTip(self.tr("Remove all the Boxes on the Image"))

        self.draw_blklist_blks = self.create_tool_button(svg="gridicons--create.svg")
        self.draw_blklist_blks.setToolTip(
            self.tr(
                "Draws all the Text Blocks in the existing Text Block List\n"
                "back on the Image (for further editing)"
            )
        )


        self.change_all_blocks_size_dec = self.create_tool_button(svg="minus_line.svg")
        self.change_all_blocks_size_dec.setToolTip(self.tr("Reduce the size of all blocks"))

        self.change_all_blocks_size_diff = MLineEdit()
        self.change_all_blocks_size_diff.setFixedWidth(30)
        self.change_all_blocks_size_diff.setText("3")

        int_validator = QIntValidator()
        self.change_all_blocks_size_diff.setValidator(int_validator)
        self.change_all_blocks_size_diff.setAlignment(QtCore.Qt.AlignCenter)

        self.change_all_blocks_size_inc = self.create_tool_button(svg="add_line.svg")
        self.change_all_blocks_size_inc.setToolTip(self.tr("Increase the size of all blocks"))


        self.brush_button = self.create_tool_button(svg="brush-fill.svg", checkable=True)
        self.brush_button.setToolTip(self.tr("Draw Brush Strokes for Cleaning Image"))
        self.brush_button.clicked.connect(self.toggle_brush_tool)
        self.tool_buttons["brush"] = self.brush_button

        self.eraser_button = self.create_tool_button(svg="eraser_fill.svg", checkable=True)
        self.eraser_button.setToolTip(self.tr("Erase Brush Strokes"))
        self.eraser_button.clicked.connect(self.toggle_eraser_tool)
        self.tool_buttons["eraser"] = self.eraser_button

        self.paint_button = self.create_tool_button(svg="paint-brush.svg", checkable=True)
        self.paint_button.setToolTip(self.tr(
            "Paint over the page in a colour — to touch up what cleaning left behind.\n"
            "Alt+click picks a colour from the page. Stays inside the selection if there is one."
        ))
        self.paint_button.clicked.connect(self.toggle_paint_tool)
        self.tool_buttons["paint"] = self.paint_button

        self.restore_button = self.create_tool_button(svg="restore-brush.svg", checkable=True)
        self.restore_button.setToolTip(self.tr(
            "Brush the original page back where cleaning or painting went too far."
        ))
        self.restore_button.clicked.connect(self.toggle_restore_tool)
        self.tool_buttons["restore"] = self.restore_button

        self.fill_button = self.create_tool_button(svg="fill-bucket.svg", checkable=True)
        self.fill_button.setToolTip(self.tr(
            "Fill a flat area with the paint colour in one click — lettering inside it is left alone.\n"
            "Ctrl fills every area of that colour; Alt+click picks the colour."
        ))
        self.fill_button.clicked.connect(self.toggle_fill_tool)
        self.tool_buttons["fill"] = self.fill_button

        self.ai_brush_button = self.create_tool_button(svg="ai-brush.svg", checkable=True)
        self.ai_brush_button.setToolTip(self.tr(
            "Paint over anything to remove it with the inpainter, right away — no Clean step."
        ))
        self.ai_brush_button.clicked.connect(self.toggle_ai_brush_tool)
        self.tool_buttons["aibrush"] = self.ai_brush_button

        self.clone_button = self.create_tool_button(svg="clone-stamp.svg", checkable=True)
        self.clone_button.setToolTip(self.tr(
            "Clone stamp: paint the page with a copy of another part of it.\n"
            "Alt+click where to copy from, then paint."
        ))
        self.clone_button.clicked.connect(self.toggle_clone_tool)
        self.tool_buttons["clone"] = self.clone_button

        self.heal_button = self.create_tool_button(svg="heal-brush.svg", checkable=True)
        self.heal_button.setToolTip(self.tr(
            "Healing brush: like the clone stamp, but the copy takes on the brightness "
            "and colour around where you paint.\n"
            "Alt+click where to copy from, then paint."
        ))
        self.heal_button.clicked.connect(self.toggle_heal_tool)
        self.tool_buttons["heal"] = self.heal_button

        self.spot_heal_button = self.create_tool_button(svg="spot-heal.svg", checkable=True)
        self.spot_heal_button.setToolTip(self.tr(
            "Spot healing brush: paint over a mark and it is filled with texture\n"
            "found nearby (screentone, hatching, artwork), in the colour around it.\n"
            "No source to choose, no AI model. For a mark across the edge of a shape,\n"
            "the AI inpaint brush rebuilds the edge better."
        ))
        self.spot_heal_button.clicked.connect(self.toggle_spot_heal_tool)
        self.tool_buttons["spotheal"] = self.spot_heal_button

        self.eyedropper_button = self.create_tool_button(svg="eyedropper.svg", checkable=True)
        self.eyedropper_button.setToolTip(self.tr("Pick the paint colour from the page."))
        self.eyedropper_button.clicked.connect(self.toggle_eyedropper_tool)
        self.tool_buttons["eyedropper"] = self.eyedropper_button

        self.marquee_button = self.create_tool_button(svg="select-rect.svg", checkable=True)
        self.marquee_button.setToolTip(self.tr(
            "Select a rectangle: drag across the area.\n"
            "Shift adds to the selection, Alt takes away; a click without dragging deselects."
        ))
        self.marquee_button.clicked.connect(self.toggle_marquee_tool)
        self.tool_buttons["marquee"] = self.marquee_button

        self.balloon_button = self.create_tool_button(svg="select-balloon.svg", checkable=True)
        self.balloon_button.setToolTip(self.tr(
            "Select a speech bubble with one click: its inside and its lettering, "
            "never its outline.\n"
            "Works best after Detect, which finds where each bubble ends.\n"
            "Shift adds to the selection, Alt takes away."
        ))
        self.balloon_button.clicked.connect(self.toggle_balloon_tool)
        self.tool_buttons["balloon"] = self.balloon_button

        self.wand_button = self.create_tool_button(svg="wand.svg", checkable=True)
        self.wand_button.setToolTip(self.tr(
            "Select a whole region with one click — the inside of a bubble, a "
            "panel gutter, a flat area behind a sound effect.\n"
            "Hold Ctrl to take every region of that colour on the page at once;\n"
            "Shift adds to the selection, Alt takes away."
        ))
        self.wand_button.clicked.connect(self.toggle_wand_tool)
        self.tool_buttons["wand"] = self.wand_button

        self.lasso_button = self.create_tool_button(svg="lasso.svg", checkable=True)
        self.lasso_button.setToolTip(self.tr(
            "Draw around an irregular shape a round brush cannot follow.\n"
            "Drag to trace it freehand, or click corner to corner for straight edges.\n"
            "Double-click or press Enter to close it; Escape to start over.\n"
            "Shift adds to the selection, Alt takes away."
        ))
        self.lasso_button.clicked.connect(self.toggle_lasso_tool)
        self.tool_buttons["lasso"] = self.lasso_button

        self.clear_brush_strokes_button = self.create_tool_button(svg="clear-outlined.svg")
        self.clean_balloons_button = self.create_tool_button(svg="clean-balloons.svg")
        self.clean_balloons_button.setToolTip(self.tr(
            "Clean white balloons: paint over the lettering of every plain white speech bubble "
            "on this page, in one step and without the AI.\n"
            "Runs Detect first if the page has not been detected. Bubbles that are not plain "
            "white are skipped."
        ))
        self.clear_brush_strokes_button.setToolTip(self.tr("Remove all the brush strokes on the Image"))


        self.brush_eraser_slider = MSlider()
        self.brush_eraser_slider.setMinimum(1)
        self.brush_eraser_slider.setMaximum(100)
        self.brush_eraser_slider.setValue(10)
        self.brush_eraser_slider.setToolTip(self.tr("Brush/Eraser Size Slider"))
        self.brush_eraser_slider.valueChanged.connect(self.set_brush_eraser_size)

        # --- Tool rail: every canvas tool, grouped, down the left edge. ---
        # The tools scroll when the window is shorter than they are; the panel
        # toggles at the bottom stay put. Without the scroll area the rail's
        # height alone set the window's minimum height (over 900 px), so the
        # window could not fit a laptop screen.
        tool_rail = QtWidgets.QWidget()
        tool_rail.setObjectName("toonToolRail")
        rail_frame = QtWidgets.QVBoxLayout(tool_rail)
        rail_frame.setContentsMargins(0, 0, 0, 8)
        rail_frame.setSpacing(4)
        rail_tools = QtWidgets.QWidget()
        rail_tools.setObjectName("toonToolRailTools")
        rail = QtWidgets.QVBoxLayout(rail_tools)
        # Narrow side margins leave room for a scroll bar inside 52 px.
        rail.setContentsMargins(3, 8, 3, 4)
        rail.setSpacing(4)
        rail_scroll = self.tool_rail_scroll = QtWidgets.QScrollArea()
        rail_scroll.setObjectName("toonToolRailScroll")
        rail_scroll.setWidgetResizable(True)
        rail_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        rail_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rail_scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        rail_scroll.setWidget(rail_tools)
        rail_frame.addWidget(rail_scroll, 1)
        groups = (
            (self.pan_button, self.box_button, self.type_text_button),
            (self.brush_button, self.eraser_button),
            (self.paint_button, self.fill_button, self.ai_brush_button, self.clone_button,
             self.heal_button, self.spot_heal_button, self.restore_button, self.eyedropper_button),
            (self.marquee_button, self.balloon_button, self.wand_button, self.lasso_button),
            (self.clean_balloons_button, self.delete_button, self.clear_rectangles_button,
             self.draw_blklist_blks, self.clear_brush_strokes_button),
        )
        for index, group in enumerate(groups):
            if index:
                rail.addWidget(_rail_divider())
            for button in group:
                _rail_button(button)
                rail.addWidget(button, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        rail.addStretch(1)
        rail_frame.addWidget(_rail_divider(), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        for button in (self.file_tree_button, self.layers_button, self.webtoon_toggle):
            _rail_button(button)
            rail_frame.addWidget(button, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        tool_rail.setFixedWidth(52)

        # --- Options bar above the canvas: the settings of the active tools. ---
        options_bar = QtWidgets.QWidget()
        options_bar.setObjectName("toonOptionsBar")
        # Never let the bar's contents set the window's minimum width: on a
        # narrow screen it is clipped, rather than the window growing off-screen.
        options_bar.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        options = QtWidgets.QHBoxLayout(options_bar)
        options.setContentsMargins(12, 4, 12, 4)
        options.setSpacing(8)
        box_label = MLabel(self.tr("Box size"))
        box_label.setObjectName("toonOptionLabel")
        self.box_options = QtWidgets.QWidget()
        box_row = QtWidgets.QHBoxLayout(self.box_options)
        box_row.setContentsMargins(0, 0, 18, 0)
        box_row.setSpacing(8)
        box_row.addWidget(box_label)
        box_row.addWidget(self.change_all_blocks_size_dec)
        box_row.addWidget(self.change_all_blocks_size_diff)
        box_row.addWidget(self.change_all_blocks_size_inc)
        options.addWidget(self.box_options)
        # The rest of the bar follows the active tool: the brush size for the
        # brush and eraser, the selection controls for the selection tools (or
        # while something is selected). Everything at once is wider than the
        # canvas column, and a layout that cannot fit widens the whole window.
        self.brush_options = QtWidgets.QWidget()
        brush_row = QtWidgets.QHBoxLayout(self.brush_options)
        brush_row.setContentsMargins(0, 0, 0, 0)
        brush_row.setSpacing(8)
        brush_label = MLabel(self.tr("Brush size"))
        brush_label.setObjectName("toonOptionLabel")
        brush_row.addWidget(brush_label)
        # The slider is what gives way when the canvas column is narrow, never
        # a label: 180 px when there is room, down to 72.
        self.brush_eraser_slider.setMinimumWidth(72)
        self.brush_eraser_slider.setMaximumWidth(180)
        self.brush_eraser_slider.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed
        )
        brush_row.addWidget(self.brush_eraser_slider)
        options.addWidget(self.brush_options)
        self.paint_options = QtWidgets.QWidget()
        paint_row = QtWidgets.QHBoxLayout(self.paint_options)
        paint_row.setContentsMargins(0, 0, 0, 0)
        paint_row.setSpacing(6)
        self._build_paint_options(paint_row)
        options.addWidget(self.paint_options)
        self.selection_options = QtWidgets.QWidget()
        selection_row = QtWidgets.QHBoxLayout(self.selection_options)
        selection_row.setContentsMargins(0, 0, 0, 0)
        selection_row.setSpacing(6)
        self._build_selection_options(selection_row)
        options.addWidget(self.selection_options)
        # Stretch 0: it shares spare room with the size slider (up to its
        # 180 px) instead of taking all of it.
        options.addStretch(0)
        for label in options_bar.findChildren(QtWidgets.QLabel):
            # MLabel reports a tiny minimum so it can elide; in this bar a
            # clipped "Hardness" reads as a different word.
            label.setMinimumWidth(label.sizeHint().width())
        self.refresh_options_bar()
        # Rows come and go with the tool; a fixed height keeps the canvas from
        # jumping a few pixels every time the box-size spin box does.
        options_bar.setFixedHeight(max(options_bar.sizeHint().height(), 36))
        central_layout.insertWidget(0, options_bar)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)

        # --- Panels: dockable windows around the canvas, as in Photoshop. ---
        text_tab = QtWidgets.QWidget()
        text_tab_layout = QtWidgets.QVBoxLayout(text_tab)
        text_tab_layout.setContentsMargins(10, 10, 10, 10)
        # Source over target: a panel is one column wide.
        input_layout.setDirection(QtWidgets.QBoxLayout.Direction.TopToBottom)
        self.s_text_edit.setFixedHeight(84)
        self.t_text_edit.setFixedHeight(84)
        text_tab_layout.addLayout(input_layout)
        set_all_row = QtWidgets.QHBoxLayout()
        set_all_row.addWidget(self.swap_particles_button)
        set_all_row.addStretch(1)
        set_all_row.addWidget(self.set_all_button)
        text_tab_layout.addLayout(set_all_row)
        text_tab_layout.addLayout(text_render_layout)
        text_tab_layout.addStretch(1)

        self.glossary_peek = GlossaryPeekPanel()
        self.glossary_peek.open_glossary.connect(self.show_glossary_dialog)
        if self.layers_panel.layout() is not None:
            self.layers_panel.layout().setContentsMargins(10, 8, 10, 8)

        panels = [
            ("dock_text", self.tr("Text"), text_tab, True),
            ("dock_glossary", self.tr("Glossary"), self.glossary_peek, False),
            ("dock_character", self.tr("Character"), self.character_panel, True),
            ("dock_paragraph", self.tr("Paragraph"), self.paragraph_panel, True),
            ("dock_layer_style", self.tr("Layer Style"), self.layer_style_panel, True),
            ("dock_layers", self.tr("Layers"), self.layers_panel, False),
        ]
        panels += self._extra_panels()
        dock_host = self._build_dock_host(central_widget, panels)
        self.window_menu_button.setMenu(self.build_window_menu(self.window_menu_button))
        layers_dock = self.panel_docks["dock_layers"]
        layers_dock.visibilityChanged.connect(self._on_layers_dock_visibility)
        self.panel_docks["dock_glossary"].visibilityChanged.connect(
            lambda visible: visible and self.glossary_peek.refresh(self)
        )

        splitter = QtWidgets.QSplitter()
        splitter.addWidget(left_widget)
        splitter.addWidget(dock_host)
        left_widget.setMinimumWidth(170)

        splitter.setStretchFactor(0, 20)
        splitter.setStretchFactor(1, 90)
        splitter.setSizes([210, 1230])

        body = QtWidgets.QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(tool_rail)
        body.addWidget(splitter, 1)

        top_bar = QtWidgets.QWidget()
        top_bar.setObjectName("toonTopBar")
        top_bar.setLayout(header_layout)

        self.editor_status_bar = EditorStatusBar()

        content_layout = QtWidgets.QVBoxLayout()
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(top_bar)
        content_layout.addWidget(self.progress_bar)
        content_layout.addLayout(body, 1)
        content_layout.addWidget(self.editor_status_bar)

        content_widget.setLayout(content_layout)

        return content_widget

    # --- Character panel ---------------------------------------------------
    #
    # The Text tab laid out like Photoshop's Character, Paragraph and Layer
    # Style panels (and PhotoCraft's, which follow them): a heading per group
    # and a name on every field. The widgets and their attribute names are the
    # ones the controllers always used — only where they sit changed.

    def _character_section(self, parent_layout: QtWidgets.QVBoxLayout, title: str) -> QtWidgets.QGridLayout:
        heading = MLabel(title)
        heading.setObjectName("toonSectionLabel")
        heading.setContentsMargins(0, 8, 0, 0)
        parent_layout.addWidget(heading)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        parent_layout.addLayout(grid)
        self.character_sections.append(heading)
        return grid

    def _field_label(self, text: str, tooltip: str = "") -> MLabel:
        label = MLabel(text).secondary()
        if tooltip:
            label.setToolTip(tooltip)
        return label

    @staticmethod
    def _panel_body() -> tuple[QtWidgets.QWidget, QtWidgets.QVBoxLayout]:
        widget = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(widget)
        layout.setContentsMargins(10, 6, 10, 10)
        layout.setSpacing(6)
        return widget, layout

    def _build_character_panel(self, text_render_layout, style_label, curve_label) -> None:
        """Build the Character, Paragraph and Layer Style panels' contents.

        Each becomes a dock of its own (`_build_dock_host`), as Photoshop's
        Character and Paragraph panels and its Layer Style effects are; the
        widgets and their attribute names are the ones the controllers use."""
        self.character_sections: list[MLabel] = []
        self.character_panel, character_layout = self._panel_body()
        self.paragraph_panel, paragraph_layout = self._panel_body()
        self.layer_style_panel, style_layout = self._panel_body()
        for combo in (
            self.font_size_dropdown, self.line_spacing_dropdown, self.letter_spacing_dropdown,
            self.horizontal_scale_dropdown, self.outline_width_dropdown, self.shadow_opacity_dropdown,
            self.shadow_offset_x_dropdown, self.shadow_offset_y_dropdown, self.shadow_blur_dropdown,
            self.gradient_angle_dropdown, self.curvature_dropdown, self.warp_style_combo,
        ):
            # Let each field take its grid column instead of a fixed 60 px.
            combo.setMinimumWidth(56)
            combo.setMaximumWidth(16777215)
            combo.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

        # Styles: a whole look in one pick.
        grid = self._character_section(character_layout, self.tr("Style"))
        style_label.setVisible(False)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.style_preset_combo, 1)
        row.addWidget(self.save_style_button)
        row.addWidget(self.delete_style_button)
        grid.addLayout(row, 0, 0, 1, 4)

        # Character.
        grid = self._character_section(character_layout, self.tr("Character"))
        font_row = QtWidgets.QHBoxLayout()
        font_row.addWidget(self.font_dropdown, 1)
        font_row.addWidget(self.font_favourite_toggle)
        font_row.addWidget(self.font_favourites_button)
        grid.addLayout(font_row, 0, 0, 1, 4)
        grid.addWidget(self._field_label(self.tr("Size"), self.tr("Font Size")), 1, 0)
        grid.addWidget(self.font_size_dropdown, 1, 1)
        grid.addWidget(self._field_label(self.tr("Leading"), self.tr("Line Spacing")), 1, 2)
        grid.addWidget(self.line_spacing_dropdown, 1, 3)
        grid.addWidget(self._field_label(self.tr("Tracking"), self.tr("Letter Spacing")), 2, 0)
        grid.addWidget(self.letter_spacing_dropdown, 2, 1)
        grid.addWidget(self._field_label(self.tr("Width %"), self.horizontal_scale_dropdown.toolTip()), 2, 2)
        grid.addWidget(self.horizontal_scale_dropdown, 2, 3)
        grid.addWidget(self._field_label(self.tr("Colour"), self.tr("Font Color")), 3, 0)
        grid.addWidget(self.block_font_color_button, 3, 1, QtCore.Qt.AlignmentFlag.AlignLeft)
        # Photoshop's row of glyph toggles: faux bold, italic, underline, then
        # all caps, small caps, superscript, subscript and strikethrough.
        self.char_style_buttons = {}
        style_row = QtWidgets.QHBoxLayout()
        style_row.setSpacing(2)
        style_row.addWidget(self.bold_button)
        style_row.addWidget(self.italic_button)
        style_row.addWidget(self.underline_button)
        style_row.addSpacing(6)
        for key, glyph, tip in (
            ("all_caps", "TT", self.tr("All Caps")),
            ("small_caps", "Tᴛ", self.tr("Small Caps")),
            ("superscript", "T¹", self.tr("Superscript")),
            ("subscript", "T₁", self.tr("Subscript")),
            ("strikethrough", "S", self.tr("Strikethrough")),
        ):
            button = MToolButton().text_only()
            button.setText(glyph)
            button.setCheckable(True)
            button.setToolTip(tip)
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            if key == "strikethrough":
                # A combining stroke (S̶) is missing from most UI faces.
                button.setStyleSheet("text-decoration: line-through;")
            self.char_style_buttons[key] = button
            style_row.addWidget(button)
        style_row.addStretch(1)
        grid.addLayout(style_row, 4, 0, 1, 4)
        hint = MLabel(self.tr(
            "Select words in the translation box (or inside the text on the page) to change only them."
        )).secondary()
        hint.setWordWrap(True)
        self.character_hint = hint
        grid.addWidget(hint, 5, 0, 1, 4)

        # Paragraph.
        grid = self._character_section(paragraph_layout, self.tr("Paragraph"))
        grid.addWidget(self._field_label(self.tr("Align")), 0, 0)
        grid.addWidget(self.alignment_tool_group, 0, 1, 1, 3, QtCore.Qt.AlignmentFlag.AlignLeft)
        # Indents and spacing, as Photoshop's Paragraph panel (item pixels).
        self.paragraph_spins = {}
        for row, pair in enumerate((
            (("indent_left", self.tr("Indent left")), ("indent_right", self.tr("Indent right"))),
            (("indent_first", self.tr("First line")), None),
            (("space_before", self.tr("Space before")), ("space_after", self.tr("Space after"))),
        ), start=1):
            for column, field in enumerate(pair):
                if field is None:
                    continue
                key, label = field
                spin = QtWidgets.QDoubleSpinBox()
                spin.setRange(-200.0 if key == "indent_first" else 0.0, 400.0)
                spin.setDecimals(0)
                spin.setSuffix(" px")
                spin.setToolTip(label)
                spin.setKeyboardTracking(False)  # one change per entry, not per digit
                self.paragraph_spins[key] = spin
                grid.addWidget(self._field_label(label), row, column * 2)
                grid.addWidget(spin, row, column * 2 + 1)

        # Stroke (Photoshop's Layer Style > Stroke), with presets.
        grid = self._character_section(style_layout, self.tr("Text Stroke"))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.outline_checkbox)
        row.addWidget(self.outline_font_color_button)
        row.addStretch(1)
        grid.addLayout(row, 0, 0, 1, 2)
        grid.addWidget(self._field_label(self.tr("Width"), self.tr("Outline Width")), 0, 2)
        grid.addWidget(self.outline_width_dropdown, 0, 3)
        self.outline_preset_combo = MComboBox().small()
        self.outline_preset_combo.setToolTip(self.tr(
            "Apply a saved outline — colour, width and any extra strokes — to the selected text."
        ))
        self.save_outline_preset_button = MPushButton(self.tr("Save…")).small()
        self.save_outline_preset_button.setToolTip(self.tr("Save the selected text's outline as a preset."))
        self.delete_outline_preset_button = MPushButton(self.tr("Delete")).small()
        self.delete_outline_preset_button.setToolTip(self.tr(
            "Delete the chosen outline preset (built-in presets cannot be deleted)."
        ))
        grid.addWidget(self._field_label(self.tr("Preset")), 1, 0)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.outline_preset_combo, 1)
        row.addWidget(self.save_outline_preset_button)
        row.addWidget(self.delete_outline_preset_button)
        grid.addLayout(row, 1, 1, 1, 3)
        grid.addWidget(self.stroke_layers_button, 2, 1, 1, 3, QtCore.Qt.AlignmentFlag.AlignLeft)

        # Drop shadow: a direction dial and a distance, as in Photoshop. The
        # X/Y offsets stay (hidden) as what the dial and distance write.
        from app.ui.angle_dial import AngleDial

        grid = self._character_section(style_layout, self.tr("Drop Shadow"))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.shadow_checkbox)
        row.addWidget(self.shadow_color_button)
        row.addStretch(1)
        grid.addLayout(row, 0, 0, 1, 2)
        grid.addWidget(self._field_label(self.tr("Opacity"), self.shadow_opacity_dropdown.toolTip()), 0, 2)
        grid.addWidget(self.shadow_opacity_dropdown, 0, 3)
        self.shadow_angle_dial = AngleDial(45.0)
        self.shadow_angle_dial.setToolTip(self.tr(
            "Direction: drag the needle to where the shadow should fall. Shift snaps to 15°."
        ))
        self.shadow_distance_dropdown = MComboBox().small()
        self.shadow_distance_dropdown.setToolTip(self.tr("Shadow Distance (px)"))
        self.shadow_distance_dropdown.addItems(["0", "2", "3", "4", "6", "8", "12", "16", "24"])
        self.shadow_distance_dropdown.set_editable(True)
        self.shadow_distance_dropdown.setMinimumWidth(56)
        grid.addWidget(self._field_label(self.tr("Direction"), self.shadow_angle_dial.toolTip()), 1, 0)
        grid.addWidget(self.shadow_angle_dial, 1, 1, QtCore.Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(self._field_label(self.tr("Distance"), self.shadow_distance_dropdown.toolTip()), 1, 2)
        grid.addWidget(self.shadow_distance_dropdown, 1, 3)
        grid.addWidget(self._field_label(self.tr("Blur"), self.shadow_blur_dropdown.toolTip()), 2, 0)
        grid.addWidget(self.shadow_blur_dropdown, 2, 1)
        for hidden in (self.shadow_offset_x_dropdown, self.shadow_offset_y_dropdown):
            grid.addWidget(hidden, 3, 0)
            hidden.setVisible(False)

        # Outer glow.
        grid = self._character_section(style_layout, self.tr("Outer Glow"))
        self.glow_checkbox = MCheckBox(self.tr("Glow"))
        self.glow_checkbox.setToolTip(self.tr("A soft halo of one colour around the text and its outline."))
        self.glow_color_button = QtWidgets.QPushButton()
        self.glow_color_button.setToolTip(self.tr("Glow Color"))
        self.glow_color_button.setFixedSize(30, 30)
        self.glow_color_button.setStyleSheet("background-color: #ffffff; border: none; border-radius: 5px;")
        self.glow_color_button.setProperty("selected_color", "#ffffff")
        self.glow_size_dropdown = MComboBox().small()
        self.glow_size_dropdown.setToolTip(self.tr("Glow Size (px): how far the glow reaches"))
        self.glow_size_dropdown.addItems(["4", "6", "8", "12", "16", "24", "32"])
        self.glow_size_dropdown.setCurrentText("8")
        self.glow_size_dropdown.set_editable(True)
        self.glow_strength_dropdown = MComboBox().small()
        self.glow_strength_dropdown.setToolTip(self.tr("Glow Strength (%)"))
        self.glow_strength_dropdown.addItems(["100", "90", "75", "60", "45", "30"])
        self.glow_strength_dropdown.setCurrentText("90")
        self.glow_strength_dropdown.set_editable(True)
        for combo in (self.glow_size_dropdown, self.glow_strength_dropdown):
            combo.setMinimumWidth(56)
            combo.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.glow_checkbox)
        row.addWidget(self.glow_color_button)
        row.addStretch(1)
        grid.addLayout(row, 0, 0, 1, 2)
        grid.addWidget(self._field_label(self.tr("Strength"), self.glow_strength_dropdown.toolTip()), 0, 2)
        grid.addWidget(self.glow_strength_dropdown, 0, 3)
        grid.addWidget(self._field_label(self.tr("Size"), self.glow_size_dropdown.toolTip()), 1, 0)
        grid.addWidget(self.glow_size_dropdown, 1, 1)

        # Gradient fill, with the same dial for its direction.
        grid = self._character_section(style_layout, self.tr("Gradient"))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.gradient_checkbox)
        row.addWidget(self.gradient_color_button)
        row.addStretch(1)
        grid.addLayout(row, 0, 0, 1, 4)
        self.gradient_angle_dial = AngleDial(90.0)
        self.gradient_angle_dial.setToolTip(self.tr(
            "Direction: drag the needle toward where the second colour should be. Shift snaps to 15°."
        ))
        grid.addWidget(self._field_label(self.tr("Direction"), self.gradient_angle_dial.toolTip()), 1, 0)
        grid.addWidget(self.gradient_angle_dial, 1, 1, QtCore.Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(self._field_label(self.tr("Angle"), self.gradient_angle_dropdown.toolTip()), 1, 2)
        grid.addWidget(self.gradient_angle_dropdown, 1, 3)

        # Warp and transform.
        grid = self._character_section(style_layout, self.tr("Warp"))
        curve_label.setText(self.tr("Style"))
        curve_label.setProperty("secondary", True)
        grid.addWidget(curve_label, 0, 0)
        grid.addWidget(self.warp_style_combo, 0, 1)
        grid.addWidget(self._field_label(self.tr("Bend"), self.curvature_dropdown.toolTip()), 0, 2)
        grid.addWidget(self.curvature_dropdown, 0, 3)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.perspective_button)
        row.addWidget(self.reset_transform_button)
        row.addStretch(1)
        grid.addLayout(row, 1, 0, 1, 4)
        for layout in (character_layout, paragraph_layout, style_layout):
            layout.addStretch(1)

    def _extra_panels(self) -> list:
        """The Color and Gradients panels: (name, title, widget, scroll)."""
        from app.ui.color_panel import ColorPanel
        from app.ui.gradients_panel import GradientsPanel

        self.color_panel = ColorPanel()
        self.gradients_panel = GradientsPanel()
        return [
            ("dock_color", self.tr("Color"), self.color_panel, False),
            ("dock_gradients", self.tr("Gradients"), self.gradients_panel, True),
        ]

    def _on_layers_dock_visibility(self, visible: bool) -> None:
        """Keep the layers button in step with whether the Layers panel shows."""
        if self.layers_button.isChecked() != visible:
            self.layers_button.blockSignals(True)
            self.layers_button.setChecked(visible)
            self.layers_button.blockSignals(False)

    def _build_selection_options(self, options: QtWidgets.QHBoxLayout) -> None:
        """The selection part of the options bar.

        "Pick into" decides where the wand and the lasso send what they pick:
        the selection (marching ants, which one of the actions beside it then
        uses) or a red mask stroke for the Clean step, as before selections
        existed. The actions are enabled only while something is selected.
        """
        label = MLabel(self.tr("Pick into"))
        label.setObjectName("toonOptionLabel")
        options.addWidget(label)
        self.region_output_group = QtWidgets.QButtonGroup(self)
        self.region_output_group.setExclusive(True)
        self.region_to_selection_button = MToolButton().text_only().small()
        self.region_to_selection_button.setText(self.tr("Selection"))
        self.region_to_selection_button.setToolTip(self.tr(
            "The magic wand and the lasso make a selection (marching ants); "
            "choose what to do with it from the buttons beside."
        ))
        self.region_to_mask_button = MToolButton().text_only().small()
        self.region_to_mask_button.setText(self.tr("Mask"))
        self.region_to_mask_button.setToolTip(self.tr(
            "The magic wand and the lasso paint a red mask straight onto the page, "
            "for the Clean step."
        ))
        for button in (self.region_to_selection_button, self.region_to_mask_button):
            button.setCheckable(True)
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            self.region_output_group.addButton(button)
            options.addWidget(button)
        self.region_to_selection_button.setChecked(True)

        options.addSpacing(10)
        self.clean_selection_button = MPushButton(self.tr("Clean Selection")).small()
        self.clean_selection_button.setToolTip(self.tr(
            "Inpaint what is inside the selection with the current inpainter. "
            "Mask strokes on the page are left alone."
        ))
        self.selection_to_mask_button = MPushButton(self.tr("To Mask")).small()
        self.selection_to_mask_button.setToolTip(self.tr(
            "Turn the selection into a red mask stroke for the Clean step."
        ))
        self.invert_selection_button = MPushButton(self.tr("Invert")).small()
        self.invert_selection_button.setToolTip(self.tr("Select everything that is not selected (Ctrl+Shift+I)."))
        self.deselect_button = MPushButton(self.tr("Deselect")).small()
        self.deselect_button.setToolTip(self.tr("Drop the selection (Ctrl+Shift+A)."))
        self.modify_selection_button = MToolButton().text_only().small()
        self.modify_selection_button.setText(self.tr("Modify") + " ▾")
        self.modify_selection_button.setToolTip(self.tr(
            "Grow, shrink, smooth or feather the selection by a number of pixels."
        ))
        self.modify_selection_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.modify_selection_menu = QtWidgets.QMenu(self.modify_selection_button)
        self.grow_selection_action = self.modify_selection_menu.addAction(self.tr("Grow…"))
        self.shrink_selection_action = self.modify_selection_menu.addAction(self.tr("Shrink…"))
        self.smooth_selection_action = self.modify_selection_menu.addAction(self.tr("Smooth…"))
        self.feather_selection_action = self.modify_selection_menu.addAction(self.tr("Feather…"))
        self.modify_selection_button.setMenu(self.modify_selection_menu)
        self.selection_action_buttons = (
            self.clean_selection_button, self.selection_to_mask_button,
            self.modify_selection_button, self.invert_selection_button, self.deselect_button,
        )
        for button in self.selection_action_buttons:
            button.setEnabled(False)
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            options.addWidget(button)

    SELECTION_TOOLS = ("marquee", "balloon", "wand", "lasso")
    PIXEL_TOOLS = ("paint", "fill", "aibrush", "clone", "heal", "spotheal", "restore", "eyedropper")
    BRUSH_SIZED_TOOLS = ("brush", "eraser", "paint", "restore", "aibrush", "clone", "heal", "spotheal")

    def _build_paint_options(self, row: QtWidgets.QHBoxLayout) -> None:
        """Colour, hardness, opacity and pen pressure for the pixel tools. The
        size is the brush slider's."""
        self.paint_colour_button = QtWidgets.QPushButton()
        self.paint_colour_button.setToolTip(self.tr("Paint colour (Alt+click the page to pick one)"))
        self.paint_colour_button.setFixedSize(26, 26)
        row.addWidget(self.paint_colour_button)
        hardness_label = self.paint_hardness_label = MLabel(self.tr("Hardness"))
        hardness_label.setObjectName("toonOptionLabel")
        row.addWidget(hardness_label)
        self.paint_hardness_slider = MSlider()
        self.paint_hardness_slider.setRange(0, 100)
        self.paint_hardness_slider.setFixedWidth(80)
        self.paint_hardness_slider.setToolTip(self.tr("Soft edge (left) to hard edge (right)"))
        row.addWidget(self.paint_hardness_slider)
        opacity_label = self.paint_opacity_label = MLabel(self.tr("Opacity"))
        opacity_label.setObjectName("toonOptionLabel")
        row.addWidget(opacity_label)
        self.paint_opacity_spin = QtWidgets.QSpinBox()
        self.paint_opacity_spin.setRange(1, 100)
        self.paint_opacity_spin.setSuffix("%")
        self.paint_opacity_spin.setFixedWidth(64)
        row.addWidget(self.paint_opacity_spin)
        tolerance_label = self.fill_tolerance_label = MLabel(self.tr("Tolerance"))
        tolerance_label.setObjectName("toonOptionLabel")
        row.addWidget(tolerance_label)
        self.fill_tolerance_spin = QtWidgets.QSpinBox()
        self.fill_tolerance_spin.setRange(0, 255)
        self.fill_tolerance_spin.setFixedWidth(60)
        self.fill_tolerance_spin.setToolTip(self.tr("How different a colour may be and still be filled"))
        row.addWidget(self.fill_tolerance_spin)
        self.clone_aligned_check = MCheckBox(self.tr("Aligned"))
        self.clone_aligned_check.setToolTip(self.tr(
            "On: every stroke keeps the same distance to where it copies from.\n"
            "Off: every stroke starts copying from the Alt+clicked point again."
        ))
        row.addWidget(self.clone_aligned_check)
        self.clone_lock_check = MCheckBox(self.tr("Lock offset"))
        self.clone_lock_check.setToolTip(self.tr(
            "Keep the distance to the source across pages, until the next Alt+click —\n"
            "for the same mark in the same place on every page."
        ))
        row.addWidget(self.clone_lock_check)
        # Pen pressure is a menu behind one small button: as a label and two
        # checkboxes it took a fifth of the bar, and the clone tools' row no
        # longer fit the canvas column. The two options are checkable actions.
        self.paint_pressure_button = MToolButton().svg("pen-pressure.svg").small()
        self.paint_pressure_button.setToolTip(self.tr("Pen pressure"))
        self.paint_pressure_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        pressure_menu = self.paint_pressure_menu = QtWidgets.QMenu(self.paint_pressure_button)
        pressure_menu.setToolTipsVisible(True)
        pressure_menu.addSection(self.tr("Pen pressure"))
        self.paint_pressure_size_check = pressure_menu.addAction(self.tr("Size"))
        self.paint_pressure_size_check.setCheckable(True)
        self.paint_pressure_size_check.setToolTip(self.tr("A lighter touch paints a thinner line (tablet only)"))
        self.paint_pressure_flow_check = pressure_menu.addAction(self.tr("Flow"))
        self.paint_pressure_flow_check.setCheckable(True)
        self.paint_pressure_flow_check.setToolTip(self.tr("A lighter touch paints more faintly (tablet only)"))
        self.paint_pressure_button.setMenu(pressure_menu)
        row.addWidget(self.paint_pressure_button)

    def refresh_options_bar(self, *_args) -> None:
        """Show the options that belong to the active tool."""
        viewer = getattr(self, "image_viewer", None)
        tool = getattr(viewer, "current_tool", None)
        has_selection = viewer is not None and not viewer.selection.is_empty()
        show_paint = tool in self.PIXEL_TOOLS
        show_selection = not show_paint and (tool in self.SELECTION_TOOLS or has_selection)
        self.paint_options.setVisible(show_paint)
        if show_paint:
            # Each pixel tool shows only the options it uses.
            uses = {
                "paint": {"colour", "hardness", "opacity", "pressure"},
                "fill": {"colour", "opacity", "tolerance"},
                "aibrush": {"pressure"},
                "clone": {"hardness", "opacity", "clone", "pressure"},
                "heal": {"hardness", "opacity", "clone", "pressure"},
                "spotheal": {"pressure"},
                "restore": {"hardness", "opacity", "pressure"},
                "eyedropper": {"colour"},
            }[tool]
            groups = {
                "colour": (self.paint_colour_button,),
                "hardness": (self.paint_hardness_label, self.paint_hardness_slider),
                "opacity": (self.paint_opacity_label, self.paint_opacity_spin),
                "tolerance": (self.fill_tolerance_label, self.fill_tolerance_spin),
                "clone": (self.clone_aligned_check, self.clone_lock_check),
                "pressure": (self.paint_pressure_button,),
            }
            for name, widgets in groups.items():
                for widget in widgets:
                    widget.setVisible(name in uses)
            # The AI brush makes a mask: in or out, nothing to be faint about.
            self.paint_pressure_flow_check.setVisible(tool not in ("aibrush", "spotheal"))
        self.selection_options.setVisible(show_selection)
        self.brush_options.setVisible(
            tool in self.BRUSH_SIZED_TOOLS or not (show_selection or show_paint)
        )
        # The selection row alone nearly fills the canvas column (in Thai);
        # box sizing is a detection-stage action, not a selection or paint one.
        self.box_options.setVisible(not (show_selection or show_paint))

    def show_layers_tab(self, show: bool) -> None:
        """The layers button: show the Layers panel (and bring it to the front), or hide it."""
        dock = self.panel_docks.get("dock_layers")
        if dock is None:
            return
        if show:
            dock.show()
            dock.raise_()
        else:
            dock.hide()

    def create_tool_button(self, text: str = "", svg: str = "", checkable: bool = False):
        if text:
            button = MToolButton().svg(svg).text_beside_icon()
            button.setText(text)
        else:
            button = MToolButton().svg(svg)

        button.setCheckable(True) if checkable else button.setCheckable(False)

        return button


def _rail_button(button) -> None:
    """A tool rail button: 40 px square, 22 px icon (touch-sized, 4 px apart)."""
    button.setFixedSize(40, 40)
    button.setIconSize(QtCore.QSize(22, 22))
    button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)


def _rail_divider() -> QtWidgets.QFrame:
    line = QtWidgets.QFrame()
    line.setObjectName("toonRailDivider")
    line.setFixedSize(24, 1)
    return line
