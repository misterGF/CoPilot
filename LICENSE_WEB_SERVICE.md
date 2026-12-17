# Local license web service

`license_web_service.py` adds a small browser interface without changing the
license bundle. Place the script in the bundle's root directory, alongside
`ms_license.mlc.txt`, `bin/`, and `java/`:

```
<bundle>/
  license_web_service.py
  license_tool_header.png
  ms_license.mlc.txt
  bin/license_decode
  bin/license_encode
  java/jre1.8.0_511/bin/java
```

The service also accepts `license_decode.sh` and `license_encode.sh` if those
are the names in a different copy of the bundle. The supplied scripts use a
bundled Java runtime under `java/jre1.8.0_511`.

The page displays `license_tool_header.png` from the bundle root when present.
Set `LICENSE_WEB_HEADER_IMAGE` to a PNG, JPEG, GIF, or WebP file path to use a
different header image.

The service requires Python 2.7.5 or later in the Python 2.7 series. Start it
from the bundle root on the Linux server:

```sh
export LICENSE_WEB_PASSWORD='choose-a-strong-password'
python2.7 license_web_service.py
```

It listens on `10.136.98.37:8765` by default. Set `LICENSE_WEB_USERNAME` to
change the default username (`admin`); `LICENSE_WEB_HOST` and
`LICENSE_WEB_PORT` can override the listen address and port. Use the browser
at `http://10.136.98.37:8765/` and authenticate with the configured
credentials.

The editor operates on the fixed `ms_license.mlc.txt` file. ENCODE and DECODE
invoke the selected script with `/bin/bash`, the bundle root as its working
directory, and `JAVA_HOME`/`PATH` set to the bundled Java runtime. Each
operation is limited to five minutes and concurrent operations are rejected.
The file and submitted editor content are limited to 1 MiB.

DOWNLOAD packages the existing `ms_license.mlc` and `ms_license.bundle` files
into one ZIP download. The browser's download settings determine the save
location (enable its "ask where to save" option to choose a location for the
download). This does not save or alter unsaved editor contents.

The supplied scripts have their own fixed `TOOL_HOME` path and operate on
`ms_license.mlc` and `ms_license.bundle`; the editor works on
`ms_license.mlc.txt`. The service leaves these existing files and scripts
unchanged and does not copy data between the text file and the script inputs.
For the supplied scripts to find the bundle, deploy it at the Linux path
already embedded in those scripts.

Basic authentication over plain HTTP is not encrypted. Run this only on a
trusted private network, or place it behind an HTTPS reverse proxy with network
access controls.
