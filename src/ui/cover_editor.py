from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton, 
                               QWidget, QSlider, QLabel, QFileDialog, QMessageBox)
from PySide6.QtCore import Qt, QRectF, QPoint, QSize, Signal, QRect
from PySide6.QtGui import QPixmap, QPainter, QColor, QPen, QImage, QPainterPath
import os

class ImageCropper(QWidget):
    zoom_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source_pixmap = None
        self.scale_factor = 1.0
        self.offset = QPoint(0, 0)
        self.last_mouse_pos = QPoint()
        self.is_panning = False
        
        # Target size for the cover (220x200)
        self.crop_size = QSize(220, 200)
        # Display scaling (1.5x) for better visibility in editor
        self.display_scale = 1.5 
        self.crop_display_size = self.crop_size * self.display_scale
        
        self.setMinimumSize(400, 400)
        self.setCursor(Qt.OpenHandCursor)

    def set_image(self, image_path):
        self.source_pixmap = QPixmap(image_path)
        if self.source_pixmap.isNull():
            return False
            
        # Initial fit
        self.reset_view()
        return True

    def reset_view(self):
        if not self.source_pixmap:
            return
            
        # Fit image to crop area initially
        w_ratio = self.crop_display_size.width() / self.source_pixmap.width()
        h_ratio = self.crop_display_size.height() / self.source_pixmap.height()
        self.scale_factor = max(w_ratio, h_ratio)
        
        # Center image
        scaled_w = self.source_pixmap.width() * self.scale_factor
        scaled_h = self.source_pixmap.height() * self.scale_factor
        
        center_x = self.width() / 2
        center_y = self.height() / 2
        
        self.offset = QPoint(
            int(center_x - scaled_w / 2),
            int(center_y - scaled_h / 2)
        )
        self.update()
        self.zoom_changed.emit(int(self.scale_factor * 100))

    def set_zoom_level(self, percent):
        if not self.source_pixmap:
            return
            
        new_scale = percent / 100.0
        if new_scale <= 0.01: return
        
        # Scale around center
        center_x = self.width() / 2
        center_y = self.height() / 2
        
        # Current vector from offset to center
        vec_x = center_x - self.offset.x()
        vec_y = center_y - self.offset.y()
        
        # Ratio
        if self.scale_factor > 0:
            scale_ratio = new_scale / self.scale_factor
        else:
            scale_ratio = 1.0
            
        vec_x *= scale_ratio
        vec_y *= scale_ratio
        
        self.offset = QPoint(int(center_x - vec_x), int(center_y - vec_y))
        self.scale_factor = new_scale
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        
        # Draw dark background
        painter.fillRect(self.rect(), QColor("#18181B"))
        
        if self.source_pixmap:
            # Draw Image with transform
            painter.translate(self.offset)
            painter.scale(self.scale_factor, self.scale_factor)
            painter.drawPixmap(0, 0, self.source_pixmap)
            
            # Reset transform for overlay
            painter.resetTransform()
            
        # Draw Overlay (Semi-transparent black)
        center_x = self.width() / 2
        center_y = self.height() / 2
        
        crop_rect = QRectF(
            center_x - self.crop_display_size.width() / 2,
            center_y - self.crop_display_size.height() / 2,
            self.crop_display_size.width(),
            self.crop_display_size.height()
        )
        
        path = QPainterPath()
        path.addRect(QRectF(self.rect()))
        
        inner_path = QPainterPath()
        inner_path.addRect(crop_rect)
        
        overlay_path = path.subtracted(inner_path)
        
        painter.fillPath(overlay_path, QColor(0, 0, 0, 180))
        
        # Draw border
        painter.setPen(QPen(QColor("#FFFFFF"), 2, Qt.SolidLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(crop_rect)
        
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.is_panning = True
            self.last_mouse_pos = event.pos()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.is_panning and self.source_pixmap:
            delta = event.pos() - self.last_mouse_pos
            self.offset += delta
            self.last_mouse_pos = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.is_panning = False
            self.setCursor(Qt.OpenHandCursor)
            
    def wheelEvent(self, event):
        if not self.source_pixmap:
            return
            
        degrees = event.angleDelta().y() / 8
        steps = degrees / 15
        zoom_factor = 1.1 ** steps
        
        new_scale = self.scale_factor * zoom_factor
        
        if new_scale < 0.01: new_scale = 0.01
        if new_scale > 20: new_scale = 20
        
        # Center zoom
        center_x = self.width() / 2
        center_y = self.height() / 2
        
        vec_x = center_x - self.offset.x()
        vec_y = center_y - self.offset.y()
        
        vec_x *= zoom_factor
        vec_y *= zoom_factor
        
        self.offset = QPoint(int(center_x - vec_x), int(center_y - vec_y))
        self.scale_factor = new_scale
        
        self.update()
        self.zoom_changed.emit(int(self.scale_factor * 100))

    def get_cropped_image(self):
        if not self.source_pixmap:
            return None
            
        result = QPixmap(self.crop_size)
        result.fill(Qt.transparent)
        
        painter = QPainter(result)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        
        center_x = self.width() / 2
        center_y = self.height() / 2
        
        crop_x = center_x - self.crop_display_size.width() / 2
        crop_y = center_y - self.crop_display_size.height() / 2
        
        effective_scale = self.scale_factor / self.display_scale
        
        rel_x = (self.offset.x() - crop_x) / self.display_scale
        rel_y = (self.offset.y() - crop_y) / self.display_scale
        
        painter.translate(rel_x, rel_y)
        painter.scale(effective_scale, effective_scale)
        
        painter.drawPixmap(0, 0, self.source_pixmap)
        painter.end()
        
        return result

class CoverEditorDialog(QDialog):
    def __init__(self, parent=None, image_path=None):
        super().__init__(parent)
        self.setWindowTitle("编辑封面")
        self.resize(600, 600)
        self.result_path = None
        
        self.setup_ui()
        
        if image_path:
            self.load_image(image_path)
            
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Cropper Area
        self.cropper = ImageCropper()
        self.cropper.zoom_changed.connect(self.on_cropper_zoom)
        layout.addWidget(self.cropper, 1) 
        
        # Controls
        ctrl_layout = QHBoxLayout()
        
        self.btn_open = QPushButton("打开图片...")
        self.btn_open.clicked.connect(self.browse_image)
        
        ctrl_layout.addWidget(self.btn_open)
        
        # Zoom Slider
        ctrl_layout.addWidget(QLabel("缩放:"))
        self.slider_zoom = QSlider(Qt.Horizontal)
        self.slider_zoom.setRange(10, 500) # 10% to 500%
        self.slider_zoom.setValue(100)
        self.slider_zoom.valueChanged.connect(self.on_slider_zoom)
        ctrl_layout.addWidget(self.slider_zoom)
        
        self.btn_reset = QPushButton("重置视图")
        self.btn_reset.clicked.connect(self.cropper.reset_view)
        ctrl_layout.addWidget(self.btn_reset)
        
        layout.addLayout(ctrl_layout)
        
        # Instructions
        layout.addWidget(QLabel("提示: 滚轮缩放，拖拽移动。框内区域将被保存为封面。"))
        
        # Buttons
        btn_layout = QHBoxLayout()
        self.btn_save = QPushButton("保存封面")
        self.btn_save.setProperty("class", "primary")
        self.btn_save.clicked.connect(self.save_cover)
        
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_save)
        
        layout.addLayout(btn_layout)

    def browse_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.load_image(path)

    def load_image(self, path):
        if self.cropper.set_image(path):
            pass
        else:
            QMessageBox.warning(self, "错误", "无法加载图片")

    def on_slider_zoom(self, value):
        self.cropper.blockSignals(True)
        self.cropper.set_zoom_level(value)
        self.cropper.blockSignals(False)
        
    def on_cropper_zoom(self, value):
        self.slider_zoom.blockSignals(True)
        self.slider_zoom.setValue(value)
        self.slider_zoom.blockSignals(False)

    def save_cover(self):
        pixmap = self.cropper.get_cropped_image()
        if not pixmap:
            QMessageBox.warning(self, "错误", "没有图片可保存")
            return
            
        try:
            temp_dir = os.path.join(os.getcwd(), "temp")
            os.makedirs(temp_dir, exist_ok=True)
            temp_path = os.path.join(temp_dir, "temp_cover.png")
            pixmap.save(temp_path, "PNG")
            self.result_path = temp_path
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败: {e}")
