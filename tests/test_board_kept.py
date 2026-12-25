"""The board, its shadow and its fingers are painted once per zoom (``view2d._paint_kept``)."""

from __future__ import annotations

import os
import pathlib

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMarginsF, QRectF, QTemporaryDir, QTimer
from PySide6.QtGui import QImage, QPageLayout, QPainter, QPdfWriter
from PySide6.QtWidgets import QApplication, QGraphicsView

from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import view2d
from perfboard_studio.ui.view2d import BoardScene, BoardSubstrateItem, EdgeConnectorItem

EXAMPLE = pathlib.Path(__file__).resolve().parent.parent / "examples" / "relay-and-supply.perf"


@pytest.fixture
def scene():
    app = QApplication.instance() or QApplication(["perfboard-studio-tests"])
    assert app is not None
    made = BoardScene(
        parse_document_or_throw(EXAMPLE.read_text(encoding="utf-8")), footprint_lookup()
    )
    # Alone, so nothing over them hides a difference.
    for item in made.items():
        if not isinstance(item, BoardSubstrateItem | EdgeConnectorItem):
            item.setVisible(False)
    assert sorted(type(item).__name__ for item in kept(made)) == [
        "BoardSubstrateItem", "EdgeConnectorItem", "EdgeConnectorItem",
    ]
    return made


def painted(scene: BoardScene, scale: float = 9.0, ratio: float = 1.5) -> QImage:
    area = scene.itemsBoundingRect()
    image = QImage(
        round(area.width() * scale * ratio), round(area.height() * scale * ratio),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.setDevicePixelRatio(ratio)
    image.fill(0xFF20242C)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scene.render(painter, QRectF(0, 0, area.width() * scale, area.height() * scale), area)
    painter.end()
    return image


def same(a: QImage, b: QImage) -> bool:
    """Alike but for edges: a kept picture lands within an eighth of a pixel of where it was
    painted (``ART_CACHE_PHASES``), so an edge pixel may differ by an eighth of its contrast."""
    assert a.size() == b.size()
    apart = [abs(x - y) for x, y in zip(bytes(a.constBits()), bytes(b.constBits()), strict=True)]
    return max(apart) <= 32 and sum(d > 6 for d in apart) < len(apart) * 0.01


def kept(scene: BoardScene) -> list[BoardSubstrateItem | EdgeConnectorItem]:
    return [i for i in scene.items() if isinstance(i, BoardSubstrateItem | EdgeConnectorItem)]


def test_the_kept_picture_is_the_one_that_was_painted(scene, monkeypatch) -> None:
    direct = painted(scene)
    assert all(item.art_cache._image is None for item in kept(scene)), "first sight is painted"
    painted(scene)
    assert all(item.art_cache._image is not None for item in kept(scene))
    # From here on only the picture can be drawn.
    monkeypatch.setattr(BoardSubstrateItem, "_paint_board", None)
    monkeypatch.setattr(EdgeConnectorItem, "_paint_fingers", None)
    assert same(painted(scene), direct)


def test_a_picked_row_of_fingers_is_marked_and_unmarked(scene) -> None:
    for _ in range(3):
        plain = painted(scene)
    row = next(iter(scene.connector_items.values()))
    row.setSelected(True)
    for _ in range(3):
        picked = painted(scene)
        assert not same(picked, plain)
    row.setSelected(False)
    for _ in range(3):
        assert same(painted(scene), plain)


def test_a_new_zoom_is_drawn_sharp_once_it_has_settled(scene) -> None:
    for _ in range(3):
        painted(scene)
    scene.art_refresh.stop()
    painted(scene, 10.0)
    assert scene.art_refresh.isActive(), "the stretched picture asks to be drawn again"
    painted(scene, 10.0)
    settled = painted(scene, 10.0)
    for item in kept(scene):
        assert not item.art_cache.stale
        item.art_cache = view2d.ArtCache()
    assert same(settled, painted(scene, 10.0))


def test_the_print_is_drawn_in_lines_and_kept_nowhere(scene) -> None:
    folder = QTemporaryDir()
    writer = QPdfWriter(folder.filePath("board.pdf"))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    for _ in range(3):
        painter = QPainter(writer)
        scene.render(painter)
        painter.end()
    assert all(item.art_cache._image is None for item in kept(scene))


def test_a_view_paints_the_board_once_for_a_still_zoom(scene, monkeypatch) -> None:
    times = []
    real = BoardSubstrateItem._paint_board
    monkeypatch.setattr(
        BoardSubstrateItem, "_paint_board", lambda self, p: (times.append(1), real(self, p))
    )
    view = QGraphicsView(scene)
    view.resize(500, 400)
    view.scale(6, 6)
    view.show()
    QApplication.processEvents()
    for _ in range(6):
        view.viewport().repaint()
    assert 1 <= len(times) <= 2
    view.close()
    assert isinstance(scene.art_refresh, QTimer)
