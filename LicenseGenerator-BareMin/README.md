# License Generator Web Service

This local web application provides a browser editor for `ms_license.mlc.txt` and runs the supplied `bin/license_decode` and `bin/license_encode` scripts.

## Requirements

- Python 2.7.5
- Java 8 compatible with Linux

The supplied `java/jre1.8.0_511` is a Linux amd64 Java 8 runtime. To use it, copy the supplied `java` directory into this app's root so `java/jre1.8.0_511/bin/java` exists, then ensure that executable has its executable bit set. The runtime is not copied into this repository. Alternatively, install a compatible Java runtime and set `JAVA_HOME` or ensure `java` is available on `PATH`. `bin/setupenv` checks the bundled path first, then falls back to `JAVA_HOME` or `PATH`.

## Start

From this directory, run:

```sh
python2.7 server.py
```

Open the printed `http://127.0.0.1:8765/` address in a browser. Use `python2.7 server.py 9000` to choose another port. The service listens only on `127.0.0.1`; stop it with Ctrl+C.

The web page edits and saves `ms_license.mlc.txt` in this directory. **DECODE** reads `ms_license.bundle` and updates the text file. **ENCODE** saves the current text and writes the generated `ms_license.bundle`.
