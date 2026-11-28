"""Windows desktop front end for extracting proprietary audio downloads."""

import ctypes
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import sys

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QFileDialog, QFrame, QHeaderView,
    QHBoxLayout, QLabel, QMenu, QMessageBox, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from conversion import INPUT_FORMATS, ConversionError, ConversionResult, convert, input_format


RESOURCES = Path(__file__).resolve().parent / "resources"
FOREGROUND = "#f6faf7"
SECONDARY = "#ccd6d0"
MINT = "#a2f3bf"
COLORS = {"ready": SECONDARY, "working": "#99c9f2", "done": MINT, "failed": "#ffaaa0"}
STATES = {"ready": "待转换", "working": "提取中", "done": "已完成", "failed": "失败"}
FORMAT_HINT = "支持网易云音乐、QQ 音乐、酷狗音乐和酷我音乐的本地下载文件"


@lru_cache
def icon(name: str, color: str = SECONDARY, size: int = 16) -> QIcon:
    source = (RESOURCES / "icons" / f"{name}.svg").read_bytes()
    renderer = QSvgRenderer(source.replace(b"currentColor", color.encode("ascii")))
    picture = QPixmap(size * 2, size * 2)
    picture.fill(Qt.GlobalColor.transparent)
    with QPainter(picture) as painter:
        renderer.render(painter)
    picture.setDevicePixelRatio(2)
    return QIcon(picture)


def button(text: str, artwork: str, style: str = "quiet") -> QPushButton:
    widget = QPushButton(text)
    widget.setProperty("kind", style)
    widget.setIcon(icon(artwork, "#11251a" if style == "primary" else SECONDARY))
    widget.setIconSize(QSize(16, 16))
    return widget


@dataclass
class Entry:
    source: Path
    size: int
    checked: bool = True
    state: str = "ready"
    result: ConversionResult | None = None
    error: str = ""


