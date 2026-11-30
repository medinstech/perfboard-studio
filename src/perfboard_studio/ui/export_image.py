"""The board as a PNG: the 2D view without the window around it.

The scene is drawn whole, at a fixed scale, rather than grabbed from the view: a grab is
cut to whatever the window frames and carries the selection and hover with it. Twelve
pixels per millimetre, as ``BoardSession.render_2d`` draws, because the editor's labels
hold a fixed pixel size (``scenetext``) and read best against the board at about that zoom.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QImageWriter, QPainter
from PySide6.QtWidgets import QGraphicsScene

PX_PER_MM = 12


def scene_image(scene: QGraphicsScene, px_per_mm: int = PX_PER_MM) -> QImage:
    """Everything in ``scene.sceneRect()``, background included, at ``px_per_mm``."""
    source = scene.sceneRect()
    image = QImage(
        round(source.width() * px_per_mm),
        round(source.height() * px_per_mm),
        QImage.Format.Format_ARGB32,
    )
    image.fill(scene.backgroundBrush().color())
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    scene.render(painter, QRectF(0, 0, image.width(), image.height()), source)
    painter.end()
    return image


def export_png(scene: QGraphicsScene, path: str | Path, px_per_mm: int = PX_PER_MM) -> Path:
    """Write ``scene`` to ``path`` as PNG. Raises OSError when Qt reports it could not."""
    out = Path(path)
    writer = QImageWriter(str(out), b"PNG")
    if not writer.write(scene_image(scene, px_per_mm)):
        raise OSError(f"could not write {out}: {writer.errorString()}")
    return out
