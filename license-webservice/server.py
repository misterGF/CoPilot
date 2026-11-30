#!/usr/bin/env python3
"""Local browser interface for the bundled license generator scripts."""

import argparse
import json
import os
import shutil
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


APP_DIR = Path(__file__).resolve().parent
LICENSE_NAME = "ms_license.mlc.txt"
BUNDLE_NAME = "ms_license.bundle"
MAX_BODY_SIZE = 1024 * 1024
ACTION_TIMEOUT_SECONDS = 120


class LicenseError(Exception):
    """An expected problem accessing the license tools or file."""


def _has_license_tools(directory):
    return all(
        (directory / path).is_file()
        for path in (
            Path("bin") / "license_decode",
            Path("bin") / "license_encode",
            Path(LICENSE_NAME),
        )
    )


def resolve_license_root(explicit_root=None):
    if explicit_root:
        root = Path(explicit_root).expanduser().resolve()
        if not _has_license_tools(root):
            raise LicenseError(
                f"{root} must contain bin/license_decode, bin/license_encode, "
                f"and {LICENSE_NAME}."
            )
        return root

    configured_root = os.environ.get("LICENSE_HOME")
    candidates = [Path(configured_root).expanduser()] if configured_root else []
    candidates.extend((APP_DIR, APP_DIR.parent))
    for candidate in candidates:
        root = candidate.resolve()
        if _has_license_tools(root):
            return root

    raise LicenseError(
        f"Could not locate the license tools. Put this app in the license "
        f"folder or set LICENSE_HOME / pass --license-home. The folder must "
        f"contain bin/license_decode, bin/license_encode, and {LICENSE_NAME}."
    )


def resolve_java(root):
    java_directory = root / "java"
    candidates = [java_directory / "bin" / "java"]
    if java_directory.is_dir():
        candidates.extend(
            sorted(java_directory.glob("*/bin/java"))
        )

    for java_binary in candidates:
        if java_binary.is_file() and os.access(java_binary, os.X_OK):
            return java_binary.parent.parent, java_binary
    raise LicenseError(
        f"No executable Linux Java runtime was found under {java_directory}."
    )


