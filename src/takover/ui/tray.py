"""TakoverTray: thin PySide6 QSystemTrayIcon shell driven by core models."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from takover.core.persona import MascotProfile
from takover.core.tray_state import MenuActionId, TrayMenuItem


class TakoverTray(QObject):
    bitten = Signal()
    take_out_requested = Signal()
    exit_requested = Signal()
    exit_all_requested = Signal()

    def __init__(
        self,
        icon: QIcon,
        tooltip: str,
        items: Sequence[TrayMenuItem],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip(tooltip)
        self._menu = QMenu()
        self._actions: dict[MenuActionId, QAction] = {}
        self._build_menu(items)
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    @property
    def tray_icon(self) -> QSystemTrayIcon:
        return self._tray

    @property
    def menu(self) -> QMenu:
        return self._menu

    @property
    def actions(self) -> dict[MenuActionId, QAction]:
        return dict(self._actions)

    def _build_menu(self, items: Sequence[TrayMenuItem]) -> None:
        for item in items:
            if item.separator_before:
                self._menu.addSeparator()
            action = QAction(item.label, self._menu)
            action.setEnabled(item.enabled)
            if item.id == MenuActionId.TAKE_OUT:
                action.triggered.connect(self.take_out_requested.emit)
            elif item.id == MenuActionId.EXIT:
                action.triggered.connect(self.exit_requested.emit)
            elif item.id == MenuActionId.EXIT_ALL:
                action.triggered.connect(self.exit_all_requested.emit)
            self._menu.addAction(action)
            self._actions[item.id] = action

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.bitten.emit()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.take_out_requested.emit()

    def set_icon(self, icon: QIcon) -> None:
        self._tray.setIcon(icon)

    def set_status_label(self, label: str) -> None:
        action = self._actions.get(MenuActionId.STATUS)
        if action is not None:
            action.setText(label)

    def set_exit_enabled(self, enabled: bool) -> None:
        action = self._actions.get(MenuActionId.EXIT)
        if action is not None:
            action.setEnabled(enabled)

    def set_take_out_enabled(self, enabled: bool) -> None:
        action = self._actions.get(MenuActionId.TAKE_OUT)
        if action is not None:
            action.setEnabled(enabled)

    def set_exit_all_visible(self, visible: bool) -> None:
        action = self._actions.get(MenuActionId.EXIT_ALL)
        if action is not None:
            action.setVisible(visible)

    def set_exit_all_enabled(self, enabled: bool) -> None:
        action = self._actions.get(MenuActionId.EXIT_ALL)
        if action is not None:
            action.setEnabled(enabled)

    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def close(self) -> None:
        self._tray.hide()
        self._tray.setContextMenu(None)
        self._menu.deleteLater()
        self._tray.deleteLater()


class BoxTray(QObject):
    """Persistent purple-and-gold Present Box tray icon (2A lifecycle)."""

    toggle_box_requested = Signal()
    drop_tray_cookie_requested = Signal()
    drop_into_tray_toggled = Signal(bool)
    eat_all_requested = Signal()
    put_away_requested = Signal()

    def __init__(
        self,
        icon: QIcon,
        profile: MascotProfile,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile = profile
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip(profile.tooltip)
        self._menu = QMenu()

        self._status_action = QAction(profile.gift_idle_label, self._menu)
        self._status_action.setEnabled(False)
        self._menu.addAction(self._status_action)

        self._menu.addSeparator()

        self._toggle_action = QAction(profile.keep_in_tray_label, self._menu)
        self._toggle_action.triggered.connect(self.toggle_box_requested.emit)
        self._menu.addAction(self._toggle_action)

        self._drop_mode_action = QAction(profile.drop_into_tray_mode_label, self._menu)
        self._drop_mode_action.setCheckable(True)
        self._drop_mode_action.setChecked(False)
        self._drop_mode_action.triggered.connect(
            lambda checked: self.drop_into_tray_toggled.emit(bool(checked))
        )
        self._menu.addAction(self._drop_mode_action)

        self._eat_all_action = QAction(profile.exit_label, self._menu)
        self._eat_all_action.setVisible(False)
        self._eat_all_action.triggered.connect(self.eat_all_requested.emit)
        self._menu.addAction(self._eat_all_action)

        self._menu.addSeparator()

        self._put_away_action = QAction(profile.put_away_label, self._menu)
        self._put_away_action.triggered.connect(self.put_away_requested.emit)
        self._menu.addAction(self._put_away_action)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    @property
    def tray_icon(self) -> QSystemTrayIcon:
        return self._tray

    @property
    def menu(self) -> QMenu:
        return self._menu

    @property
    def status_action(self) -> QAction:
        return self._status_action

    @property
    def toggle_action(self) -> QAction:
        return self._toggle_action

    @property
    def drop_mode_action(self) -> QAction:
        return self._drop_mode_action

    def set_drop_into_tray_mode(self, enabled: bool) -> None:
        self._drop_mode_action.setChecked(enabled)

    @property
    def eat_all_action(self) -> QAction:
        return self._eat_all_action

    @property
    def put_away_action(self) -> QAction:
        return self._put_away_action

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_box_requested.emit()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.drop_tray_cookie_requested.emit()

    def set_state(self, *, cookie_count: int, box_visible: bool) -> None:
        count = max(0, cookie_count)
        if count == 0:
            self._status_action.setText(self._profile.gift_idle_label)
            self._eat_all_action.setVisible(False)
        elif count == 1:
            self._status_action.setText(self._profile.status_label)
            self._eat_all_action.setText(self._profile.exit_label)
            self._eat_all_action.setVisible(True)
        else:
            self._status_action.setText(
                self._profile.gift_multi_status_template.format(count=count)
            )
            self._eat_all_action.setText(self._profile.exit_all_label)
            self._eat_all_action.setVisible(True)

        self._toggle_action.setText(
            self._profile.keep_in_tray_label if box_visible else self._profile.open_box_label
        )
        self._put_away_action.setText(
            self._profile.put_away_with_cookies_label
            if count > 0
            else self._profile.put_away_label
        )

    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def close(self) -> None:
        self._tray.hide()
        self._tray.setContextMenu(None)
        self._menu.deleteLater()
        self._tray.deleteLater()
