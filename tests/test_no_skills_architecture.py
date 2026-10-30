"""Packaging contracts for the new skills-first architecture."""
import json
import unittest
from pathlib import Path
from research_review_agent.registry import load_workflow_registry, validate_workflow_registry


class SkillsArchitectureTests(unittest.TestCase):
    def test_five_skills_cover_all_registered_phases(self):
        root = Path(__file__).resolve().parents[1]
        names = {'research-review', 'review-literature', 'review-evidence', 'review-synthesis', 'review-writing'}
        self.assertEqual({p.name for p in (root / 'skills').iterdir() if p.is_dir()}, names)
        for name in names:
            source = (root / 'skills' / name / 'SKILL.md').read_text()
            self.assertTrue(source.startswith('---\nname: ' + name))
            self.assertTrue((root / 'skills' / name / 'references/usage.md').is_file())
        manifest = json.loads((root / 'plugin.json').read_text())
        self.assertEqual(manifest['name'], 'research-review')
        self.assertEqual(len(load_workflow_registry()['phases']), 19)
        self.assertEqual(validate_workflow_registry(), [])
