"""sf#598 PR 1: the loader reads factory.yaml when it exists, else dispatcher.yaml, and the two give the same Config."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import steps  # noqa: E402


class FactoryYamlLoader(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.legacy = self.tmp / 'dispatcher.yaml'
        self.factory = self.tmp / 'factory.yaml'
        shutil.copy(ROOT / 'dispatcher.yaml', self.legacy)

    def patched(self):
        return mock.patch.multiple(steps, LEGACY_CONFIG=self.legacy, FACTORY_CONFIG=self.factory)

    def test_falls_back_to_dispatcher_yaml(self):
        with self.patched():
            self.assertEqual(steps.default_config_path(), self.legacy)

    def test_factory_yaml_wins_when_present(self):
        shutil.copy(self.legacy, self.factory)
        with self.patched():
            self.assertEqual(steps.default_config_path(), self.factory)

    def test_both_files_parse_to_the_same_config(self):
        shutil.copy(self.legacy, self.factory)
        self.assertEqual(steps.load_config(self.legacy), steps.load_config(self.factory))

    def test_load_config_without_a_path_reads_factory_yaml(self):
        self.factory.write_text(self.legacy.read_text().replace('max_rework: 3', 'max_rework: 5'))
        with self.patched():
            self.assertEqual(steps.load_config().max_rework, 5)

    def test_factory_yaml_keeps_the_strict_checks(self):
        self.factory.write_text(self.legacy.read_text().replace('kind: worker, role: build', 'kind: worker, role: build, bogus: 1', 1))
        with self.assertRaises(steps.ConfigError):
            steps.load_config(self.factory)


if __name__ == '__main__':
    unittest.main()
