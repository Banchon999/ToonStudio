"""Closing the window while a project save runs on a worker.

CI crashed with a segfault inside sqlite3 (PR #93, test_batch_prefetch): the
batch's auto-save was writing blobs on a worker thread through the cached
connection while the window's closeEvent closed that connection
(shutdown_autosave → close_state_store → close_cached_connection). The save
wrote blobs without the connection's lock, and close never took it. Now the
save holds the lock from its first blob to its last row and close waits for it.
"""

import threading

import numpy as np
import pytest
from PIL import Image

from app.projects import project_state_v2 as v2
from app.projects.page_state_store import PageStateStore


@pytest.fixture
def controller(qapp):
    import controller as controller_mod

    win = controller_mod.ComicTranslate()
    yield win
    win._skip_close_prompt = True
    win.close()


def _one_page(controller, tmp_path):
    page = tmp_path / "001.png"
    Image.fromarray(np.full((40, 60, 3), 200, dtype=np.uint8)).save(page)
    path = str(page)
    controller.image_files = [path]
    controller.image_data = {path: np.full((40, 60, 3), 200, dtype=np.uint8)}
    controller.image_states = PageStateStore({
        path: PageStateStore.build_page_state(
            viewer_state={}, source_lang="Korean", target_lang="English",
            brush_strokes=[], blk_list=[], skip=False, export_group_name="ch1",
        )
    })


def test_closing_waits_for_a_save_in_progress(controller, tmp_path, monkeypatch):
    _one_page(controller, tmp_path)
    proj = str(tmp_path / "proj.ctpr")
    v2.save_state_to_proj_file_v2(controller, proj)        # the cached connection exists now

    inside, go_on = threading.Event(), threading.Event()
    real = v2.ensure_lazy_blob_materialized

    def paused(path):
        inside.set()
        go_on.wait(10)
        return real(path)

    monkeypatch.setattr(v2, "ensure_lazy_blob_materialized", paused)
    errors = []

    def save():
        try:
            v2.save_state_to_proj_file_v2(controller, proj)
        except Exception as exc:                            # noqa: BLE001
            errors.append(exc)

    saver = threading.Thread(target=save)
    saver.start()
    assert inside.wait(10), "the save never reached its blobs"

    closer = threading.Thread(target=v2.close_cached_connection)
    closer.start()
    closer.join(0.5)
    assert closer.is_alive(), "close did not wait for the save using the connection"

    go_on.set()
    saver.join(10)
    closer.join(10)
    assert not saver.is_alive() and not closer.is_alive()
    assert errors == []

    v2.load_state_from_proj_file_v2(controller, proj)
    assert len(controller.image_files) == 1
