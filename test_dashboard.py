import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dashboard import (
    HomeAssistant,
    PreviewHomeAssistant,
    SUPPORTED_DOMAINS,
    TouchReader,
    get_page_states,
    load_settings,
    select_room_entities,
)
from run import run as start_panel


class FakeWebSocket:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.sent = []
        self.closed = False

    def recv(self):
        return json.dumps(next(self.responses))

    def send(self, message):
        self.sent.append(json.loads(message))

    def close(self):
        self.closed = True


class FakeTouchDevice:
    def __init__(self, _path):
        self.fd = 42
        self.closed = False
        self.capabilities_argument = None
        self.events = [
            SimpleNamespace(type=3, code=57, value=1),
            SimpleNamespace(type=3, code=53, value=2048),
            SimpleNamespace(type=3, code=54, value=1024),
            SimpleNamespace(type=0, code=0, value=0),
        ]

    def capabilities(self, absinfo=True):
        self.capabilities_argument = absinfo
        if absinfo:
            return {3: [(53, object()), (54, object())]}
        return {3: [53, 54, 57]}

    def absinfo(self, axis):
        return SimpleNamespace(min=0, max=4095)

    def read(self):
        events, self.events = self.events, []
        return events

    def close(self):
        self.closed = True


class FakeAds7846Device(FakeTouchDevice):
    def __init__(self, path):
        super().__init__(path)
        self.events = [
            SimpleNamespace(type=1, code=330, value=1),
            SimpleNamespace(type=3, code=0, value=1024),
            SimpleNamespace(type=3, code=1, value=3072),
            SimpleNamespace(type=0, code=0, value=0),
        ]

    def capabilities(self, absinfo=True):
        self.capabilities_argument = absinfo
        if absinfo:
            return {3: [(0, object()), (1, object()), (24, object())]}
        return {3: [0, 1, 24]}


class FakeCornerTouchDevice(FakeAds7846Device):
    def __init__(self, path):
        super().__init__(path)
        self.events = [
            SimpleNamespace(type=1, code=330, value=1),
            SimpleNamespace(type=3, code=0, value=522),
            SimpleNamespace(type=3, code=1, value=3596),
            SimpleNamespace(type=0, code=0, value=0),
        ]


