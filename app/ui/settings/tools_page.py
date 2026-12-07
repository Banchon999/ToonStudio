from PySide6 import QtCore, QtWidgets
from ..dayu_widgets.label import MLabel
from ..dayu_widgets.check_box import MCheckBox
from ..dayu_widgets.combo_box import MComboBox
from ..dayu_widgets.spin_box import MSpinBox
from .utils import create_title_and_combo, set_combo_box_width
from modules.utils.device import is_gpu_available

class ToolsPage(QtWidgets.QWidget):
    def __init__(
        self,
        translators: list[str],
        ocr_engines: list[str],
        detectors: list[str],
        inpainters: list[str],
        inpaint_strategy: list[str],
        unavailable_ocr_engines: dict[str, list[str]] | None = None,
        parent=None
    ):
        super().__init__(parent)
        self.translators = translators
        self.ocr_engines = ocr_engines
        self.detectors = detectors
        self.inpainters = inpainters
        self.inpaint_strategy = inpaint_strategy
        self.unavailable_ocr_engines = unavailable_ocr_engines or {}

        layout = QtWidgets.QVBoxLayout(self)

        translator_widget, self.translator_combo = create_title_and_combo(self.tr("Translator"), self.translators, h4=True)
        set_combo_box_width(self.translator_combo, self.translators)

        ocr_widget, self.ocr_combo = create_title_and_combo(self.tr("Text Recognition"), self.ocr_engines, h4=True)
        set_combo_box_width(self.ocr_combo, self.ocr_engines)
        self._mark_unavailable_ocr_engines()
        hayai = self.ocr_combo.findText("Hayai")
        if hayai >= 0:
            self.ocr_combo.setItemData(hayai, self.tr(
                "Reads Korean, English and Japanese pages, the whole block at once\n"
                "(~265 MB download on first use). Pages in other languages are read\n"
                "by the Default engine for their language."
            ), QtCore.Qt.ItemDataRole.ToolTipRole)

        detector_widget, self.detector_combo = create_title_and_combo(self.tr("Text Detector"), self.detectors, h4=True)
        set_combo_box_width(self.detector_combo, self.detectors)

        detector_conf_layout = QtWidgets.QHBoxLayout()
        detector_conf_label = MLabel(self.tr("Detector Confidence (%):"))
        self.detector_conf_spinbox = MSpinBox().small()
        self.detector_conf_spinbox.setFixedWidth(70)
        self.detector_conf_spinbox.setRange(5, 95)
        self.detector_conf_spinbox.setSingleStep(5)
        self.detector_conf_spinbox.setValue(30)
        self.detector_conf_spinbox.setToolTip(self.tr(
            "Lower values detect more (possibly noisy) text; higher values keep only confident detections."
        ))
        detector_conf_layout.addWidget(detector_conf_label)
        detector_conf_layout.addWidget(self.detector_conf_spinbox)
        detector_conf_layout.addStretch()

        self.stitch_detection_checkbox = MCheckBox(
            self.tr("Stitch neighboring pages during batch detection (long-strip chapters)")
        )
        self.stitch_detection_checkbox.setToolTip(self.tr(
            "For webtoon/strip chapters split into image files: adds part of the previous and next\n"
            "page as context when detecting text, so speech bubbles cut off at page borders are still found.\n"
            "Only pages with the same width are stitched."
        ))

        self.skia_text_checkbox = MCheckBox(
            self.tr("Draw text with Skia")
        )
        self.skia_text_checkbox.setChecked(True)
        self.skia_text_checkbox.setToolTip(self.tr(
            "Lays out and draws translated text with Skia instead of Qt.\n"
            "On by default: it fits text to a bubble about twenty times faster,\n"
            "and the editor preview and the exported page match exactly.\n"
            "Measurement and drawing switch together — using one engine for each\n"
            "would make the preview stop matching the export.\n"
            "Turn it off to go back to Qt's renderer; curved text uses Qt either way."
        ))

        inpainting_label = MLabel(self.tr("Image Cleaning")).h4()

        self.text_segmentation_checkbox = MCheckBox(
            self.tr("Use the AI text segmentation model (more precise cleaning)")
        )
        self.text_segmentation_checkbox.setChecked(True)
        self.text_segmentation_checkbox.setToolTip(self.tr(
            "Works out which pixels are lettering with a neural model instead of by\n"
            "thresholding each box on its own. Much more accurate on text over artwork,\n"
            "gradients and screentone, and on coloured text.\n"
            "Downloads a 90 MB model once, and adds a few seconds per page on CPU."
        ))

        # Which model makes that prediction. Values are stored, labels translated.
        self.text_seg_engine_options = [
            ("ctd", self.tr("comic-text-detector — the whole page at once (default)")),
            ("ctm", self.tr("comic-text-mask — one text box at a time, lighter")),
        ]
        self.text_seg_engine_widget, self.text_seg_engine_combo = create_title_and_combo(
            self.tr("Text segmentation model"),
            [label for _value, label in self.text_seg_engine_options], h4=False)
        for index, (value, _label) in enumerate(self.text_seg_engine_options):
            self.text_seg_engine_combo.setItemData(index, value)
        set_combo_box_width(self.text_seg_engine_combo,
                            [label for _value, label in self.text_seg_engine_options])
        self.text_seg_engine_combo.setToolTip(self.tr(
            "comic-text-detector reads the whole page in one pass (~420 MB, a second or two\n"
            "a page). Its blurred view of the page is what lets cleaning take in the glow round\n"
            "white lettering, so it stays the default.\n"
            "comic-text-mask reads each detected text box on its own (~150 MB, ~60 ms a box,\n"
            "57 MB download). On the test pages it removed a little more text over artwork\n"
            "and was otherwise the same."
        ))
        self.text_segmentation_checkbox.toggled.connect(self.text_seg_engine_widget.setEnabled)

        self.free_models_checkbox = MCheckBox(
            self.tr("Free AI model memory after 3 minutes with no work")
        )
        self.free_models_checkbox.setChecked(True)
        self.free_models_checkbox.setToolTip(self.tr(
            "The detection, text and cleaning models take 1–1.5 GB of memory while loaded.\n"
            "With this on they are let go when nothing has run for 3 minutes — editing text,\n"
            "reading or a browser alongside get that memory back — and the next step loads\n"
            "them again in a few seconds. Turn it off on a PC with plenty of memory."
        ))

        self.denoise_checkbox = MCheckBox(
            self.tr("Tidy JPEG artefacts around cleaned text")
        )
        self.denoise_checkbox.setChecked(True)
        self.denoise_checkbox.setToolTip(self.tr(
            "Smooths the ring of pixels just around each cleaned area, where a low-quality\n"
            "JPEG leaves a halo that inpainting blends into the patch. The rest of the page\n"
            "is left untouched, and an area whose surroundings are a flat fill is skipped\n"
            "entirely — so a clean source loses nothing by leaving this on."
        ))

        mask_padding_layout = QtWidgets.QHBoxLayout()
        mask_padding_label = MLabel(self.tr("Text Mask Expansion (px):"))
        self.mask_padding_spinbox = MSpinBox().small()
        self.mask_padding_spinbox.setFixedWidth(70)
        self.mask_padding_spinbox.setRange(0, 20)
        self.mask_padding_spinbox.setValue(5)
        self.mask_padding_spinbox.setToolTip(self.tr(
            "How far the text-removal mask grows past the detected glyphs."
        ))
        mask_padding_layout.addWidget(mask_padding_label)
        mask_padding_layout.addWidget(self.mask_padding_spinbox)
        mask_padding_layout.addStretch()

        bubble_inset_layout = QtWidgets.QHBoxLayout()
        bubble_inset_label = MLabel(self.tr("Bubble Protection Inset (px):"))
        self.bubble_inset_spinbox = MSpinBox().small()
        self.bubble_inset_spinbox.setFixedWidth(70)
        self.bubble_inset_spinbox.setRange(1, 20)
        self.bubble_inset_spinbox.setValue(5)
        self.bubble_inset_spinbox.setToolTip(self.tr(
            "Keeps the cleaning mask this many pixels away from the speech bubble outline.\n"
            "Increase it if cleaning eats into bubble borders."
        ))
        bubble_inset_layout.addWidget(bubble_inset_label)
        bubble_inset_layout.addWidget(self.bubble_inset_spinbox)
        bubble_inset_layout.addStretch()

        ocr_padding_layout = QtWidgets.QHBoxLayout()
        ocr_padding_label = MLabel(self.tr("OCR Box Padding (%):"))
        self.ocr_padding_spinbox = MSpinBox().small()
        self.ocr_padding_spinbox.setFixedWidth(70)
        self.ocr_padding_spinbox.setRange(0, 60)
        self.ocr_padding_spinbox.setValue(5)
        self.ocr_padding_spinbox.setToolTip(self.tr(
            "How much larger than the detected box the crop sent to text recognition is.\n"
            "Raise it when recognised text comes back clipped or garbled."
        ))
        ocr_padding_layout.addWidget(ocr_padding_label)
        ocr_padding_layout.addWidget(self.ocr_padding_spinbox)

        ocr_min_padding_label = MLabel(self.tr("Minimum (px):"))
        self.ocr_min_padding_spinbox = MSpinBox().small()
        self.ocr_min_padding_spinbox.setFixedWidth(70)
        self.ocr_min_padding_spinbox.setRange(0, 40)
        self.ocr_min_padding_spinbox.setValue(4)
        self.ocr_min_padding_spinbox.setToolTip(self.tr(
            "A percentage of a small box is still a small number of pixels, which is\n"
            "why tight boxes around short lines get clipped. This is the floor in pixels."
        ))
        ocr_padding_layout.addWidget(ocr_min_padding_label)
        ocr_padding_layout.addWidget(self.ocr_min_padding_spinbox)
        ocr_padding_layout.addStretch()

        inpainter_widget, self.inpainter_combo = create_title_and_combo(self.tr("Inpainter"), self.inpainters, h4=False)
        set_combo_box_width(self.inpainter_combo, self.inpainters)
        self.inpainter_combo.setCurrentText(self.tr("AOT"))

        # Smart Fill paints white and heals smooth backgrounds with no model;
        # this says what happens to lettering over texture. Items carry their
        # internal value as data, so the stored setting never depends on the
        # interface language.
        self.smart_fill_textured_options = [
            ("model", self.tr("Send to the AI model (LaMa) — best, slowest")),
            ("heal", self.tr("Spot heal — copy texture from nearby, no model, fast")),
            ("leave", self.tr("Leave as is — fix by hand")),
        ]
        self.smart_fill_textured_widget, self.smart_fill_textured_combo = create_title_and_combo(
            self.tr("Smart Fill: text over screentone or artwork"),
            [label for _value, label in self.smart_fill_textured_options], h4=False)
        for index, (value, _label) in enumerate(self.smart_fill_textured_options):
            self.smart_fill_textured_combo.setItemData(index, value)
        set_combo_box_width(self.smart_fill_textured_combo,
                            [label for _value, label in self.smart_fill_textured_options])
        self.smart_fill_textured_combo.setToolTip(self.tr(
            "Smart Fill paints white bubbles and heals smooth backgrounds without any model.\n"
            "This decides what happens to lettering over texture:\n"
            "• AI model — LaMa rebuilds the texture. Best result, the slow part of Clean.\n"
            "• Spot heal — screentone, hatching or artwork copied from the best match nearby,\n"
            "  in the colour around it, like the spot healing brush. Fast; an edge or line\n"
            "  running through the text may come out slightly broken.\n"
            "• Leave as is — the text stays, to fix with the healing or clone brush."
        ))
        self.inpainter_combo.currentTextChanged.connect(self._update_smart_fill_widgets)

        inpaint_strategy_widget, self.inpaint_strategy_combo = create_title_and_combo(self.tr("HD Strategy"), self.inpaint_strategy, h4=False)
        set_combo_box_width(self.inpaint_strategy_combo, self.inpaint_strategy)
        self.inpaint_strategy_combo.setCurrentText(self.tr("Resize"))

        # HD Strategy detail widgets
        self.hd_strategy_widgets = QtWidgets.QWidget()
        self.hd_strategy_layout = QtWidgets.QVBoxLayout(self.hd_strategy_widgets)

        # Resize panel
        self.resize_widget = QtWidgets.QWidget()
        about_resize_layout = QtWidgets.QVBoxLayout(self.resize_widget)
        resize_layout = QtWidgets.QHBoxLayout()
        resize_label = MLabel(self.tr("Resize Limit:"))
        about_resize_label = MLabel(self.tr("Resize the longer side of the image to a specific size,\nthen do inpainting on the resized image."))
        self.resize_spinbox = MSpinBox().small()
        self.resize_spinbox.setFixedWidth(70)
        self.resize_spinbox.setMaximum(3000)
        self.resize_spinbox.setValue(960)
        resize_layout.addWidget(resize_label)
        resize_layout.addWidget(self.resize_spinbox)
        resize_layout.addStretch()
        about_resize_layout.addWidget(about_resize_label)
        about_resize_layout.addLayout(resize_layout)
        about_resize_layout.setContentsMargins(5, 5, 5, 5)
        about_resize_layout.addStretch()

        # Crop panel
        self.crop_widget = QtWidgets.QWidget()
        crop_layout = QtWidgets.QVBoxLayout(self.crop_widget)
        about_crop_label = MLabel(self.tr("Crop masking area from the original image to do inpainting."))
        crop_margin_layout = QtWidgets.QHBoxLayout()
        crop_margin_label = MLabel(self.tr("Crop Margin:"))
        self.crop_margin_spinbox = MSpinBox().small()
        self.crop_margin_spinbox.setFixedWidth(70)
        self.crop_margin_spinbox.setMaximum(3000)
        self.crop_margin_spinbox.setValue(512)
        crop_margin_layout.addWidget(crop_margin_label)
        crop_margin_layout.addWidget(self.crop_margin_spinbox)
        crop_margin_layout.addStretch()

        crop_trigger_layout = QtWidgets.QHBoxLayout()
        crop_trigger_label = MLabel(self.tr("Crop Trigger Size:"))
        self.crop_trigger_spinbox = MSpinBox().small()
        self.crop_trigger_spinbox.setFixedWidth(70)
        self.crop_trigger_spinbox.setMaximum(3000)
        self.crop_trigger_spinbox.setValue(512)
        crop_trigger_layout.addWidget(crop_trigger_label)
        crop_trigger_layout.addWidget(self.crop_trigger_spinbox)
        crop_trigger_layout.addStretch()

        crop_layout.addWidget(about_crop_label)
        crop_layout.addLayout(crop_margin_layout)
        crop_layout.addLayout(crop_trigger_layout)
        crop_layout.setContentsMargins(5, 5, 5, 5)

        self.hd_strategy_layout.addWidget(self.resize_widget)
        self.hd_strategy_layout.addWidget(self.crop_widget)

        self.resize_widget.show()
        self.crop_widget.hide()
        self.inpaint_strategy_combo.currentIndexChanged.connect(self._update_hd_strategy_widgets)


        # How Thai is cut into words when text is fitted to a bubble.
        from modules.rendering.render import ICU, PYTHAINLP, icu_available
        self.thai_wrap_label = MLabel(self.tr("Thai word breaking:"))
        self.thai_wrap_combo = MComboBox().small()
        self.thai_wrap_combo.addItem(self.tr("Dictionary (pythainlp)"), PYTHAINLP)
        self.thai_wrap_combo.addItem(self.tr("ICU (as Intl.Segmenter)"), ICU)
        self.thai_wrap_combo.setToolTip(self.tr(
            "Where Thai lines may break when text is fitted to a bubble.\n"
            "Dictionary: pythainlp, the default.\n"
            "ICU: the word breaker browsers use (JavaScript's Intl.Segmenter).\n"
            "Applies to text rendered from now on."
        ))
        if not icu_available():
            item = self.thai_wrap_combo.model().item(1)
            if item is not None:
                item.setEnabled(False)
                item.setToolTip(self.tr("Needs the icu4py package: pip install icu4py"))
        self.thai_wrap_layout = QtWidgets.QHBoxLayout()
        self.thai_wrap_layout.addWidget(self.thai_wrap_label)
        self.thai_wrap_layout.addWidget(self.thai_wrap_combo)
        self.thai_wrap_layout.addStretch()

        self.use_gpu_checkbox = MCheckBox(self.tr("Use GPU"))
        if not is_gpu_available():
            self.use_gpu_checkbox.setVisible(False)


        layout.addWidget(translator_widget)
        layout.addSpacing(10)
        layout.addWidget(detector_widget)
        layout.addLayout(detector_conf_layout)
        layout.addWidget(self.stitch_detection_checkbox)
        layout.addWidget(self.skia_text_checkbox)
        layout.addLayout(self.thai_wrap_layout)
        layout.addWidget(self.free_models_checkbox)
        layout.addSpacing(10)
        layout.addWidget(ocr_widget)
        layout.addLayout(ocr_padding_layout)
        layout.addSpacing(10)
        layout.addWidget(inpainting_label)
        layout.addWidget(self.text_segmentation_checkbox)
        layout.addWidget(self.text_seg_engine_widget)
        layout.addWidget(self.denoise_checkbox)
        layout.addLayout(mask_padding_layout)
        layout.addLayout(bubble_inset_layout)
        layout.addWidget(inpainter_widget)
        layout.addWidget(self.smart_fill_textured_widget)
        layout.addWidget(inpaint_strategy_widget)
        layout.addWidget(self.hd_strategy_widgets)
        layout.addSpacing(10)
        layout.addWidget(self.use_gpu_checkbox)
        layout.addStretch(1)

        self._update_hd_strategy_widgets(self.inpaint_strategy_combo.currentIndex())
        self._update_smart_fill_widgets(self.inpainter_combo.currentText())

    # How to install what each optional engine needs, keyed by the package that
    # is missing. Naming the command is the whole point — "unavailable" alone
    # leaves the user guessing.
    INSTALL_HINTS = {
        'torch': 'pip install torch torchvision "transformers>=5"',
        'torchvision': 'pip install torch torchvision "transformers>=5"',
        'transformers': 'pip install torch torchvision "transformers>=5"',
        'easyocr': 'pip install easyocr',
    }

    def _mark_unavailable_ocr_engines(self):
        """Grey out engines whose Python packages are not installed.

        The entry stays in the list so it can be found and its requirement
        read; Qt will not let it be picked while it is disabled.
        """
        model = self.ocr_combo.model()
        for name, missing in self.unavailable_ocr_engines.items():
            index = self.ocr_combo.findText(name)
            if index < 0:
                continue

            item = model.item(index)
            if item is not None:
                item.setEnabled(False)

            command = self.INSTALL_HINTS.get(missing[0], "")
            tooltip = self.tr("{0} needs: {1}").format(name, ", ".join(missing))
            if command:
                tooltip += "\n" + self.tr("Install with: {0}").format(command)
            tooltip += "\n" + self.tr("Restart the app afterwards.")
            self.ocr_combo.setItemData(index, tooltip, QtCore.Qt.ItemDataRole.ToolTipRole)

    def _update_smart_fill_widgets(self, inpainter: str):
        self.smart_fill_textured_widget.setVisible(inpainter == "Smart Fill")

    def text_seg_engine(self) -> str:
        value = self.text_seg_engine_combo.currentData()
        return value if value in {v for v, _ in self.text_seg_engine_options} else "ctd"

    def set_text_seg_engine(self, value: str) -> None:
        index = self.text_seg_engine_combo.findData(value)
        self.text_seg_engine_combo.setCurrentIndex(index if index >= 0 else 0)

    def smart_fill_textured(self) -> str:
        value = self.smart_fill_textured_combo.currentData()
        return value if value in {v for v, _ in self.smart_fill_textured_options} else "model"

    def set_smart_fill_textured(self, value: str) -> None:
        index = self.smart_fill_textured_combo.findData(value)
        self.smart_fill_textured_combo.setCurrentIndex(index if index >= 0 else 0)

    def _update_hd_strategy_widgets(self, index: int):
        strategy = self.inpaint_strategy_combo.itemText(index)
        self.resize_widget.setVisible(strategy == self.tr("Resize"))
        self.crop_widget.setVisible(strategy == self.tr("Crop"))
        if strategy == self.tr("Original"):
            self.hd_strategy_widgets.setFixedHeight(0)
        else:
            self.hd_strategy_widgets.setFixedHeight(self.hd_strategy_widgets.sizeHint().height())
