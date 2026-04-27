import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import chat_payload_utils as payload_utils


class ChatPayloadUtilsTests(unittest.TestCase):
    def test_strip_historical_images_keeps_latest_user_image(self) -> None:
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "first"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
                ],
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "latest"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,BBB"}},
                ],
            },
        ]

        payload_utils.strip_historical_images_for_api(messages)

        self.assertEqual(messages[0]["content"][1]["type"], "text")
        self.assertEqual(messages[1]["content"][1]["type"], "image_url")

    def test_shorten_oldest_large_tool(self) -> None:
        messages = [
            {"role": "tool", "content": "A" * 120},
            {"role": "tool", "content": "B" * 30},
        ]

        changed = payload_utils.shorten_oldest_large_tool(messages, max_len=40)

        self.assertTrue(changed)
        self.assertIn("[truncated", messages[0]["content"])
        self.assertEqual(messages[1]["content"], "B" * 30)

    def test_select_recent_messages_by_budget_drops_leading_tool(self) -> None:
        messages = [
            {"role": "tool", "content": "x" * 200},
            {"role": "assistant", "content": "ok"},
        ]

        selected, dropped = payload_utils.select_recent_messages_by_token_budget(
            messages,
            budget_tokens=500,
            keep_last=2,
        )

        self.assertEqual(selected[0]["role"], "assistant")
        self.assertEqual(dropped, 1)

    def test_estimate_json_size_returns_positive(self) -> None:
        size = payload_utils.estimate_v1_chat_json_size(
            [{"role": "user", "content": "hello"}],
            "license-1",
            "AA:BB",
        )

        self.assertGreater(size, 0)


if __name__ == "__main__":
    unittest.main()