class ExtractionThread(QThread):
    processing = Signal(int)
    extracted = Signal(int, object)
    failed = Signal(int, str)

    def __init__(self, targets: list[tuple[int, Path]], destination: Path | None, parent: QWidget):
        super().__init__(parent)
        self.targets = targets
        self.destination = destination

    def run(self) -> None:
        for row, source in self.targets:
            self.processing.emit(row)
            try:
                result = convert(source, self.destination)
            except (ConversionError, OSError, ValueError) as error:
                self.failed.emit(row, str(error))
            else:
                self.extracted.emit(row, result)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.entries: list[Entry] = []
        self.destination: Path | None = None
        self.worker: ExtractionThread | None = None
        self.batch_total = self.batch_done = self.batch_failed = 0
        self.last_summary = ""
        self.working_rows: set[int] = set()
        self.setWindowTitle("音频转换器")
        self.setWindowIcon(icon("audio-lines", MINT, 32))
        self.setAcceptDrops(True)
        self.resize(960, 640)
        self.setMinimumSize(660, 475)
        self.setObjectName("window")
        stylesheet = (RESOURCES / "theme.qss").read_text(encoding="utf-8")
        self.setStyleSheet(stylesheet.replace("@icons@", (RESOURCES / "icons").as_posix()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        workspace = QWidget()
        body = QVBoxLayout(workspace)
        body.setContentsMargins(28, 24, 28, 23)
        body.setSpacing(12)
        title = QLabel(f'私有音频 <span style="color:{SECONDARY}">→</span> <span style="color:{MINT}">原始格式</span>')
        title.setObjectName("title")
        title.setAccessibleName("私有音频转原始格式")
        body.addWidget(title)
        body.addSpacing(7)

        toolbar = QHBoxLayout()
        self.add = button("添加文件", "plus", "add")
        self.add.setShortcut("Ctrl+O")
        self.remove = button("移除所选", "trash-2")
        self.clear = button("清除已完成", "list-x")
        toolbar.addWidget(self.add)
        toolbar.addStretch()
        toolbar.addWidget(self.remove)
        toolbar.addWidget(self.clear)
        body.addLayout(toolbar)

        self.queue = QFrame(objectName="queue")
        queue_layout = QVBoxLayout(self.queue)
        queue_layout.setContentsMargins(1, 1, 1, 1)
        queue_layout.setSpacing(0)
        self.table = QTableWidget(0, 5)
        self.table.setObjectName("files")
        self.table.setAccessibleName("待转换文件列表")
        self.table.setHorizontalHeaderLabels(["", "文件名", "大小", "状态", "操作"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(55)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setShowGrid(False)
        self.table.setIconSize(QSize(23, 23))
        header = self.table.horizontalHeader()
        header.setFixedHeight(37)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 41), (2, 84), (3, 91), (4, 113)):
            self.table.setColumnWidth(column, width)
        self.master = QCheckBox(header.viewport())
        self.master.setTristate(True)
        self.master.setGeometry(13, 6, 28, 25)
        self.master.setAccessibleName("全选或取消待转换文件")
        self.master.setToolTip("全选或取消待转换文件")
        queue_layout.addWidget(self.table, 1)

        self.drop = button("将音乐文件拖到这里", "upload", "drop")
        self.drop.setToolTip(FORMAT_HINT)
        self.add.setToolTip(FORMAT_HINT)
        self.drop.setMinimumHeight(48)
        queue_layout.addWidget(self.drop)
        body.addWidget(self.queue, 1)
        layout.addWidget(workspace, 1)

        footer = QFrame(objectName="footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(28, 15, 28, 18)
        footer_layout.setSpacing(15)
        output_group = QVBoxLayout()
        output_group.setSpacing(5)
        label = QLabel("输出目录", objectName="detail")
        self.output = button("原文件所在文件夹", "folder", "directory")
        self.output.setMaximumWidth(274)
        path_menu = QMenu(self.output)
        path_menu.addAction("原文件所在文件夹", self.use_source_directory)
        path_menu.addAction("选择输出文件夹…", self.pick_directory)
        self.output.setMenu(path_menu)
        output_group.addWidget(label)
        output_group.addWidget(self.output)
        footer_layout.addLayout(output_group)
        footer_layout.addStretch()
        batch_group = QVBoxLayout()
        batch_group.setSpacing(5)
        self.summary = QLabel(objectName="detail")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.hide()
        batch_group.addWidget(self.summary)
        batch_group.addWidget(self.progress)
        footer_layout.addLayout(batch_group)
        self.start = button("转换所选（0）", "arrow-right-left", "primary")
        self.start.setMinimumWidth(151)
        footer_layout.addWidget(self.start, alignment=Qt.AlignmentFlag.AlignBottom)
        layout.addWidget(footer)

        self.add.clicked.connect(self.pick_files)
        self.drop.clicked.connect(self.pick_files)
        self.remove.clicked.connect(self.remove_selected)
        self.clear.clicked.connect(self.clear_completed)
        self.start.clicked.connect(self.start_selected)
        self.master.clicked.connect(self.toggle_all)
        self.table.itemChanged.connect(self.update_selection)
        self.refresh_controls()

    def showEvent(self, event):
        super().showEvent(event)
        if sys.platform == "win32":
            enabled = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(self.winId()), 20, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )

    def closeEvent(self, event):
        if self.worker is not None:
            self.summary.setText("提取进行中，请等待当前批次完成。")
            event.ignore()
            return
        super().closeEvent(event)

    def dragEnterEvent(self, event):
        if self.worker is None and any(
            url.isLocalFile() and input_format(Path(url.toLocalFile())) is not None
            for url in event.mimeData().urls()
        ):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.worker is None:
            self.add_files([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()

    def pick_files(self):
        groups = [f"{name} ({' '.join('*' + suffix for suffix in suffixes)})" for name, suffixes in INPUT_FORMATS.items()]
        patterns = " ".join("*" + suffix for suffixes in INPUT_FORMATS.values() for suffix in suffixes)
        filters = ";;".join([f"所有支持的音乐文件 ({patterns})", *groups])
        names, _ = QFileDialog.getOpenFileNames(self, "添加音乐文件", "", filters)
        self.add_files(names)

    def add_files(self, names: list[str]):
        if not names:
            return
        seen = {entry.source for entry in self.entries}
        for name in names:
            path = Path(name).resolve()
            if input_format(path) is None or path in seen or not path.is_file():
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            self.entries.append(Entry(path, size))
            seen.add(path)
        self.last_summary = ""
        self.rebuild()

    def use_source_directory(self):
        self.destination = None
        self.output.setText("原文件所在文件夹")
        self.output.setToolTip("")

    def pick_directory(self):
        name = QFileDialog.getExistingDirectory(self, "选择输出文件夹", str(self.destination or ""))
        if name:
            self.destination = Path(name)
            text = self.output.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 211)
            self.output.setText(text)
            self.output.setToolTip(name)

    def remove_selected(self):
        self.entries = [entry for entry in self.entries if not entry.checked]
        self.last_summary = ""
        self.rebuild()

    def clear_completed(self):
        self.entries = [entry for entry in self.entries if entry.state != "done"]
        self.last_summary = ""
        self.rebuild()

    def toggle_all(self):
        selected = any(not entry.checked for entry in self.entries if entry.state != "done")
        for entry in self.entries:
            if entry.state != "done":
                entry.checked = selected
        self.last_summary = ""
        self.rebuild()

    def update_selection(self, item: QTableWidgetItem):
        if item.column() == 0 and self.worker is None:
            self.entries[item.row()].checked = item.checkState() == Qt.CheckState.Checked
            self.last_summary = ""
            with QSignalBlocker(self.table):
                self.paint_row(item.row())
            self.refresh_controls()

    def paint_row(self, row: int):
        entry = self.entries[row]
        shade = QColor("#1c2720" if entry.checked else "#141816")
        for column in range(5):
            self.table.item(row, column).setBackground(shade)

    def rebuild(self):
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.entries))
            for row in range(len(self.entries)):
                self.update_row(row)
        self.refresh_controls()

    def update_row(self, row: int):
        entry = self.entries[row]
        check = QTableWidgetItem()
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if self.worker is None and entry.state != "done":
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        check.setFlags(flags)
        check.setCheckState(Qt.CheckState.Checked if entry.checked else Qt.CheckState.Unchecked)
        check.setToolTip(f"选择 {entry.source.name}")
        name = QTableWidgetItem(icon("file-audio", SECONDARY, 22), entry.source.name)
        name.setForeground(QColor(FOREGROUND))
        name.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.DemiBold))
        name.setToolTip(str(entry.source))
        size = QTableWidgetItem(f"{entry.size / 1048576:.1f} MB")
        size.setForeground(QColor(SECONDARY))
        status = QTableWidgetItem(f"●  {STATES[entry.state]}")
        status.setForeground(QColor(COLORS[entry.state]))
        if entry.error:
            status.setToolTip(entry.error)
        elif entry.result:
            status.setToolTip(str(entry.result.path))
        for column, item in enumerate((check, name, size, status, QTableWidgetItem())):
            self.table.setItem(row, column, item)
        if entry.result:
            action = button("查看结果", "folder-open", "row")
            action.clicked.connect(lambda: self.show_result(entry))
        elif entry.state == "failed":
            action = button("重试", "rotate-ccw", "row")
            action.clicked.connect(lambda: self.begin([row]))
            action.setToolTip(entry.error)
        else:
            action = button("转换", "play", "row")
            action.clicked.connect(lambda: self.begin([row]))
        action.setAccessibleName(f"{action.text()} {entry.source.name}")
        action.setEnabled(self.worker is None)
        self.table.setCellWidget(row, 4, action)
        self.paint_row(row)

    def refresh_controls(self):
        enabled = self.worker is None
        selectable = [entry for entry in self.entries if entry.state != "done"]
        count = sum(entry.checked for entry in selectable)
        self.master.setEnabled(enabled and bool(selectable))
        if count == 0:
            self.master.setCheckState(Qt.CheckState.Unchecked)
        elif count == len(selectable):
            self.master.setCheckState(Qt.CheckState.Checked)
        else:
            self.master.setCheckState(Qt.CheckState.PartiallyChecked)
        for control in (self.add, self.drop, self.output):
            control.setEnabled(enabled)
        self.remove.setEnabled(enabled and count > 0)
        self.clear.setEnabled(enabled and any(entry.result for entry in self.entries))
        self.start.setEnabled(enabled and count > 0)
        self.start.setText(f"转换所选（{count}）" if enabled else "提取中…")
        if enabled:
            self.summary.setText(self.last_summary or f"共 {len(self.entries)} 个文件 · 已选 {count} 个")
        else:
            self.summary.setText(f"已处理 {self.batch_done} / {self.batch_total}")
        self.progress.setVisible(not enabled)

    def start_selected(self):
        self.begin([row for row, entry in enumerate(self.entries) if entry.checked])

    def begin(self, rows: list[int]):
        if not rows or self.worker is not None:
            return
        self.batch_total = len(rows)
        self.batch_done = self.batch_failed = 0
        self.progress.setRange(0, self.batch_total)
        self.progress.setValue(0)
        self.worker = ExtractionThread([(row, self.entries[row].source) for row in rows], self.destination, self)
        self.worker.processing.connect(self.on_processing)
        self.worker.extracted.connect(self.on_extracted)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self.on_finished)
        self.rebuild()
        self.worker.start()

    def refresh_row(self, row: int):
        with QSignalBlocker(self.table):
            self.update_row(row)
        self.refresh_controls()

    def on_processing(self, row: int):
        entry = self.entries[row]
        entry.state = "working"
        entry.error = ""
        self.refresh_row(row)

    def on_extracted(self, row: int, result: ConversionResult):
        entry = self.entries[row]
        entry.state = "done"
        entry.result = result
        entry.checked = False
        self.batch_done += 1
        self.progress.setValue(self.batch_done)
        self.refresh_row(row)

    def on_failed(self, row: int, reason: str):
        entry = self.entries[row]
        entry.state = "failed"
        entry.error = reason
        self.batch_failed += 1
        self.batch_done += 1
        self.progress.setValue(self.batch_done)
        self.refresh_row(row)

    def on_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.last_summary = f"成功 {self.batch_done - self.batch_failed} · 失败 {self.batch_failed}"
        self.rebuild()

    def show_result(self, entry: Entry):
        dialog = QMessageBox(self)
        dialog.setWindowTitle("提取结果")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(entry.result.path.name)
        dialog.setInformativeText(f"原始编码  {entry.result.codec}\n{entry.result.path.parent}")
        open_folder = dialog.addButton("打开所在文件夹", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        dialog.exec()
        if dialog.clickedButton() == open_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(entry.result.path.parent)))


def create_app() -> QApplication:
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setApplicationName("音频转换器")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    palette = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, "#171a19"),
        (QPalette.ColorRole.WindowText, FOREGROUND),
        (QPalette.ColorRole.Base, "#141816"),
        (QPalette.ColorRole.Text, FOREGROUND),
        (QPalette.ColorRole.Button, "#252e28"),
        (QPalette.ColorRole.ButtonText, FOREGROUND),
        (QPalette.ColorRole.Highlight, MINT),
        (QPalette.ColorRole.HighlightedText, "#11251a"),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    return app


if __name__ == "__main__":
    application = create_app()
    window = Window()
    window.add_files(sys.argv[1:])
    window.show()
    sys.exit(application.exec())
