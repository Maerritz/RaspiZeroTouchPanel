# HA Panel für 480×320

Das Panel zeigt nach dem Bootlogo bis zu vier Kacheln gleichzeitig für einen Home-Assistant-Bereich. Es findet passende Entitäten automatisch über die Bereichs-, Entity- und Geräte-Registry; sind mehr als vier vorhanden, kann per Touch durch die Seiten gewechselt werden. Das Intercom ist noch nicht implementiert.

## Einrichtung

1. `settings.example.json` als `settings.json` kopieren.
2. `home_assistant_url` und `room_name` anpassen. `room_name` muss dem Namen eines Bereichs in Home Assistant entsprechen. `domains` legt fest, welche Entitätstypen als Kacheln erscheinen; voreingestellt sind Heizung (`climate`), Cover (`cover`), Licht (`light`) und Schalter (`switch`).
3. In Home Assistant ein persönliches **Long-Lived Access Token** erstellen und in `access_token` eintragen. Das Token nur in `settings.json` speichern; diese Datei ist in `.gitignore` eingetragen.
4. Auf Raspberry Pi OS/Debian die Pakete über `apt` installieren. Das System-Python ist durch PEP 668 geschützt; `pip install --user` oder `--break-system-packages` sollte dafür nicht verwendet werden:

   ```sh
   sudo apt update
   sudo apt install python3-pygame python3-evdev python3-websocket
   ```

5. Touch-Gerätenummer herausfinden und `touch_device` setzen. Die Eventnummer kann sich zwischen Neustarts ändern; `ls -l /dev/input/by-path/` zeigt oft stabilere Pfade. Das Gerät muss lesbar sein, zum Beispiel über die Gruppe `input`.
6. Manuell starten und testen:

   ```sh
   python3 run.py
   ```

Für eine isolierte Installation statt der Debian-Pakete zuerst `python3-full` installieren, dann eine virtuelle Umgebung anlegen und darin `python -m pip install -r requirements.txt` ausführen. In diesem Fall müssen der manuelle Start und der Autostart den Python-Interpreter aus dieser virtuellen Umgebung verwenden.

Das Programm erwartet ein RGB565-Framebuffer unter `/dev/fb1`. Entitys werden berücksichtigt, wenn sie im Entity- oder Geräte-Eintrag dem angegebenen Bereich zugeordnet und nicht deaktiviert oder verborgen sind. Die Registry wird beim Start und danach alle fünf Minuten abgefragt; Zustände der vier sichtbaren Kacheln werden im Hintergrund entsprechend `refresh_interval` aktualisiert, nicht die komplette HA-Zustandsliste. Touch-Eingaben und Seitenwechsel bleiben während der Abfragen bedienbar. `Ctrl+C` beendet das Dashboard ohne Traceback.

Heizungskacheln stellen die Solltemperatur in 0,5-Grad-Schritten zwischen 5 und 35 °C ein. Licht und Schalter lassen sich ein- und ausschalten; Cover lassen sich öffnen und schließen. Fehler bei Verbindung, Bereichssuche oder Service-Aufrufen werden im Dashboard angezeigt.

## Vorschau auf dem PC

Auf dem PC Abhängigkeiten installieren (unter Windows wird `evdev` automatisch übersprungen) und im HA_Panel-Ordner starten:

```sh
python -m pip install -r requirements.txt
python run.py --preview
```

Es öffnet sich ein 480×320-Fenster mit Demo-Werten für Heizung, Cover, Licht und Schalter. Die Kacheln und Seitenwechsel lassen sich mit der Maus testen; es wird weder eine Home-Assistant-Verbindung noch `settings.json`, ein Raspberry Pi oder ein Touchgerät benötigt. Mit dem Schließen des Fensters endet die Vorschau.

## Autostart

Wenn der manuelle Start funktioniert, die Zeile `@python3 /home/pi/HA_Panel/run.py` in die Desktop-Autostart-Datei des verwendeten Benutzers eintragen (bei Raspberry Pi OS mit LXDE meist `~/.config/lxsession/LXDE-pi/autostart`). Verzeichnis und Benutzerpfad an die tatsächliche Installation anpassen. `run.py` spielt zuerst das Bootlogo ab und startet danach das Dashboard; das Bootlogo sollte nicht separat zusätzlich gestartet werden.

## Touch-Ausrichtung

Falls die Touch-Koordinaten nicht zur Anzeige passen, `touch_swap_xy`, `touch_flip_x` oder `touch_flip_y` in `settings.json` anpassen. Für die hier getestete ADS7846-Ausrichtung sind `touch_swap_xy: true`, `touch_flip_x: true` und `touch_flip_y: false` passend. `touch_x_min/max` und `touch_y_min/max` kalibrieren den tatsächlichen Wertebereich; die Beispielwerte stammen aus den vier Eckmessungen dieses Displays. Für den gewählten Touch-Eingang sind Zugriff auf `/dev/input/event*` und passende ABS-X/Y-Achsen nötig.
