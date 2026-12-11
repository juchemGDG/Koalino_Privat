"""Entry point used by PyInstaller builds."""
import multiprocessing
import sys

multiprocessing.freeze_support()

# ──────────────────────────────────────────────────────────────────────────────
# Tool-Dispatcher (mpremote / esptool)
# In einem PyInstaller-Bundle ist sys.executable die App selbst (kein Python),
# und der System-Python enthält die Pakete mpremote/esptool i. d. R. NICHT
# ("No module named mpremote"). Damit die App ihre eigenen, mitgelieferten Tools
# nutzen kann, ruft sie sich selbst als Interpreter auf ("App -m mpremote ...").
# Diese Aufrufe werden hier abgefangen und das jeweilige Modul in-process
# ausgeführt – die GUI wird dabei NICHT gestartet.
# ──────────────────────────────────────────────────────────────────────────────
if getattr(sys, "frozen", False) and len(sys.argv) >= 3 and sys.argv[1] == "-m":
    _module = sys.argv[2]
    if _module == "mpremote":
        # Mit robustem Raw-REPL-Einstieg (ESP32 startet beim Öffnen des Ports neu,
        # siehe koalino/mpremote_compat.py)
        from koalino import mpremote_compat as _mpremote_compat
        sys.argv = ["mpremote", *sys.argv[3:]]
        try:
            sys.exit(_mpremote_compat.main())
        except Exception as _exc:
            # Ohne Abfangen zeigt der PyInstaller-Bootloader (console=False) ein
            # Windows-Fehlerfenster ("Unhandled exception in script"). Stattdessen
            # die Meldung auf stderr ausgeben, damit sie im Koalino-Protokoll landet.
            sys.stderr.write(f"{type(_exc).__name__}: {_exc}\n")
            sys.exit(1)
    if _module == "esptool":
        import esptool
        sys.argv = ["esptool", *sys.argv[3:]]
        sys.exit(esptool._main())

# ──────────────────────────────────────────────────────────────────────────────
# Fork-Bomb-Schutz
# Wird die App versehentlich als Interpreter gestartet ("App -i", "App -c ...",
# "App -m <unbekannt>"), darf sie NICHT die GUI öffnen – sonst startet sich die
# App rekursiv immer wieder neu (Endlosschleife, kann den Rechner zum Absturz
# bringen). In diesem Fall sofort und sauber beenden.
# ──────────────────────────────────────────────────────────────────────────────
if getattr(sys, "frozen", False) and len(sys.argv) > 1 and sys.argv[1] in ("-i", "-m", "-c"):
    sys.stderr.write(
        "Koalino wurde fälschlich als Python-Interpreter aufgerufen "
        f"({' '.join(sys.argv[1:])}). Beende, um eine Endlosschleife zu verhindern.\n"
    )
    sys.exit(0)

from koalino.main import main


if __name__ == "__main__":
    main()
