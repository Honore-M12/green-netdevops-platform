import importlib.util
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("r1_api", ROOT / "apps/api/server.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_health(self):
        with urlopen(self.base + "/health", timeout=5) as response:
            self.assertEqual(json.load(response), {"status": "ok"})

    def test_work(self):
        with urlopen(self.base + "/work?ms=20", timeout=5) as response:
            result = json.load(response)
            self.assertEqual(result["status"], "ok")
            self.assertGreaterEqual(result["cpu_ms"], 20)
            self.assertIsInstance(result["value"], int)

    def test_default_duration(self):
        with urlopen(self.base + "/work", timeout=5) as response:
            self.assertGreaterEqual(json.load(response)["cpu_ms"], 50)

    def test_invalid_duration(self):
        for query in ("ms=bad", "ms=", "ms=0", "ms=501", "ms=1&ms=2"):
            with self.subTest(query=query), self.assertRaises(HTTPError) as error:
                urlopen(self.base + "/work?" + query, timeout=5)
            self.assertEqual(error.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
