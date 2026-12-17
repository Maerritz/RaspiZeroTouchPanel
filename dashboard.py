# -*- coding: utf-8 -*-
import json
import math
import os
import select
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pygame
import websocket

from bootlogo import update_fb

WIDTH, HEIGHT = 480, 320
TILE_COUNT = 4
BG = (17, 24, 39)
PANEL = (31, 41, 55)
TEXT = (245, 247, 250)
MUTED = (156, 163, 175)
BLUE = (24, 188, 242)
GREEN = (34, 197, 94)
RED = (248, 113, 113)
SUPPORTED_DOMAINS = ("climate", "cover", "light", "switch")
DOMAIN_LABELS = {
    "climate": "HEIZUNG",
    "cover": "COVER",
    "light": "LICHT",
    "switch": "SCHALTER",
}


def load_settings(path):
    with open(path, "r", encoding="utf-8") as settings_file:
        settings = json.load(settings_file)
    required = ("home_assistant_url", "access_token", "room_name", "touch_device")
    missing = [key for key in required if not settings.get(key)]
    if missing:
        raise ValueError("Fehlende Einstellungen: " + ", ".join(missing))
    if settings["access_token"] == "YOUR_LONG_LIVED_ACCESS_TOKEN":
        raise ValueError("Bitte zuerst den Home-Assistant-Token in settings.json eintragen.")
    domains = settings.get("domains", list(SUPPORTED_DOMAINS))
    if not isinstance(domains, list) or not domains:
        raise ValueError("domains muss eine nicht-leere Liste sein.")
    invalid_domains = [domain for domain in domains if domain not in SUPPORTED_DOMAINS]
    if invalid_domains:
        raise ValueError(
            "Nicht unterstützte domains: " +
            ", ".join(str(domain) for domain in invalid_domains)
        )
    settings["domains"] = list(dict.fromkeys(domains))
    settings["home_assistant_url"] = settings["home_assistant_url"].rstrip("/")
    settings["refresh_interval"] = max(3, int(settings.get("refresh_interval", 10)))
    return settings


def select_room_entities(room_name, domains, areas, entities, devices):
    normalized_name = room_name.strip().casefold()
    area = next(
        (item for item in areas
         if item.get("name", "").strip().casefold() == normalized_name),
        None,
    )
    if area is None:
        raise ValueError("Home-Assistant-Bereich nicht gefunden: " + room_name)

    device_areas = {
        device["id"]: device.get("area_id")
        for device in devices
        if device.get("id")
    }
    allowed_domains = set(domains)
    domain_order = {domain: index for index, domain in enumerate(domains)}
    selected = []
    for entity in entities:
        entity_id = entity.get("entity_id", "")
        domain, separator, _ = entity_id.partition(".")
        if not separator or domain not in allowed_domains:
            continue
        if entity.get("disabled_by") is not None or entity.get("hidden_by") is not None:
            continue
        area_id = entity.get("area_id") or device_areas.get(entity.get("device_id"))
        if area_id != area.get("area_id"):
            continue
        selected.append({
            "entity_id": entity_id,
            "domain": domain,
            "name": entity.get("name") or entity_id.partition(".")[2].replace("_", " "),
        })

    selected.sort(
        key=lambda item: (
            domain_order[item["domain"]],
            item["name"].casefold(),
            item["entity_id"],
        )
    )
    return selected


