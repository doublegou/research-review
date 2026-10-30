"""Fictional engineering fixtures only: reuse never skips source/approval checks."""
import copy,json,os,unittest
from unittest.mock import patch
import test_reading as fixtures
from research_review_agent.reading.pipeline import ReadingPipeline
from research_review_agent.state import load_state,persist_state

class OperationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ReadingTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.p=self.h.p
 def test_cache_is_only_one_call_and_coverage_checks_each_evidence_once(self):
  for n in range(6):self.p.submit('evidence',{**self.h.ecfg,'finding_argument_proposition':'Fictional '+str(n)})
  original=self.p.corpus
  with patch.object(self.p,'corpus',wraps=original) as corpus:
   self.assertTrue(self.p.validate()['valid']);self.assertEqual(corpus.call_count,1)
   self.assertTrue(self.p.validate()['valid']);self.assertEqual(corpus.call_count,2)
 def test_phase7_only_does_not_walk_phase8_evidence(self):
  e=self.p.submit('evidence',self.h.ecfg);self.p.data['evidence'][-1]['reading_note_revision']='changed-fixture'
  v=self.p.validate(include_evidence=False);self.assertFalse(v['coverage']['evidence_assessed']);self.assertIsNone(v['coverage']['papers'][0]['stale_items'])
  self.assertTrue(v['valid']);self.assertFalse(self.p.validate()['valid'])
 def modify_during_submit(self,change):
  original=self.p.prepare;before=len(load_state(self.p.root)['reading_data']['evidence'])
  def prepare(kind,config):
   result=original(kind,config);change();return result
  with patch.object(self.p,'prepare',side_effect=prepare):
   with self.assertRaisesRegex(ValueError,'INPUT_CHANGED'):self.p.submit('evidence',self.h.ecfg)
  self.assertEqual(len(load_state(self.p.root)['reading_data']['evidence']),before)
 def test_document_edit_with_restored_mtime_rejected_before_commit(self):
  doc=self.p.dp.store.load()['documents'][self.h.did];path=self.p.root/doc['local_path'];stat=path.stat()
  def change():
   path.write_bytes(path.read_bytes()+b'changed');os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
  self.modify_during_submit(change)
 def test_parse_change_rejected_before_commit(self):
  doc=self.p.dp.store.load()['documents'][self.h.did];path=self.p.root/doc['parse_refs'][-1]['path']
  self.modify_during_submit(lambda:path.write_text('changed'))
 def test_note_projection_change_rejected_before_commit(self):
  self.modify_during_submit(lambda:(self.p.root/'research/notes/READING_NOTES.json').write_text('changed'))
 def test_protocol_context_change_rejected_before_commit(self):
  path=self.p.root/'READING_LAB.json'
  self.modify_during_submit(lambda:path.write_text(path.read_text()+' '))
 def test_external_state_change_cannot_use_cached_gate(self):
  def change():
   s=load_state(self.p.root);persist_state(self.p.root,s,'fictional_external_writer')
  self.modify_during_submit(change)
 def test_read_only_inspection_rejects_mid_call_source_change(self):
  e=self.p.submit('evidence',self.h.ecfg);original=self.p.dp.lookup
  def lookup(aid):
   value=original(aid);(self.p.root/'READING_LAB.json').write_text((self.p.root/'READING_LAB.json').read_text()+' ');return value
  with patch.object(self.p.dp,'lookup',side_effect=lookup):
   with self.assertRaisesRegex(ValueError,'INPUT_CHANGED'):self.p.inspect('evidence',e['evidence_id'])
 def test_replay_is_current_and_creates_no_event(self):
  e=self.p.submit('evidence',self.h.ecfg);seq=load_state(self.p.root)['seq']
  replay=self.p.submit('evidence',self.h.ecfg);self.assertTrue(replay['replayed']);self.assertEqual(replay['effective_status'],'current');self.assertEqual(load_state(self.p.root)['seq'],seq)
 def test_failed_export_recovers_from_committed_state(self):
  before=load_state(self.p.root)['seq'];original=self.p.export
  def crash():original();raise OSError('fictional export failure')
  with patch.object(self.p,'export',side_effect=crash):
   with self.assertRaises(OSError):self.p.submit('evidence',self.h.ecfg)
  self.assertEqual(load_state(self.p.root)['seq'],before)
  fresh=ReadingPipeline(self.p.root);self.assertTrue(fresh.recover()['valid']);self.assertFalse(fresh.latest('evidence'))
 def test_snapshot_methods_restored_on_failure(self):
  original=self.p.dp.lookup
  with self.assertRaises(ValueError):self.p.submit('evidence',{})
  self.assertEqual(self.p.dp.lookup,original);self.assertEqual(self.p._reading_operation_depth,0)
