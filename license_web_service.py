#!/usr/bin/env python
"""Small Python 2.7-compatible web interface for the supplied license tools."""

import base64
import hashlib
import hmac
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

try:
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
    from urlparse import parse_qs
    from StringIO import StringIO
except ImportError:
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs
    from io import BytesIO as StringIO

try:
    from html import escape as html_escape
except ImportError:
    import cgi
    html_escape = cgi.escape


ROOT = os.path.dirname(os.path.realpath(__file__))
LICENSE_FILE = os.path.join(ROOT, "ms_license.mlc.txt")
JAVA_DIRECTORY = os.path.join(ROOT, "java")
BUNDLED_SCRIPT_HOME = "/nfs/home/tstest06/Mike/License/LicenseGenerator-BareMin"
HEADER_IMAGE_PATH = os.environ.get(
    "LICENSE_WEB_HEADER_IMAGE", os.path.join(ROOT, "license_tool_header.png"))
HEADER_IMAGE_TYPES = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
MAX_FILE_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 32 * 1024
COMMAND_TIMEOUT_SECONDS = 300
CSRF_SECRET = os.urandom(32)
COMMAND_LOCK = threading.Lock()


def _constant_time_equal(left, right):
    if len(left) != len(right):
        return False
    difference = 0
    for index in range(len(left)):
        difference |= ord(left[index]) ^ ord(right[index])
    return difference == 0


def _read_license():
    if not os.path.isfile(LICENSE_FILE):
        raise IOError("License file not found: ms_license.mlc.txt")
    with open(LICENSE_FILE, "rb") as license_file:
        contents = license_file.read(MAX_FILE_BYTES + 1)
    if len(contents) > MAX_FILE_BYTES:
        raise ValueError("The license file exceeds the 1 MiB limit.")
    try:
        return contents.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("The license file is not valid UTF-8 text.")


def _download_archive():
    archive_buffer = StringIO()
    with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for filename in ("ms_license.mlc", "ms_license.bundle"):
            file_path = os.path.join(ROOT, filename)
            if not os.path.isfile(file_path):
                raise IOError("License file not found: %s" % filename)
            with open(file_path, "rb") as source_file:
                archive.writestr(filename, source_file.read())
    return archive_buffer.getvalue()


def _save_license(contents):
    encoded = contents.encode("utf-8")
    if len(encoded) > MAX_FILE_BYTES:
        raise ValueError("The license file exceeds the 1 MiB limit.")

    mode = 0o600
    if os.path.exists(LICENSE_FILE):
        mode = os.stat(LICENSE_FILE).st_mode & 0o777

    descriptor, temporary_path = tempfile.mkstemp(
        prefix=".ms_license.", dir=ROOT)
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(encoded)
        os.chmod(temporary_path, mode)
        if hasattr(os, "replace"):
            os.replace(temporary_path, LICENSE_FILE)
        else:
            os.rename(temporary_path, LICENSE_FILE)
    except Exception:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)
        raise


def _find_tool_script(action):
    script_base = {
        "decode": "license_decode",
        "encode": "license_encode",
    }[action]
    for filename in (script_base + ".sh", script_base):
        script_path = os.path.join(ROOT, "bin", filename)
        if os.path.isfile(script_path):
            return script_path
    raise IOError("Required script not found: bin/%s or bin/%s.sh" %
                  (script_base, script_base))


def _find_java_home():
    candidates = [
        os.path.join(JAVA_DIRECTORY, "jre1.8.0_511"),
        JAVA_DIRECTORY,
    ]
    for candidate in candidates:
        if os.path.isfile(os.path.join(candidate, "bin", "java")):
            return candidate
    raise IOError("Bundled Java executable not found under java/.")


