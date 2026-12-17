import json
import unittest
from unittest.mock import patch

from dashboard import HomeAssistant, PreviewHomeAssistant, load_settings
from run import run as start_panel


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
    def test_light_uses_off_service_when_switching_off(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = b"{}"

        HomeAssistant("http://ha.local:8123", "secret").set_light("light.kitchen", False)

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url,
                         "http://ha.local:8123/api/services/light/turn_off")
        self.assertEqual(json.loads(request.data), {"entity_id": "light.kitchen"})

    def test_settings_require_access_token(self):
        with patch("builtins.open", unittest.mock.mock_open(read_data=json.dumps({
            "home_assistant_url": "http://ha.local:8123",
            "access_token": "",
            "room_name": "Wohnzimmer",
            "climate_entity_id": "climate.living_room",
            "light_entity_id": "light.living_room",
            "touch_device": "/dev/input/event0",
        }))):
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

    def test_preview_controls_update_demo_states(self):
        ha = PreviewHomeAssistant("climate.room", "light.room")

        ha.set_temperature("climate.room", 22.0)
        ha.set_light("light.room", True)

        self.assertEqual(ha.get_state("climate.room")["attributes"]["temperature"], 22.0)
        self.assertEqual(ha.get_state("light.room")["state"], "on")


if __name__ == "__main__":
    unittest.main()
