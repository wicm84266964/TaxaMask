"""Prepare a single workbench image for the editable Agent Center draft."""
from uuid import uuid4

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtWidgets import QMenu, QMessageBox, QToolButton

from .workbench_controls import describe, icon_button


def visual_attachment(pixmap, name):
    """Encode pixels in memory. Keep the source untouched even for large scans."""
    if pixmap is None or pixmap.isNull():
        raise ValueError("No image")
    image = pixmap.toImage()
    while True:
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise ValueError("PNG encoding failed")
        if buffer.size() <= 8 * 1024 * 1024:
            return dict(id="workbench-" + uuid4().hex, name=name + ".png",
                        type="image", mimeType="image/png", size=buffer.size(),
                        data=bytes(buffer.data().toBase64()).decode("ascii"))
        image = image.scaled(image.width() * 3 // 4, image.height() * 3 // 4,
                             Qt.KeepAspectRatio, Qt.SmoothTransformation)


def workbench_picture(owner, annotated, volume=False):
    canvas = owner.canvas
    if volume:
        axis, index = owner._active_slice_position()
        name = f"slice-{axis.upper()}-{index + 1}"
        if annotated:
            pixmap = canvas.grab()
        else:
            plane = owner._extract_axis_slice(owner.image_volume, axis, index)
            pixmap = owner._render_slice_pixmap(plane)
    else:
        name = "original"
        pixmap = canvas.grab() if annotated else canvas.original_pixmap
    if annotated:
        name = (name + "-" if volume else "") + "annotation-preview"
    return visual_attachment(pixmap, name)


def picture_button(owner, context, open_agent, *, volume=False):
    button = icon_button("picture")
    button.setPopupMode(QToolButton.InstantPopup)
    menu = QMenu(button)
    button.setMenu(menu)
    raw = menu.addAction("")
    preview = menu.addAction("")

    def chinese():
        return getattr(owner, "lang", getattr(owner, "current_lang", "zh")) == "zh"

    def prepare():
        zh = chinese()
        if volume:
            available = owner.image_volume is not None and owner.view_stack.currentWidget() is owner.canvas
            raw.setText("附当前切片" if zh else "Attach current slice")
            rendered = available and getattr(owner, "_displayed_slice_context", None) == owner._slice_render_request(
                *owner._active_slice_position())["context"]
            hint = "请先打开切片复核" if zh else "Open slice review first"
        else:
            pixmap = owner.canvas.original_pixmap
            available = bool(pixmap and not pixmap.isNull())
            if hasattr(owner, "image_id"):
                available = available and bool(owner.project and owner.image_id)
            else:
                available = available and bool(owner.current_image)
            raw.setText("附当前原图" if zh else "Attach original image")
            rendered = available
            hint = "请先选择图片" if zh else "Select an image first"
        raw.setEnabled(available)
        preview.setEnabled(rendered)
        preview.setText("附标注预览" if zh else "Attach annotation preview")
        if not available:
            raw.setText(hint)
        elif not rendered:
            preview.setText("等待切片显示" if zh else "Waiting for slice")

    def attach(annotated):
        try:
            picture = workbench_picture(owner, annotated, volume)
        except (ValueError, OSError, MemoryError, RuntimeError) as error:
            message = "无法生成图片预览" if chinese() else "Cannot prepare the image"
            QMessageBox.warning(owner, "Agent", f"{message}\n{error}")
            return
        open_agent({**context(), "_agent_visual": picture})

    menu.aboutToShow.connect(prepare)
    raw.triggered.connect(lambda: attach(False))
    preview.triggered.connect(lambda: attach(True))
    describe_picture(button, "zh" if chinese() else "en")
    return button


def describe_picture(button, lang):
    describe(button, "附图询问 Agent · 发送前可预览和移除" if lang == "zh"
             else "Ask with an image · Preview or remove before sending")
