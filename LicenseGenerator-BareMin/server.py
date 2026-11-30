#!/usr/bin/env python2.7
"""Loopback-only web interface for the bundled license converter."""

import io
import json
import os
import subprocess
import sys
import tempfile
try:
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
except ImportError:
    from http.server import BaseHTTPRequestHandler, HTTPServer

try:
    text_type = unicode
    binary_type = str
except NameError:
    text_type = str
    binary_type = bytes


ROOT = os.path.dirname(os.path.abspath(__file__))
LICENSE_PATH = os.path.join(ROOT, "ms_license.mlc.txt")
BUNDLE_PATH = os.path.join(ROOT, "ms_license.bundle")
PAGE_PATH = os.path.join(ROOT, "static", "index.html")
MAX_BODY_SIZE = 1024 * 1024


def json_bytes(value):
    return json.dumps(value, ensure_ascii=True).encode("utf-8")


def text_from_bytes(value):
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return value.decode("latin-1")


class LicenseHandler(BaseHTTPRequestHandler):
    def respond(self, status, payload, content_type):
        if isinstance(payload, binary_type):
            body = payload
        elif isinstance(payload, text_type):
            body = payload.encode("utf-8")
        else:
            body = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def respond_error(self, status, message):
        self.respond(status, {"error": message}, "application/json; charset=utf-8")

    def valid_host(self):
        host = self.headers.get("Host", "")
        return host in (
            "127.0.0.1:%d" % self.server.server_port,
            "localhost:%d" % self.server.server_port,
        )

    def valid_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return origin in (
            "http://127.0.0.1:%d" % self.server.server_port,
            "http://localhost:%d" % self.server.server_port,
        )

    def do_GET(self):
        if not self.valid_host():
            return self.respond_error(403, "Use the local web address shown at startup.")
        if self.path == "/":
            try:
                with io.open(PAGE_PATH, "rb") as page:
                    self.respond(200, page.read(), "text/html; charset=utf-8")
            except IOError as error:
                self.respond_error(500, "Unable to load the web interface: %s" % error)
        elif self.path == "/api/license":
            try:
                with io.open(LICENSE_PATH, "r", encoding="utf-8") as license_file:
                    content = license_file.read()
                self.respond(200, {"content": content}, "application/json; charset=utf-8")
            except (IOError, UnicodeError) as error:
                self.respond_error(500, "Unable to read the license file: %s" % error)
        else:
            self.respond_error(404, "Not found.")

    def read_json_body(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ValueError("A valid Content-Length header is required.")
        if length < 0 or length > MAX_BODY_SIZE:
            raise ValueError("Request body exceeds the 1 MiB limit.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("Incomplete request body.")
        try:
            return json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Request body must be valid JSON.")

    def save_license(self, content):
        if not isinstance(content, (binary_type, text_type)):
            raise ValueError("License content must be text.")
        if isinstance(content, text_type):
            encoded = content.encode("utf-8")
        else:
            try:
                content.decode("utf-8")
                encoded = content
            except UnicodeDecodeError:
                raise ValueError("License content must be valid UTF-8.")
        if len(encoded) > MAX_BODY_SIZE:
            raise ValueError("License content exceeds the 1 MiB limit.")

        descriptor, temporary_path = tempfile.mkstemp(
            prefix=".ms_license.", dir=ROOT
        )
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(encoded)
            replace = getattr(os, "replace", os.rename)
            replace(temporary_path, LICENSE_PATH)
        except Exception:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass
            raise

    def read_log_tail(self):
        path = os.path.join(ROOT, "logs", "license_configure.log")
        try:
            with io.open(path, "rb") as log_file:
                log_file.seek(0, os.SEEK_END)
                size = log_file.tell()
                log_file.seek(max(0, size - 16384), os.SEEK_SET)
                return text_from_bytes(log_file.read())
        except IOError:
            return ""

    def do_POST(self):
        if not self.valid_host() or not self.valid_origin():
            return self.respond_error(403, "Request must come from this local application.")
        try:
            data = self.read_json_body()
        except ValueError as error:
            return self.respond_error(400, str(error))
        if not isinstance(data, dict):
            return self.respond_error(400, "A JSON object is required.")

        if self.path == "/api/license":
            try:
                self.save_license(data.get("content"))
            except (IOError, OSError, ValueError) as error:
                return self.respond_error(400, "Unable to save license file: %s" % error)
            return self.respond(200, {"saved": True}, "application/json; charset=utf-8")

        if self.path != "/api/action":
            return self.respond_error(404, "Not found.")

        action = data.get("action")
        if action not in ("DECODE", "ENCODE"):
            return self.respond_error(400, "Action must be DECODE or ENCODE.")

        script = os.path.join(ROOT, "bin", "license_" + action.lower())
        command = [
            "/bin/sh",
            script,
            LICENSE_PATH,
            BUNDLE_PATH,
        ]
        environment = os.environ.copy()
        environment["SHARED_HOME"] = ROOT
        environment["INSTALL"] = ROOT
        environment["LICENSE_CONFIG_DIR"] = os.path.join(ROOT, "config")
        try:
            process = subprocess.Popen(
                command,
                cwd=ROOT,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            output = process.communicate()[0]
        except OSError as error:
            return self.respond_error(500, "Unable to start %s: %s" % (action, error))

        log_output = self.read_log_tail()
        details = text_from_bytes(output)
        if log_output:
            details = (details + "\n" + log_output).strip()
        result = {
            "action": action,
            "returncode": process.returncode,
            "output": details,
        }
        if process.returncode != 0:
            return self.respond(500, result, "application/json; charset=utf-8")
        if action == "DECODE":
            try:
                with io.open(LICENSE_PATH, "r", encoding="utf-8") as license_file:
                    result["content"] = license_file.read()
            except (IOError, UnicodeError) as error:
                return self.respond_error(500, "DECODE completed, but the license file could not be read: %s" % error)
        return self.respond(200, result, "application/json; charset=utf-8")

    def log_message(self, format_string, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), format_string % args))


def main():
    port = 8765
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            sys.stderr.write("Usage: python2.7 server.py [port]\n")
            return 2
    if port < 1 or port > 65535:
        sys.stderr.write("Port must be between 1 and 65535.\n")
        return 2
    try:
        server = HTTPServer(("127.0.0.1", port), LicenseHandler)
    except (IOError, OSError) as error:
        sys.stderr.write("Unable to start local server: %s\n" % error)
        return 1
    sys.stdout.write("License Generator is running at http://127.0.0.1:%d/\n" % port)
    sys.stdout.write("Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.stdout.write("\nStopping License Generator.\n")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
