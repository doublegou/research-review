"""Fictional fixtures: operation reuse must retain provenance and review gates."""
import os
import unittest
from unittest.mock import patch

import test_synthesis as synth
import test_writing as writing
from research_review_agent.reading.operation import Snapshot
from research_review_agent.state import load_state, persist_state
from research_review_agent.synthesis.pipeline import SynthesisPipeline
from research_review_agent.writing.pipeline import WritingPipeline


class SynthesisScopeTests(unittest.TestCase):
    def setUp(self):
        self.h = synth.SynthesisTests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.p = self.h.p

    def test_submit_and_full_return_share_reader_and_one_snapshot(self):
        reader = self.p.rp
        with patch('research_review_agent.reading.operation.Snapshot', wraps=Snapshot) as snapshot:
            result = self.p.submit('theme', synth.config(self.p, 'theme'))
        self.assertEqual(snapshot.call_count, 1)
        self.assertIs(self.p.rp, reader)
        self.assertTrue(result['trace'][0]['reading_note']['record']['source_anchor_ids'])
        self.assertTrue(result['trace'][0]['document_version'])
        self.assertTrue(result['trace'][0]['paper_identity'])
        self.assertEqual(result['record']['semantic_review_status'], 'not_assessed')
        self.assertFalse(self.p.completion(9)['allowed'])
        self.assertFalse(reader._reading_caches)

    def test_cached_evidence_inspect_does_not_acquire_synthesis_trace_fields(self):
        v = self.h.submit('theme')
        def check():
            self.p.inspect(v['record_id'])
            ev = self.p.rp.inspect('evidence', v['evidence_ids'][0])
            self.assertNotIn('reading_note', ev)
            self.assertNotIn('paper_identity', ev)
        self.p.rp.in_operation(check)

    def test_sources_checked_again_on_next_inspection(self):
        v = self.h.submit('theme')
        self.assertFalse(self.p.inspect(v['record_id'])['stale_reasons'])
        ev = self.p.rp.latest('evidence', v['evidence_ids'][0])
        path = self.p.root / self.p.rp.dp.store.load()['documents'][ev['document_id']]['local_path']
        path.write_bytes(path.read_bytes() + b'fictional changed source')
        self.assertTrue(self.p.inspect(v['record_id'])['stale_reasons'])

    def change_during_export(self, change):
        original = self.p.export
        before = load_state(self.p.root)['seq']
        def export():
            original()
            change()
        with patch.object(self.p, 'export', side_effect=export):
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
                self.p.submit('theme', synth.config(self.p, 'theme'))
        self.assertEqual(load_state(self.p.root)['seq'], before)
        self.assertEqual(self.p._stage_operation_depth, 0)
        self.assertEqual(self.p.rp._reading_operation_depth, 0)

    def test_source_change_during_export_rejected_before_commit(self):
        ev = next(iter(self.p.rp.latest('evidence').values()))
        path = self.p.root / self.p.rp.dp.store.load()['documents'][ev['document_id']]['local_path']
        stat = path.stat()
        def change():
            path.write_bytes(path.read_bytes() + b'fictional external change')
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.change_during_export(change)

    def test_projection_changed_after_generation_is_not_a_native_write(self):
        path = self.p.root / 'research/synthesis/THEME_MAP.md'
        self.change_during_export(lambda: path.write_text('fictional external projection edit'))

    def test_input_changes_before_export_cannot_reuse_validated_sources(self):
        paths = ['READING_LAB.json', 'research/notes/READING_NOTES.json',
                 'research/evidence/EVIDENCE_ITEMS.json', '.review/documents/manifest.json']
        original = self.p.dependencies
        for relative in paths:
            path = self.p.root / relative
            content = path.read_bytes()
            before = load_state(self.p.root)['seq']
            def dependencies(*args, **kwargs):
                value = original(*args, **kwargs)
                path.write_bytes(content + b' ')
                return value
            with self.subTest(path=relative), patch.object(self.p, 'dependencies', side_effect=dependencies):
                with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
                    self.h.submit('theme')
            self.assertEqual(load_state(self.p.root)['seq'], before)
            path.write_bytes(content)
            self.p = SynthesisPipeline(self.p.root)
            self.h.p = self.p

    def test_external_state_change_during_export_rejected(self):
        before = load_state(self.p.root)['seq']
        def change():
            s = load_state(self.p.root)
            persist_state(self.p.root, s, 'fictional_concurrent_writer')
        original = self.p.export
        def export():
            original()
            change()
        with patch.object(self.p, 'export', side_effect=export):
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
                self.h.submit('theme')
        saved = load_state(self.p.root)
        self.assertEqual(saved['seq'], before + 1)
        self.assertFalse(saved['synthesis_data']['records'])

    def test_parse_edit_during_read_rejected_and_methods_restored(self):
        v = self.h.submit('theme')
        original = self.p.rp.source
        def source(*args, **kwargs):
            value = original(*args, **kwargs)
            (self.p.root / value[2]['path']).write_text('fictional changed parse')
            return value
        with patch.object(self.p.rp, 'source', side_effect=source) as mocked:
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
                self.p.inspect(v['record_id'])
            self.assertIs(self.p.rp.source, mocked)
        self.assertEqual(self.p.rp.source, original)

    def test_export_failure_recovers_without_committing_draft(self):
        before = load_state(self.p.root)['seq']
        original = self.p.export
        def export():
            original()
            raise OSError('fictional interrupted projection')
        with patch.object(self.p, 'export', side_effect=export):
            with self.assertRaises(OSError):
                self.h.submit('theme')
        self.assertEqual(load_state(self.p.root)['seq'], before)
        fresh = SynthesisPipeline(self.p.root)
        self.assertTrue(fresh.recover()['valid'])
        self.assertFalse(fresh.latest())

    def test_first_corpus_export_failure_can_recover_empty_canonical_state(self):
        from research_review_agent.synthesis.pipeline import initialize_lab
        root = self.p.root.parent / 'first-corpus-failure'
        initialize_lab(root, self.h.h.root)
        fresh = SynthesisPipeline(root)
        original = fresh.export
        def export():
            original()
            raise OSError('fictional first export failure')
        with patch.object(fresh, 'export', side_effect=export):
            with self.assertRaises(OSError):
                fresh.create_corpus(synth.corpus_config(fresh))
        restored = SynthesisPipeline(root)
        restored.recover()
        self.assertFalse(restored.data['corpora'])
        self.assertFalse(restored.latest())
        self.assertIn('SYNTHESIS_CORPUS_REQUIRED', ';'.join(restored.validate()['errors']))

    def test_interrupted_return_preserves_saved_record_without_duplicate(self):
        with patch.object(self.p, 'inspect', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.h.submit('theme')
        fresh = SynthesisPipeline(self.p.root)
        self.assertEqual(len(fresh.latest()), 1)
        record = next(iter(fresh.latest().values()))
        self.assertEqual(fresh.inspect(record['record_id'])['record'], record)
        self.assertTrue(fresh.validate()['valid'])

    def test_new_semantic_assessment_cannot_reuse_old_approval(self):
        self.h.official()
        self.p = self.h.p
        record = self.h.reviewed('theme')
        self.assertTrue(self.p.approved(record))
        self.p.assess(record['record_id'], synth.semantic(record, outcome='uncertain'))
        self.assertFalse(self.p.approved(record))
        self.assertEqual(self.p.inspect(record['record_id'])['effective_status'], 'provisional')


class WritingScopeTests(unittest.TestCase):
    def setUp(self):
        self.h = writing.WritingTests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.p = self.h.p

    def test_save_trace_and_independent_context_retain_reader(self):
        reader, synthesis = self.p.rp, self.p.sp
        draft = self.h.prepared()
        self.assertIs(self.p.rp, reader)
        self.assertIs(self.p.sp, synthesis)
        with patch('research_review_agent.reading.operation.Snapshot', wraps=Snapshot) as snapshot:
            trace = self.p.trace(draft['spans'][0]['span_id'])
        self.assertEqual(snapshot.call_count, 1)
        self.assertTrue(trace['claims'][0]['trace'][0]['reading_note'])
        self.assertTrue(trace['claims'][0]['trace'][0]['document_version'])
        with patch('research_review_agent.reading.operation.Snapshot', wraps=Snapshot) as snapshot:
            ctx = self.p.audit_context('FICTIONAL independent auditor', 'fictional-independent-context')
        self.assertEqual(snapshot.call_count, 1)
        source = next(iter(ctx['sources'].values()))
        self.assertTrue(source['parsed'])
        self.assertTrue(source['anchors'])
        self.assertFalse(ctx['human_verification'])
        self.assertIs(self.p.rp, self.p.sp.rp)

    def test_changed_evidence_during_writing_export_rejected_before_commit(self):
        before = load_state(self.p.root)['seq']
        original = self.p.export
        path = self.p.root / 'research/evidence/EVIDENCE_ITEMS.json'
        def export():
            original()
            path.write_text(path.read_text() + ' ')
        with patch.object(self.p, 'export', side_effect=export):
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
                self.p.submit('outline', writing.outline(self.p))
        self.assertEqual(load_state(self.p.root)['seq'], before)

    def test_failed_save_restores_readers_and_recovers(self):
        original = self.p.export
        def export():
            original()
            raise OSError('fictional interrupted writing export')
        with patch.object(self.p, 'export', side_effect=export):
            with self.assertRaises(OSError):
                self.p.submit('outline', writing.outline(self.p))
        self.assertEqual(self.p._stage_operation_depth, 0)
        fresh = WritingPipeline(self.p.root)
        fresh.recover()
        self.assertTrue(fresh.validate()['valid'])
        self.assertFalse(fresh.latest())