class HomeAssistant:
    def __init__(self, base_url, token, timeout=5):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._command_id = 0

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
        state = self._request(
            "GET",
            "/api/states/" + urllib.parse.quote(entity_id, safe=""),
        )
        if not isinstance(state, dict):
            raise ValueError("Home Assistant hat keinen gültigen Zustand geliefert.")
        return state

    def _websocket_url(self):
        parts = urllib.parse.urlsplit(self.base_url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("home_assistant_url muss mit http:// oder https:// beginnen.")
        scheme = "wss" if parts.scheme == "https" else "ws"
        path = parts.path.rstrip("/") + "/api/websocket"
        return urllib.parse.urlunsplit((scheme, parts.netloc, path, "", ""))

    def _send_ws_command(self, connection, command):
        self._command_id += 1
        command_id = self._command_id
        connection.send(json.dumps({"id": command_id, "type": command}))
        while True:
            response = json.loads(connection.recv())
            if response.get("id") != command_id:
                continue
            if response.get("type") != "result":
                raise ValueError("Unerwartete Antwort von Home Assistant.")
            if not response.get("success"):
                message = response.get("error", {}).get("message", "unbekannter Fehler")
                raise ValueError("Home-Assistant-Befehl fehlgeschlagen: " + message)
            return response.get("result")

    def discover_entities(self, room_name, domains):
        connection = None
        try:
            connection = websocket.create_connection(
                self._websocket_url(), timeout=self.timeout
            )
            greeting = json.loads(connection.recv())
            if greeting.get("type") != "auth_required":
                raise ValueError("Home Assistant erwartet keine WebSocket-Anmeldung.")
            connection.send(json.dumps({
                "type": "auth",
                "access_token": self.token,
            }))
            auth_response = json.loads(connection.recv())
            if auth_response.get("type") != "auth_ok":
                raise PermissionError(
                    "WebSocket-Anmeldung bei Home Assistant fehlgeschlagen."
                )
            areas = self._send_ws_command(connection, "config/area_registry/list")
            entities = self._send_ws_command(connection, "config/entity_registry/list")
            devices = self._send_ws_command(connection, "config/device_registry/list")
        except websocket.WebSocketException as exc:
            raise OSError("WebSocket-Verbindung zu Home Assistant fehlgeschlagen.") from exc
        finally:
            if connection is not None:
                connection.close()
        return select_room_entities(room_name, domains, areas, entities, devices)

    def call_service(self, domain, service, entity_id, service_data=None):
        data = {"entity_id": entity_id}
        if service_data:
            data.update(service_data)
        self._request("POST", "/api/services/{}/{}".format(domain, service), data)

    def set_temperature(self, entity_id, temperature):
        self.call_service(
            "climate", "set_temperature", entity_id, {"temperature": temperature}
        )

    def set_entity_power(self, domain, entity_id, is_on):
        if domain not in ("light", "switch"):
            raise ValueError("Ein/Aus-Steuerung ist für diesen Entitätstyp nicht verfügbar.")
        service = "turn_on" if is_on else "turn_off"
        self.call_service(domain, service, entity_id)

    def set_cover(self, entity_id, service):
        if service not in ("open_cover", "close_cover"):
            raise ValueError("Nicht unterstützte Cover-Aktion: " + service)
        self.call_service("cover", service, entity_id)


class PreviewHomeAssistant:
    def __init__(self):
        self.entities = [
            {"entity_id": "climate.wohnzimmer", "domain": "climate", "name": "Heizung"},
            {"entity_id": "cover.rollladen", "domain": "cover", "name": "Rollladen"},
            {"entity_id": "light.deckenlicht", "domain": "light", "name": "Deckenlicht"},
            {"entity_id": "switch.steckdose", "domain": "switch", "name": "Steckdose"},
            {"entity_id": "light.stehlampe", "domain": "light", "name": "Stehlampe"},
        ]
        self.states = {
            "climate.wohnzimmer": {
                "state": "heat",
                "attributes": {
                    "current_temperature": 20.5,
                    "temperature": 21.0,
                    "hvac_action": "heating",
                },
            },
            "cover.rollladen": {
                "state": "open",
                "attributes": {"current_position": 60},
            },
            "light.deckenlicht": {"state": "off", "attributes": {}},
            "switch.steckdose": {"state": "on", "attributes": {}},
            "light.stehlampe": {"state": "on", "attributes": {}},
        }
        for entity in self.entities:
            self.states[entity["entity_id"]]["attributes"]["friendly_name"] = entity["name"]

    def discover_entities(self, room_name, domains):
        if room_name.strip().casefold() != "wohnzimmer":
            return []
        return [
            entity for entity in self.entities
            if entity["domain"] in domains
        ]

    def get_state(self, entity_id):
        return {"entity_id": entity_id, **self.states[entity_id]}

    def set_temperature(self, entity_id, temperature):
        self.states[entity_id]["attributes"]["temperature"] = temperature

    def set_entity_power(self, domain, entity_id, is_on):
        if entity_id.partition(".")[0] != domain:
            raise ValueError("Domain stimmt nicht mit der Vorschau-Entity überein.")
        self.states[entity_id]["state"] = "on" if is_on else "off"

    def set_cover(self, entity_id, service):
        self.states[entity_id]["state"] = "open" if service == "open_cover" else "closed"
        self.states[entity_id]["attributes"]["current_position"] = (
            100 if service == "open_cover" else 0
        )


class TouchReader:
    def __init__(
        self,
        device_path,
        swap_xy=False,
        flip_x=False,
        flip_y=False,
        x_min=None,
        x_max=None,
        y_min=None,
        y_max=None,
    ):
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
        capabilities = self.device.capabilities(absinfo=False)
        if self.abs_x not in capabilities.get(self.ecodes.EV_ABS, []):
            self.abs_x, self.abs_y = self.ecodes.ABS_X, self.ecodes.ABS_Y
        self.x_info = self.device.absinfo(self.abs_x)
        self.y_info = self.device.absinfo(self.abs_y)
        if self.x_info is None or self.y_info is None:
            raise ValueError("Touchgerät hat keine lesbaren X/Y-Achsen.")
        self.x_min = self.x_info.min if x_min is None else int(x_min)
        self.x_max = self.x_info.max if x_max is None else int(x_max)
        self.y_min = self.y_info.min if y_min is None else int(y_min)
        self.y_max = self.y_info.max if y_max is None else int(y_max)
        if self.x_max <= self.x_min or self.y_max <= self.y_min:
            raise ValueError("Ungültige Touch-Kalibrierung: min muss kleiner als max sein.")
        self.x_value = self.x_info.min
        self.y_value = self.y_info.min
        self.pressed = False
        self.pending_click = False

    @staticmethod
    def _scale(value, minimum, maximum, size):
        span = maximum - minimum
        if span <= 0:
            raise ValueError("Ungültiger Wertebereich der Touch-Achse.")
        return max(0, min(size - 1, int((value - minimum) * (size - 1) / span)))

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
                        if is_pressed and not self.pressed:
                            self.pending_click = True
                        self.pressed = is_pressed
                elif (event.type == self.ecodes.EV_SYN
                      and event.code == self.ecodes.SYN_REPORT):
                    if self.pressed and self.pending_click:
                        x = self._scale(self.x_value, self.x_min, self.x_max, WIDTH)
                        y = self._scale(self.y_value, self.y_min, self.y_max, HEIGHT)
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


def draw_centered(surface, font, text, center_x, top, color=TEXT):
    rendered = font.render(str(text), True, color)
    surface.blit(rendered, (center_x - rendered.get_width() // 2, top))


def draw_button(surface, font, rect, label, fill=BLUE, text_color=BG):
    pygame.draw.rect(surface, fill, rect, border_radius=8)
    rendered = font.render(label, True, text_color)
    surface.blit(rendered, (rect[0] + (rect[2] - rendered.get_width()) // 2,
                            rect[1] + (rect[3] - rendered.get_height()) // 2))


def draw_wrapped_text(surface, font, text, x, y, width, color=TEXT, max_lines=3):
    words = str(text).replace("_", " ").split()
    lines = []
    line = ""
    for word in words or [""]:
        candidate = word if not line else line + " " + word
        if font.size(candidate)[0] <= width:
            line = candidate
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and font.size(last + "...")[0] > width:
            last = last[:-1]
        lines[-1] = last + "..."
    for index, line in enumerate(lines):
        draw_centered(surface, font, line, x + width // 2, y + index * 17, color)


def state_for(states, entity_id):
    return states.get(entity_id)


def get_page_states(ha, entities, page):
    visible_entities = entities[page * TILE_COUNT:(page + 1) * TILE_COUNT]
    return {
        entity["entity_id"]: ha.get_state(entity["entity_id"])
        for entity in visible_entities
    }


def state_is_on(state):
    return isinstance(state, dict) and state.get("state") == "on"


def draw_entity_card(surface, entity, state, index, fonts):
    x = index * (WIDTH // TILE_COUNT)
    tile_width = WIDTH // TILE_COUNT
    rect = (x + 4, 43, tile_width - 8, 237)
    pygame.draw.rect(surface, PANEL, rect, border_radius=10)
    pygame.draw.line(surface, (55, 65, 81), (x, 43), (x, 280), 1)

    draw_centered(surface, fonts["label"], DOMAIN_LABELS[entity["domain"]],
                  x + tile_width // 2, 53, BLUE)
    attrs = state.get("attributes", {}) if isinstance(state, dict) else {}
    display_name = attrs.get("friendly_name") or entity.get("name") or entity["entity_id"]
    draw_wrapped_text(surface, fonts["small"], display_name, x + 10, 79,
                      tile_width - 20, TEXT, max_lines=3)

    if state is None:
        draw_centered(surface, fonts["small"], "Keine Daten",
                      x + tile_width // 2, 145, MUTED)
    elif entity["domain"] == "climate":
        current = attrs.get("current_temperature")
        target = attrs.get("temperature")
        current_text = "--" if current is None else "{}°".format(current)
        target_text = "--" if target is None else "{}°".format(target)
        draw_centered(surface, fonts["small"], "IST  " + current_text,
                      x + tile_width // 2, 137, MUTED)
        draw_centered(surface, fonts["value"], target_text,
                      x + tile_width // 2, 161, TEXT)
        draw_centered(surface, fonts["tiny"],
                      attrs.get("hvac_action", state.get("state", "")),
                      x + tile_width // 2, 194, GREEN)
        draw_button(surface, fonts["small"], (x + 8, 229, 44, 38), "-",
                    fill=(75, 85, 99))
        draw_button(surface, fonts["small"], (x + 68, 229, 44, 38), "+")
    elif entity["domain"] == "cover":
        position = attrs.get("current_position")
        state_text = {
            "open": "OFFEN",
            "closed": "GESCHLOSSEN",
            "opening": "OEFFNET",
            "closing": "SCHLIESST",
        }.get(state.get("state"), state.get("state", "—").upper())
        draw_centered(surface, fonts["small"], state_text,
                      x + tile_width // 2, 145, TEXT)
        if position is not None:
            draw_centered(surface, fonts["tiny"], "Position {}%".format(position),
                          x + tile_width // 2, 171, MUTED)
        draw_button(surface, fonts["tiny"], (x + 8, 229, 44, 38), "AUF")
        draw_button(surface, fonts["tiny"], (x + 68, 229, 44, 38), "ZU",
                    fill=(75, 85, 99))
    else:
        is_on = state_is_on(state)
        draw_centered(surface, fonts["value"], "EIN" if is_on else "AUS",
                      x + tile_width // 2, 151, GREEN if is_on else MUTED)
        draw_button(
            surface,
            fonts["tiny"],
            (x + 8, 229, tile_width - 16, 38),
            "AUS" if is_on else "EIN",
            fill=(248, 113, 113) if is_on else GREEN,
        )


def draw_dashboard(surface, settings, entities, states, page, error, preview, fonts):
    surface.fill(BG)
    title = "HA  |  " + settings["room_name"]
    draw_text(surface, fonts["title"], title[:36], (10, 5))
    status = "VORSCHAU" if preview else ("ONLINE" if not error else "OFFLINE")
    draw_text(surface, fonts["tiny"], status, (405, 13),
              BLUE if preview else (GREEN if not error else RED))
    if error:
        draw_text(surface, fonts["tiny"], error[:68], (10, 26), RED)

    pages = max(1, math.ceil(len(entities) / TILE_COUNT))
    page = min(page, pages - 1)
    first_entity = page * TILE_COUNT
    for index in range(TILE_COUNT):
        entity_index = first_entity + index
        if entity_index < len(entities):
            entity = entities[entity_index]
            draw_entity_card(
                surface,
                entity,
                state_for(states, entity["entity_id"]),
                index,
                fonts,
            )
        else:
            x = index * (WIDTH // TILE_COUNT)
            pygame.draw.rect(surface, PANEL, (x + 4, 43, 112, 237), border_radius=10)
            draw_centered(surface, fonts["tiny"], "FREI", x + 60, 154, MUTED)

    if not entities and not error:
        draw_centered(surface, fonts["small"], "Keine passenden Entitaeten",
                      WIDTH // 2, 150, MUTED)

    draw_button(surface, fonts["tiny"], (8, 289, 96, 25), "< ZURUECK",
                fill=BLUE if page > 0 else (55, 65, 81))
    draw_centered(surface, fonts["tiny"], "SEITE {} / {}".format(page + 1, pages),
                  WIDTH // 2, 295, MUTED)
    draw_button(surface, fonts["tiny"], (376, 289, 96, 25), "WEITER >",
                fill=BLUE if page + 1 < pages else (55, 65, 81))
    return page


def get_attributes(state):
    if not isinstance(state, dict):
        return {}
    attributes = state.get("attributes", {})
    return attributes if isinstance(attributes, dict) else {}


def run(settings, preview=False):
    if preview and os.environ.get("SDL_VIDEODRIVER") == "dummy":
        del os.environ["SDL_VIDEODRIVER"]
    elif not preview:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.font.init()
    surface = pygame.Surface((WIDTH, HEIGHT))
    window = None
    if preview:
        pygame.display.init()
        window = pygame.display.set_mode((WIDTH, HEIGHT))
        pygame.display.set_caption("HA Panel - Vorschau")
    fonts = {
        "title": pygame.font.SysFont("dejavusans", 18, bold=True),
        "label": pygame.font.SysFont("dejavusans", 13, bold=True),
        "value": pygame.font.SysFont("dejavusans", 23, bold=True),
        "small": pygame.font.SysFont("dejavusans", 13),
        "tiny": pygame.font.SysFont("dejavusans", 11, bold=True),
    }
    if preview:
        ha = PreviewHomeAssistant()
        touch = None
    else:
        ha = HomeAssistant(settings["home_assistant_url"], settings["access_token"])
        touch = TouchReader(
            settings["touch_device"],
            settings.get("touch_swap_xy", False),
            settings.get("touch_flip_x", False),
            settings.get("touch_flip_y", False),
            settings.get("touch_x_min"),
            settings.get("touch_x_max"),
            settings.get("touch_y_min"),
            settings.get("touch_y_max"),
        )

    entities = []
    states = {}
    error = "Verbinde mit Home Assistant"
    page = 0
    discovered = False
    next_refresh = 0
    next_discovery = 0
    state_executor = ThreadPoolExecutor(max_workers=2)
    state_futures = {}
    try:
        while True:
            now = time.time()
            for future, requested_page in list(state_futures.items()):
                if not future.done():
                    continue
                del state_futures[future]
                if future.cancelled():
                    continue
                try:
                    states.update(future.result())
                    if requested_page == page:
                        error = ""
                except (OSError, ValueError, TypeError, urllib.error.URLError) as exc:
                    if requested_page == page:
                        error = str(exc)[:68]

            if now >= next_refresh:
                try:
                    if not discovered or now >= next_discovery:
                        entities = ha.discover_entities(
                            settings["room_name"], settings["domains"]
                        )
                        discovered = True
                        next_discovery = now + 300
                    page = min(page, max(0, math.ceil(len(entities) / TILE_COUNT) - 1))
                    if entities and page not in state_futures.values():
                        future = state_executor.submit(
                            get_page_states, ha, entities, page
                        )
                        state_futures[future] = page
                    elif not entities:
                        states = {}
                        error = ""
                except (OSError, ValueError, urllib.error.URLError) as exc:
                    error = str(exc)[:68]
                next_refresh = now + settings["refresh_interval"]

            page = draw_dashboard(
                surface, settings, entities, states, page, error, preview, fonts
            )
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
                page_count = max(1, math.ceil(len(entities) / TILE_COUNT))
                if y >= 285:
                    if x < 120 and page > 0:
                        page -= 1
                        next_refresh = 0
                        for future, requested_page in list(state_futures.items()):
                            if requested_page != page and future.cancel():
                                del state_futures[future]
                    elif x >= 360 and page + 1 < page_count:
                        page += 1
                        next_refresh = 0
                        for future, requested_page in list(state_futures.items()):
                            if requested_page != page and future.cancel():
                                del state_futures[future]
                elif 43 <= y <= 280 and entities:
                    index = page * TILE_COUNT + x // (WIDTH // TILE_COUNT)
                    if index < len(entities):
                        entity = entities[index]
                        entity_id = entity["entity_id"]
                        domain = entity["domain"]
                        state = states.get(entity_id)
                        try:
                            if domain == "climate" and state is not None and 229 <= y <= 267:
                                target = get_attributes(state).get("temperature")
                                if target is not None:
                                    direction = -0.5 if x % 120 < 60 else 0.5
                                    temperature = max(5, min(35, float(target) + direction))
                                    ha.set_temperature(entity_id, temperature)
                            elif domain in ("light", "switch") and 229 <= y <= 267:
                                ha.set_entity_power(domain, entity_id,
                                                    not state_is_on(state))
                            elif domain == "cover" and 229 <= y <= 267:
                                action = "open_cover" if x % 120 < 60 else "close_cover"
                                ha.set_cover(entity_id, action)
                            next_refresh = 0
                            error = ""
                        except (OSError, ValueError, TypeError, urllib.error.URLError) as exc:
                            error = str(exc)[:68]

            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        for future in state_futures:
            future.cancel()
        state_executor.shutdown(wait=False)
        if touch is not None:
            touch.close()
        pygame.quit()


def main(preview=False):
    if preview:
        run({
            "room_name": "Wohnzimmer",
            "domains": list(SUPPORTED_DOMAINS),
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
