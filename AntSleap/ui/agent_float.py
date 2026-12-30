"""A non-modal workbench host for the same Ant-Code panel used on the start page."""
from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from .main_window_i18n import tr
from .style import BUTTON_ROLE_NEUTRAL, BUTTON_ROLE_STOP, apply_semantic_button_style


class AgentFloat(QWidget):
    def __init__(self, owner, home_layout):
        super().__init__(owner, Qt.Tool | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setObjectName("agentFloat")
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.owner = owner
        self.panel = owner.agent_panel
        self.home = home_layout
        self.home_width = self.panel.minimumWidth()
        self.expanded_size = QSize(460, 680)
        self.compact = False
        self.placed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 5, 6, 5)
        layout.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(5)
        layout.addLayout(bar)
        self.status = QLabel()
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setTextFormat(Qt.PlainText)
        bar.addWidget(self.status, 1)
        self.context = QPushButton()
        self.takeover = QPushButton()
        self.fold = QPushButton()
        for button in (self.context, self.takeover, self.fold):
            role = BUTTON_ROLE_STOP if button is self.takeover else BUTTON_ROLE_NEUTRAL
            apply_semantic_button_style(button, role, "padding: 4px 8px;")
            bar.addWidget(button)
        self.context.clicked.connect(lambda: owner.open_agent_from_context())
        self.takeover.clicked.connect(owner.agent_takeover.trigger)
        self.takeover.setToolTip("Ctrl+Shift+F12")
        self.fold.clicked.connect(self.toggle_compact)

        self.action = QAction(owner)
        self.action.setShortcut("Ctrl+Shift+J")
        self.action.setAutoRepeat(False)
        self.action.triggered.connect(self.toggle)
        owner.addAction(self.action)
        self.addAction(self.action)
        self.launcher = QToolButton(owner.menuBar())
        self.launcher.setDefaultAction(self.action)
        self.launcher.setToolButtonStyle(Qt.ToolButtonTextOnly)
        apply_semantic_button_style(self.launcher, BUTTON_ROLE_NEUTRAL, "padding: 2px 10px;")
        owner.menuBar().setCornerWidget(self.launcher, Qt.TopRightCorner)
        owner.tabs.currentChanged.connect(self.sync_page)

        self.poll = QTimer(self)
        self.poll.setInterval(1000)
        self.poll.timeout.connect(self._read_run_status)
        self.panel.running_state_changed.connect(self._update_state)
        self.panel.status_changed.connect(self.status.setToolTip)
        self.translate()
        self.sync_page()

    def translate(self):
        lang = self.owner.current_lang
        self.setWindowTitle("Ant-Code · TaxaMask")
        self.action.setText(tr("Floating agent", lang))
        self.action.setToolTip(tr("Show or hide agent", lang) + "  Ctrl+Shift+J")
        self.context.setText(tr("Add context", lang))
        self.context.setToolTip(tr("Insert the current workbench context into the draft.", lang))
        self.takeover.setText(tr("Take over", lang))
        self.fold.setText(tr("Expand chat" if self.compact else "Collapse", lang))
        self._update_state(self.panel.running_state())

    def sync_page(self):
        current = self.owner.tabs.currentWidget()
        workbench = current is not None and current is not getattr(self.owner, "start_center_widget", None)
        self.action.setEnabled(workbench)
        self.launcher.setVisible(workbench)
        if current is not None and not workbench and self.panel.parentWidget() is self:
            self.close()

    def toggle(self):
        if self.isVisible() and not self.compact:
            self.close()
            return
        self.open_chat()
        if not self.panel.is_running() or self.panel.running_state() == "error":
            self.panel.start_dashboard()

    def open_chat(self):
        if self.panel.parentWidget() is not self:
            # Moving the live widget keeps its web page, attachments and unsent text.
            self.home.removeWidget(self.panel)
            self.panel.setMinimumWidth(350)
            self.layout().addWidget(self.panel, 1)
            self.panel.show()
        if self.compact:
            self.toggle_compact()
        if not self.placed:
            area = self.owner.screen().availableGeometry()
            self.resize(self.expanded_size.boundedTo(area.size() - QSize(32, 88)))
            frame = self.owner.frameGeometry()
            self.move(frame.right() - self.width() - 20, frame.top() + 68)
            self.placed = True
        self.show()
        self._keep_visible()
        self.raise_()
        self.activateWindow()

    def _keep_visible(self):
        # A collapsed bar can be moved near a screen edge or to a second monitor.
        frame = self.frameGeometry()
        screen = QGuiApplication.screenAt(frame.topLeft()) or self.owner.screen()
        area = screen.availableGeometry()
        self.move(QPoint(max(area.left(), min(frame.left(), area.right() - frame.width() + 1)),
                         max(area.top(), min(frame.top(), area.bottom() - frame.height() + 1))))

    def toggle_compact(self):
        self.compact = not self.compact
        if self.compact:
            self.expanded_size = self.size()
        self.context.setVisible(not self.compact)
        self.panel.setVisible(not self.compact)
        self.translate()
        self.layout().activate()
        if self.compact:
            self.setFixedHeight(self.layout().sizeHint().height())
            self.resize(320, self.height())
            self.poll.start()
            self._read_run_status()
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.resize(self.expanded_size)
            self.poll.stop()
        self._keep_visible()

    def _update_state(self, state):
        self.takeover.setEnabled(state == "running")
        key = {"running": "Connected", "starting": "Starting…", "stopping": "Stopping…",
               "error": "Connection error"}.get(state, "Stopped")
        self.status.setText(tr(key, self.owner.current_lang))
        self.status.setToolTip(self.panel.status_text())

    def _read_run_status(self):
        # Only sample the existing dashboard while its own status is folded away.
        view = self.panel.web_view
        if view is None or self.panel.running_state() != "running":
            return
        def display(text):
            if isValid(self) and self.compact and self.panel.running_state() == "running" and text:
                self.status.setText(text)
                self.status.setToolTip(text)
        view.page().runJavaScript("""
            (() => {
              const status = document.querySelector('#run-status')?.textContent.trim();
              const live = document.querySelector('#live-status:not(.hidden) #live-title');
              return [status, live?.textContent.trim()].filter(Boolean).join(' · ');
            })()
        """, display)

    def closeEvent(self, event):
        self.poll.stop()
        if self.panel.parentWidget() is self:
            if self.compact:
                self.toggle_compact()
            self.layout().removeWidget(self.panel)
            self.panel.setMinimumWidth(self.home_width)
            self.home.addWidget(self.panel, 1)
            self.panel.show()
        super().closeEvent(event)
