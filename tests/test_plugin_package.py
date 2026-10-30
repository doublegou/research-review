"""The installable archive is self-contained and contains no research workspace."""
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path


class PluginPackageTests(unittest.TestCase):
    def test_archive_contains_marketplace_and_five_complete_skills(self):
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location('package_plugin', root / 'scripts/package_plugin.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            archive = module.build(Path(directory) / 'plugin.zip')
            with zipfile.ZipFile(archive) as bundle:
                names = bundle.namelist()
                self.assertEqual(len(names), len(set(names)))
                self.assertEqual(sum(n.endswith('/SKILL.md') for n in names), 5)
                manifest = json.loads(bundle.read('research-review/plugin.json'))
                marketplace = json.loads(bundle.read('research-review/.agents/plugins/marketplace.json'))
                self.assertEqual(marketplace['plugins'][0]['name'], manifest['name'])
                self.assertEqual(marketplace['plugins'][0]['source']['path'], './')
                self.assertIn('research-review/skills/research-review/scripts/bootstrap.py', names)
                self.assertIn('research-review/research_review_agent/resources/schema_catalog.json', names)
                for name in names:
                    self.assertTrue(name.startswith('research-review/'))
                    self.assertFalse(set(Path(name).parts) & {'..', '.review', 'validation', 'reference', 'tryout', '__pycache__', '.venv'})
                    self.assertEqual(bundle.read(name), (root / name.removeprefix('research-review/')).read_bytes())
