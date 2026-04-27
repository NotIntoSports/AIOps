import base64
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import auth_pack_utils as auth_utils


class DecodeAuthPackTests(unittest.TestCase):
    def test_decode_valid_pack(self) -> None:
        raw = "https://example.com/v1/|license-123"
        packed = base64.b64encode(raw.encode("utf-8")).decode("ascii")

        base, lid = auth_utils.decode_auth_pack(packed, "en")

        self.assertEqual(base, "https://example.com/v1")
        self.assertEqual(lid, "license-123")

    def test_decode_rejects_non_http_scheme(self) -> None:
        raw = "ftp://example.com|license-123"
        packed = base64.b64encode(raw.encode("utf-8")).decode("ascii")

        with self.assertRaises(ValueError):
            auth_utils.decode_auth_pack(packed, "en")

    def test_decode_rejects_invalid_ipv4(self) -> None:
        raw = "http://999.10.10.10|license-123"
        packed = base64.b64encode(raw.encode("utf-8")).decode("ascii")

        with self.assertRaises(ValueError):
            auth_utils.decode_auth_pack(packed, "en")


if __name__ == "__main__":
    unittest.main()
