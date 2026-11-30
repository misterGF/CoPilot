import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server


class LicenseWebserviceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / "bin").mkdir()
        java = self.root / "java" / "jre-test" / "bin" / "java"
        java.parent.mkdir(parents=True)
        java.write_text("", encoding="utf-8")
        java.chmod(0o755)
        (self.root / "bin" / "license_decode").write_text("", encoding="utf-8")
        (self.root / "bin" / "license_encode").write_text("", encoding="utf-8")
        (self.root / server.LICENSE_NAME).write_text("before\n", encoding="utf-8")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.LicenseRequestHandler)
        self.httpd.license_root = self.root
        self.httpd.license_file = self.root / server.LICENSE_NAME
        self.httpd.operation_lock = threading.Lock()
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        self.temp_dir.cleanup()

    def request(self, path, method="GET", body=None, origin=True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = self.base_url
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            response = urlopen(request)
        except Exception as error:
            if hasattr(error, "read"):
                return error.code, json.loads(error.read().decode("utf-8"))
            raise
        return response.status, json.loads(response.read().decode("utf-8"))

    def test_reads_and_saves_the_license_text(self):
        status, payload = self.request("/api/license")
        self.assertEqual(status, 200)
        self.assertEqual(payload["content"], "before\n")

        status, payload = self.request(
            "/api/license", "PUT", {"content": "updated\n"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(self.httpd.license_file.read_text(encoding="utf-8"), "updated\n")

    def test_rejects_cross_origin_writes(self):
        status, payload = self.request(
            "/api/license", "PUT", {"content": "not saved"}, origin=False
        )
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"], "Requests must come from this local app.")
        self.assertEqual(self.httpd.license_file.read_text(encoding="utf-8"), "before\n")

    def test_action_uses_the_bundled_script_java_and_license_paths(self):
        java_binary = self.root / "java" / "jre-test" / "bin" / "java"
        with mock.patch(
            "server.resolve_java",
            return_value=(java_binary.parent.parent, java_binary),
        ):
            with mock.patch("server.shutil.which", return_value="/bin/sh"):
                with mock.patch("server.subprocess.run") as run:
                    run.return_value = mock.Mock(
                        returncode=0, stdout="Done", stderr=""
                    )
                    for action in ("decode", "encode"):
                        with self.subTest(action=action):
                            status, payload = self.request(
                                "/api/action", "POST", {"action": action}
                            )
                            self.assertEqual(status, 200)
                            self.assertEqual(payload["output"], "Done")
                            command = run.call_args.args[0]
                            environment = run.call_args.kwargs["env"]
                            self.assertEqual(
                                command[1], str(self.root / "bin" / f"license_{action}")
                            )
                            self.assertEqual(command[2], str(self.httpd.license_file))
                            self.assertEqual(command[3], str(self.root / server.BUNDLE_NAME))
                            self.assertEqual(environment["JAVA"], str(java_binary))
                            self.assertEqual(
                                environment["LICENSE_CONFIG_DIR"], str(self.root / "config")
                            )

    def test_rejects_unknown_action(self):
        status, payload = self.request("/api/action", "POST", {"action": "other"})
        self.assertEqual(status, 400)
        self.assertIn("decode or encode", payload["error"])


if __name__ == "__main__":
    unittest.main()
