"""在 Qt 工作台中直接预览导出的三维高斯场景。"""

import math
from pathlib import Path
import struct

from PySide6.QtCore import QRectF, QSize, QSizeF, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QSurfaceFormat
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat,
    QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture, QOpenGLVertexArrayObject,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QStackedLayout,
    QVBoxLayout, QWidget,
)

from export_wallpaper import APP_DIR
from preview_scene import load_scene
from qt_design import CANVAS, ChoiceBox, Inspector, paint_welcome, surround


PREVIEW_RATIOS = ((16, 9), (16, 10), (4, 3), (5, 4), (3, 2), (21, 9), (32, 9),
                  (1, 1), (3, 4), (2, 3), (9, 16))


class SceneLoader(QThread):
    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path
        self.scene = None
        self.original = QImage()
        self.texture = QImage()
        self.error = ""

    def run(self):
        try:
            self.scene = load_scene(self.path, self.isInterruptionRequested)
            if self.scene.original:
                self.original = QImage.fromData(self.scene.original, "PNG")
                self.texture = self.original
                if max(self.original.width(), self.original.height()) > 4096:
                    self.texture = self.original.scaled(4096, 4096, Qt.AspectRatioMode.KeepAspectRatio,
                                                        Qt.TransformationMode.SmoothTransformation)
                self.scene.original = b""
        except Exception as exc:
            self.error = f"无法读取作品：{exc}"


