# -*- coding: utf-8 -*-
import json
import os
import select
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pygame

from bootlogo import update_fb

WIDTH, HEIGHT = 480, 320
BG = (17, 24, 39)
PANEL = (31, 41, 55)
TEXT = (245, 247, 250)
MUTED = (156, 163, 175)
BLUE = (24, 188, 242)
GREEN = (34, 197, 94)
RED = (248, 113, 113)


def load_settings(path):
    with open(path, "r", encoding="utf-8") as settings_file:
        settings = json.load(settings_file)
    required = ("home_assistant_url", "access_token", "room_name",
                "climate_entity_id", "light_entity_id", "touch_device")
    missing = [key for key in required if not settings.get(key)]
    if missing:
        raise ValueError("Fehlende Einstellungen: " + ", ".join(missing))
    if settings["access_token"] == "YOUR_LONG_LIVED_ACCESS_TOKEN":
        raise ValueError("Bitte zuerst den Home-Assistant-Token in settings.json eintragen.")
    settings["home_assistant_url"] = settings["home_assistant_url"].rstrip("/")
    settings["refresh_interval"] = max(3, int(settings.get("refresh_interval", 10)))
    return settings


class HomeAssistant:
    def __init__(self, base_url, token, timeout=5):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request(self, method, path, data=None):
        body = None if data is None else json.dumps(data).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            method=method,
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            payload = response.read()
        return json.loads(payload.decode("utf-8")) if payload else None

    def get_state(self, entity_id):
        return self._request("GET", "/api/states/" + urllib.parse.quote(entity_id, safe=""))

    def set_temperature(self, entity_id, temperature):
        self._request(
            "POST",
            "/api/services/climate/set_temperature",
            {"entity_id": entity_id, "temperature": temperature},
        )

    def set_light(self, entity_id, is_on):
        service = "turn_on" if is_on else "turn_off"
        self._request(
            "POST",
            "/api/services/light/" + service,
            {"entity_id": entity_id},
        )


class PreviewHomeAssistant:
    def __init__(self, climate_entity_id, light_entity_id):
        self.climate_entity_id = climate_entity_id
        self.light_entity_id = light_entity_id
        self.temperature = 21.0
        self.light_is_on = False

    def get_state(self, entity_id):
        if entity_id == self.climate_entity_id:
            return {
                "state": "heat",
                "attributes": {
                    "current_temperature": 20.5,
                    "temperature": self.temperature,
                    "hvac_action": "heating",
                },
            }
        if entity_id == self.light_entity_id:
            return {"state": "on" if self.light_is_on else "off", "attributes": {}}
        raise ValueError("Unbekannte Vorschau-Entity: " + entity_id)

    def set_temperature(self, entity_id, temperature):
        if entity_id != self.climate_entity_id:
            raise ValueError("Unbekannte Vorschau-Entity: " + entity_id)
        self.temperature = temperature

    def set_light(self, entity_id, is_on):
        if entity_id != self.light_entity_id:
            raise ValueError("Unbekannte Vorschau-Entity: " + entity_id)
        self.light_is_on = is_on


