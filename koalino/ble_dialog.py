"""Dialog „Bluetooth-Board verbinden“: Boards in der Nähe suchen und anmelden."""
from PyQt6.QtCore import QCoreApplication, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from . import ap_password, ble_board

_SCAN_MS = 8000


class _ConnectWorker(QThread):
    done = pyqtSignal(str)   # Fehlermeldung, "" = verbunden

    def __init__(self, port: str):
        super().__init__()
        self._port = port

    def run(self):
        try:
            ble_board.client(self._port).connect()
            self.done.emit("")
        except ble_board.BoardError as e:
            self.done.emit(str(e))


class BleConnectDialog(QDialog):
    """Nach ``accept()`` steht der verbundene Port in ``port`` (``ble:<Name>``)."""

    _last_password = ""   # nur für diese Sitzung, wird nicht gespeichert

    def __init__(self, firmware_dir, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bluetooth-Board verbinden")
        self.setMinimumWidth(440)
        self.port = ""
        self._agent = None
        self._worker: _ConnectWorker | None = None

        lay = QVBoxLayout(self)
        intro = QLabel("Das Board braucht die Koalino-Software mit Bluetooth. Aufspielen per USB: "
                       "MicroPython → iPad-Programmierung aufs Board spielen …")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self._list = QListWidget()
        self._list.currentItemChanged.connect(lambda *_: self._update_buttons())
        self._list.itemDoubleClicked.connect(lambda _i: self._connect())
        lay.addWidget(self._list)
        form = QFormLayout()
        self._password = QLineEdit(self._last_password or ap_password.read_default(firmware_dir or "."))
        self._password.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        form.addRow("Passwort des Boards:", self._password)
        lay.addLayout(form)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)

        box = QDialogButtonBox()
        box.addButton("Abbrechen", QDialogButtonBox.ButtonRole.RejectRole)
        self._btn_scan = QPushButton("Erneut suchen")
        self._btn_scan.setAutoDefault(False)
        self._btn_scan.clicked.connect(lambda: self._scan())
        box.addButton(self._btn_scan, QDialogButtonBox.ButtonRole.ActionRole)
        self._btn_connect = QPushButton("Verbinden")
        self._btn_connect.setDefault(True)
        self._btn_connect.clicked.connect(lambda: self._connect())
        box.addButton(self._btn_connect, QDialogButtonBox.ButtonRole.ActionRole)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._update_buttons()
        self._scan()

    def _update_buttons(self):
        busy = self._worker is not None
        self._btn_connect.setEnabled(not busy and self._list.currentItem() is not None)
        self._btn_scan.setEnabled(not busy and (self._agent is None or not self._agent.isActive()))

    # ── Suche ────────────────────────────────────────────────────────────
    def _scan(self):
        try:
            from PyQt6.QtBluetooth import QBluetoothDeviceDiscoveryAgent, QBluetoothUuid
        except ImportError:
            self._status.setText("⚠ Bluetooth steht auf diesem Rechner nicht zur Verfügung.")
            return
        if not self._permission_granted():
            return
        if self._agent is None:
            self._service = QBluetoothUuid(ble_board.P.SERVICE_UUID)
            self._agent = QBluetoothDeviceDiscoveryAgent(self)
            self._agent.setLowEnergyDiscoveryTimeout(_SCAN_MS)
            self._agent.deviceDiscovered.connect(self._on_device)
            # Name und Dienst kommen oft erst mit einem späteren Werbepaket
            self._agent.deviceUpdated.connect(lambda dev, _fields: self._on_device(dev))
            self._agent.finished.connect(self._on_scan_done)
            self._agent.errorOccurred.connect(self._on_scan_error)
        self._list.clear()
        self._status.setText("⏳ Suche Boards in der Nähe …")
        self._agent.start(QBluetoothDeviceDiscoveryAgent.DiscoveryMethod.LowEnergyMethod)
        self._update_buttons()

    def _permission_granted(self) -> bool:
        """macOS fragt beim ersten Mal nach; nach der Antwort geht die Suche weiter."""
        from PyQt6.QtCore import QBluetoothPermission
        app = QCoreApplication.instance()
        status = app.checkPermission(QBluetoothPermission())
        if status == Qt.PermissionStatus.Undetermined:
            self._status.setText("Bitte den Zugriff auf Bluetooth erlauben.")
            app.requestPermission(QBluetoothPermission(), self._on_permission)
            return False
        if status == Qt.PermissionStatus.Denied:
            self._status.setText("⚠ Koalino darf Bluetooth nicht benutzen. Erlauben unter: "
                                 "Systemeinstellungen → Datenschutz & Sicherheit → Bluetooth.")
            return False
        return True

    def _on_permission(self, permission):
        if permission.status() != Qt.PermissionStatus.Undetermined:
            self._scan()

    def _on_device(self, dev):
        if self._service not in dev.serviceUuids() or not dev.name():
            return
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item.text() == dev.name():
                item.setData(Qt.ItemDataRole.UserRole, dev)
                return
        item = QListWidgetItem(dev.name())
        item.setData(Qt.ItemDataRole.UserRole, dev)
        self._list.addItem(item)
        if self._list.count() == 1:
            self._list.setCurrentRow(0)

    def _on_scan_done(self):
        if self._worker is None:
            self._status.setText("" if self._list.count() else
                                 "Kein Board gefunden. Ist es eingeschaltet und nicht schon mit einem "
                                 "anderen Gerät verbunden?")
        self._update_buttons()

    def _on_scan_error(self, _error):
        self._status.setText(f"⚠ Bluetooth: {self._agent.errorString()}")
        self._update_buttons()

    # ── Verbinden ────────────────────────────────────────────────────────
    def _connect(self):
        item = self._list.currentItem()
        if item is None or self._worker is not None:
            return
        self._agent.stop()
        port = ble_board.register(item.text(), item.data(Qt.ItemDataRole.UserRole), self._password.text())
        self._status.setText(f"⏳ Verbinde mit {item.text()} …")
        self._worker = _ConnectWorker(port)
        self._worker.done.connect(lambda error: self._on_connected(port, error))
        self._worker.start()
        self._update_buttons()

    def _on_connected(self, port: str, error: str):
        self._worker.wait(2000)
        self._worker = None
        if error:
            self._status.setText(f"⚠ {error}")
            self._update_buttons()
            return
        BleConnectDialog._last_password = self._password.text()
        self.port = port
        self.accept()

    def done(self, result: int):
        if self._worker is not None:
            self._status.setText("Verbindung wird noch aufgebaut – bitte kurz warten …")
            return
        if self._agent is not None:
            self._agent.stop()
        super().done(result)
