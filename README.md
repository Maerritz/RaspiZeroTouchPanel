# HA Panel für 480×320

Das Panel zeigt nach dem Bootlogo eine konfigurierbare Heizungs- und Lichtsteuerung. Home Assistant wird über die REST API angesprochen. Das Intercom ist noch nicht implementiert.

## Einrichtung

1. `settings.example.json` als `settings.json` kopieren.
2. `home_assistant_url`, `room_name`, `climate_entity_id` und `light_entity_id` anpassen. `room_name` ist die Überschrift im Panel; die Entity-IDs bestimmen konkret, welche Heizung und welches Licht gesteuert werden. Entity-IDs findest du in Home Assistant unter **Einstellungen → Geräte & Dienste → Entitäten**.
3. In Home Assistant ein persönliches **Long-Lived Access Token** erstellen und in `access_token` eintragen. Das Token nur in `settings.json` speichern; diese Datei ist in `.gitignore` eingetragen.
4. Auf dem Raspberry Pi im HA_Panel-Ordner Abhängigkeiten installieren:

   ```sh
   python3 -m pip install -r requirements.txt
   ```

5. Touch-Gerätenummer herausfinden und `touch_device` setzen. Die Eventnummer kann sich zwischen Neustarts ändern; `ls -l /dev/input/by-path/` zeigt oft stabilere Pfade. Das Gerät muss lesbar sein, zum Beispiel über die Gruppe `input`.
6. Manuell starten und testen:

   ```sh
   python3 run.py
   ```

Das Programm erwartet ein RGB565-Framebuffer unter `/dev/fb1`. Bei fehlender Verbindung oder ungültigen Entity-IDs werden Fehler in der Oberfläche angezeigt. Temperatur lässt sich in 0,5-Grad-Schritten zwischen 5 und 35 °C ändern; das Licht wird über `light.turn_on` beziehungsweise `light.turn_off` geschaltet.

## Vorschau auf dem PC

Python und Pygame installieren (zum Beispiel `python -m pip install pygame`) und im HA_Panel-Ordner starten:

```sh
python run.py --preview
```

Es öffnet sich ein 480×320-Fenster mit Demo-Werten. Die Temperatur- und Lichtknöpfe lassen sich mit der Maus testen; es wird weder eine Home-Assistant-Verbindung noch `settings.json`, ein Raspberry Pi oder ein Touchgerät benötigt. Mit dem Schließen des Fensters endet die Vorschau.

## Autostart

Wenn der manuelle Start funktioniert, die Zeile `@python3 /home/pi/HA_Panel/run.py` in die Desktop-Autostart-Datei des verwendeten Benutzers eintragen (bei Raspberry Pi OS mit LXDE meist `~/.config/lxsession/LXDE-pi/autostart`). Verzeichnis und Benutzerpfad an die tatsächliche Installation anpassen. `run.py` spielt zuerst das Bootlogo ab und startet danach das Dashboard; das Bootlogo sollte nicht separat zusätzlich gestartet werden.

## Touch-Ausrichtung

Falls die Touch-Koordinaten nicht zur Anzeige passen, `touch_swap_xy`, `touch_flip_x` oder `touch_flip_y` in `settings.json` anpassen. Für den gewählten Touch-Eingang sind Zugriff auf `/dev/input/event*` und passende ABS-X/Y-Achsen nötig.
