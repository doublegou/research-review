import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research_review_agent.project import initialize_project
from research_review_agent.state import load_state, persist_state, recover_state
from research_review_agent.delivery import doctor, export_project
from research_review_agent.layout import artifact_path
from research_review_agent.writing.bibliography import reconcile


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'project'
        initialize_project(self.root, 'FICTIONAL engineering question', 'test')

    def test_compact_layout_and_recoverable_view(self):
        self.assertEqual({p.name for p in self.root.iterdir()}, {'papers','research','output','.review','README.md','AGENTS.md'})
        self.assertTrue((self.root / 'research/protocol/PROTOCOL.json').is_file())
        self.assertFalse((self.root / 'research/notes').exists())
        homepage = (self.root / 'README.md').read_text()
        self.assertIn('[研究方案](research/protocol/REVIEW_PROTOCOL.md)', homepage)
        self.assertIn('| 方案 | 进行中 |', homepage)
        self.assertNotIn('phase-context', homepage)
        (self.root / 'README.md').write_text('accidental edit')
        recovered = recover_state(self.root)
        self.assertIn(recovered['research_question'], (self.root / 'README.md').read_text())
        self.assertEqual(artifact_path('03_library/documents/files/a.pdf'), 'papers/a.pdf')
        self.assertEqual(artifact_path('03_library/documents/parsed/a.json'), '.review/documents/parsed/a.json')

    def test_resume_preserves_project_specific_instructions(self):
        instructions = self.root / 'AGENTS.md'
        custom = instructions.read_text() + '\n本项目约定：先报告缺失全文，不替换来源。\n'
        instructions.write_text(custom)
        original = load_state(self.root)
        recover_state(self.root)
        self.assertEqual(instructions.read_text(), custom)
        self.assertEqual(load_state(self.root), original)
        self.assertFalse((self.root / '项目.md').exists())

    def test_projection_failure_does_not_lose_commit(self):
        state = load_state(self.root)
        with patch.object(Path, 'write_text', side_effect=OSError('read only view')):
            with self.assertWarns(RuntimeWarning):
                persist_state(self.root, state, 'fictional_checkpoint')
        self.assertEqual(load_state(self.root)['seq'], 2)
        self.assertEqual(recover_state(self.root)['seq'], 2)

    def test_export_is_repeatable_and_never_approves(self):
        original = (self.root / '.review/state.json').read_bytes()
        first = export_project(self.root)
        self.assertEqual(first['status'], 'draft')
        self.assertTrue(any(x['path'].endswith('evidence.csv') for x in first['files']))
        self.assertEqual(first['files'], export_project(self.root)['files'])
        self.assertEqual(original, (self.root / '.review/state.json').read_bytes())

    def test_corrupt_journal_blocks_export(self):
        (self.root / '.review/events.jsonl').write_text('{}\n')
        with self.assertRaises((ValueError, KeyError)):
            export_project(self.root)
        self.assertFalse((self.root / 'output/delivery').exists())

    def test_export_rejects_symlink_destination(self):
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        (self.root / 'output/delivery').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            export_project(self.root)
        self.assertEqual(list(outside.iterdir()), [])

    def test_doctor_missing_renderer_is_actionable_and_offline(self):
        with patch('research_review_agent.delivery.shutil.which', return_value=None):
            result = doctor()
        self.assertFalse(result['ready'])
        self.assertFalse(result['network_checked'])
        self.assertTrue(any('Poppler' in action for action in result['actions']))

    def test_uncited_duplicate_title_does_not_block_cited_bibliography(self):
        def bib(rec):
            return '@article{' + rec['key'] + ',title={Same title},author={Test},year={2099}}'
        records = {k: {'key': k, 'title':'Same title','authors':['Test'],'publication_year':2099} for k in ['a','b','c']}
        target = self.root / 'research/library/references.bib'
        target.write_text('\n'.join(bib(r) for r in records.values()))
        with patch('research_review_agent.writing.bibliography.PaperRegistry') as registry:
            registry.return_value.data = {'records':records}
            registry.return_value._bib_entry.side_effect = bib
            result = reconcile(self.root, ['b'], {'b'})
            self.assertTrue(result['valid'], result['findings'])
            result = reconcile(self.root, ['b','c'], {'b','c'})
            self.assertFalse(result['valid'])
