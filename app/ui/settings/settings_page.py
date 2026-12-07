import os, shutil
import logging
from dataclasses import asdict, is_dataclass

from PySide6 import QtWidgets, QtGui
from PySide6.QtCore import Signal, QSettings, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase

from app.ui.dayu_widgets import dayu_theme
from app.shortcuts import get_default_shortcuts
from .settings_ui import SettingsPageUI
from modules.utils.device import is_gpu_available
from app.update_checker import UpdateChecker, is_installer
from modules.utils.paths import get_user_data_dir, get_default_project_autosave_dir
from modules.utils.llm_providers import chosen_model, credential_fields, provider


logger = logging.getLogger(__name__)


class SettingsPage(QtWidgets.QWidget):
    theme_changed = Signal(str)
    font_imported = Signal(str)

    def __init__(self, parent=None):
        super(SettingsPage, self).__init__(parent)

        self.ui = SettingsPageUI(self)
        self._setup_connections()
        self._loading_settings = False
        self._is_background_check = False
        self._current_language = None  # Track current language for revert

        # Update Checker
        self.update_checker = UpdateChecker()
        self.update_checker.update_available.connect(self.on_update_available)
        self.update_checker.up_to_date.connect(self.on_up_to_date)
        self.update_checker.error_occurred.connect(self.on_update_error)
        self.update_checker.download_progress.connect(self.on_download_progress)
        self.update_checker.download_finished.connect(self.on_download_finished)
        self.update_dialog = None

        # Use the Settings UI directly; inner content is scrollable on the
        # right side (see settings_ui.py). This keeps the left navbar fixed.
        layout = QtWidgets.QVBoxLayout()
        layout.addWidget(self.ui)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

    def _setup_connections(self):
        # Connect signals to slots
        self.ui.theme_combo.currentTextChanged.connect(self.on_theme_changed)
        self.ui.lang_combo.currentTextChanged.connect(self.on_language_changed)
        self.ui.translator_combo.currentTextChanged.connect(self._sync_extra_context_limit)
        self.ui.font_browser.sig_files_changed.connect(self.import_font)
        self.ui.shortcuts_page.shortcut_changed.connect(self.on_shortcut_changed)
        self.ui.check_update_button.clicked.connect(self.check_for_updates)
        self._sync_extra_context_limit(self.ui.translator_combo.currentText())

        # Autosave settings shortly after any change so nothing is lost if
        # the app never reaches a clean closeEvent (crash, force-quit).
        self._settings_autosave_timer = QTimer(self)
        self._settings_autosave_timer.setSingleShot(True)
        self._settings_autosave_timer.setInterval(1500)
        self._settings_autosave_timer.timeout.connect(self._autosave_settings)
        self._connect_settings_autosave()

    def _connect_settings_autosave(self):
        ui = self.ui
        combos = [
            ui.lang_combo, ui.theme_combo, ui.translator_combo, ui.ocr_combo,
            ui.detector_combo, ui.inpainter_combo, ui.inpaint_strategy_combo,
            ui.smart_fill_textured_combo, ui.tools_page.text_seg_engine_combo,
        ]
        for combo in combos:
            combo.currentTextChanged.connect(self._mark_settings_dirty)

        checkboxes = [
            ui.use_gpu_checkbox, ui.save_keys_checkbox, ui.image_checkbox,
            ui.uppercase_checkbox, ui.raw_text_checkbox,
            ui.translated_text_checkbox, ui.inpainted_image_checkbox,
            ui.per_class_fonts_checkbox, ui.stitch_detection_checkbox,
            ui.text_segmentation_checkbox, ui.denoise_checkbox,
            ui.skia_text_checkbox, ui.free_models_checkbox,
            ui.use_style_defaults_checkbox, ui.auto_font_size_checkbox,
        ]
        for checkbox in checkboxes:
            checkbox.stateChanged.connect(self._mark_settings_dirty)

        ui.export_page.watermark_section.changed.connect(self._mark_settings_dirty)
        ui.thai_wrap_combo.currentIndexChanged.connect(self._mark_settings_dirty)
        ui.bubble_font_combo.currentTextChanged.connect(self._mark_settings_dirty)
        ui.free_font_combo.currentTextChanged.connect(self._mark_settings_dirty)
        ui.default_outline_width_combo.currentTextChanged.connect(self._mark_settings_dirty)
        ui.default_text_color_button.clicked.connect(self._mark_settings_dirty)
        ui.default_outline_color_button.clicked.connect(self._mark_settings_dirty)
        ui.default_bubble_preset_combo.currentIndexChanged.connect(self._mark_settings_dirty)
        ui.default_free_preset_combo.currentIndexChanged.connect(self._mark_settings_dirty)

        spinboxes = [
            ui.resize_spinbox, ui.crop_margin_spinbox, ui.crop_trigger_spinbox,
            ui.min_font_spinbox, ui.max_font_spinbox,
            ui.project_autosave_interval_spinbox,
            ui.detector_conf_spinbox, ui.mask_padding_spinbox, ui.bubble_inset_spinbox,
            ui.ocr_padding_spinbox, ui.ocr_min_padding_spinbox,
        ]
        for spinbox in spinboxes:
            spinbox.valueChanged.connect(self._mark_settings_dirty)

        ui.extra_context.textChanged.connect(self._mark_settings_dirty)
        ui.project_autosave_folder_input.textChanged.connect(self._mark_settings_dirty)
        for widget in ui.credential_widgets.values():
            widget.textChanged.connect(self._mark_settings_dirty)

    def _mark_settings_dirty(self, *args):
        if getattr(self, "_loading_settings", False):
            return
        self._settings_autosave_timer.start()

    def _autosave_settings(self):
        try:
            self.save_settings()
        except Exception:
            logger.exception("Failed to autosave settings")
        # Also persist main-page state (fonts, colors, languages) so those
        # survive crashes too.
        try:
            owner = self.window()
            project_ctrl = getattr(owner, 'project_ctrl', None)
            if project_ctrl is not None:
                project_ctrl.save_main_page_settings()
        except Exception:
            logger.exception("Failed to autosave main page settings")

    def _sync_extra_context_limit(self, translator: str) -> None:
        normalized = self.ui.value_mappings.get(translator, translator)
        self.ui.llms_page.set_extra_context_unlimited(
            normalized in ("Custom", "OpenRouter") or provider(normalized) is not None)

    def on_theme_changed(self, theme: str):
        self.theme_changed.emit(theme)

    def get_language(self):
        return self.ui.lang_combo.currentText()
    
    def get_theme(self):
        return self.ui.theme_combo.currentText()

    def get_tool_selection(self, tool_type):
        tool_combos = {
            'translator': self.ui.translator_combo,
            'ocr': self.ui.ocr_combo,
            'inpainter': self.ui.inpainter_combo,
            'detector': self.ui.detector_combo
        }
        return tool_combos[tool_type].currentText()

    def is_gpu_enabled(self):
        if not is_gpu_available():
            return False
        return self.ui.use_gpu_checkbox.isChecked()

    def get_detector_confidence(self) -> float:
        return self.ui.detector_conf_spinbox.value() / 100.0

    def get_mask_padding(self) -> int:
        return int(self.ui.mask_padding_spinbox.value())

    def get_bubble_inset(self) -> int:
        return int(self.ui.bubble_inset_spinbox.value())

    def get_use_text_segmentation_model(self) -> bool:
        return self.ui.text_segmentation_checkbox.isChecked()

    def get_text_segmentation_engine(self) -> str:
        """Which text segmentation model: "ctd" (comic-text-detector) or "ctm" (comic-text-mask)."""
        return self.ui.tools_page.text_seg_engine()

    def get_free_models_when_idle(self) -> bool:
        return self.ui.free_models_checkbox.isChecked()

    def get_denoise_cleaned_areas(self) -> bool:
        return self.ui.denoise_checkbox.isChecked()

    def get_smart_fill_textured(self) -> str:
        """What Smart Fill does with text over texture: "model", "heal" or "leave"."""
        return self.ui.tools_page.smart_fill_textured()

    #: Marks that the "Skia on by default" change has been applied to this
    #: profile. Bump the suffix only if a later default change needs to reach
    #: existing users again.
    SKIA_DEFAULT_MIGRATION_KEY = 'skia_text_engine_default_applied'

    @staticmethod
    def _migrate_skia_default(settings) -> None:
        """Turn Skia on once for a profile that predates it being the default.

        Changing the fallback passed to `settings.value` is not enough on its
        own. `skia_text_engine` is written on *every* settings save — it is part
        of `get_all_settings()`, which autosaves about a second after any change
        — so anyone who has ever touched a setting already has an explicit
        `False` stored, and a new fallback would never be consulted for them.
        The flip would silently reach new installs only.

        Applied once and recorded, so a user who then turns Skia off stays off.
        """
        key = SettingsPage.SKIA_DEFAULT_MIGRATION_KEY
        if settings.value(key, False, type=bool):
            return
        settings.setValue('skia_text_engine', True)
        settings.setValue(key, True)

    def get_text_engine(self) -> str:
        """Which engine lays out and draws translated text.

        One answer for both, deliberately: see core/text_engine.py. Falls back
        to Qt when skia-python is not installed rather than failing to start.
        """
        from core import text_engine

        if not self.ui.skia_text_checkbox.isChecked():
            return text_engine.QT
        if text_engine.SKIA not in text_engine.available_engines():
            return text_engine.QT
        return text_engine.SKIA

    def get_thai_word_breaker(self) -> str:
        """How Thai is cut into words for wrapping (render.THAI_SEGMENTERS).

        ICU only when it can run here; the saved choice is kept regardless,
        so a machine without icu4py does not overwrite it.
        """
        from modules.rendering.render import ICU, PYTHAINLP, icu_available

        choice = self.ui.thai_wrap_combo.currentData() or PYTHAINLP
        return ICU if choice == ICU and icu_available() else PYTHAINLP

    def get_ocr_padding(self) -> tuple[int, int]:
        """(percentage, minimum pixels) to expand a box by before OCR crops it."""
        return (
            int(self.ui.ocr_padding_spinbox.value()),
            int(self.ui.ocr_min_padding_spinbox.value()),
        )

    def get_llm_settings(self):
        return {
            'extra_context': self.ui.extra_context.toPlainText(),
            'image_input_enabled': self.ui.image_checkbox.isChecked(),
        }

    def get_extra_context(self, source_text: str = "") -> str:
        """Extra context for LLM translators: user context plus the glossary.

        When source_text is provided and the glossary is set to match-only,
        only terms that appear in that text are included.
        """
        extra_context = self.ui.extra_context.toPlainText()
        manager = self.ui.glossary_page.manager
        setting_line = manager.setting_context()
        glossary_block = manager.build_prompt(source_text)
        if not setting_line and not glossary_block:
            return extra_context
        parts = [extra_context] if extra_context.strip() else []
        # The series' setting first: the glossary's pronouns follow it.
        parts += [p for p in (setting_line, glossary_block) if p]
        return "\n\n".join(parts)

    def get_export_settings(self):
        owner = self.window()
        title_bar = getattr(owner, "title_bar", None)
        settings = QSettings("ComicLabs", "ComicTranslate")
        settings.beginGroup('export')
        persisted_autosave_enabled = settings.value('project_autosave_enabled', False, type=bool)
        settings.endGroup()
        if title_bar is not None:
            autosave_enabled = bool(title_bar.autosave_switch.isChecked())
        else:
            autosave_enabled = bool(persisted_autosave_enabled)
        autosave_folder = self.ui.project_autosave_folder_input.text().strip()
        if not autosave_folder:
            autosave_folder = get_default_project_autosave_dir()
        settings = {
            'export_raw_text': self.ui.raw_text_checkbox.isChecked(),
            'export_translated_text': self.ui.translated_text_checkbox.isChecked(),
            'export_inpainted_image': self.ui.inpainted_image_checkbox.isChecked(),
            'project_autosave_enabled': autosave_enabled,
            'project_autosave_interval_min': int(self.ui.project_autosave_interval_spinbox.value()),
            'project_autosave_folder': autosave_folder,
        }
        return settings

    def get_watermark_settings(self):
        """The export watermark (Settings > Export), as `core.watermark.WatermarkSettings`."""
        return self.ui.export_page.watermark_section.settings()

    def get_translator_cache_key(self) -> str:
        """The translator as translation caches should know it.

        The translator's name alone missed the model: after choosing another
        model for OpenRouter, Custom or a provider, the next run served the
        old model's cached translation.
        """
        translator = self.get_tool_selection('translator')
        normalized = self.ui.value_mappings.get(translator, translator)
        if "model" not in credential_fields(normalized):
            return translator
        creds = self.get_credentials(translator)
        prov = provider(normalized)
        model = chosen_model(prov, creds) if prov else (creds.get('model') or '').strip()
        return f"{translator}|{model}"

    def get_credentials(self, service: str = ""):
        save_keys = self.ui.save_keys_checkbox.isChecked()

        def _text_or_none(widget_key):
            w = self.ui.credential_widgets.get(widget_key)
            return w.text() if w is not None else None

        if service:
            normalized = self.ui.value_mappings.get(service, service)
            creds = {'save_key': save_keys}
            for field in credential_fields(normalized):
                creds[field] = _text_or_none(f"{normalized}_{field}")

            return creds

        # no `service` passed → recurse over all known services
        return {s: self.get_credentials(s) for s in self.ui.credential_services}
        
    def get_hd_strategy_settings(self):
        strategy = self.ui.inpaint_strategy_combo.currentText()
        settings = {
            'strategy': strategy
        }

        if strategy == self.ui.tr("Resize"):
            settings['resize_limit'] = self.ui.resize_spinbox.value()
        elif strategy == self.ui.tr("Crop"):
            settings['crop_margin'] = self.ui.crop_margin_spinbox.value()
            settings['crop_trigger_size'] = self.ui.crop_trigger_spinbox.value()

        return settings
    
    def get_all_settings(self):
        return {
            'language': self.get_language(),
            'theme': self.get_theme(),
            'tools': {
                'translator': self.get_tool_selection('translator'),
                'ocr': self.get_tool_selection('ocr'),
                'detector': self.get_tool_selection('detector'),
                'inpainter': self.get_tool_selection('inpainter'),
                'use_gpu': self.is_gpu_enabled(),
                'detector_confidence': int(self.ui.detector_conf_spinbox.value()),
                'mask_padding': self.get_mask_padding(),
                'bubble_inset': self.get_bubble_inset(),
                'ocr_padding': self.get_ocr_padding()[0],
                'ocr_min_padding': self.get_ocr_padding()[1],
                'stitch_detection': self.ui.stitch_detection_checkbox.isChecked(),
                'text_segmentation_model': self.get_use_text_segmentation_model(),
                'text_segmentation_engine': self.get_text_segmentation_engine(),
                'denoise_cleaned_areas': self.get_denoise_cleaned_areas(),
                'smart_fill_textured': self.get_smart_fill_textured(),
                # The checkbox, not the resolved engine: get_text_engine()
                # answers Qt when skia-python is missing, and persisting
                # that would silently turn the preference off for good.
                'skia_text_engine': self.ui.skia_text_checkbox.isChecked(),
                'thai_word_breaking': self.ui.thai_wrap_combo.currentData() or 'pythainlp',
                'free_models_when_idle': self.get_free_models_when_idle(),
                'hd_strategy': self.get_hd_strategy_settings()
            },
            'llm': self.get_llm_settings(),
            'export': self.get_export_settings(),
            'shortcuts': self.ui.shortcuts_page.get_shortcuts(),
            'credentials': self.get_credentials(),
            'save_keys': self.ui.save_keys_checkbox.isChecked(),
        }

    def on_shortcut_changed(self, shortcut_id: str, sequence: str) -> None:
        if self._loading_settings:
            return

        settings = QSettings("ComicLabs", "ComicTranslate")
        settings.beginGroup("shortcuts")
        settings.setValue(shortcut_id, sequence)
        settings.endGroup()

        owner = self.window()
        shortcut_ctrl = getattr(owner, "shortcut_ctrl", None)
        if shortcut_ctrl is not None:
            shortcut_ctrl.apply_shortcuts()

    def import_font(self, file_paths: list[str]):

        file_paths = [f for f in file_paths 
                      if f.lower().endswith((".ttf", ".ttc", ".otf", ".woff", ".woff2"))]
        
        # Determine user font directory
        user_font_dir = os.path.join(get_user_data_dir(), "fonts")

        if not os.path.exists(user_font_dir):
            os.makedirs(user_font_dir, exist_ok=True)

        if file_paths:
            loaded_families = []
            for src in file_paths:
                dst = os.path.join(user_font_dir, os.path.basename(src))
                if os.path.normcase(src) != os.path.normcase(dst):
                    shutil.copy(src, dst)
                font_family = self.add_font_family(dst)
                if font_family:
                    loaded_families.append(font_family)

            if loaded_families:
                self.font_imported.emit(loaded_families[0])

    def select_color(self, outline = False):
        default_color = QtGui.QColor('#000000') if not outline else QtGui.QColor('#FFFFFF')
        color_dialog = QtWidgets.QColorDialog()
        color_dialog.setCurrentColor(default_color)
        
        if color_dialog.exec() == QtWidgets.QDialog.Accepted:
            color = color_dialog.selectedColor()
            if color.isValid():
                button = self.ui.color_button if not outline else self.ui.outline_color_button
                button.setStyleSheet(
                    f"background-color: {color.name()}; border: none; border-radius: 5px;"
                )
                button.setProperty('selected_color', color.name())

    # With the mappings, settings are saved with English values and loaded in the selected language
    def save_settings(self):
        settings = QSettings("ComicLabs", "ComicTranslate")
        all_settings = self.get_all_settings()

        def process_group(group_key, group_value, settings_obj: QSettings):
            """Helper function to process a group and its nested values."""
            if is_dataclass(group_value):
                group_value = asdict(group_value)
            if isinstance(group_value, dict):
                settings_obj.beginGroup(group_key)
                for sub_key, sub_value in group_value.items():
                    process_group(sub_key, sub_value, settings_obj)
                settings_obj.endGroup()
            else:
                # Convert value to English using mappings if available
                mapped_value = self.ui.value_mappings.get(group_value, group_value)
                settings_obj.setValue(group_key, mapped_value)

        for key, value in all_settings.items():
            process_group(key, value, settings)

        # Written directly, not through process_group: value_mappings would
        # rewrite a watermark text that happens to equal a mapped label.
        settings.beginGroup('watermark')
        for key, value in self.get_watermark_settings().to_dict().items():
            settings.setValue(key, value)
        settings.endGroup()

        # Remove deprecated export keys from older versions.
        settings.beginGroup('export')
        settings.remove('auto_save')
        settings.remove('archive_save_as')
        settings.endGroup()

        # Save credentials separately if save_keys is checked
        credentials = self.get_credentials()
        save_keys = self.ui.save_keys_checkbox.isChecked()
        settings.beginGroup('credentials')
        settings.setValue('save_keys', save_keys)
        if save_keys:
            for service, cred in credentials.items():
                translated_service = self.ui.value_mappings.get(service, service)
                for field in credential_fields(translated_service):
                    settings.setValue(f"{translated_service}_{field}", cred.get(field) or '')
        else:
            settings.remove('credentials')  # Clear all credentials if save_keys is unchecked
        settings.endGroup()

    def load_settings(self):
        self._loading_settings = True
        settings = QSettings("ComicLabs", "ComicTranslate")

        # The hosted-account sign-in is gone; drop what it left behind (the
        # cached profile and the tokens kept here when no keyring existed).
        for stale_group in ("user_info", "auth"):
            settings.remove(stale_group)

        # Load language
        language = settings.value('language', 'English')
        translated_language = self.ui.reverse_mappings.get(language, language)
        self.ui.lang_combo.setCurrentText(translated_language)

        # Load theme
        theme = settings.value('theme', 'Dark')
        translated_theme = self.ui.reverse_mappings.get(theme, theme)
        self.ui.theme_combo.setCurrentText(translated_theme)
        self.theme_changed.emit(translated_theme)

        # Load tools settings
        settings.beginGroup('tools')
        translator = settings.value('translator', 'Gemini-3.1-Flash-Lite')
        translated_translator = self.ui.reverse_mappings.get(translator, translator)
        if self.ui.translator_combo.findText(translated_translator) != -1:
            self.ui.translator_combo.setCurrentText(translated_translator)
        else:
            self.ui.translator_combo.setCurrentIndex(-1)

        ocr = settings.value('ocr', 'Default')
        if ocr == 'Hayai (Korean)':  # its name while it read Korean only
            ocr = 'Hayai'
        translated_ocr = self.ui.reverse_mappings.get(ocr, ocr)
        # An engine chosen on a machine that had its packages, opened on one
        # that does not, would otherwise be restored and then fail at OCR time.
        # The listed-but-disabled entry is still findable, so check availability
        # rather than presence.
        if translated_ocr in getattr(self.ui, 'unavailable_ocr_engines', {}):
            logger.info("Saved OCR engine %s is unavailable here; falling back to Default", ocr)
            translated_ocr = self.ui.reverse_mappings.get('Default', 'Default')
        if self.ui.ocr_combo.findText(translated_ocr) != -1:
            self.ui.ocr_combo.setCurrentText(translated_ocr)
        else:
            self.ui.ocr_combo.setCurrentIndex(-1)

        inpainter = settings.value('inpainter', 'AOT')
        translated_inpainter = self.ui.reverse_mappings.get(inpainter, inpainter)
        if self.ui.inpainter_combo.findText(translated_inpainter) != -1:
            self.ui.inpainter_combo.setCurrentText(translated_inpainter)
        else:
            self.ui.inpainter_combo.setCurrentIndex(-1)

        detector = settings.value('detector', 'RT-DETR-v2')
        translated_detector = self.ui.reverse_mappings.get(detector, detector)
        if self.ui.detector_combo.findText(translated_detector) != -1:
            self.ui.detector_combo.setCurrentText(translated_detector)
        else:
            self.ui.detector_combo.setCurrentIndex(-1)

        if is_gpu_available():
            self.ui.use_gpu_checkbox.setChecked(settings.value('use_gpu', False, type=bool))
        else:
            self.ui.use_gpu_checkbox.setChecked(False)

        self.ui.detector_conf_spinbox.setValue(settings.value('detector_confidence', 30, type=int))
        self.ui.mask_padding_spinbox.setValue(settings.value('mask_padding', 5, type=int))
        self.ui.bubble_inset_spinbox.setValue(settings.value('bubble_inset', 5, type=int))
        self.ui.ocr_padding_spinbox.setValue(settings.value('ocr_padding', 5, type=int))
        self.ui.ocr_min_padding_spinbox.setValue(settings.value('ocr_min_padding', 4, type=int))
        self.ui.stitch_detection_checkbox.setChecked(settings.value('stitch_detection', False, type=bool))
        self.ui.text_segmentation_checkbox.setChecked(
            settings.value('text_segmentation_model', True, type=bool)
        )
        self.ui.tools_page.set_text_seg_engine(
            str(settings.value('text_segmentation_engine', 'ctd'))
        )
        self.ui.denoise_checkbox.setChecked(
            settings.value('denoise_cleaned_areas', True, type=bool)
        )
        self.ui.free_models_checkbox.setChecked(
            settings.value('free_models_when_idle', True, type=bool)
        )
        self.ui.tools_page.set_smart_fill_textured(
            str(settings.value('smart_fill_textured', 'model'))
        )
        # Off unless skia-python is present: restoring a saved "on" on a
        # machine without it would silently mean Qt anyway, and the checkbox
        # would be lying about what is drawing the page.
        from core import text_engine as _text_engine

        self._migrate_skia_default(settings)
        self.ui.skia_text_checkbox.setChecked(
            settings.value('skia_text_engine', True, type=bool)
            and _text_engine.SKIA in _text_engine.available_engines()
        )
        self.ui.skia_text_checkbox.setEnabled(
            _text_engine.SKIA in _text_engine.available_engines()
        )
        index = self.ui.thai_wrap_combo.findData(settings.value('thai_word_breaking', 'pythainlp'))
        self.ui.thai_wrap_combo.setCurrentIndex(max(index, 0))

        # Load HD strategy settings
        settings.beginGroup('hd_strategy')
        strategy = settings.value('strategy', 'Resize')
        translated_strategy = self.ui.reverse_mappings.get(strategy, strategy)
        if self.ui.inpaint_strategy_combo.findText(translated_strategy) != -1:
            self.ui.inpaint_strategy_combo.setCurrentText(translated_strategy)
        else:
            self.ui.inpaint_strategy_combo.setCurrentIndex(0)

        if strategy == 'Resize':
            self.ui.resize_spinbox.setValue(settings.value('resize_limit', 960, type=int))
        elif strategy == 'Crop':
            self.ui.crop_margin_spinbox.setValue(settings.value('crop_margin', 512, type=int))
            self.ui.crop_trigger_spinbox.setValue(settings.value('crop_trigger_size', 512, type=int))
        settings.endGroup()  # hd_strategy
        settings.endGroup()  # tools

        # Load LLM settings
        settings.beginGroup('llm')
        self.ui.extra_context.setPlainText(settings.value('extra_context', ''))
        self.ui.image_checkbox.setChecked(settings.value('image_input_enabled', False, type=bool))
        settings.endGroup()

        # Load export settings
        settings.beginGroup('watermark')
        from core.watermark import WatermarkSettings
        stored = {key: settings.value(key) for key in settings.childKeys()}
        settings.endGroup()
        self.ui.export_page.watermark_section.set_settings(WatermarkSettings.from_dict(stored))

        settings.beginGroup('export')
        self.ui.raw_text_checkbox.setChecked(settings.value('export_raw_text', False, type=bool))
        self.ui.translated_text_checkbox.setChecked(settings.value('export_translated_text', False, type=bool))
        self.ui.inpainted_image_checkbox.setChecked(settings.value('export_inpainted_image', False, type=bool))
        autosave_enabled = settings.value('project_autosave_enabled', False, type=bool)
        owner = self.parent()
        title_bar = getattr(owner, "title_bar", None)
        if title_bar is not None:
            title_bar.set_autosave_checked(bool(autosave_enabled))
        self.ui.project_autosave_interval_spinbox.setValue(
            settings.value('project_autosave_interval_min', 3, type=int)
        )
        self.ui.project_autosave_folder_input.setText(
            settings.value('project_autosave_folder', get_default_project_autosave_dir(), type=str)
        )

        settings.endGroup()  # export

        settings.beginGroup('shortcuts')
        default_shortcuts = get_default_shortcuts()
        shortcut_values = {}
        for shortcut_id, default_value in default_shortcuts.items():
            shortcut_values[shortcut_id] = settings.value(shortcut_id, default_value, type=str)
        settings.endGroup()
        self.ui.shortcuts_page.load_shortcuts(shortcut_values)
        owner = self.window()
        shortcut_ctrl = getattr(owner, "shortcut_ctrl", None)
        if shortcut_ctrl is not None:
            shortcut_ctrl.apply_shortcuts()

        # Load credentials
        settings.beginGroup('credentials')
        save_keys = settings.value('save_keys', False, type=bool)
        self.ui.save_keys_checkbox.setChecked(save_keys)
        if save_keys:
            for service in self.ui.credential_services:
                translated_service = self.ui.value_mappings.get(service, service)
                for field in credential_fields(translated_service):
                    widget = self.ui.credential_widgets.get(f"{translated_service}_{field}")
                    if widget is not None:
                        widget.setText(settings.value(f"{translated_service}_{field}", '') or '')
        settings.endGroup()

        # Initialize current language tracker after loading
        self._current_language = self.ui.lang_combo.currentText()

        self._loading_settings = False


    def on_language_changed(self, new_language):
        if not self._loading_settings:  
            # Pass the previous language so we can revert if needed
            self.show_restart_dialog(new_language)

    def _show_message_box(self, icon: QtWidgets.QMessageBox.Icon, title: str, text: str):
        msg_box = QtWidgets.QMessageBox(self)
        msg_box.setIcon(icon)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        ok_btn = msg_box.addButton(self.tr("OK"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        msg_box.setDefaultButton(ok_btn)
        msg_box.exec()

    def _ask_yes_no(self, title: str, text: str, default_yes: bool = False) -> bool:
        msg_box = QtWidgets.QMessageBox(self)
        msg_box.setIcon(QtWidgets.QMessageBox.Icon.Question)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        yes_btn = msg_box.addButton(self.tr("Yes"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        no_btn = msg_box.addButton(self.tr("No"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
        msg_box.setDefaultButton(yes_btn if default_yes else no_btn)
        msg_box.exec()
        return msg_box.clickedButton() == yes_btn

    def show_restart_dialog(self, new_language):
        from modules.utils.common_utils import restart_application
        
        response = self._ask_yes_no(
            self.tr("Restart Required"),
            self.tr("The application needs to restart for the language changes to take effect.\nRestart now?"),
            default_yes=True
        )
        
        if response:
            # Save settings before restarting
            self.save_settings()
            self._current_language = new_language  # Update tracking
            restart_application()
        else:
            # User declined - revert to previous language
            self._loading_settings = True  # Prevent triggering the handler again
            self.ui.lang_combo.setCurrentText(self._current_language)
            self._loading_settings = False



    def get_min_font_size(self):
        return int(self.ui.min_font_spinbox.value())
    
    def get_max_font_size(self):
        return int(self.ui.max_font_spinbox.value())

    def add_font_family(self, font_input: str) -> QFont:
        # Check if font_input is a file path
        if os.path.splitext(font_input)[1].lower() in [".ttf", ".ttc", ".otf", ".woff", ".woff2"]:
            font_id = QFontDatabase.addApplicationFont(font_input)
            if font_id != -1:
                font_families = QFontDatabase.applicationFontFamilies(font_id)
                if font_families:
                    return font_families[0]
        
        # If not a file path or loading failed, treat as font family name
        return font_input
    
    def check_for_updates(self, is_background=False):
        self._is_background_check = is_background
        if not is_background:
            self.ui.check_update_button.setEnabled(False)
            self.ui.check_update_button.setText(self.tr("Checking..."))
        self.update_checker.check_for_updates()

    def on_update_available(self, version, release_url, download_url):
        if not self._is_background_check:
            self.ui.check_update_button.setEnabled(True)
            self.ui.check_update_button.setText(self.tr("Check for Updates"))
        
        # Check ignored version
        settings = QSettings("ComicLabs", "ComicTranslate")
        ignored_version = settings.value("updates/ignored_version", "")
        
        if self._is_background_check and version == ignored_version:
            return

        msg_box = QtWidgets.QMessageBox(self)
        msg_box.setWindowTitle(self.tr("Update Available"))
        msg_box.setTextFormat(Qt.RichText)
        msg_box.setTextInteractionFlags(Qt.TextBrowserInteraction)
        msg_box.setText(self.tr("A new version {version} is available.").format(version=version))
        link_text = self.tr("Release Notes")
        msg_box.setInformativeText(f'<a href="{release_url}" style="color: {dayu_theme.tokens["info"]};">{link_text}</a>')
        
        download_btn = msg_box.addButton(self.tr("Yes"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        cancel_btn = msg_box.addButton(self.tr("No"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
        
        dotted_ask_btn = None
        if self._is_background_check:
            dotted_ask_btn = msg_box.addButton(self.tr("Skip This Version"), QtWidgets.QMessageBox.ButtonRole.ApplyRole)
        
        msg_box.setDefaultButton(download_btn)
        msg_box.exec()

        if msg_box.clickedButton() == download_btn:
            self.start_download(download_url)
        elif dotted_ask_btn and msg_box.clickedButton() == dotted_ask_btn:
            settings.setValue("updates/ignored_version", version)
    
    def on_up_to_date(self):
        if self._is_background_check:
            return

        self.ui.check_update_button.setEnabled(True)
        self.ui.check_update_button.setText(self.tr("Check for Updates"))
        self._show_message_box(
            QtWidgets.QMessageBox.Icon.Information,
            self.tr("Up to Date"),
            self.tr("You are using the latest version.")
        )

    def on_update_error(self, message):
        if self._is_background_check:
            logger.error(f"Background update check failed: {message}")
            return

        self.ui.check_update_button.setEnabled(True)
        self.ui.check_update_button.setText(self.tr("Check for Updates"))
        if self.update_dialog:
             self.update_dialog.close()
        
        self._show_message_box(
            QtWidgets.QMessageBox.Icon.Warning,
            self.tr("Update Error"),
            message
        )

    def start_download(self, url):
        # Create a progress dialog
        self.update_dialog = QtWidgets.QProgressDialog(self.tr("Downloading update..."), self.tr("Cancel"), 0, 100, self)
        self.update_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.update_dialog.show()
        
        filename = url.split("/")[-1]
        self.update_checker.download_installer(url, filename)

    def on_download_progress(self, percent):
        if self.update_dialog:
             self.update_dialog.setValue(percent)

    def on_download_finished(self, file_path):
        if self.update_dialog:
             self.update_dialog.close()
        
        # An installer is offered to run; a release archive is shown in its
        # folder, to be unpacked over (or beside) the current copy.
        if is_installer(file_path):
            question = self.tr("Installer downloaded to {path}. Run it now?").format(path=file_path)
        else:
            question = self.tr(
                "Update downloaded to {path}. Show it in its folder? "
                "Unpack it and run Toon Studio from the new folder."
            ).format(path=file_path)
        if self._ask_yes_no(self.tr("Download Complete"), question, default_yes=True):
             self.update_checker.run_installer(file_path)

    def shutdown(self):
        """Cleanup resources before app exit."""
        if getattr(self, "_is_shutting_down", False):
            return
        self._is_shutting_down = True

        try:
            self.update_checker.shutdown()
        except Exception:
            pass
    



