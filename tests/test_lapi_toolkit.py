import argparse
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lapi_toolkit


class LapiToolkitTests(unittest.TestCase):
    def test_generic_profile_loads(self):
        profile = lapi_toolkit.Profile.load("generic-uniview")
        self.assertEqual(profile.name, "generic-uniview")
        self.assertIn("system.device_basic_info", profile.by_id)
        self.assertEqual(profile.by_id["system.device_basic_info"].risk, 0)

    def test_non_get_requires_allow_write(self):
        endpoint = lapi_toolkit.Endpoint(
            endpoint_id="debug.telnet",
            path="/LAPI/V1.0/Channel/0/NetWork/Telnet",
            methods=["GET", "PUT"],
            category="debug",
            description="Telnet toggle",
            risk=4,
        )
        args = argparse.Namespace(allow_write=False, yes=False)
        with self.assertRaises(SystemExit):
            lapi_toolkit.confirm_write(endpoint, "PUT", args)

    def test_high_risk_write_requires_yes(self):
        endpoint = lapi_toolkit.Endpoint(
            endpoint_id="debug.telnet",
            path="/LAPI/V1.0/Channel/0/NetWork/Telnet",
            methods=["GET", "PUT"],
            category="debug",
            description="Telnet toggle",
            risk=4,
        )
        args = argparse.Namespace(allow_write=True, yes=False)
        with self.assertRaises(SystemExit):
            lapi_toolkit.confirm_write(endpoint, "PUT", args)

    def test_low_risk_get_is_allowed(self):
        endpoint = lapi_toolkit.Endpoint(
            endpoint_id="system.device_basic_info",
            path="/LAPI/V1.0/System/DeviceBasicInfo",
            methods=["GET"],
            category="system",
            description="Device info",
            risk=0,
        )
        args = argparse.Namespace(allow_write=False, yes=False)
        lapi_toolkit.confirm_write(endpoint, "GET", args)


if __name__ == "__main__":
    unittest.main()
