"""Exercise paid request boundaries without contacting a provider."""
import http.client
import io
import os
import sys
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

src = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path[:0] = [str(src / "scripts"), str(src / "gateway")]
import review as R
import server as G


class Guard(unittest.TestCase):
    def setUp(self):
        self.payload = dict(mode="prompt", flow="full", system="rules", user="body",
                            model="gpt-6.1-terra", request_id="unit")
        for stub in (patch.dict(G.SETTINGS, _api_key="test", retries=3),
                     patch.object(G, "audit"), patch.object(time, "sleep")):
            stub.start()
            self.addCleanup(stub.stop)

    def test_provider(self):
        failures = [G.UpstreamTimeout("first_token", "wait", "", 600),
                    G.UpstreamTimeout("streaming", "idle", "partial", 151),
                    http.client.RemoteDisconnected(),
                    urllib.error.HTTPError("stub", 504, "", {}, io.BytesIO())]
        for failure in failures:
            with self.subTest(failure=failure), patch.object(G, "_fetch_completion", side_effect=failure) as send:
                with self.assertRaises((G.UpstreamTimeout, RuntimeError)):
                    G.call_openai(self.payload)
                self.assertEqual(send.call_count, 1)

    def test_client(self):
        for failure in (TimeoutError(), http.client.RemoteDisconnected(),
                        urllib.error.HTTPError("stub", 502, "", {}, io.BytesIO())):
            with self.subTest(failure=failure), patch.object(R, "gateway_caps", return_value=["sse"]), \
                    patch.object(R, "gateway_alive", return_value=True), patch.object(R, "_open", side_effect=failure) as send:
                with self.assertRaises((RuntimeError, SystemExit)):
                    R.call_gateway({"gateway":{"url":"http://localhost", "retries":3}}, self.payload)
                self.assertEqual(send.call_count, 1)

    def test_uncertain_duplicate(self):
        with patch.dict(G._UNCERTAIN, clear=True):
            G._mark_uncertain("a")
            self.assertTrue(G._pending_charge("a"))
            self.assertFalse(G._pending_charge("b"))
            with patch.object(time, "monotonic", return_value=time.monotonic()+1900):
                self.assertFalse(G._pending_charge("a"))

    def test_regeneration_budget(self):
        model = self.payload["model"]
        self.assertTrue(R._retry_block_reason({}, model, 0, 0, 0, True))
        self.assertTrue(R._retry_block_reason({}, model, 0, 0, 0, False))
        self.assertTrue(R._retry_block_reason({"gateway":{"audit_budget_cny":1}}, model, 120000, 0, 16000, False))
        self.assertFalse(R._retry_block_reason({}, model, 35000, 0, 8000, False))


if __name__ == "__main__":
    unittest.main()
