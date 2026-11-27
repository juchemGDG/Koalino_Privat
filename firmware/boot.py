# boot.py
# Wird beim Start automatisch ausgefuehrt (vor main.py).
# Startet den WLAN-Accesspoint (wifi_ap.py) – ausser im reinen
# Bluetooth-Modus (radio_mode.txt = "ble", siehe board_settings.py); dann
# bleibt das WLAN aus und main.py startet nur Bluetooth.

import board_settings
import wifi_ap

if board_settings.wifi_enabled():
    wifi_ap.start_ap()
else:
    wifi_ap.skip_wifi()   # WLAN nicht anfassen, sonst startet BLE nicht (siehe dort)
