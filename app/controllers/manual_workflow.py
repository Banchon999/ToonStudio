from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Sequence

from PySide6 import QtCore

from modules.detection.processor import TextBlockDetector

from modules.ocr.processor import OCRProcessor
from modules.rendering.render import pyside_word_wrap, is_vertical_block, get_best_render_area, font_size_range
from modules.translation.processor import Translator
from modules.utils.common_utils import is_close
from modules.utils.device import resolve_device
from modules.utils.glossary import collect_source_text
from modules.utils.language_utils import get_language_code, is_no_space_lang
from modules.utils.language_utils import to_canonical_language_name
from app.ui.messages import Messages
from app.validation import validate_ocr, validate_translator
from modules.utils.textblock import sort_blk_list
from modules.utils.text_segmentation import segment_page
from modules.utils.translator_utils import is_there_text, format_translations, set_upper_case
from pipeline.webtoon_utils import get_visible_text_items, get_first_visible_block

#: Pages a multi-page Translate (Smart Workflow included) sends at once.
TRANSLATE_CONCURRENCY = 3

if TYPE_CHECKING:
    from app.ui.canvas.text_item import TextBlockItem
    from controller import ComicTranslate
    from modules.utils.textblock import TextBlock


class ManualWorkflowController:
    def __init__(self, main: ComicTranslate) -> None:
        self.main = main

    def _current_file_path(self) -> str | None:
        if 0 <= self.main.curr_img_idx < len(self.main.image_files):
            return self.main.image_files[self.main.curr_img_idx]
        return None

    def _selected_page_paths(self) -> list[str]:
        return self.main.get_selected_page_paths()

    def _cancelled(self) -> bool:
        """Smart Workflow asked to stop; multi-page loops check it between pages."""
        smart = getattr(self.main, "smart_ctrl", None)
        return bool(smart is not None and smart.cancel_requested)

    def _step_callbacks(self, on_done, finished, error=None):
        """(error, finished) callbacks that also tell on_done(ok) how the step went.

        `paths`/`on_done` are how Smart Workflow runs a step on pages of its
        choosing; without on_done these are the step's usual callbacks.
        """
        error = error or self.main.default_error_handler
        failed: list = []

        def on_error(error_tuple):
            failed.append(error_tuple)
            error(error_tuple)

        def on_finished():
            # Every page a webtoon step set aside comes back, from the state
            # it wrote, also after an error (finished runs either way).
            self._reload_parked_webtoon_pages()
            if finished is not None:
                finished()
            if on_done is not None:
                on_done(not failed)

        return on_error, on_finished

    def _load_page_image(self, file_path: str):
        # Read, not kept: every caller is a loop over pages on a worker thread
        # that uses the image and moves on. Storing it in image_data held every
        # page of a Smart Workflow run in memory (6 MB a page at 1200x1800, all
        # of them, past max_images_in_memory) and wrote the GUI thread's dict
        # from a worker.
        img = self.main.image_data.get(file_path)
        if img is None:
            img = self.main.image_ctrl.load_image(file_path)
        return img

    def _prepare_multi_page_context(self, selected_paths: list[str]) -> dict[str, Any]:
        current_file = self._current_file_path()
        current_page_unloaded = False
        if self.main.webtoon_mode:
            manager = getattr(self.main.image_viewer, "webtoon_manager", None)
            scene_mgr = getattr(manager, "scene_item_manager", None) if manager is not None else None
            if scene_mgr is not None:
                scene_mgr.save_all_scene_items_to_states()
                # Every page on screen that the step will rewrite is set aside,
                # not only the one in view: the others' stale items would be
                # saved over the step's results by the next step.
                selected = set(selected_paths)
                for page_idx in sorted(manager.loaded_pages):
                    if 0 <= page_idx < len(self.main.image_files) and self.main.image_files[page_idx] in selected:
                        scene_mgr.park_page(page_idx)
                current_page_unloaded = self.main.curr_img_idx in scene_mgr.parked_pages
        else:
            self.main.image_ctrl.save_current_image_state()

        return {
            "current_file": current_file,
            "current_page_unloaded": current_page_unloaded,
        }

    def _webtoon_scene_manager(self):
        if not self.main.webtoon_mode:
            return None
        manager = getattr(self.main.image_viewer, "webtoon_manager", None)
        return getattr(manager, "scene_item_manager", None) if manager is not None else None

    def _reload_current_webtoon_page(self) -> None:
        """Put the page in view back on the canvas once its state is written.
        The other pages a step set aside come back when the step finishes
        (`_step_callbacks`): a result handler that writes pages one by one
        must not bring back a page whose state it has not written yet."""
        scene_mgr = self._webtoon_scene_manager()
        if scene_mgr is None:
            return
        page_idx = self.main.curr_img_idx
        if not (0 <= page_idx < len(self.main.image_files)):
            return
        scene_mgr.unpark_page(page_idx)
        self.main.text_ctrl.clear_text_edits()

    def _reload_parked_webtoon_pages(self) -> None:
        scene_mgr = self._webtoon_scene_manager()
        if scene_mgr is None or not getattr(scene_mgr, "parked_pages", None):
            return
        scene_mgr.unpark_pages()
        self.main.text_ctrl.clear_text_edits()

    def _copy_blocks_for_current_webtoon_page(self, blk_list: list[TextBlock]) -> list[TextBlock]:
        blocks = [
            blk.deep_copy() if hasattr(blk, "deep_copy") else blk
            for blk in (blk_list or [])
        ]
        if not blocks or not self.main.webtoon_mode:
            return blocks

        manager = getattr(self.main.image_viewer, "webtoon_manager", None)
        scene_mgr = getattr(manager, "scene_item_manager", None) if manager is not None else None
        text_block_mgr = getattr(scene_mgr, "text_block_manager", None) if scene_mgr is not None else None
        page_idx = self.main.curr_img_idx
        if text_block_mgr is None or page_idx < 0 or page_idx >= len(self.main.image_files):
            return blocks

        for blk in blocks:
            text_block_mgr._convert_textblock_coordinates(blk, page_idx, to_scene=True)
        return blocks

    def _set_current_blocks_from_page_state(
        self,
        blk_list: list[TextBlock],
        *,
        current_page_unloaded: bool = False,
    ) -> None:
        if not self.main.webtoon_mode:
            self.main.blk_list = [blk.deep_copy() if hasattr(blk, "deep_copy") else blk for blk in blk_list]
            return

        if current_page_unloaded:
            self._reload_current_webtoon_page()
            return

        self.main.blk_list = self._copy_blocks_for_current_webtoon_page(blk_list)

    def _serialize_rectangles_from_blocks(self, blk_list: list[TextBlock]) -> list[dict]:
        rects: list[dict] = []
        for blk in blk_list:
            x1, y1, x2, y2 = blk.xyxy
            rects.append(
                {
                    "rect": (float(x1), float(y1), float(x2 - x1), float(y2 - y1)),
                    "rotation": float(getattr(blk, "angle", 0)),
                    "transform_origin": tuple(blk.tr_origin_point) if getattr(blk, "tr_origin_point", None) else (0.0, 0.0),
                }
            )
        return rects

    def _serialize_segmentation_strokes(self, blk_list: list[TextBlock], image=None) -> list[dict]:
        strokes: list[dict] = []
        for _blk, stroke in self._segmentation_strokes(blk_list, image):
            if stroke is not None:
                strokes.append(stroke)
        return strokes

    def _segmentation_strokes(self, blk_list: list[TextBlock], image=None) -> list[tuple[TextBlock, Any]]:
        """(block, stroke) for each block of one page. Run on a worker.

        The page's text-model prediction is computed here (`segment_page`,
        cached, so the Clean that follows reuses it). Without it the strokes
        came from thresholding each box, and on real pages that painted box
        frames, smoke and SFX red along with the lettering.
        """
        if image is None:
            image = self.main.image_viewer.get_image_array()
        page_text_mask = segment_page(image, self.main.settings_page, blk_list) if image is not None else None
        build_stroke = self.main.image_viewer.drawing_manager.make_segmentation_stroke_data
        results = []
        for blk in blk_list:
            if blk.xyxy is None or len(blk.xyxy) < 4:
                continue
            results.append((blk, build_stroke(blk, image, page_text_mask=page_text_mask)))
        return results

    def block_detect(self, load_rects: bool = True, paths: list[str] | None = None, on_done=None) -> None:
        selected_paths = paths if paths is not None else self._selected_page_paths()
        if paths is not None or len(selected_paths) > 1:
            self.main.loading.setVisible(True)
            self.main.disable_hbutton_group()
            context = self._prepare_multi_page_context(selected_paths)
            source_lang_fallback = to_canonical_language_name(
                self.main.s_combo.currentText(),
                self.main.lang_mapping,
            )

            def detect_selected_pages() -> dict[str, list[TextBlock]]:
                if self.main.pipeline.block_detection.block_detector_cache is None:
                    self.main.pipeline.block_detection.block_detector_cache = TextBlockDetector(self.main.settings_page)
                detector = self.main.pipeline.block_detection.block_detector_cache
                results: dict[str, list[TextBlock]] = {}
                for file_path in selected_paths:
                    if self._cancelled():
                        break
                    image = self._load_page_image(file_path)
                    if image is None:
                        continue
                    blk_list = detector.detect(image)
                    state = self.main.image_states.get_page_state(file_path, {})
                    source_lang = state.get("source_lang", source_lang_fallback)
                    if blk_list:
                        get_best_render_area(blk_list, image)
                    self.main.pipeline.block_detection.annotate_language_if_auto(image, blk_list, source_lang)
                    rtl = source_lang == "Japanese"
                    results[file_path] = sort_blk_list(blk_list, rtl)
                return results

            def on_detect_ready(results: dict[str, list[TextBlock]]) -> None:
                current_file = context["current_file"]
                current_blocks: list[TextBlock] | None = None
                for file_path, blk_list in (results or {}).items():
                    state = self.main.image_states.get_page_state(file_path)
                    if state is None:
                        continue
                    state["blk_list"] = blk_list
                    viewer_state = state.setdefault("viewer_state", {})
                    viewer_state["rectangles"] = self._serialize_rectangles_from_blocks(blk_list)
                    if file_path == current_file:
                        current_blocks = blk_list

                if current_blocks is not None:
                    if self.main.webtoon_mode:
                        self._set_current_blocks_from_page_state(
                            current_blocks,
                            current_page_unloaded=context["current_page_unloaded"],
                        )
                    elif load_rects:
                        self.main.blk_list = [blk.deep_copy() if hasattr(blk, "deep_copy") else blk for blk in current_blocks]
                        self.main.pipeline.load_box_coords(self.main.blk_list)

                if results:
                    self.main.mark_project_dirty()

            error_cb, finished_cb = self._step_callbacks(on_done, self.main.on_manual_finished)
            self.main.run_threaded(
                detect_selected_pages,
                on_detect_ready,
                error_cb,
                finished_cb,
            )
            return

        self.main.loading.setVisible(True)
        self.main.disable_hbutton_group()
        self.main.run_threaded(
            self.main.pipeline.detect_blocks,
            self.main.pipeline.on_blk_detect_complete,
            self.main.default_error_handler,
            self.main.on_manual_finished,
            load_rects,
        )

    def finish_ocr_translate(self, single_block: bool = False) -> None:
        if self.main.blk_list:
            if single_block:
                rect = self.main.image_viewer.selected_rect
            else:
                if self.main.webtoon_mode:
                    first_block = get_first_visible_block(
                        self.main.blk_list, self.main.image_viewer
                    )
                    if first_block is None:
                        first_block = self.main.blk_list[0]
                else:
                    first_block = self.main.blk_list[0]
                rect = self.main.rect_item_ctrl.find_corresponding_rect(first_block, 0.5)
            self.main.image_viewer.select_rectangle(rect)
        self.main.set_tool("box")
        self.main.on_manual_finished()

    def ocr(self, single_block: bool = False, paths: list[str] | None = None, on_done=None) -> None:
        if not validate_ocr(self.main):
            if on_done is not None:
                on_done(False)
            return
        selected_paths = paths if paths is not None else self._selected_page_paths()
        if (paths is not None or len(selected_paths) > 1) and not single_block:
            self.main.loading.setVisible(True)
            self.main.disable_hbutton_group()
            context = self._prepare_multi_page_context(selected_paths)
            source_lang_fallback = to_canonical_language_name(
                self.main.s_combo.currentText(),
                self.main.lang_mapping,
            )

            def ocr_selected_pages() -> dict[str, list[TextBlock]]:
                cache_manager = self.main.pipeline.cache_manager
                ocr = OCRProcessor()
                ocr_model = self.main.settings_page.get_tool_selection("ocr")
                device = resolve_device(self.main.settings_page.is_gpu_enabled())
                results: dict[str, list[TextBlock]] = {}
                for file_path in selected_paths:
                    if self._cancelled():
                        break
                    state = self.main.image_states.get_page_state(file_path, {})
                    blk_list = state.get("blk_list", [])
                    if not blk_list:
                        continue
                    image = self._load_page_image(file_path)
                    if image is None:
                        continue
                    source_lang = state.get("source_lang", source_lang_fallback)
                    cache_key = cache_manager._get_ocr_cache_key(image, source_lang, ocr_model, device)
                    # A page whose blocks already hold the cached text is
                    # being read again on purpose (see OCRHandler.OCR_image).
                    reread = cache_manager.ocr_cache_would_change_nothing(cache_key, blk_list)
                    if not reread and cache_manager._can_serve_all_blocks_from_ocr_cache(cache_key, blk_list):
                        cache_manager._apply_cached_ocr_to_blocks(cache_key, blk_list)
                    else:
                        ocr.initialize(self.main, source_lang)
                        ocr.process(image, blk_list)
                        cache_manager._cache_ocr_results(cache_key, blk_list)
                    results[file_path] = blk_list
                return results

            def on_ocr_ready(results: dict[str, list[TextBlock]]) -> None:
                current_file = context["current_file"]
                for file_path, blk_list in (results or {}).items():
                    state = self.main.image_states.get_page_state(file_path)
                    if state is None:
                        continue
                    state["blk_list"] = blk_list
                    if file_path == current_file:
                        self._set_current_blocks_from_page_state(
                            blk_list,
                            current_page_unloaded=context["current_page_unloaded"],
                        )

                if results:
                    self.main.mark_project_dirty()

            error_cb, finished_cb = self._step_callbacks(on_done, lambda: self.finish_ocr_translate(single_block))
            self.main.run_threaded(
                ocr_selected_pages,
                on_ocr_ready,
                error_cb,
                finished_cb,
            )
            return

        # Segment and Render take the boxes off the canvas, and the blocks
        # stay. OCR used to need the boxes, so after Clean the button did
        # nothing at all and the only way to read a page again was to undo
        # back to before it. The boxes come back with the blocks they stand for.
        if (not self.main.webtoon_mode and not single_block and self.main.blk_list
                and self.main.image_viewer.hasPhoto() and not self.main.image_viewer.rectangles):
            self.main.pipeline.load_box_coords(self.main.blk_list)

        self.main.loading.setVisible(True)
        self.main.disable_hbutton_group()

        if self.main.webtoon_mode:
            self.main.run_threaded(
                lambda: self.main.pipeline.OCR_webtoon_visible_area(single_block),
                None,
                self.main.default_error_handler,
                lambda: self.finish_ocr_translate(single_block),
            )
        else:
            self.main.run_threaded(
                lambda: self.main.pipeline.OCR_image(single_block),
                None,
                self.main.default_error_handler,
                lambda: self.finish_ocr_translate(single_block),
            )

    def translate_image(self, single_block: bool = False, paths: list[str] | None = None, on_done=None) -> None:
        selected_paths = paths if paths is not None else self._selected_page_paths()
        if (paths is not None or len(selected_paths) > 1) and not single_block:
            has_any_text = False
            for file_path in selected_paths:
                blk_list = self.main.image_states.blk_list(file_path)
                if is_there_text(blk_list):
                    has_any_text = True
                    break
            if not has_any_text:
                if on_done is not None:
                    on_done(True)
                return
            for file_path in selected_paths:
                target_lang = self.main.image_states.get_page_state(file_path, {}).get(
                    "target_lang",
                    to_canonical_language_name(
                        self.main.t_combo.currentText(),
                        self.main.lang_mapping,
                    ),
                )
                if not validate_translator(self.main, target_lang):
                    if on_done is not None:
                        on_done(False)
                    return

            self.main.loading.setVisible(True)
            self.main.disable_hbutton_group()
            context = self._prepare_multi_page_context(selected_paths)
            source_lang_fallback = to_canonical_language_name(
                self.main.s_combo.currentText(),
                self.main.lang_mapping,
            )
            target_lang_fallback = to_canonical_language_name(
                self.main.t_combo.currentText(),
                self.main.lang_mapping,
            )
            settings_page = self.main.settings_page
            translator_key = settings_page.get_translator_cache_key()
            upper_case = settings_page.ui.uppercase_checkbox.isChecked()

            glossary_issues: list = []

            def translate_selected_pages() -> dict[str, list[TextBlock]]:
                cache_manager = self.main.pipeline.cache_manager
                jobs = []
                for file_path in selected_paths:
                    state = self.main.image_states.get_page_state(file_path, {})
                    blk_list = state.get("blk_list", [])
                    if blk_list:
                        jobs.append((
                            file_path, blk_list,
                            state.get("source_lang", source_lang_fallback),
                            state.get("target_lang", target_lang_fallback),
                        ))

                def translate_page(job):
                    file_path, blk_list, source_lang, target_lang = job
                    if self._cancelled():
                        return None
                    image = self._load_page_image(file_path)
                    if image is None:
                        return None
                    translator = Translator(self.main, source_lang, target_lang)
                    # Per page, not hoisted above the loop: match-only glossary
                    # terms depend on each page's own OCR text, so one page's
                    # matches must not leak into another's prompt or cache key.
                    extra_context = settings_page.get_extra_context(
                        collect_source_text(blk_list)
                    )
                    cache_key = cache_manager._get_translation_cache_key(
                        image,
                        source_lang,
                        target_lang,
                        translator_key,
                        extra_context,
                    )
                    if cache_manager._can_serve_all_blocks_from_translation_cache(cache_key, blk_list):
                        cache_manager._apply_cached_translations_to_blocks(cache_key, blk_list)
                    else:
                        translator.translate(blk_list, image, extra_context)
                        cache_manager._cache_translation_results(cache_key, blk_list)
                    set_upper_case(blk_list, upper_case)
                    return blk_list, translator.check_glossary(blk_list)

                # Each page is its own request and waits on the network, so
                # several are in flight at once. Pages share one engine object,
                # set up for one language pair: a selection mixing pairs goes
                # one page at a time. The first page goes alone, so the engine
                # is built once rather than by several threads at the same time.
                pairs = {(src, trg) for _p, _b, src, trg in jobs}
                workers = TRANSLATE_CONCURRENCY if len(pairs) == 1 else 1
                done: dict[str, tuple] = {}
                if jobs:
                    first = translate_page(jobs[0])
                    if first is not None:
                        done[jobs[0][0]] = first
                rest = jobs[1:]
                if rest and workers > 1:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futures = [(job[0], pool.submit(translate_page, job)) for job in rest]
                        try:
                            for file_path, future in futures:
                                result = future.result()
                                if result is not None:
                                    done[file_path] = result
                        except BaseException:
                            for _p, future in futures:
                                future.cancel()
                            raise
                else:
                    for job in rest:
                        result = translate_page(job)
                        if result is not None:
                            done[job[0]] = result

                results: dict[str, list[TextBlock]] = {}
                for file_path, _b, _s, _t in jobs:   # in page order
                    if file_path in done:
                        blk_list, issues = done[file_path]
                        results[file_path] = blk_list
                        glossary_issues.extend(issues)
                return results

            def on_translation_ready(results: dict[str, list[TextBlock]]) -> None:
                current_file = context["current_file"]
                for file_path, blk_list in (results or {}).items():
                    state = self.main.image_states.get_page_state(file_path)
                    if state is None:
                        continue
                    state["blk_list"] = blk_list
                    if file_path == current_file:
                        self._set_current_blocks_from_page_state(
                            blk_list,
                            current_page_unloaded=context["current_page_unloaded"],
                        )

                if results:
                    self.main.mark_project_dirty()
                self.report_glossary_issues(glossary_issues)

            error_cb, finished_cb = self._step_callbacks(
                on_done, lambda: self.update_translated_text_items(single_block))
            self.main.run_threaded(
                translate_selected_pages,
                on_translation_ready,
                error_cb,
                finished_cb,
            )
            return

        target_lang = self.main.t_combo.currentText()
        if not is_there_text(self.main.blk_list) or not validate_translator(
            self.main, target_lang
        ):
            return
        self.main.loading.setVisible(True)
        self.main.disable_hbutton_group()

        if self.main.webtoon_mode:
            self.main.run_threaded(
                lambda: self.main.pipeline.translate_webtoon_visible_area(single_block),
                self.report_glossary_issues,
                self.main.default_error_handler,
                lambda: self.update_translated_text_items(single_block),
            )
        else:
            self.main.run_threaded(
                lambda: self.main.pipeline.translate_image(single_block),
                self.report_glossary_issues,
                self.main.default_error_handler,
                lambda: self.update_translated_text_items(single_block),
            )

    def report_glossary_issues(self, issues) -> None:
        """Warn, on the GUI thread, that a translation ignored glossary terms.

        Only a warning, by the owner's choice: re-translating automatically
        would spend another request and could still come back the same.
        """
        # Kept for the editor's Glossary tab, which shows the last warning.
        self.main.last_glossary_issues = list(issues or [])
        if issues:
            Messages.show_glossary_issues(self.main, issues)

    def _get_visible_text_items(self) -> list[TextBlockItem]:
        if not self.main.webtoon_mode:
            return self.main.image_viewer.text_items
        return get_visible_text_items(
            self.main.image_viewer.text_items, self.main.image_viewer.webtoon_manager
        )

    def update_translated_text_items(self, single_blk: bool) -> None:
        
        def set_new_text(
            text_item: TextBlockItem, 
            wrapped: str, 
            font_size: int
        ) -> None:
            text_item.set_plain_text(wrapped)
            text_item.set_font_size(font_size)

        text_items_to_process = self._get_visible_text_items()
        if not text_items_to_process:
            self.finish_ocr_translate(single_blk)
            return

        rs = self.main.render_settings()
        upper = rs.upper_case
        target_lang_en = self.main.lang_mapping.get(self.main.t_combo.currentText(), None)
        trg_lng_cd = get_language_code(target_lang_en)

        def on_format_finished() -> None:
            for text_item in text_items_to_process:
                text_item.handleDeselection()
                x1, y1 = int(text_item.pos().x()), int(text_item.pos().y())
                rot = text_item.rotation()

                blk = next(
                    (
                        b
                        for b in self.main.blk_list
                        if is_close(b.xyxy[0], x1, 5)
                        and is_close(b.xyxy[1], y1, 5)
                        and is_close(b.angle, rot, 1)
                    ),
                    None,
                )
                if not (blk and blk.translation):
                    continue

                vertical = is_vertical_block(blk, trg_lng_cd)
                top, bottom = font_size_range(blk, self.main.blk_list, text_item.font_family,
                                              rs.min_font_size, rs.max_font_size, rs.auto_font_size)
                wrap_args = (
                    blk.translation,
                    text_item.font_family,
                    blk.xyxy[2] - blk.xyxy[0],
                    blk.xyxy[3] - blk.xyxy[1],
                    float(text_item.line_spacing),
                    float(text_item.outline_width),
                    text_item.bold,
                    text_item.italic,
                    text_item.underline,
                    text_item.alignment,
                    text_item.direction,
                    top,
                    bottom,
                    vertical,
                    is_no_space_lang(trg_lng_cd),
                )

                self.main.run_threaded(
                    pyside_word_wrap,
                    lambda wrap_res, ti=text_item: set_new_text(
                        ti, wrap_res[0], wrap_res[1]
                    ),
                    self.main.default_error_handler,
                    None,
                    *wrap_args,
                )

            self.main.run_finish_only(finished_callback=self.main.on_manual_finished)

        self.main.run_threaded(
            lambda: format_translations(self.main.blk_list, trg_lng_cd, upper_case=upper),
            None,
            self.main.default_error_handler,
            on_format_finished,
        )

    def inpaint_and_set(self, paths: list[str] | None = None, on_done=None) -> None:
        if not self.main.image_viewer.hasPhoto():
            if on_done is not None:
                on_done(False)
            return

        selected_paths = paths if paths is not None else self._selected_page_paths()
        if paths is not None or len(selected_paths) > 1:
            self.main.text_ctrl.clear_text_edits()
            self.main.loading.setVisible(True)
            self.main.disable_hbutton_group()
            context = self._prepare_multi_page_context(selected_paths)

            def inpaint_selected_pages() -> dict[str, list[dict]]:
                results: dict[str, list[dict]] = {}
                path_to_index = {p: i for i, p in enumerate(self.main.image_files)}

                for file_path in selected_paths:
                    if self._cancelled():
                        break
                    state = self.main.image_states.get_page_state(file_path, {})
                    strokes = state.get("brush_strokes", [])
                    if not strokes:
                        continue
                    blk_list = state.get("blk_list", [])
                    image = self._load_page_image(file_path)
                    if image is None:
                        continue

                    patches = self.main.pipeline.inpainting.inpaint_page_from_saved_strokes(
                        image,
                        strokes,
                        blk_list=blk_list,
                    )

                    if self.main.webtoon_mode and patches:
                        page_idx = path_to_index.get(file_path)
                        if page_idx is not None:
                            for patch in patches:
                                x, y, _w, _h = patch['bbox']
                                scene_pos = self.main.image_viewer.page_to_scene_coordinates(
                                    page_idx,
                                    QtCore.QPointF(x, y),
                                )
                                if scene_pos is not None:
                                    patch['scene_pos'] = [scene_pos.x(), scene_pos.y()]
                                    patch['page_index'] = page_idx

                    results[file_path] = patches

                return results

            def on_selected_inpaint_ready(results: dict[str, list[dict]]) -> None:
                current_file = context["current_file"]
                processed_any = False

                for file_path, patches in (results or {}).items():
                    stack = self.main.undo_stacks.get(file_path)
                    if stack is not None:
                        stack.beginMacro("inpaint")
                    try:
                        if patches:
                            self.main.image_ctrl.on_inpaint_patches_processed(patches, file_path)
                    finally:
                        if stack is not None:
                            stack.endMacro()

                    state = self.main.image_states.get_page_state(file_path)
                    if state is not None:
                        state['brush_strokes'] = []
                    processed_any = True

                if not self.main.webtoon_mode and current_file in (results or {}):
                    self.main.image_viewer.clear_brush_strokes(page_switch=True)

                if self.main.webtoon_mode and context["current_page_unloaded"]:
                    self._reload_current_webtoon_page()

                if processed_any:
                    self.main.mark_project_dirty()

            error_cb, finished_cb = self._step_callbacks(on_done, self.main.on_manual_finished)
            self.main.run_threaded(
                inpaint_selected_pages,
                on_selected_inpaint_ready,
                error_cb,
                finished_cb,
            )
            return

        if self.main.image_viewer.has_drawn_elements():
            self.main.text_ctrl.clear_text_edits()
            self.main.loading.setVisible(True)
            self.main.disable_hbutton_group()
            self.main.undo_group.activeStack().beginMacro("inpaint")
            self.main.run_threaded(
                self.main.pipeline.inpaint,
            self.main.pipeline.inpaint_complete,
                self.main.default_error_handler,
                self.main.on_manual_finished,
            )
        elif not self.main.image_viewer.selection.is_empty():
            # No mask, but a selection: that is what the user marked, so clean it.
            self.main.selection_ctrl.clean_selection()
        else:
            # Cleaning with nothing marked used to fall off the end of this
            # branch and do nothing at all — no patch, no error, no message —
            # which is indistinguishable from a broken button. Say what is
            # missing instead.
            Messages.show_nothing_to_clean(self.main)

    def blk_detect_segment(
        self, 
        result: tuple[list[TextBlock], bool] | tuple[list[TextBlock], bool, Any]
    ) -> None:
        
        detected, strokes = result
        blk_list = detected[0]
        self.main.blk_list = blk_list
        self.main.undo_group.activeStack().beginMacro("draw_segmentation_boxes")
        for blk, stroke in strokes:
            if stroke is not None:
                self.main.image_viewer.draw_segmentation_lines(blk.xyxy, stroke=stroke)
        self.main.undo_group.activeStack().endMacro()

    def _detect_and_segment(self):
        """Detect blocks, then their strokes, on the worker (Segment with no blocks yet)."""
        detected = self.main.pipeline.detect_blocks()
        if not detected:
            return ([], True, None), []
        blk_list = detected[0] or []
        if self.main.webtoon_mode:
            self.main.blk_list = blk_list
            strokes = self.main.pipeline.segment_webtoon_visible_area()
        else:
            strokes = self._segmentation_strokes(blk_list)
        return detected, strokes

    def load_segmentation_points(self, paths: list[str] | None = None, on_done=None) -> None:
        if not self.main.image_viewer.hasPhoto() and on_done is not None:
            on_done(False)
        if self.main.image_viewer.hasPhoto():
            self.main.text_ctrl.clear_text_edits()
            self.main.disable_hbutton_group()
            if paths is None:
                # The button: make way for the strokes on the page in view.
                # Smart Workflow leaves the canvas alone — a page it skips
                # keeps its boxes and rendered text.
                self.main.set_tool("brush")
                self.main.image_viewer.clear_rectangles()
                self.main.image_viewer.clear_text_items()

            self.main.loading.setVisible(True)
            self.main.disable_hbutton_group()

            selected_paths = paths if paths is not None else self._selected_page_paths()
            if paths is not None or len(selected_paths) > 1:
                self.main.undo_group.activeStack().beginMacro("draw_segmentation_boxes")
                context = self._prepare_multi_page_context(selected_paths)

                def compute_selected_bboxes() -> dict[str, tuple[list[TextBlock], list[dict]]]:
                    results = {}
                    for file_path in selected_paths:
                        if self._cancelled():
                            break
                        state = self.main.image_states.get_page_state(file_path, {})
                        blk_list = state.get("blk_list", [])
                        if not blk_list:
                            continue
                        image = self._load_page_image(file_path)
                        if image is None:
                            continue
                        strokes = self._serialize_segmentation_strokes(blk_list, image)
                        results[file_path] = (blk_list, strokes)
                    return results

                def on_selected_bboxes_ready(results: dict[str, tuple[list[TextBlock], list[dict]]]) -> None:
                    current_file = context["current_file"]
                    for file_path, (blk_list, strokes) in (results or {}).items():
                        state = self.main.image_states.get_page_state(file_path)
                        if state is None:
                            continue
                        state["blk_list"] = blk_list
                        viewer_state = state.setdefault("viewer_state", {})
                        viewer_state["rectangles"] = []
                        state["brush_strokes"] = strokes
                        if file_path == current_file:
                            self._set_current_blocks_from_page_state(
                                blk_list,
                                current_page_unloaded=context["current_page_unloaded"],
                            )

                    if (
                        not self.main.webtoon_mode
                        and current_file is not None
                        and current_file in (results or {})
                    ):
                        for stroke in results[current_file][1]:
                            self.main.image_viewer.draw_segmentation_lines(None, stroke=stroke)

                    if results:
                        self.main.mark_project_dirty()
                    self.main.undo_group.activeStack().endMacro()

                def on_selected_bboxes_error(error_tuple: tuple) -> None:
                    try:
                        self.main.undo_group.activeStack().endMacro()
                    except Exception:
                        pass
                    self.main.default_error_handler(error_tuple)

                error_cb, finished_cb = self._step_callbacks(
                    on_done, self.main.on_manual_finished, error=on_selected_bboxes_error)
                self.main.run_threaded(
                    compute_selected_bboxes,
                    on_selected_bboxes_ready,
                    error_cb,
                    finished_cb,
                )
                return

            if self.main.blk_list:
                self.main.undo_group.activeStack().beginMacro("draw_segmentation_boxes")

                if self.main.webtoon_mode:
                    self.main.run_threaded(
                        lambda: self.main.pipeline.segment_webtoon_visible_area(),
                        self._on_segmentation_bboxes_ready,
                        self.main.default_error_handler,
                        self.main.on_manual_finished,
                    )
                else:

                    self.main.run_threaded(
                        lambda: self._segmentation_strokes(self.main.blk_list),
                        self._on_segmentation_bboxes_ready,
                        self.main.default_error_handler,
                        self.main.on_manual_finished,
                    )

            else:
                self.main.run_threaded(
                    self._detect_and_segment,
                    self.blk_detect_segment,
                    self.main.default_error_handler,
                    self.main.on_manual_finished,
                )

    def _on_segmentation_bboxes_ready(
        self, 
        results: Sequence[tuple[TextBlock, Any] | TextBlock]
    ) -> None:
        for blk, stroke in results:
            if stroke is not None:
                self.main.image_viewer.draw_segmentation_lines(blk.xyxy, stroke=stroke)
        self.main.undo_group.activeStack().endMacro()
