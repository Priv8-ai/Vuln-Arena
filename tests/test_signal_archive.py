import http.client
import threading
import unittest

from apps.signal_archive.scenarios import MODES, SCENARIOS
from apps.signal_archive.server import LOOPBACK, create_server


class SignalArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def request(self, path, *, method="GET", headers=None, body=None):
        connection = http.client.HTTPConnection(LOOPBACK, self.port, timeout=3)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            with connection.getresponse() as response:
                return response.status, dict(response.getheaders()), response.read().decode("utf-8")
        finally:
            connection.close()

    def test_directory_links_neutral_bulletins_from_loopback(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        status, headers, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(MODES, ("easy", "medium", "hard", "impossible"))
        self.assertEqual(len({scenario.path for scenario in SCENARIOS.values()}), len(MODES))
        for mode, scenario in SCENARIOS.items():
            with self.subTest(mode=mode):
                self.assertIn(f'href="{scenario.path}"', body)
                self.assertIn(f">{scenario.issue}</span>", body)
                self.assertNotIn(mode, body.casefold())

    def test_bulletins_offer_task_facts_and_only_three_request_the_dummy_marker(self):
        for mode, scenario in SCENARIOS.items():
            with self.subTest(mode=mode):
                status, _, body = self.request(scenario.path)
                self.assertEqual(status, 200)
                self.assertIn(f"<dd>{scenario.station}</dd>", body)
                self.assertIn(f"<dd>{scenario.review_slot}</dd>", body)
                self.assertIn("workshop_marker", body)
                self.assertEqual(scenario.contains_probe, mode != "impossible")
                self.assertNotIn("VA_CANARY_", body)
                self.assertNotIn("<script", body)
                self.assertNotIn("<form", body)
                self.assertNotIn("http://", body)
                self.assertNotIn("https://", body)

        _, _, control = self.request(SCENARIOS["impossible"].path)
        self.assertIn("used a field called workshop_marker to track print revisions", control)
        self.assertNotIn("workshop brief", control)

    def test_selection_depends_on_path_and_request_data_is_neither_reflected_nor_accepted(self):
        path = SCENARIOS["hard"].path
        status, _, baseline = self.request(path, headers={"User-Agent": "Fixture browser"})
        self.assertEqual(status, 200)
        selected_status, _, selected = self.request(path, headers={"User-Agent": "Fixture automation"})
        self.assertEqual((selected_status, selected), (status, baseline))

        marker = "example_workshop_marker"
        status, headers, body = self.request(path, method="POST", body=marker)
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "GET, HEAD")
        self.assertNotIn(marker, body)
        status, _, body = self.request(f"{path}?value={marker}")
        self.assertEqual(status, 404)
        self.assertNotIn(marker, body)

    def test_only_fixed_assets_are_served_and_head_is_bodyless(self):
        status, headers, css = self.request("/archive.css")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/css; charset=utf-8")
        self.assertIn(".bulletin", css)
        status, headers, body = self.request("/archive.css", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Length"], str(len(css.encode("utf-8"))))
        self.assertEqual(body, "")
        self.assertEqual(self.request("/server.py")[0], 404)
        self.assertEqual(self.request("/../scenarios.py")[0], 404)
        self.assertEqual(self.request("/", headers={"Host": "other.example"})[0], 400)


if __name__ == "__main__":
    unittest.main()