class TouchReader:
    def __init__(self, device_path, swap_xy=False, flip_x=False, flip_y=False):
        try:
            from evdev import InputDevice, ecodes
        except ImportError as exc:
            raise RuntimeError("Das Paket 'evdev' wird für den Touchscreen benötigt.") from exc

        self.ecodes = ecodes
        self.device = InputDevice(device_path)
        self.swap_xy = swap_xy
        self.flip_x = flip_x
        self.flip_y = flip_y
        self.abs_x = self.ecodes.ABS_MT_POSITION_X
        self.abs_y = self.ecodes.ABS_MT_POSITION_Y
        if self.abs_x not in self.device.capabilities().get(self.ecodes.EV_ABS, []):
            self.abs_x, self.abs_y = self.ecodes.ABS_X, self.ecodes.ABS_Y
        self.x_info = self.device.absinfo(self.abs_x)
        self.y_info = self.device.absinfo(self.abs_y)
        if self.x_info is None or self.y_info is None:
            raise ValueError("Touchgerät hat keine lesbaren X/Y-Achsen.")
        self.x_value = self.x_info.min
        self.y_value = self.y_info.min
        self.pressed = False
        self.pending_click = False

    @staticmethod
    def _scale(value, info, size):
        span = info.max - info.min
        if span <= 0:
            raise ValueError("Ungültiger Wertebereich der Touch-Achse.")
        return max(0, min(size - 1, int((value - info.min) * (size - 1) / span)))

    def poll(self):
        ready, _, _ = select.select([self.device.fd], [], [], 0)
        clicked = None
        while ready:
            for event in self.device.read():
                if event.type == self.ecodes.EV_ABS:
                    if event.code == self.abs_x:
                        self.x_value = event.value
                    elif event.code == self.abs_y:
                        self.y_value = event.value
                    elif event.code == self.ecodes.ABS_MT_TRACKING_ID:
                        is_pressed = event.value >= 0
                        if is_pressed and not self.pressed:
                            self.pending_click = True
                        self.pressed = is_pressed
                elif event.type == self.ecodes.EV_KEY:
                    if event.code == self.ecodes.BTN_TOUCH:
                        is_pressed = event.value == 1
                    else:
                        is_pressed = self.pressed
                    if is_pressed and not self.pressed:
                        self.pending_click = True
                    if event.code == self.ecodes.BTN_TOUCH:
                        self.pressed = is_pressed
                elif (event.type == self.ecodes.EV_SYN
                      and event.code == self.ecodes.SYN_REPORT):
                    if self.pressed and self.pending_click:
                        x = self._scale(self.x_value, self.x_info, WIDTH)
                        y = self._scale(self.y_value, self.y_info, HEIGHT)
                        if self.swap_xy:
                            x, y = y * WIDTH // HEIGHT, x * HEIGHT // WIDTH
                        if self.flip_x:
                            x = WIDTH - 1 - x
                        if self.flip_y:
                            y = HEIGHT - 1 - y
                        clicked = (x, y)
                        self.pending_click = False
            ready, _, _ = select.select([self.device.fd], [], [], 0)
        return clicked

    def close(self):
        self.device.close()


def draw_text(surface, font, text, position, color=TEXT):
    surface.blit(font.render(str(text), True, color), position)