def run_license_action(root, action):
    if action not in ("decode", "encode"):
        raise LicenseError("Action must be decode or encode.")

    script = root / "bin" / f"license_{action}"
    license_file = root / LICENSE_NAME
    bundle_file = root / BUNDLE_NAME
    if not script.is_file():
        raise LicenseError(f"License script not found: {script}")
    if not license_file.is_file():
        raise LicenseError(f"License file not found: {license_file}")

    java_home, java_binary = resolve_java(root)
    shell = shutil.which("sh")
    if not shell:
        raise LicenseError("A POSIX-compatible sh shell is required.")

    environment = os.environ.copy()
    environment.update(
        {
            "JAVA_HOME": str(java_home),
            "JAVA": str(java_binary),
            "SHARED_HOME": str(root),
            "INSTALL": str(root),
            "LICENSE_CONFIG_DIR": str(root / "config"),
            "LICENSE_FILE_NAME": str(license_file),
            "LICENSE_BUNDLE_NAME": str(bundle_file),
        }
    )
    try:
        result = subprocess.run(
            [shell, str(script), str(license_file), str(bundle_file)],
            cwd=str(root),
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=ACTION_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise LicenseError(
            f"{action.upper()} timed out after {ACTION_TIMEOUT_SECONDS} seconds."
        ) from error
    except OSError as error:
        raise LicenseError(f"Could not start {action.upper()}: {error}") from error

    output = "\n".join(part for part in (result.stdout, result.stderr) if part).strip()
    if result.returncode:
        raise LicenseError(
            f"{action.upper()} failed with exit code {result.returncode}."
            + (f"\n{output}" if output else "")
        )
    return output or f"{action.upper()} completed successfully."


class LicenseRequestHandler(BaseHTTPRequestHandler):
    server_version = "LicenseWebservice/1.0"

    def _send_json(self, status, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _request_has_local_origin(self):
        host = self.headers.get("Host", "").lower()
        if not self._request_has_local_host():
            return False
        origin = self.headers.get("Origin")
        if not origin:
            return False
        parsed_origin = urlsplit(origin)
        return (
            parsed_origin.scheme == "http"
            and parsed_origin.netloc.lower() == host
            and parsed_origin.path in ("", "/")
            and not parsed_origin.query
            and not parsed_origin.fragment
        )

    def _request_has_local_host(self):
        host = self.headers.get("Host", "").lower()
        return host in (
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        )

    def _read_json(self, max_size=MAX_BODY_SIZE):
        try:
            content_length = int(self.headers.get("Content-Length", ""))
        except ValueError as error:
            raise LicenseError("A valid Content-Length header is required.") from error
        if content_length < 0 or content_length > max_size:
            raise LicenseError(f"Request body must not exceed {max_size} bytes.")
        try:
            return json.loads(self.rfile.read(content_length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LicenseError("Request body must be valid UTF-8 JSON.") from error

    def do_GET(self):
        if not self._request_has_local_host():
            self._send_json(403, {"error": "Requests must use the local app address."})
            return
        if self.path == "/":
            content = (APP_DIR / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)
            return

        if self.path == "/styles.css":
            self._send_asset("styles.css", "text/css; charset=utf-8")
            return
        if self.path == "/app.js":
            self._send_asset("app.js", "text/javascript; charset=utf-8")
            return
        if self.path == "/api/license":
            try:
                with self.server.operation_lock:
                    content = self.server.license_file.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                self._send_json(500, {"error": f"Could not read the license file: {error}"})
                return
            self._send_json(200, {"file": LICENSE_NAME, "content": content})
            return

        self._send_json(404, {"error": "Not found."})

    def _send_asset(self, filename, content_type):
        content = (APP_DIR / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def do_PUT(self):
        if self.path != "/api/license":
            self._send_json(404, {"error": "Not found."})
            return
        if not self._request_has_local_origin():
            self._send_json(403, {"error": "Requests must come from this local app."})
            return

        try:
            payload = self._read_json()
            content = payload.get("content") if isinstance(payload, dict) else None
            if not isinstance(content, str):
                raise LicenseError("The content field must be text.")
            if len(content.encode("utf-8")) > MAX_BODY_SIZE:
                raise LicenseError(f"License text must not exceed {MAX_BODY_SIZE} bytes.")
            with self.server.operation_lock:
                self.server.license_file.write_text(content, encoding="utf-8")
        except (LicenseError, OSError, UnicodeError) as error:
            status = 400 if isinstance(error, (LicenseError, UnicodeError)) else 500
            self._send_json(status, {"error": str(error)})
            return
        self._send_json(200, {"saved": True, "file": LICENSE_NAME})

    def do_POST(self):
        if self.path != "/api/action":
            self._send_json(404, {"error": "Not found."})
            return
        if not self._request_has_local_origin():
            self._send_json(403, {"error": "Requests must come from this local app."})
            return

        try:
            payload = self._read_json(1024)
            action = payload.get("action") if isinstance(payload, dict) else None
            if action not in ("decode", "encode"):
                self._send_json(400, {"error": "Action must be decode or encode."})
                return
            with self.server.operation_lock:
                output = run_license_action(self.server.license_root, action)
        except LicenseError as error:
            self._send_json(500, {"error": str(error)})
            return
        except (OSError, UnicodeError) as error:
            self._send_json(500, {"error": f"License operation failed: {error}"})
            return
        self._send_json(200, {"action": action.upper(), "output": output})

    def log_message(self, format_string, *args):
        print(f"[web] {self.address_string()} {format_string % args}")


def main():
    parser = argparse.ArgumentParser(description="Run the local license editor web app.")
    parser.add_argument(
        "--license-home",
        help="directory containing bin/, java/, and ms_license.mlc.txt "
             "(defaults to LICENSE_HOME or the app's parent directory)",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")

    try:
        license_root = resolve_license_root(args.license_home)
    except LicenseError as error:
        parser.error(str(error))

    server = ThreadingHTTPServer(("127.0.0.1", args.port), LicenseRequestHandler)
    server.license_root = license_root
    server.license_file = license_root / LICENSE_NAME
    server.operation_lock = threading.Lock()
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"License editor: {url}")
    print(f"License tools:  {license_root}")
    if not args.no_browser:
        try:
            if not webbrowser.open(url):
                print(f"Open this address in your browser: {url}")
        except (webbrowser.Error, OSError) as error:
            print(f"Could not open a browser ({error}). Open this address: {url}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping license editor.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
