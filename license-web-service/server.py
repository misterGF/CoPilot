#!/usr/bin/env python3
"""Small local web UI for the supplied LicenseGenerator-BareMin scripts."""

from __future__ import annotations

import json
import os
import shlex
import stat
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


WEB_ROOT = Path(__file__).resolve().parent
LICENSE_NAME = "ms_license.mlc.txt"
BUNDLE_NAME = "ms_license.bundle"
MAX_REQUEST_SIZE = 1_048_576


class ServiceError(Exception):
    def __init__(self, message: str, status: int = 500) -> None:
        super().__init__(message)
        self.status = status


class LicenseService:
    def __init__(self, tool_root: Path, shell: str = "/bin/sh") -> None:
        self.tool_root = tool_root.expanduser().resolve()
        self.shell = shell
        self.lock = threading.Lock()
        self.license_path = self.tool_root / LICENSE_NAME
        self._validate_installation()

    def _validate_installation(self) -> None:
        if not self.tool_root.is_dir():
            raise ServiceError(f"License tool directory does not exist: {self.tool_root}")
        for relative in (
            "bin/license_decode",
            "bin/license_encode",
            "bin/license_generator",
            "java/jre1.8.0_511/bin/java",
        ):
            if not (self.tool_root / relative).is_file():
                raise ServiceError(f"Required tool file is missing: {relative}")
        if not Path(self.shell).is_file():
            raise ServiceError(f"Shell executable was not found: {self.shell}")
        self._check_license_path()

    def _check_license_path(self) -> None:
        if self.license_path.is_symlink():
            raise ServiceError(f"{LICENSE_NAME} must not be a symbolic link.")
        if self.license_path.exists() and not self.license_path.is_file():
            raise ServiceError(f"{LICENSE_NAME} is not a regular file.")

    def load_license(self) -> str:
        with self.lock:
            self._check_license_path()
            try:
                with self.license_path.open("r", encoding="utf-8", newline="") as license_file:
                    return license_file.read()
            except FileNotFoundError as error:
                raise ServiceError(f"{LICENSE_NAME} was not found in {self.tool_root}.", 404) from error
            except UnicodeDecodeError as error:
                raise ServiceError(f"{LICENSE_NAME} is not valid UTF-8 text.") from error

    def save_license(self, content: str) -> None:
        with self.lock:
            self._write_license(content)

    def _write_license(self, content: str) -> None:
        self._check_license_path()
        old_mode = stat.S_IMODE(self.license_path.stat().st_mode) if self.license_path.exists() else 0o600
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=self.tool_root,
                prefix=".ms_license.",
                delete=False,
            ) as temporary:
                temporary_path = temporary.name
                temporary.write(content)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.chmod(temporary_path, old_mode)
            os.replace(temporary_path, self.license_path)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.unlink(temporary_path)

    @staticmethod
    def _replace_once(text: str, old: str, new: str, description: str) -> str:
        if text.count(old) != 1:
            raise ServiceError(f"Could not adapt supplied script: expected one {description}.")
        return text.replace(old, new, 1)

    def _make_launch_copy(self, action: str, directory: str) -> Path:
        source = self.tool_root / "bin" / f"license_{action}"
        try:
            text = source.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise ServiceError(f"Could not read supplied script {source}: {error}") from error

        hardcoded_root = "/nfs/home/tstest06/Mike/License/LicenseGenerator-BareMin"
        text = self._replace_once(
            text,
            f"TOOL_HOME={hardcoded_root}",
            f"TOOL_HOME={shlex.quote(str(self.tool_root))}",
            "installation path",
        )
        if action == "decode":
            text = self._replace_once(
                text,
                "LICENSE_FILE_NAME=ms_license.mlc",
                f"LICENSE_FILE_NAME={LICENSE_NAME}",
                "decode license filename",
            )
        text = self._replace_once(
            text,
            "if [ -x $TOOL_HOME/bin/license_generator ]",
            'if [ -f "$TOOL_HOME/bin/license_generator" ]',
            "generator check",
        )
        text = self._replace_once(
            text,
            "$TOOL_HOME/bin/license_generator || exit $?",
            'sh "$TOOL_HOME/bin/license_generator" || exit $?',
            "generator invocation",
        )

        launch_path = Path(directory) / f"license_{action}"
        launch_path.write_text(text, encoding="utf-8", newline="")
        return launch_path

    def run_action(self, action: str, content: str, timeout: int) -> dict[str, Any]:
        if action not in ("decode", "encode"):
            raise ServiceError("Action must be 'decode' or 'encode'.", 400)
        with self.lock:
            self._write_license(content)
            try:
                with tempfile.TemporaryDirectory(prefix="license-web-") as directory:
                    launch_path = self._make_launch_copy(action, directory)
                    args = [str(launch_path)]
                    if action == "encode":
                        args.extend([str(self.tool_root), LICENSE_NAME, BUNDLE_NAME])
                    result = subprocess.run(
                        [self.shell, *args],
                        cwd=self.tool_root,
                        env=os.environ.copy(),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=timeout,
                        check=False,
                    )
            except subprocess.TimeoutExpired as error:
                stdout = error.stdout or ""
                stderr = error.stderr or ""
                if isinstance(stdout, bytes):
                    stdout = stdout.decode("utf-8", errors="replace")
                if isinstance(stderr, bytes):
                    stderr = stderr.decode("utf-8", errors="replace")
                raise ServiceError(
                    f"{action.title()} timed out after {timeout} seconds.\n{stdout}{stderr}",
                    504,
                ) from error
            except OSError as error:
                raise ServiceError(f"Could not run the {action} script: {error}") from error

            return {
                "action": action,
                "returncode": result.returncode,
                "output": result.stdout + result.stderr,
            }


