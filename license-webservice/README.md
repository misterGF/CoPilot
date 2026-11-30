# License Studio

A dependency-free Linux web application for editing and processing the supplied
license-generator files. It serves a browser interface on loopback only and
uses the `bin/license_decode` and `bin/license_encode` wrappers with the Java
runtime found under the license folder's `java/` directory.

## Run

Place this `license-webservice` directory inside the license-tools folder, next
to `bin/`, `java/`, and `ms_license.mlc.txt`, then run:

```sh
chmod +x license-webservice/run.sh
./license-webservice/run.sh
```

The app opens `http://127.0.0.1:8765/` in the browser. The supplied license
folder can also be selected explicitly without moving this app:

```sh
python3 license-webservice/server.py --license-home /path/to/LicenseGenerator-BareMin
```

Alternatively, set `LICENSE_HOME` to that directory. Use `--port PORT` to
choose another local port or `--no-browser` on a headless machine. Python 3
and a POSIX `sh` shell are required. The Java runtime under `java/` must be a
Linux executable.

## Use

The editor opens `ms_license.mlc.txt`. **Save changes** writes that file;
**DECODE** and **ENCODE** first save the current editor contents, then invoke
the corresponding script with the text file and `ms_license.bundle` paths.
Command output and errors appear in the Activity panel.

The service binds to `127.0.0.1`; it is not exposed to the network. The
license file and generated bundle remain in the selected license-tools folder.
