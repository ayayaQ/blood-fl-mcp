"""Exercise the controller installer without touching real FL Studio settings."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ControllerInstallation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.default = self.home / 'Documents/Image-Line/FL Studio'
        self.env = dict(os.environ, HOME=str(self.home))
        self.env.pop('FL_USER_DIR', None)

    def install(self, success=True):
        result = subprocess.run([str(ROOT / 'install-controller.sh')], cwd=self.home,
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stderr

    def test_install_and_upgrade(self):
        hardware = self.default / 'Settings/Hardware'
        self.assertIn('not found', self.install(False))
        hardware.mkdir(parents=True)
        self.install()
        dest = hardware / 'Blood FL MCP'
        self.assertTrue((dest / '.blood-fl-mcp').is_file())
        (dest / 'device_BloodFL.py').write_text('old version')
        (dest / 'keep.txt').write_text('local file')
        self.install()
        self.assertEqual((dest / 'keep.txt').read_text(), 'local file')
        sources = list((ROOT / 'controller').glob('*.py'))
        self.assertEqual(len(sources), 3)
        for src in sources:
            self.assertEqual((dest / src.name).read_bytes(), src.read_bytes())

    def test_custom_folder_and_unrelated_controllers(self):
        custom = self.home / 'Custom user data'
        self.env['FL_USER_DIR'] = str(custom)
        dest = custom / 'Settings/Hardware/Blood FL MCP'
        dest.mkdir(parents=True)
        (dest / 'device_BloodFL.py').write_text('unrelated')
        self.assertIn('Refusing', self.install(False))
        self.assertEqual((dest / 'device_BloodFL.py').read_text(), 'unrelated')
        other = dest.rename(dest.parent / 'Other')
        dest.symlink_to(other, target_is_directory=True)
        self.assertIn('Refusing', self.install(False))
        self.assertEqual((other / 'device_BloodFL.py').read_text(), 'unrelated')
        dest.unlink()
        self.install()
        self.assertTrue((dest / 'device_BloodFL.py').is_file())
        self.assertFalse(self.default.exists())


if __name__ == '__main__':
    unittest.main()
