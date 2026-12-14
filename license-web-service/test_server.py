import tempfile
import unittest
from pathlib import Path
import sys

from server import LICENSE_NAME, LicenseService


class LicenseServiceTests(unittest.TestCase):
    def make_service(self, root: Path) -> LicenseService:
        (root / "bin").mkdir()
        (root / "java" / "jre1.8.0_511" / "bin").mkdir(parents=True)
        (root / "java" / "jre1.8.0_511" / "bin" / "java").touch()
        for name in ("license_decode", "license_encode", "license_generator"):
            (root / "bin" / name).write_text(
                "#!/usr/bin/sh\n"
                "TOOL_HOME=/nfs/home/tstest06/Mike/License/LicenseGenerator-BareMin\n"
                + ("LICENSE_FILE_NAME=ms_license.mlc\n" if name == "license_decode" else "")
                + 'if [ -x $TOOL_HOME/bin/license_generator ]\n'
                + 'then\n    $TOOL_HOME/bin/license_generator || exit $?\nfi\n',
                encoding="utf-8",
            )
        return LicenseService(root, shell=sys.executable)

    def test_save_and_load_license_preserves_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = self.make_service(root)
            content = "line one\r\nline two\n"

            service.save_license(content)

            self.assertEqual(service.load_license(), content)
            with (root / LICENSE_NAME).open("r", encoding="utf-8", newline="") as license_file:
                self.assertEqual(license_file.read(), content)

    def test_launch_copy_adapts_scripts_without_changing_originals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = self.make_service(root)
            original = (root / "bin" / "license_decode").read_text(encoding="utf-8")

            with tempfile.TemporaryDirectory() as launch_directory:
                adapted_path = service._make_launch_copy("decode", launch_directory)
                adapted = adapted_path.read_text(encoding="utf-8")

            self.assertIn(f"TOOL_HOME='{service.tool_root}'", adapted)
            self.assertIn(f"LICENSE_FILE_NAME={LICENSE_NAME}", adapted)
            self.assertIn('sh "$TOOL_HOME/bin/license_generator"', adapted)
            self.assertEqual((root / "bin" / "license_decode").read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
