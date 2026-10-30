"""Fictional engineering state and approvals only."""
import copy,json,tempfile,unittest,sqlite3
from pathlib import Path
from unittest.mock import patch
from research_review_agent.state import new_state,persist_state,load_state,recover_state,iter_events
from research_review_agent.journal_maintenance import optimize,rollback
from research_review_agent import compact_journal as cj
import test_screening as sf

class JournalTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  self.state=new_state('FICTIONAL','Software test only','test');self.state['phases']['0']['status']='completed'
  for i in range(3):self.state=persist_state(self.root,self.state,'fixture',{'n':i})
 def test_exact_history_migration_recovery_and_rollback(self):
  history=list(iter_events(self.root));before=copy.deepcopy(load_state(self.root));r=optimize(self.root)
  self.assertFalse(r['scientific_state_changed']);self.assertEqual(list(iter_events(self.root)),history)
  (self.root/'.review/state.json').write_text('corrupt');self.assertEqual(recover_state(self.root),before)
  rollback(self.root);self.assertFalse(cj.active(self.root));self.assertEqual(list(iter_events(self.root)),history)
 def test_committed_append_recovers_after_projection_failure(self):
  optimize(self.root);s=load_state(self.root);s['facts']=['fictional']
  with patch('research_review_agent.state.write_json_atomic',side_effect=OSError('crash after DB commit')):
   with self.assertRaises(OSError):persist_state(self.root,s,'fixture_append')
  self.assertEqual(recover_state(self.root)['facts'],['fictional'])
  with self.assertRaisesRegex(ValueError,'NEW_EVENTS'):rollback(self.root)
 def test_prefix_or_delta_tampering_is_detected(self):
  optimize(self.root)
  with cj.connection(self.root) as db:db.execute("UPDATE events SET body=? WHERE seq=1",(b'bad',))
  with self.assertRaisesRegex(ValueError,'INTEGRITY'):cj.last(self.root)
 def test_checkpoint_replay_and_storage_are_bounded(self):
  optimize(self.root)
  s=load_state(self.root);s['items']=[]
  for i in range(105):
   s['items'].append({'id':i,'text':'fictional'*30});s=persist_state(self.root,s,'append')
  self.assertEqual(cj.last(self.root)['state'],load_state(self.root))
  self.assertEqual(len(list(iter_events(self.root))),108)
  self.assertFalse(list((self.root/'.review/backups').glob('*.json')))
 def test_failed_activation_preserves_originals(self):
  original=(self.root/'.review/events.jsonl').read_bytes()
  import os
  replace=os.replace
  def fail(src,dst):
   if str(dst).endswith('journal.sqlite3'):raise OSError('synthetic activation failure')
   return replace(src,dst)
  with patch('research_review_agent.journal_maintenance.os.replace',side_effect=fail):
   with self.assertRaises(OSError):optimize(self.root)
  self.assertFalse(cj.active(self.root));self.assertEqual((self.root/'.review/events.jsonl').read_bytes(),original)
  optimize(self.root);self.assertTrue(cj.active(self.root))
 def test_cleanup_is_resumable_and_archive_verified(self):
  optimize(self.root);optimize(self.root)
  archive=self.root/'.review/recovery/legacy-journal.tar.xz';archive.write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'ARCHIVE_CHANGED'):optimize(self.root)

class BatchTests(unittest.TestCase):
 def test_native_batch_replay_and_partial_failure(self):
  h=sf.ScreeningTests();h.setUp();self.addCleanup(h.tearDown)
  h.official();optimize(h.root)
  pid=h.pid;packet=h.p.stage_context(pid,'title');proposal=sf.proposal(h.p,packet,'uncertain');proposal.pop('packet_id')
  request={'paper_id':pid,'stage':'title','proposal':proposal}
  from research_review_agent.screening.pipeline import ScreeningPipeline
  p=ScreeningPipeline(h.root);r=p.batch([request]);self.assertEqual(r['count'],1)
  p=ScreeningPipeline(h.root);self.assertTrue(p.batch([request])['results'][0]['replayed'])
  p=ScreeningPipeline(h.root)
  with self.assertRaises(ValueError):p.batch([request,{'paper_id':'unknown','stage':'title','proposal':proposal}])
  self.assertTrue(ScreeningPipeline(h.root).validate()['valid'])
  self.assertTrue(all(x['approval_status']=='proposed' for x in load_state(h.root)['screening_data']['decisions']))

 def test_interrupted_batch_requires_projection_recovery(self):
  h=sf.ScreeningTests();h.setUp();self.addCleanup(h.tearDown);h.official();optimize(h.root)
  from research_review_agent.screening.pipeline import ScreeningPipeline
  p=ScreeningPipeline(h.root);p._defer_exports=True;p.stage_context(h.pid,'title')
  self.assertFalse(ScreeningPipeline(h.root).validate()['valid'])
  with self.assertRaisesRegex(ValueError,'EXPORTS_PENDING'):ScreeningPipeline(h.root).stage_context(h.pid,'title')
  self.assertTrue(ScreeningPipeline(h.root).recover()['validation']['valid'])

 def test_large_batch_requires_compact_storage_before_writing(self):
  h=sf.ScreeningTests();h.setUp();self.addCleanup(h.tearDown);h.official()
  before=load_state(h.root)
  with self.assertRaisesRegex(ValueError,'JOURNAL_OPTIMIZATION_REQUIRED'):h.p.batch([{}]*21)
  self.assertEqual(load_state(h.root),before)
 def test_uncommitted_database_transaction_rolls_back(self):
  h=sf.ScreeningTests();h.setUp();self.addCleanup(h.tearDown);h.official();optimize(h.root)
  from research_review_agent.state import state_checksum
  old=cj.last(h.root);event=copy.deepcopy(old);event['seq']+=1;event['state']['seq']+=1;event['state_sha256']=state_checksum(event['state'])
  with self.assertRaises(RuntimeError):
   with cj.connection(h.root) as db:
    cj.append(db,event,old['state']);raise RuntimeError('synthetic interruption before commit')
  self.assertEqual(cj.last(h.root),old)
 def test_cleanup_interruption_resumes_from_verified_archive(self):
  h=sf.ScreeningTests();h.setUp();self.addCleanup(h.tearDown);h.official()
  original=load_state(h.root);unlink=Path.unlink
  def fail(path,*args,**kwargs):
   if path==h.root/'.review/events.jsonl':raise OSError('synthetic cleanup interruption')
   return unlink(path,*args,**kwargs)
  with patch.object(Path,'unlink',fail):
   with self.assertRaises(OSError):optimize(h.root)
  self.assertTrue(cj.active(h.root));self.assertTrue((h.root/'.review/events.jsonl').exists())
  optimize(h.root);self.assertEqual(load_state(h.root),original);self.assertFalse((h.root/'.review/events.jsonl').exists())