def _read_json(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError as error:
        raise ServiceError("Invalid Content-Length.", 400) from error
    if length <= 0 or length > MAX_REQUEST_SIZE:
        raise ServiceError("Request body must be between 1 byte and 1 MiB.", 413)
    if handler.headers.get_content_type() != "application/json":
        raise ServiceError("Content-Type must be application/json.", 415)
    try:
        body = json.loads(handler.rfile.read(length))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ServiceError("Request body must contain valid JSON.", 400) from error
    if not isinstance(body, dict):
        raise ServiceError("Request body must be a JSON object.", 400)
    return body


def make_handler(service: LicenseService, timeout: int) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "LicenseWeb/1.0"

        def _send_json(self, status: int, value: dict[str, Any]) -> None:
            payload = json.dumps(value).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def _handle_error(self, error: ServiceError) -> None:
            self._send_json(error.status, {"error": str(error)})

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/":
                try:
                    html = (WEB_ROOT / "index.html").read_bytes()
                except OSError as error:
                    self._handle_error(ServiceError(f"Could not load the web interface: {error}"))
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html)
                return
            if path == "/api/license":
                try:
                    self._send_json(200, {"content": service.load_license()})
                except ServiceError as error:
                    self._handle_error(error)
                return
            self._send_json(404, {"error": "Not found."})

        def do_PUT(self) -> None:
            if urlparse(self.path).path != "/api/license":
                self._send_json(404, {"error": "Not found."})
                return
            try:
                body = _read_json(self)
                content = body.get("content")
                if not isinstance(content, str):
                    raise ServiceError("The 'content' field must be text.", 400)
                service.save_license(content)
                self._send_json(200, {"saved": True})
            except ServiceError as error:
                self._handle_error(error)

        def do_POST(self) -> None:
            if urlparse(self.path).path != "/api/action":
                self._send_json(404, {"error": "Not found."})
                return
            try:
                body = _read_json(self)
                action = body.get("action")
                content = body.get("content")
                if not isinstance(action, str) or not isinstance(content, str):
                    raise ServiceError("Both 'action' and 'content' fields are required.", 400)
                self._send_json(200, service.run_action(action, content, timeout))
            except ServiceError as error:
                self._handle_error(error)

    return Handler


def main() -> None:
    default_root = WEB_ROOT.parent / "LicenseGenerator-BareMin"
    tool_root = Path(os.environ.get("LICENSE_TOOL_HOME", str(default_root)))
    host = os.environ.get("LICENSE_HOST", "10.136.98.37")
    port = int(os.environ.get("LICENSE_PORT", "8765"))
    timeout = int(os.environ.get("LICENSE_ACTION_TIMEOUT", "300"))
    shell = os.environ.get("LICENSE_SHELL", "/bin/sh")
    service = LicenseService(tool_root, shell)
    server = ThreadingHTTPServer((host, port), make_handler(service, timeout))
    server.daemon_threads = True
    print(f"License web UI listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
