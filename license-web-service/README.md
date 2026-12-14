# License Generator Web UI

This standalone Python web service provides a browser editor and `DECODE` /
`ENCODE` controls for an existing `LicenseGenerator-BareMin` installation.
It adds files beside the supplied code and does not modify that installation.

## Linux setup

1. Copy this `license-web-service` directory and the supplied
   `LicenseGenerator-BareMin` directory to the Linux server. Keep the tool's
   files in their original locations.
2. Set `LICENSE_TOOL_HOME` to the absolute path of the supplied tool directory.
   The service defaults to a sibling directory named `LicenseGenerator-BareMin`.
3. Run the service with Python 3:

   ```sh
   cd /opt/license-web-service
   LICENSE_TOOL_HOME=/opt/LicenseGenerator-BareMin python3 server.py
   ```

4. Open `http://10.136.98.37:8765` in a browser. The service binds to
   `10.136.98.37` and port `8765` by default. Override with `LICENSE_HOST` and
   `LICENSE_PORT` if needed.

Python 3.10+ and `/bin/sh` are the only web-service dependencies. The supplied
scripts are named `bin/license_decode` and `bin/license_encode` (they do not
have a `.sh` suffix). They contain an installation-specific `TOOL_HOME`, so
the service makes temporary launch copies with the configured installation
path and invokes the original `bin/license_generator`; supplied files remain
unchanged. The launch copies are removed after each operation.

The UI loads and saves `ms_license.mlc.txt`. `ENCODE` and `DECODE` save the
current editor contents first and pass that filename to the supplied converter;
the bundle remains `ms_license.bundle`.

The attached Java directory contains `java/jre1.8.0_511`, a Java runtime (JRE),
not a full JDK. The supplied generator uses this bundled runtime and does not
need `javac`. If the runtime is not executable on Linux, restore execute
permissions on the bundled `java/jre1.8.0_511/bin/java` file.

The service has no login screen; keep the bound address on a trusted network
and apply firewall restrictions appropriate for your environment. Set
`LICENSE_ACTION_TIMEOUT` to change the converter timeout (default: 300 seconds).
