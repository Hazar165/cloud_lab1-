import unittest

from shared.processing import ProcessingError, process
from shared.validation import ValidationError, validate_measurement


def msg(**over):
    base = {
        "sensor_id": "temp-01",
        "sensor_type": "temperature",
        "value": 21.5,
        "unit": "C",
        "location": {"lat": 50.45, "lon": 30.52},
        "measured_at": "2026-12-14T10:00:00Z",
    }
    base.update(over)
    return base


class ValidationTests(unittest.TestCase):
    def test_valid(self):
        out = validate_measurement(msg())
        self.assertEqual(out["measured_at"], "2026-12-14T10:00:00.000Z")

    def test_missing_field(self):
        body = msg()
        del body["unit"]
        with self.assertRaisesRegex(ValidationError, "unit"):
            validate_measurement(body)

    def test_bad_type(self):
        with self.assertRaises(ValidationError):
            validate_measurement(msg(sensor_type="pressure"))

    def test_bool_is_not_number(self):
        with self.assertRaises(ValidationError):
            validate_measurement(msg(value=True))

    def test_non_utc(self):
        with self.assertRaises(ValidationError):
            validate_measurement(msg(measured_at="2026-12-14T10:00:00+02:00"))
        with self.assertRaises(ValidationError):
            validate_measurement(msg(measured_at="2026-12-14T10:00:00"))

    def test_bad_location(self):
        with self.assertRaises(ValidationError):
            validate_measurement(msg(location={"lat": 999, "lon": 0}))

    def test_camera_needs_own_key(self):
        cam = msg(sensor_id="cam-01", sensor_type="camera", value=1000, unit="bytes")
        with self.assertRaises(ValidationError):
            validate_measurement(cam)
        cam["object_key"] = "camera/other/2026/x.png"
        with self.assertRaises(ValidationError):
            validate_measurement(cam)
        cam["object_key"] = "camera/cam-01/2026/12/14/x.png"
        self.assertEqual(validate_measurement(cam)["object_key"], cam["object_key"])


class ProcessingTests(unittest.TestCase):
    def test_temperature_conversion(self):
        r = process(msg(value=212, unit="F"), None)
        self.assertAlmostEqual(r.normalized_value, 100.0)
        self.assertEqual(r.status, "out_of_range")
        r = process(msg(value=20), None)
        self.assertEqual((r.derived_value, r.status), (68.0, "ok"))

    def test_temperature_anomaly(self):
        r = process(msg(value=30), 20.0)
        self.assertEqual((r.delta, r.status), (10.0, "anomaly"))

    def test_humidity(self):
        h = msg(sensor_type="humidity", unit="%")
        self.assertEqual(process({**h, "value": 105}, None).status, "out_of_range")
        self.assertEqual(process({**h, "value": 0.5, "unit": "fraction"}, None).normalized_value, 50.0)

    def test_light_ratio(self):
        light = msg(sensor_type="light", unit="lx", value=1000)
        self.assertEqual(process(light, 100.0).status, "anomaly")
        self.assertEqual(process(light, 900.0).status, "ok")

    def test_unknown_unit_is_poison(self):
        with self.assertRaises(ProcessingError):
            process(msg(unit="parsecs"), None)


if __name__ == "__main__":
    unittest.main()