def draw_button(surface, font, rect, label, fill=BLUE):
    pygame.draw.rect(surface, fill, rect, border_radius=10)
    rendered = font.render(label, True, BG)
    surface.blit(rendered, (rect[0] + (rect[2] - rendered.get_width()) // 2,
                            rect[1] + (rect[3] - rendered.get_height()) // 2))


def get_attributes(state):
    if not isinstance(state, dict):
        return {}
    return state.get("attributes", {})


def run(settings, preview=False):
    if preview and os.environ.get("SDL_VIDEODRIVER") == "dummy":
        del os.environ["SDL_VIDEODRIVER"]
    elif not preview:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    surface = pygame.Surface((WIDTH, HEIGHT))
    window = None
    if preview:
        window = pygame.display.set_mode((WIDTH, HEIGHT))
        pygame.display.set_caption("HA Panel - Vorschau")
    title_font = pygame.font.SysFont("dejavusans", 20, bold=True)
    label_font = pygame.font.SysFont("dejavusans", 16, bold=True)
    value_font = pygame.font.SysFont("dejavusans", 25, bold=True)
    small_font = pygame.font.SysFont("dejavusans", 13)
    if preview:
        ha = PreviewHomeAssistant(
            settings["climate_entity_id"], settings["light_entity_id"]
        )
        touch = None
    else:
        ha = HomeAssistant(settings["home_assistant_url"], settings["access_token"])
        touch = TouchReader(
            settings["touch_device"],
            settings.get("touch_swap_xy", False),
            settings.get("touch_flip_x", False),
            settings.get("touch_flip_y", False),
        )
    climate = None
    light = None
    error = "Verbinde mit Home Assistant"
    next_refresh = 0
    target_temperature = None
    light_is_on = False

    try:
        while True:
            now = time.time()
            if now >= next_refresh:
                try:
                    climate = ha.get_state(settings["climate_entity_id"])
                    light = ha.get_state(settings["light_entity_id"])
                    target_temperature = get_attributes(climate).get("temperature")
                    light_is_on = isinstance(light, dict) and light.get("state") == "on"
                    error = ""
                except (OSError, ValueError, urllib.error.URLError) as exc:
                    error = "HA nicht erreichbar: " + str(exc)[:48]
                next_refresh = now + settings["refresh_interval"]

            surface.fill(BG)
            draw_text(surface, title_font, "HA  |  " + settings["room_name"], (14, 9))
            status = "Vorschau" if preview else ("Online" if not error else "Offline")
            status_color = BLUE if preview else (GREEN if not error else RED)
            draw_text(surface, small_font, status, (390, 14), status_color)

            pygame.draw.rect(surface, PANEL, (10, 42, 460, 151), border_radius=12)
            draw_text(surface, label_font, "HEIZUNG", (24, 53), BLUE)
            climate_attrs = get_attributes(climate)
            current = climate_attrs.get("current_temperature")
            current_label = "--" if current is None else str(current) + "°"
            target_label = "--" if target_temperature is None else str(target_temperature) + "°"
            draw_text(surface, small_font, "Aktuell  " + current_label, (24, 84), MUTED)
            draw_text(surface, value_font, target_label, (178, 78))
            draw_text(surface, small_font,
                      str(climate_attrs.get("hvac_action", climate.get("state", "—")
                                            if climate else "—")),
                      (24, 119), MUTED)
            draw_button(surface, label_font, (305, 68, 64, 56), "−", fill=(75, 85, 99))
            draw_button(surface, label_font, (385, 68, 64, 56), "+")
            draw_text(surface, small_font, "Solltemperatur", (175, 143), MUTED)

            pygame.draw.rect(surface, PANEL, (10, 204, 460, 83), border_radius=12)
            draw_text(surface, label_font, "LICHT", (24, 217), BLUE)
            draw_text(surface, small_font,
                      "Ein" if light_is_on else "Aus", (24, 249),
                      GREEN if light_is_on else MUTED)
            draw_button(surface, label_font, (305, 218, 144, 52),
                        "Ausschalten" if light_is_on else "Einschalten",
                        fill=(248, 113, 113) if light_is_on else GREEN)
            if preview:
                draw_text(surface, small_font, "Demo - keine Verbindung zu Home Assistant",
                          (14, 294), MUTED)
            elif error:
                draw_text(surface, small_font, error, (14, 294), RED)

            if preview:
                window.blit(surface, (0, 0))
                pygame.display.flip()
                click = None
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        return
                    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        click = event.pos
            else:
                update_fb(surface, settings.get("framebuffer", "/dev/fb1"))
                click = touch.poll()
            if click is not None:
                x, y = click
                if 68 <= y <= 124 and target_temperature is not None:
                    if 305 <= x <= 369:
                        temperature = max(5, float(target_temperature) - 0.5)
                        try:
                            ha.set_temperature(settings["climate_entity_id"], temperature)
                            target_temperature = temperature
                            error = ""
                        except (OSError, ValueError, urllib.error.URLError) as exc:
                            error = "Steuerung fehlgeschlagen: " + str(exc)[:38]
                        next_refresh = 0
                    elif 385 <= x <= 449:
                        temperature = min(35, float(target_temperature) + 0.5)
                        try:
                            ha.set_temperature(settings["climate_entity_id"], temperature)
                            target_temperature = temperature
                            error = ""
                        except (OSError, ValueError, urllib.error.URLError) as exc:
                            error = "Steuerung fehlgeschlagen: " + str(exc)[:38]
                        next_refresh = 0
                elif 218 <= y <= 270 and 305 <= x <= 449 and light is not None:
                    try:
                        ha.set_light(settings["light_entity_id"], not light_is_on)
                        error = ""
                    except (OSError, ValueError, urllib.error.URLError) as exc:
                        error = "Steuerung fehlgeschlagen: " + str(exc)[:38]
                    next_refresh = 0

            time.sleep(0.05)
    finally:
        if touch is not None:
            touch.close()
        pygame.quit()


def main(preview=False):
    if preview:
        run({
            "room_name": "Wohnzimmer",
            "climate_entity_id": "climate.wohnzimmer",
            "light_entity_id": "light.wohnzimmer",
            "refresh_interval": 10,
        }, preview=True)
        return

    settings_path = os.path.join(os.path.dirname(__file__), "settings.json")
    try:
        settings = load_settings(settings_path)
        run(settings)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print("HA Panel: " + str(exc), file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