def _run_license_tool(action):
    script_path = _find_tool_script(action)
    if (os.path.basename(script_path) in ("license_decode", "license_encode")
            and os.path.normpath(ROOT) != BUNDLED_SCRIPT_HOME):
        raise IOError(
            "The supplied scripts are hard-coded for %s; install this service "
            "and bundle at that path to run them unchanged." %
            BUNDLED_SCRIPT_HOME)
    java_home = _find_java_home()

    environment = os.environ.copy()
    environment["JAVA_HOME"] = java_home
    environment["PATH"] = os.path.join(java_home, "bin") + os.pathsep + \
        environment.get("PATH", "")

    if not COMMAND_LOCK.acquire(False):
        raise RuntimeError("Another license operation is already running.")

    try:
        output_file = tempfile.TemporaryFile()
        try:
            process = subprocess.Popen(
                ["/bin/bash", script_path],
                cwd=ROOT,
                env=environment,
                stdout=output_file,
                stderr=subprocess.STDOUT,
                shell=False,
                preexec_fn=os.setsid)
            deadline = time.time() + COMMAND_TIMEOUT_SECONDS
            while process.poll() is None:
                if time.time() >= deadline:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    output_file.seek(0, os.SEEK_END)
                    size = output_file.tell()
                    output_file.seek(max(0, size - MAX_OUTPUT_BYTES))
                    return (None, output_file.read(), True)
                time.sleep(0.2)

            output_file.seek(0, os.SEEK_END)
            size = output_file.tell()
            output_file.seek(max(0, size - MAX_OUTPUT_BYTES))
            return (process.returncode, output_file.read(), False)
        finally:
            output_file.close()
    finally:
        COMMAND_LOCK.release()