class HomeAssistantTests(unittest.TestCase):
    @patch("dashboard.urllib.request.urlopen")
    def test_set_temperature_posts_correct_entity_and_value(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = b"{}"

        HomeAssistant("http://ha.local:8123", "secret").set_temperature(
            "climate.living_room", 21.5
        )

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url,
                         "http://ha.local:8123/api/services/climate/set_temperature")
        self.assertEqual(json.loads(request.data),
                         {"entity_id": "climate.living_room", "temperature": 21.5})
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")

    @patch("dashboard.urllib.request.urlopen")
    def test_switch_uses_domain_specific_off_service(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = b"{}"

        HomeAssistant("http://ha.local:8123", "secret").set_entity_power(
            "switch", "switch.kitchen", False
        )

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url,
                         "http://ha.local:8123/api/services/switch/turn_off")
        self.assertEqual(json.loads(request.data), {"entity_id": "switch.kitchen"})

    @patch("dashboard.urllib.request.urlopen")
    def test_get_state_requests_only_the_selected_entity(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = b'{"entity_id":"light.ceiling","state":"on"}'

        state = HomeAssistant("http://ha.local:8123", "secret").get_state(
            "light.ceiling"
        )

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url,
                         "http://ha.local:8123/api/states/light.ceiling")
        self.assertEqual(state["state"], "on")

    @patch("dashboard.websocket.create_connection")
    def test_discovery_authenticates_and_reads_registries(self, create_connection):
        connection = FakeWebSocket([
            {"type": "auth_required"},
            {"type": "auth_ok"},
            {
                "id": 1,
                "type": "result",
                "success": True,
                "result": [{"area_id": "living", "name": "Wohnzimmer"}],
            },
            {
                "id": 2,
                "type": "result",
                "success": True,
                "result": [{
                    "entity_id": "light.ceiling",
                    "area_id": "living",
                    "name": "Deckenlicht",
                }],
            },
            {
                "id": 3,
                "type": "result",
                "success": True,
                "result": [],
            },
        ])
        create_connection.return_value = connection

        found = HomeAssistant("https://ha.local", "secret").discover_entities(
            "Wohnzimmer", ["light"]
        )

        self.assertEqual([item["entity_id"] for item in found], ["light.ceiling"])
        self.assertEqual(create_connection.call_args.args[0],
                         "wss://ha.local/api/websocket")
        self.assertEqual(connection.sent[0],
                         {"type": "auth", "access_token": "secret"})
        self.assertEqual(
            [message["type"] for message in connection.sent[1:]],
            [
                "config/area_registry/list",
                "config/entity_registry/list",
                "config/device_registry/list",
            ],
        )
        self.assertTrue(connection.closed)

    def test_room_discovery_includes_device_area_and_excludes_other_entities(self):
        areas = [
            {"area_id": "living", "name": "Wohnzimmer"},
            {"area_id": "office", "name": "Büro"},
        ]
        devices = [
            {"id": "blind-device", "area_id": "living"},
            {"id": "switch-device", "area_id": "living"},
            {"id": "other-device", "area_id": "office"},
        ]
        entities = [
            {"entity_id": "switch.socket", "device_id": "switch-device"},
            {"entity_id": "light.office", "area_id": "office"},
            {"entity_id": "light.hidden", "area_id": "living", "hidden_by": "user"},
            {"entity_id": "sensor.temperature", "area_id": "living"},
            {"entity_id": "cover.blind", "device_id": "blind-device"},
            {"entity_id": "climate.heater", "area_id": "living"},
            {"entity_id": "light.disabled", "area_id": "living", "disabled_by": "user"},
            {"entity_id": "light.ceiling", "area_id": "living"},
        ]

        found = select_room_entities(
            " Wohnzimmer ", list(SUPPORTED_DOMAINS), areas, entities, devices
        )

        self.assertEqual(
            [item["entity_id"] for item in found],
            ["climate.heater", "cover.blind", "light.ceiling", "switch.socket"],
        )

    def test_room_discovery_reports_unknown_area(self):
        with self.assertRaisesRegex(ValueError, "Bereich nicht gefunden"):
            select_room_entities("Flur", [], [], [], [])

    def test_touch_reader_uses_multitouch_axes_and_detects_a_tap(self):
        codes = SimpleNamespace(
            ABS_MT_POSITION_X=53,
            ABS_MT_POSITION_Y=54,
            ABS_MT_TRACKING_ID=57,
            ABS_X=0,
            ABS_Y=1,
            EV_ABS=3,
            EV_KEY=1,
            EV_SYN=0,
            BTN_TOUCH=330,
            SYN_REPORT=0,
        )
        fake_evdev = SimpleNamespace(InputDevice=FakeTouchDevice, ecodes=codes)
        with patch.dict(sys.modules, {"evdev": fake_evdev}):
            touch = TouchReader("/dev/input/event7")
        with patch("dashboard.select.select",
                   side_effect=[([touch.device.fd], [], []), ([], [], [])]):
            self.assertEqual(touch.poll(), (239, 79))
        self.assertFalse(touch.device.capabilities_argument)
        self.assertEqual(touch.abs_x, codes.ABS_MT_POSITION_X)
        touch.close()
        self.assertTrue(touch.device.closed)

    def test_ads7846_single_touch_events_are_recognized(self):
        codes = SimpleNamespace(
            ABS_MT_POSITION_X=53,
            ABS_MT_POSITION_Y=54,
            ABS_MT_TRACKING_ID=57,
            ABS_X=0,
            ABS_Y=1,
            EV_ABS=3,
            EV_KEY=1,
            EV_SYN=0,
            BTN_TOUCH=330,
            SYN_REPORT=0,
        )
        fake_evdev = SimpleNamespace(InputDevice=FakeAds7846Device, ecodes=codes)
        with patch.dict(sys.modules, {"evdev": fake_evdev}):
            touch = TouchReader("/dev/input/event0")
        with patch("dashboard.select.select",
                   side_effect=[([touch.device.fd], [], []), ([], [], [])]):
            self.assertEqual(touch.poll(), (119, 239))
        self.assertEqual(touch.abs_x, codes.ABS_X)
        self.assertEqual(touch.abs_y, codes.ABS_Y)
        touch.close()

    def test_ads7846_corner_coordinates_match_dashboard_orientation(self):
        codes = SimpleNamespace(
            ABS_MT_POSITION_X=53,
            ABS_MT_POSITION_Y=54,
            ABS_MT_TRACKING_ID=57,
            ABS_X=0,
            ABS_Y=1,
            EV_ABS=3,
            EV_KEY=1,
            EV_SYN=0,
            BTN_TOUCH=330,
            SYN_REPORT=0,
        )
        fake_evdev = SimpleNamespace(InputDevice=FakeCornerTouchDevice, ecodes=codes)
        with patch.dict(sys.modules, {"evdev": fake_evdev}):
            touch = TouchReader(
                "/dev/input/event0",
                swap_xy=True,
                flip_x=True,
                flip_y=False,
                x_min=465,
                x_max=3507,
                y_min=454,
                y_max=3605,
            )
        with patch("dashboard.select.select",
                   side_effect=[([touch.device.fd], [], []), ([], [], [])]):
            self.assertEqual(touch.poll(), (2, 5))
        touch.close()

    def test_settings_require_access_token(self):
        settings = {
            "home_assistant_url": "http://ha.local:8123",
            "access_token": "",
            "room_name": "Wohnzimmer",
            "touch_device": "/dev/input/event0",
        }
        with patch("builtins.open", unittest.mock.mock_open(
            read_data=json.dumps(settings)
        )):
            with self.assertRaisesRegex(ValueError, "access_token"):
                load_settings("settings.json")

    @patch("run.dashboard_main")
    @patch("run.show_bootlogo")
    def test_bootlogo_runs_before_dashboard(self, show_bootlogo, dashboard_main):
        start_panel()

        show_bootlogo.assert_called_once_with()
        dashboard_main.assert_called_once_with()

    @patch("run.dashboard_main")
    @patch("run.show_bootlogo")
    def test_preview_skips_bootlogo(self, show_bootlogo, dashboard_main):
        start_panel(preview=True)

        show_bootlogo.assert_not_called()
        dashboard_main.assert_called_once_with(preview=True)

    def test_preview_entities_support_control_updates(self):
        ha = PreviewHomeAssistant()
        self.assertEqual(len(ha.discover_entities("Wohnzimmer", list(SUPPORTED_DOMAINS))), 5)

        ha.set_temperature("climate.wohnzimmer", 22.0)
        ha.set_entity_power("light", "light.deckenlicht", True)
        ha.set_cover("cover.rollladen", "close_cover")

        self.assertEqual(ha.get_state("climate.wohnzimmer")["attributes"]["temperature"],
                         22.0)
        self.assertEqual(ha.get_state("light.deckenlicht")["state"], "on")
        self.assertEqual(ha.get_state("cover.rollladen")["state"], "closed")

    def test_state_refresh_reads_only_current_four_entity_page(self):
        class FakeStateClient:
            def __init__(self):
                self.requested = []

            def get_state(self, entity_id):
                self.requested.append(entity_id)
                return {"entity_id": entity_id, "state": "on"}

        entities = [
            {"entity_id": "light.{}".format(index)}
            for index in range(9)
        ]
        client = FakeStateClient()

        states = get_page_states(client, entities, 1)

        self.assertEqual(
            client.requested,
            ["light.4", "light.5", "light.6", "light.7"],
        )
        self.assertEqual(set(states), set(client.requested))


if __name__ == "__main__":
    unittest.main()
