"""The read-only viewer page (build_public.py, port 8081): no admin parts, and every script it loads is in public/
(D-22, 2026-12-13). Builds into a temporary copy so the tracked public/ is not touched."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class BuildPublicTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copy(HERE / 'build_public.py', self.root)
        shutil.copytree(HERE / 'web', self.root / 'web')
        (self.root / 'public').mkdir()
        shutil.copy(HERE / 'public' / 'viewer.js', self.root / 'public')   # written by hand, not built
        subprocess.run([sys.executable, 'build_public.py'], cwd=self.root, check=True)
        self.html = (self.root / 'public' / 'index.html').read_text(encoding='utf-8')

    def test_every_loaded_file_is_shipped(self):
        names = re.findall(r'(?:src|href)="/([^"/?#]+\.(?:js|css))"', self.html)
        self.assertIn('viewer.js', names)
        for name in names:
            self.assertTrue((self.root / 'public' / name).is_file(), name)

    def test_no_admin_parts(self):
        for text in ('/app.js', '/device.js', '/podium.js', '/lap.js', 'config-form', 'delete-dialog', 'start-log', 'imu-level', 'imu-reset'):
            self.assertNotIn(text, self.html)
        self.assertIn('WEB / VIEWER', self.html)


if __name__ == '__main__':
    unittest.main()