class LicenseRequestHandler(BaseHTTPRequestHandler):
    server_version = "LicenseToolUI/1.0"

    def _send_text(self, status, message):
        body = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        authorization = self.headers.get("Authorization", "")
        if not authorization.startswith("Basic "):
            return False
        try:
            credentials = base64.b64decode(authorization[6:])
            if sys.version_info[0] >= 3:
                credentials = credentials.decode("utf-8")
            username, password = credentials.split(":", 1)
        except (TypeError, ValueError):
            return False
        configured_username = os.environ.get(
            "LICENSE_WEB_USERNAME", "admin")
        configured_password = os.environ.get("LICENSE_WEB_PASSWORD", "")
        return (_constant_time_equal(username, configured_username) and
                _constant_time_equal(password, configured_password))

    def _require_authentication(self):
        if self._authorized():
            return True
        self.send_response(401)
        self.send_header(
            "WWW-Authenticate", 'Basic realm="License tool", charset="UTF-8"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _csrf_token(self):
        client_address = self.client_address[0]
        return hmac.new(CSRF_SECRET, client_address.encode("utf-8"),
                        hashlib.sha256).hexdigest()

    def _render(self, contents=u"", message=u"", output=u""):
        token = html_escape(self._csrf_token(), quote=True)
        escaped_contents = html_escape(contents, quote=False)
        escaped_message = html_escape(message, quote=False)
        escaped_output = html_escape(output, quote=False)
        header_image = u""
        image_extension = os.path.splitext(HEADER_IMAGE_PATH)[1].lower()
        if (image_extension in HEADER_IMAGE_TYPES and
                os.path.isfile(HEADER_IMAGE_PATH)):
            header_image = (
                u'<img class="header-image" src="/header-image" '
                u'alt="DPM Subscriber License Tool">')
        page = u"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DPM Subscriber License Tool</title>
<style>
body { font: 16px sans-serif; max-width: 900px; margin: 2em auto; padding: 0 1em; }
header { margin: 0 0 1em; }
.header-image { display: block; max-width: 100%%; max-height: 240px; height: auto; }
textarea { box-sizing: border-box; width: 100%%; height: 28em; font: 14px monospace; }
button { margin: .6em .5em .6em 0; padding: .6em 1.1em; }
.message { white-space: pre-wrap; background: #f2f2f2; padding: .8em; }
.output { white-space: pre-wrap; overflow-wrap: anywhere; background: #f7f7f7; padding: .8em; }
</style>
</head>
<body>
<header>%s<h1>DPM Subscriber License Tool</h1></header>
<p>Use the LOAD option to open an existing decoded license file. Use the DECODE option to decrypt an existing license.  Use the ENCODE option to encrypt an updated license.  Use the DOWNLOAD option to retrieve the license files.</p>
<form method="post" action="/">
<input type="hidden" name="csrf" value="%s">
<textarea name="contents" aria-label="License file contents">%s</textarea>
<div>
<button type="submit" name="action" value="load">LOAD</button>
<button type="submit" name="action" value="save">SAVE</button>
<button type="submit" name="action" value="decode">DECODE</button>
<button type="submit" name="action" value="encode">ENCODE</button>
<button type="submit" name="action" value="download">DOWNLOAD</button>
</div>
</form>
%s
%s
</body>
</html>""" % (header_image, token, escaped_contents,
              u'<p class="message">%s</p>' % escaped_message
              if escaped_message else u"",
              u'<pre class="output">%s</pre>' % escaped_output
              if escaped_output else u"")
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._require_authentication():
            return
        if self.path == "/header-image":
            image_extension = os.path.splitext(HEADER_IMAGE_PATH)[1].lower()
            if image_extension not in HEADER_IMAGE_TYPES or not os.path.isfile(
                    HEADER_IMAGE_PATH):
                self._send_text(404, "Header image not found")
                return
            with open(HEADER_IMAGE_PATH, "rb") as image_file:
                image = image_file.read()
            self.send_response(200)
            self.send_header("Content-Type",
                             HEADER_IMAGE_TYPES[image_extension])
            self.send_header("Content-Length", str(len(image)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(image)
            return
        if self.path != "/":
            self._send_text(404, "Not found")
            return
        self._render(message=u"Choose LOAD to open the license file.")

    def do_POST(self):
        if not self._require_authentication():
            return
        if self.path != "/":
            self._send_text(404, "Not found")
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_text(400, "Invalid request length")
            return
        if length < 0 or length > MAX_FILE_BYTES * 3 + 4096:
            self._send_text(413, "Request is too large")
            return

        content_type = self.headers.get("Content-Type", "")
        if not content_type.startswith("application/x-www-form-urlencoded"):
            self._send_text(415, "Expected a form submission")
            return
        raw_body = self.rfile.read(length)
        try:
            if sys.version_info[0] < 3:
                fields = parse_qs(raw_body, keep_blank_values=True)
            else:
                fields = parse_qs(raw_body.decode("ascii"),
                                  keep_blank_values=True)
            form = {}
            for name, values in fields.items():
                value = values[0]
                if sys.version_info[0] < 3:
                    value = value.decode("utf-8")
                form[name] = value
        except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
            self._send_text(400, "Form data must be valid UTF-8")
            return

        if not _constant_time_equal(form.get("csrf", ""), self._csrf_token()):
            self._send_text(403, "Invalid request token; reload the page.")
            return

        action = form.get("action", "")
        contents = form.get("contents", u"")
        if action == "download":
            try:
                archive = _download_archive()
            except (IOError, OSError) as error:
                self._render(contents, unicode(error)
                             if sys.version_info[0] < 3 else str(error))
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header(
                "Content-Disposition",
                'attachment; filename="dpm-subscriber-license-files.zip"')
            self.send_header("Content-Length", str(len(archive)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(archive)
        elif action == "load":
            try:
                self._render(_read_license(),
                             u"Loaded ms_license.mlc.txt.")
            except (IOError, OSError, ValueError) as error:
                self._render(message=unicode(error) if sys.version_info[0] < 3
                             else str(error))
        elif action in ("save", "decode", "encode"):
            try:
                _save_license(contents)
            except (IOError, OSError, UnicodeEncodeError, ValueError) as error:
                self._render(contents, unicode(error)
                             if sys.version_info[0] < 3 else str(error))
                return

            if action == "save":
                self._render(contents, u"Saved ms_license.mlc.txt.")
                return

            try:
                return_code, output, timed_out = _run_license_tool(action)
                output = output.decode("utf-8", "replace")
                if timed_out:
                    message = u"%s timed out after %s seconds." % (
                        action.upper(), COMMAND_TIMEOUT_SECONDS)
                else:
                    message = u"%s finished with exit code %s." % (
                        action.upper(), return_code)
                self._render(_read_license(), message, output)
            except (IOError, OSError, RuntimeError, ValueError) as error:
                self._render(contents, unicode(error)
                             if sys.version_info[0] < 3 else str(error))
        else:
            self._render(contents, u"Unknown action.")


class LicenseHTTPServer(HTTPServer):
    allow_reuse_address = True


def main():
    password = os.environ.get("LICENSE_WEB_PASSWORD", "")
    if not password:
        sys.stderr.write(
            "Set LICENSE_WEB_PASSWORD to a non-empty password before starting.\n")
        return 2
    try:
        port = int(os.environ.get("LICENSE_WEB_PORT", "8765"))
    except ValueError:
        sys.stderr.write("LICENSE_WEB_PORT must be an integer.\n")
        return 2
    if port < 1 or port > 65535:
        sys.stderr.write("LICENSE_WEB_PORT must be between 1 and 65535.\n")
        return 2

    host = os.environ.get("LICENSE_WEB_HOST", "10.136.98.37")
    try:
        server = LicenseHTTPServer((host, port), LicenseRequestHandler)
    except (IOError, OSError) as error:
        sys.stderr.write("Cannot listen on %s:%s: %s\n" %
                         (host, port, error))
        return 1

    sys.stdout.write("License tool UI listening on http://%s:%s/\n" %
                     (host, port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