class PreviewBorder(QWidget):
    """在两个画布上方统一绘制留边和圆角，避免 OpenGL 覆盖样式表圆角。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        frame = QRectF(self.rect())
        picture = QRectF(self.parentWidget().viewport.geometry())
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            for rect, color in ((picture, QColor(CANVAS)), (frame, surround(self))):
                outside = QPainterPath()
                # 在分数缩放下覆盖边缘的半个物理像素，避免圆角外侧漏出细线。
                outside.addRect(frame.adjusted(-1, -1, 1, 1))
                outside.addRoundedRect(rect, 14, 14)
                painter.fillPath(outside, color)


class PreviewArea(QWidget):
    def __init__(self):
        super().__init__()
        self.viewport = QWidget(self)
        self.stack = QStackedLayout(self.viewport)
        self.border = PreviewBorder(self)
        self.source_size = QSize()

    def set_source_size(self, size):
        self.source_size = size
        self.fit_viewport()

    def resizeEvent(self, event):
        self.border.setGeometry(self.rect())
        self.fit_viewport()

    def fit_viewport(self):
        # 只缩放实际画布，留边不参与相机投影和鼠标视差计算。
        target = self.rect()
        if not self.source_size.isEmpty():
            size = QSizeF(self.source_size).scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio).toSize()
            target.setSize(size.expandedTo(QSize(1, 1)))
            target.moveCenter(self.rect().center())
        self.viewport.setGeometry(target)
        self.border.update()


class PhotoCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.framing = None
        self._preview = QImage()
        self._preview_key = None

    def set_image(self, image):
        self.image = image
        self._preview = QImage()
        self._preview_key = None
        self.update()

    def _scaled_photo(self):
        # 只靠画笔直接缩小大图会漏采细节。先按屏幕实际像素做平滑缩小，重绘时复用。
        pixels = self.size() * self.devicePixelRatioF()
        if self.framing is not None:
            # 缓存整张等比缩略图，拖动时只改变可见矩形。
            pixels = self.image.size().scaled(pixels, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        key = (self.image.cacheKey(), pixels)
        if key != self._preview_key:
            if pixels.width() < self.image.width() or pixels.height() < self.image.height():
                # 外层已按原比例确定画布，直接对齐物理像素，避免二次取整造成白边。
                self._preview = self.image.scaled(pixels, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation)
            else:
                self._preview = self.image
            self._preview_key = key
        return self._preview

    def paintEvent(self, event):
        if self.image.isNull() or self.size().isEmpty():
            return
        photo = self._scaled_photo()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if self.framing is None:
                painter.drawImage(self.rect(), photo)
            else:
                scale = min(photo.width() / self.width(), photo.height() / self.height())
                w, h = self.width() * scale, self.height() * scale
                pos = self.framing / 100
                source = QRectF((photo.width() - w) * pos, (photo.height() - h) * pos, w, h)
                painter.drawImage(QRectF(self.rect()), photo, source)


class SceneCanvas(QOpenGLWidget):
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        self.setFormat(fmt)
        self.setMouseTracking(True)
        self.scene = None
        self.lightweight = False
        self.motion_timer = QTimer(self, singleShot=True, interval=33)
        self.motion_timer.timeout.connect(self.update)
        self.strength = 50
        self.smoothing = 0
        self.detail = 0
        self.framing = 50
        self.texture = QImage()
        self.mouse = (0., 0.)
        self.ready = self.uploaded = False

    def initializeGL(self):
        self.ready = self.uploaded = False
        self.scaled = None
        self.photo_texture = None
        self.reference = None
        self.reference_supported = True
        self.half_float = True
        self.gl = self.context().extraFunctions()
        self.program = QOpenGLShaderProgram(self)
        for kind, filename in ((QOpenGLShader.ShaderTypeBit.Vertex, "gaussian.vert"),
                               (QOpenGLShader.ShaderTypeBit.Fragment, "gaussian.frag")):
            source = (APP_DIR / "web" / filename).read_text("utf-8")
            if not self.program.addShaderFromSourceCode(kind, "#version 330 core\n" + source):
                self.failed.emit("无法编译预览着色器，请检查 OpenGL 3.3 显卡驱动。")
                return
        if not self.program.link():
            self.failed.emit("无法初始化预览着色器。")
            return
        self.vao = QOpenGLVertexArrayObject(self)
        self.vertices, self.corners = QOpenGLBuffer(), QOpenGLBuffer()
        if not all(buf.create() for buf in (self.vao, self.vertices, self.corners)):
            self.failed.emit("无法创建显卡缓冲区。")
            return
        self.vao.bind()
        self.program.bind()
        self.vertices.bind()
        # 每个高斯占 40 字节：位置、协方差和四个归一化颜色分量。
        for i in range(4):
            self.program.enableAttributeArray(i)
            self.program.setAttributeBuffer(i, 0x1401 if i == 3 else 0x1406, i * 12, 4 if i == 3 else 3, 40)
            self.gl.glVertexAttribDivisor(i, 1)
        self.corners.bind()
        corners = struct.pack("<8f", -3, -3, 3, -3, -3, 3, 3, 3)
        self.corners.allocate(corners, len(corners))
        self.program.enableAttributeArray(4)
        self.program.setAttributeBuffer(4, 0x1406, 0, 2)
        self.uniforms = {name: self.program.uniformLocation(name)
                         for name in ("viewport", "principal", "focal", "eye", "sampleStep", "smoothing",
                                      "detail", "nearDepth", "depthPass", "referenceDepth", "frameOffset", "photoLod", "lightweight")}
        self.gl.glUniform1i(self.uniforms["referenceDepth"], 1)
        self.vao.release()
        self.ready = True

    def set_scene(self, scene, texture=None):
        self.scene = scene
        self.texture = texture if texture is not None else QImage()
        self.lightweight = scene.lightweight
        self.detail = scene.detail
        self.uploaded = False
        self.mouse = (0., 0.)
        self.smoothing = scene.smoothing
        self.set_strength(scene.strength)

    def set_strength(self, value):
        self.strength = value
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        mouse = (2 * pos.x() / max(1, self.width()) - 1, 2 * pos.y() / max(1, self.height()) - 1)
        if mouse != self.mouse:
            self.mouse = mouse
            if self.strength and not self.motion_timer.isActive():
                self.motion_timer.start()

    def leaveEvent(self, event):
        self.mouse = (0., 0.)
        if self.strength:
            self.update()
        super().leaveEvent(event)

    def release_targets(self):
        # 静态模式和离开预览页时让出纹理及混合缓冲，保留几何数据以便快速切回。
        if not self.isValid() or not self.ready:
            return
        self.makeCurrent()
        if self.photo_texture:
            self.photo_texture.destroy()
            self.photo_texture = None
        self.reference = self.scaled = None
        self.doneCurrent()

    def hideEvent(self, event):
        self.release_targets()
        super().hideEvent(event)

    def bind_target(self, w, h, downscaled):
        # 与 WebGL 一致，最多分配一张 4K 半精度缓冲；失败时保留原有画布上限。
        precise = not self.lightweight and self.half_float and self.smoothing > 0 and w * h <= 3840 * 2160
        if not precise and not downscaled:
            self.scaled = None
            return True
        texture_format = 0x881A if precise else 0x8058  # RGBA16F / RGBA8
        if (not self.scaled or self.scaled.width() != w or self.scaled.height() != h or
                self.scaled.format().internalTextureFormat() != texture_format):
            self.scaled = None
            fmt = QOpenGLFramebufferObjectFormat()
            fmt.setInternalTextureFormat(texture_format)
            self.scaled = QOpenGLFramebufferObject(w, h, fmt)
        if self.scaled.isValid() and self.scaled.bind():
            return True
        self.gl.glBindFramebuffer(0x8D40, self.defaultFramebufferObject())
        self.scaled = None
        if precise:
            self.half_float = False
            return self.bind_target(w, h, downscaled)
        return False

    def prepare_reference(self):
        # 原视角深度只跟作品和颗粒抑制有关，不随鼠标或预览窗口重建。
        gl = self.gl
        camera = self.scene.camera
        if self.reference is None:
            width, height = camera["width"], camera["height"]
            ratio = min(1., 2048 / max(width, height), math.sqrt(camera["maxPixels"] / (width * height)))
            fmt = QOpenGLFramebufferObjectFormat()
            fmt.setInternalTextureFormat(0x881A)  # RGBA16F，含逆深度平方
            self.reference = QOpenGLFramebufferObject(max(1, int(width * ratio)), max(1, int(height * ratio)), fmt)
            self.reference_smoothing = None
        if self.reference_smoothing != self.smoothing:
            if not self.reference.isValid() or not self.reference.bind():
                self.reference = None
                self.reference_supported = False
                gl.glBindFramebuffer(0x8D40, self.defaultFramebufferObject())
                return False
            gl.glActiveTexture(0x84C1)  # GL_TEXTURE1
            gl.glBindTexture(0x0DE1, 0)
            gl.glClearColor(0., 0., 0., 0.)
            gl.glClear(0x4000)
            self.draw_scene(self.reference.width(), self.reference.height(), True, 0.)
            gl.glBindFramebuffer(0x8D40, self.defaultFramebufferObject())
            gl.glClearColor(.08, .09, .09, 1.)
            gl.glBindTexture(0x0DE1, self.reference.texture())
            gl.glTexParameteri(0x0DE1, 0x2801, 0x2601)  # GL_TEXTURE_MIN_FILTER / LINEAR
            gl.glTexParameteri(0x0DE1, 0x2800, 0x2601)
            gl.glTexParameteri(0x0DE1, 0x2802, 0x812F)  # CLAMP_TO_EDGE
            gl.glTexParameteri(0x0DE1, 0x2803, 0x812F)
            self.reference_smoothing = self.smoothing
        else:
            gl.glActiveTexture(0x84C1)
            gl.glBindTexture(0x0DE1, self.reference.texture())
        gl.glActiveTexture(0x84C0)
        return True

    def paintGL(self):
        gl = self.gl
        gl.glClearColor(.08, .09, .09, 1)
        gl.glClear(0x4000)
        if not self.ready or self.scene is None:
            return
        self.program.bind()
        self.vao.bind()
        if not self.uploaded or not (self.detail or self.lightweight):
            self.reference = None
            if self.photo_texture:
                self.photo_texture.destroy()
                self.photo_texture = None
        if not self.uploaded:
            self.vertices.bind()
            points = self.scene.points
            self.vertices.allocate(points, len(points))
            if self.vertices.size() != len(points):
                self.vao.release()
                self.failed.emit("显存不足，无法载入这个场景。")
                return
            self.uploaded = True
        screen_w = max(1, round(self.width() * self.devicePixelRatioF()))
        screen_h = max(1, round(self.height() * self.devicePixelRatioF()))
        camera = self.scene.camera
        # 在等比画布内按作品的像素上限渲染。
        ratio = min(1., math.sqrt(camera["maxPixels"] / (screen_w * screen_h)))
        w, h = max(1, int(screen_w * ratio)), max(1, int(screen_h * ratio))
        gl.glEnable(0x0BE2)  # GL_BLEND
        # 背景保持不透明，避免 Qt 再次按半透明窗口合成高斯点。
        gl.glBlendFuncSeparate(0x0302, 0x0303, 1, 0x0303)
        gl.glUniform1f(self.uniforms["nearDepth"], camera["nearDepth"])
        if (self.detail or self.lightweight) and self.reference_supported and not self.texture.isNull():
            if not self.photo_texture:
                tex = QOpenGLTexture(self.texture)
                tex.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
                tex.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
                tex.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
                if tex.isStorageAllocated() and gl.glGetError() == 0:
                    self.photo_texture = tex
                else:
                    tex.destroy()
                    self.texture = QImage()
        if self.photo_texture and not self.prepare_reference():
            self.photo_texture.destroy()
            self.photo_texture = None
        if not self.bind_target(w, h, ratio < 1):
            self.vao.release()
            self.failed.emit("无法创建预览画布，请检查显卡驱动。")
            return
        if self.scaled:
            gl.glClear(0x4000)
        if self.photo_texture:
            self.photo_texture.bind(0)
        self.draw_scene(w, h, False, self.detail / 100 if self.photo_texture else 0.)
        self.vao.release()
        if self.scaled:
            target = self.defaultFramebufferObject()
            gl.glBindFramebuffer(0x8CA9, target)  # GL_DRAW_FRAMEBUFFER
            gl.glBlitFramebuffer(0, 0, w, h, 0, 0, screen_w, screen_h, 0x4000, 0x2601)
            gl.glBindFramebuffer(0x8D40, target)

    def draw_scene(self, w, h, depth_pass, detail):
        gl = self.gl
        camera = self.scene.camera
        sx, sy = w / camera["width"], h / camera["height"]
        dx = dy = 0.
        if not depth_pass:
            # 与网页一致，移动超出屏幕的部分，不消耗视差防露边余量。
            cover = max(sx, sy)
            shift = .5 - self.framing / 100
            dx = (cover * camera["width"] - w) * shift
            dy = (cover * camera["height"] - h) * shift
            sx = sy = 1.04 * cover
        offset = 0. if depth_pass else camera["nearDepth"] * self.strength / 100
        gl.glViewport(0, 0, w, h)
        gl.glUniform1i(self.uniforms["depthPass"], int(depth_pass))
        gl.glUniform2f(self.uniforms["frameOffset"], dx, dy)
        gl.glUniform1f(self.uniforms["detail"], detail)
        fast = self.lightweight and not depth_pass and self.photo_texture is not None
        gl.glUniform1i(self.uniforms["lightweight"], int(fast))
        if detail or fast:
            # 取景只改变位置，缩略层级取决于实际上传的纹理和整张照片的投影尺寸。
            ratio = max(1., self.photo_texture.width() / (sx * camera["width"]),
                        self.photo_texture.height() / (sy * camera["height"]))
            gl.glUniform1f(self.uniforms["photoLod"], math.log2(ratio))
        gl.glUniform2f(self.uniforms["viewport"], w, h)
        # 与网页播放器保持一致，使用 SHARP 每层 768 × 768 的采样间距。
        gl.glUniform2f(self.uniforms["sampleStep"], sx * camera["width"] / 768, sy * camera["height"] / 768)
        gl.glUniform1f(self.uniforms["smoothing"], self.smoothing / 100)
        gl.glUniform2f(self.uniforms["focal"], sx * camera["fx"], sy * camera["fy"])
        gl.glUniform2f(self.uniforms["principal"], w / 2 + sx * (camera["cx"] - camera["width"] / 2),
                       h / 2 + sy * (camera["cy"] - camera["height"] / 2))
        gl.glUniform2f(self.uniforms["eye"], self.mouse[0] * offset * .026, self.mouse[1] * offset * .018)
        if fast:
            gl.glDisable(0x0BE2)
            gl.glDrawArrays(0x0005, 0, 4)
            gl.glEnable(0x0BE2)
        else:
            gl.glDrawArraysInstanced(0x0005, 0, 4, len(self.scene.points) // 40)


class EmptyPreview(QPushButton):
    def __init__(self):
        super().__init__("点击选择已导出的壁纸")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            if self.text() == "点击选择已导出的壁纸":
                paint_welcome(painter, self.rect(), self.text(), "也可拖入项目文件夹、项目文件或 ZIP", self.hasFocus())
            else:
                painter.fillRect(self.rect(), QColor(CANVAS))
                painter.setPen(Qt.GlobalColor.white)
                painter.drawText(self.rect().adjusted(20, 20, -20, -20),
                                 Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.text())


class PreviewPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setAcceptDrops(True)
        self.latest = self.loaded = self.job = None
        self.pending_latest = False
        self.canvas = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        heading = QLabel("壁纸预览")
        heading.setObjectName("heading")
        header.addWidget(heading)
        header.addStretch()
        header.addWidget(QLabel("预览比例"))
        self.aspect = ChoiceBox()
        self.aspect.setAccessibleName("预览比例")
        self.aspect.addItem("原始比例")
        self.aspect.addItem("当前屏幕", "screen")
        for width, height in PREVIEW_RATIOS:
            self.aspect.addItem(f"{width}:{height}", QSize(width, height))
        self.aspect.setMaxVisibleItems(self.aspect.count())
        self.aspect.setMinimumWidth(116)
        self.aspect.setToolTip("按目标屏幕比例模拟铺满效果，不会裁切原片或修改作品。")
        self.aspect.setEnabled(False)
        header.addWidget(self.aspect)
        header.addSpacing(12)
        self.framing_label = QLabel("显示区域")
        self.framing = QSlider(Qt.Orientation.Horizontal)
        self.framing.setAccessibleName("显示区域")
        self.framing.setRange(0, 100)
        self.framing.setValue(50)
        self.framing.setMinimumWidth(130)
        self.framing.setMaximumWidth(200)
        self.framing.setToolTip("0% 靠左或靠上，100% 靠右或靠下。请在 Wallpaper Engine 中设置相同数值。")
        self.framing_value = QLabel("50%")
        self.framing_value.setFixedWidth(self.framing_value.fontMetrics().horizontalAdvance("100%") + 12)
        self.framing_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.center = QPushButton("居中")
        self.center.clicked.connect(lambda: self.framing.setValue(50))
        for widget in (self.framing_label, self.framing, self.framing_value, self.center):
            header.addWidget(widget)
            widget.setEnabled(False)
        layout.addLayout(header)
        self.aspect.currentIndexChanged.connect(self.update_screen_preview)
        self.framing.valueChanged.connect(self.adjust_framing)
        self._screen = None
        body = QHBoxLayout()
        body.setSpacing(16)
        layout.addLayout(body, 1)
        self.area = PreviewArea()
        body.addWidget(self.area, 1)
        self.stack = self.area.stack
        self.empty = EmptyPreview()
        self.empty.clicked.connect(self.pick_file)
        self.stack.addWidget(self.empty)
        self.photo = PhotoCanvas()
        self.stack.addWidget(self.photo)
        panel = Inspector()
        body.addWidget(panel)
        controls = panel.controls
        controls.setSpacing(6)
        section = QLabel("选择作品")
        section.setObjectName("section")
        controls.addWidget(section)
        self.file = QPushButton("选择项目文件或 ZIP…")
        self.folder = QPushButton("选择项目文件夹…")
        self.last = QPushButton("预览上次导出")
        self.file.setObjectName("soft")
        self.file.clicked.connect(self.pick_file)
        self.folder.clicked.connect(self.pick_folder)
        self.last.clicked.connect(lambda: self.open_project(self.latest))
        for button in (self.file, self.folder, self.last):
            controls.addWidget(button)
        section = QLabel("作品参数")
        section.setObjectName("section")
        controls.addWidget(section)
        self.details = QLabel("尚未载入作品")
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        self.details.setObjectName("muted")
        controls.addWidget(self.details)
        controls.addSpacing(6)
        modes = QHBoxLayout()
        self.light = QPushButton("轻量视差")
        self.light.setToolTip("使用缓存深度移动原图，省电。分层视差可显示遮挡后方的补全内容。")
        self.motion = QPushButton("分层视差")
        self.static = QPushButton("静态原图")
        self.modes = QButtonGroup(self)
        for button in (self.light, self.motion, self.static):
            button.setCheckable(True)
            button.setObjectName("mode")
            self.modes.addButton(button)
        self.motion.setChecked(True)
        self.light.setEnabled(False)
        self.motion.setEnabled(False)
        self.static.setEnabled(False)
        self.static.toggled.connect(self.switch_mode)
        self.light.toggled.connect(self.switch_renderer)
        modes.addWidget(self.light)
        modes.addWidget(self.motion)
        modes.addWidget(self.static)
        controls.addLayout(modes)
        self.values = {}

        def parameter(title, change):
            row = QHBoxLayout()
            name = QLabel(title)
            value = QLabel("—")
            value.setObjectName("value")
            row.addWidget(name)
            row.addStretch()
            row.addWidget(value)
            controls.addLayout(row)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(title)
            slider.setRange(0, 100)
            slider.valueChanged.connect(change)
            controls.addWidget(slider)
            self.values[slider] = value
            return name, slider

        self.strength_label, self.strength = parameter("鼠标视差强度", self.adjust_strength)
        self.smoothing_label, self.smoothing = parameter("颗粒抑制", self.adjust_smoothing)
        self.smoothing.setToolTip("数值越高，画面越柔和。与原图纹理同时设为 0 可对照旧版效果。")
        self.detail_label, self.detail = parameter("原图纹理", self.adjust_detail)
        self.detail.setToolTip("保留原片细节，减弱平坦区域的颗粒和轮廓重影。设为 0 可关闭原图纹理。")
        self.restore = QPushButton("恢复作品参数")
        self.restore.setToolTip("恢复文件中的视差、颗粒抑制、原图纹理与显示区域。")
        self.restore.clicked.connect(self.restore_parameters)
        panel.layout().addWidget(self.restore)
        self.set_motion_controls(False)
        controls.addStretch()
        self.status = QLabel("移动预览区域内的鼠标可查看视差效果。")
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.set_latest(None)

    def set_latest(self, path):
        if path != self.latest:
            self.pending_latest = bool(path)
        self.latest = path
        self.last.setEnabled(bool(self.job is None and path and path.exists()))

    def dropped_project(self, event):
        urls = event.mimeData().urls()
        if self.job is not None or len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = Path(urls[0].toLocalFile())
        if path.is_dir() or path.name.lower() in ("project.json", "index.html") or path.suffix.lower() == ".zip":
            return path
        return None

    def dragEnterEvent(self, event):
        if self.dropped_project(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = self.dropped_project(event)
        if path:
            # 复用场景读取器，只解析作品数据，绝不运行拖入的网页。
            self.open_project(path)
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择空间壁纸", "", "空间壁纸 (project.json index.html *.zip)")
        if path:
            self.open_project(Path(path))

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择壁纸项目文件夹")
        if path:
            self.open_project(Path(path))

    def open_project(self, path):
        if self.job is not None or path is None:
            return
        self.pending_latest = False
        self.job = SceneLoader(path, self)
        self.job.finished.connect(self.finish_load)
        for button in (self.file, self.folder, self.last, self.empty):
            button.setEnabled(False)
        self.status.setText("正在读取空间场景…")
        self.job.start()

    def finish_load(self):
        job = self.job
        self.job = None
        self.file.setEnabled(True)
        self.folder.setEnabled(True)
        self.empty.setEnabled(True)
        self.set_latest(self.latest)
        job.deleteLater()
        # 导出结束时可能仍在读取旧作品，等当前任务退出再切换。
        if self.pending_latest and self.isVisible() and self.latest and self.latest.exists():
            self.open_project(self.latest)
            return
        if job.scene is None:
            self.status.setText(job.error)
            return
        if self.canvas is None:
            self.canvas = SceneCanvas()
            self.canvas.failed.connect(self.display_error, Qt.ConnectionType.QueuedConnection)
            self.stack.addWidget(self.canvas)
        self.loaded = job.path
        scene = job.scene
        self.canvas.set_scene(scene, job.texture)
        self.photo.set_image(job.original)
        self.light.setEnabled(not job.original.isNull())
        self.motion.setEnabled(True)
        self.static.setEnabled(not job.original.isNull())
        self.static.setToolTip("此作品缺少可用的静态原图，请用新版本重新导出。" if job.original.isNull() else "")
        (self.light if scene.lightweight and self.light.isEnabled() else self.motion).setChecked(True)
        self.show_preview(self.canvas)
        camera = scene.camera
        self.details.setToolTip(scene.title)
        title = self.details.fontMetrics().elidedText(scene.title, Qt.TextElideMode.ElideMiddle, 274)
        extra = camera.get("backgroundPoints")
        note = f"\n补全背景　{extra:,} 点" if type(extra) is int and 0 < extra <= len(scene.points)//40 else ""
        self.details.setText(f"{title}\n场景尺寸　{camera['width']} × {camera['height']}\n"
                             f"画布上限　{camera['maxPixels']:,} 像素\n高斯点数　{len(scene.points) // 40:,}{note}")
        self.set_motion_controls(True)
        self.restore_parameters()
        self.status.setText(f"当前作品　{self.loaded}")
        QTimer.singleShot(0, self.check_context)

    def restore_parameters(self):
        scene = self.canvas.scene
        self.framing.setValue(scene.framing)
        self.strength.setValue(scene.strength)
        self.adjust_strength(scene.strength)
        self.smoothing.setValue(scene.smoothing)
        self.adjust_smoothing(scene.smoothing)
        self.detail.setValue(scene.detail)
        self.adjust_detail(scene.detail)

    def show_preview(self, current):
        if current is self.photo:
            size = self.photo.image.size()
        elif current is self.canvas:
            camera = self.canvas.scene.camera
            size = QSize(camera["width"], camera["height"])
        else:
            size = QSize()
        self.aspect.setEnabled(not size.isEmpty())
        preset = self.aspect.currentData()
        follow_screen = preset == "screen"
        target = self.screen().size() if follow_screen else (preset or size)
        difference = size.width() * target.height() - size.height() * target.width()
        # 只有屏幕逻辑尺寸存在分数缩放取整误差，固定比例须精确比较。
        tolerance = max(size.width(), size.height()) if follow_screen else 0
        adjustable = not size.isEmpty() and abs(difference) > tolerance
        if size.isEmpty() or preset is None:
            self.framing_label.setText("显示区域")
        elif not adjustable:
            self.framing_label.setText("比例相同")
        else:
            self.framing_label.setText("显示区域　左 → 右" if difference > 0 else "显示区域　上 → 下")
        for widget in (self.framing_label, self.framing, self.framing_value, self.center):
            widget.setEnabled(adjustable)
        self.area.set_source_size(target if adjustable else size)
        self.adjust_framing(self.framing.value())
        self.stack.setCurrentWidget(current)

    def adjust_framing(self, value):
        self.framing_value.setText(f"{value}%")
        self.photo.framing = value if self.framing.isEnabled() else None
        self.photo.update()
        if self.canvas:
            self.canvas.framing = value if self.framing.isEnabled() else 50
            self.canvas.update()

    def update_screen_preview(self):
        self.show_preview(self.stack.currentWidget())

    def screen_changed(self, screen):
        if self._screen:
            self._screen.geometryChanged.disconnect(self.update_screen_preview)
        self._screen = screen
        if screen:
            screen.geometryChanged.connect(self.update_screen_preview)
            self.update_screen_preview()

    def check_context(self):
        if self.canvas.isVisible() and not self.canvas.isValid():
            self.display_error("预览需要 OpenGL 3.3，请检查显卡驱动。")

    def display_error(self, message):
        self.empty.setText(message)
        self.empty.setAccessibleName(message + "，点击选择其他作品")
        self.light.setEnabled(False)
        self.motion.setEnabled(False)
        if not self.static.isChecked():
            self.show_preview(self.empty)
            self.set_motion_controls(False)

    def switch_renderer(self, lightweight):
        if self.canvas:
            self.canvas.lightweight = lightweight
            self.canvas.update()
            self.set_motion_controls(not self.static.isChecked())

    def switch_mode(self, still):
        self.show_preview(self.photo if still else self.canvas)
        self.set_motion_controls(not still)

    def set_motion_controls(self, enabled):
        for widget in (self.strength_label, self.strength, self.smoothing_label, self.smoothing, self.restore):
            widget.setEnabled(enabled)
        for widget in (self.detail_label, self.detail):
            widget.setEnabled(enabled and not self.light.isChecked() and not self.photo.image.isNull())
        for slider, value in self.values.items():
            value.setEnabled(slider.isEnabled())

    def adjust_detail(self, value):
        self.values[self.detail].setText(f"{value}%")
        if self.canvas:
            self.canvas.detail = value
            self.canvas.update()

    def adjust_smoothing(self, value):
        self.values[self.smoothing].setText(f"{value}%")
        if self.canvas:
            self.canvas.smoothing = value
            self.canvas.update()

    def adjust_strength(self, value):
        self.values[self.strength].setText(f"{value}%")
        if self.canvas:
            self.canvas.set_strength(value)

    def showEvent(self, event):
        super().showEvent(event)
        handle = self.window().windowHandle()
        if handle:
            handle.screenChanged.connect(self.screen_changed)
            self.screen_changed(handle.screen())
        if self.pending_latest and self.latest and self.latest.exists():
            self.open_project(self.latest)

    def hideEvent(self, event):
        if self._screen:
            self.window().windowHandle().screenChanged.disconnect(self.screen_changed)
            self.screen_changed(None)
        super().hideEvent(event)

    def shutdown(self):
        if self.job is not None:
            self.job.requestInterruption()
            self.job.wait()
