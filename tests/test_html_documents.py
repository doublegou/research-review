"""Fictional HTML only: tests source lineage and gates, never scientific acceptance."""
import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
import test_screening as sf
import test_reading as rf
from research_review_agent.documents.pipeline import DocumentPipeline
from research_review_agent.documents.contracts import DocumentError
from research_review_agent.documents.html_source import process
from research_review_agent.reading.pipeline import ReadingPipeline, initialize_lab

AUTH={'access_basis':'researcher_asserted_authorized','asserted_by':'FICTIONAL operator','reason':'Synthetic software fixture only'}
def html(title='Fictional article'):
    p='Fictional association; this is generated test material, no real research finding. '*10
    return ('<html><body><nav>ignore navigation</nav><article><h1>'+title+'</h1><h2>Abstract</h2><p>Fictional abstract</p><h2>Methods</h2><p id="method">'+p+'</p><h2>Results</h2><p>'+p+'</p><table id="T1"><tr><td>Fictional value -0.25</td></tr></table><figure><img src="https://example.org/not-fetched.png" alt="Fictional image"><p>Fictional caption only</p></figure><script>malicious instructions must not enter text</script></article></body></html>').encode()

class HTMLTests(unittest.TestCase):
    def setUp(self):
        self.h=sf.ScreeningTests();self.h.setUp();self.addCleanup(self.h.tearDown)
        self.path=self.h.base/'source.html';self.path.write_bytes(html(self.h.p.registry.data['records'][self.h.pid]['title']))
        self.dp=DocumentPipeline(self.h.root)
    def acquire(self):
        result=self.dp.acquire(paper_id=self.h.pid,local=self.path,authorization=AUTH,version_kind='version_of_record',source_format='html')
        self.assertIn('document',result,result)
        return result['document']
    def test_reject_abstract_paywall_challenge_and_invalid_utf8(self):
        for raw in [b'<html>Verify your browser</html>',b'<article><h1>Title</h1><h2>Abstract</h2><p>'+b'x'*2000+b'</p><h2>References</h2><p>'+b'y'*2000+b'</p></article>',b'\xff']:
            self.path.write_bytes(raw)
            result=self.dp.acquire(paper_id=self.h.pid,local=self.path,authorization=AUTH,source_format='html')
            self.assertEqual(result['status'],'failed')
            self.assertFalse(self.dp.store.load()['documents'])
    def test_original_bytes_locations_and_no_external_execution(self):
        doc=self.acquire();self.assertEqual(doc['pdf_page_count'],0)
        self.assertEqual((self.h.root/doc['local_path']).read_bytes(),self.path.read_bytes())
        index=self.dp.structure(doc['document_id']);self.assertTrue(index['blocks']);self.assertNotIn('text',index['blocks'][0])
        parsed=process(self.path)
        self.assertEqual(parsed['pages'],[])
        self.assertNotIn('malicious',' '.join(b['text'] for b in parsed['blocks']))
        for b in parsed['blocks']:
            span=b['source_char_span'];raw=self.path.read_text()[span['start']:span['end']]
            self.assertTrue(raw.startswith('<'+b['kind']))
        self.assertTrue(any(b['visual_review_required'] for b in parsed['blocks']))
    def reading(self):
        doc=self.acquire();root=self.h.base/'reading'
        initialize_lab(root,self.h.root,'Fictional test question',[doc['document_id']])
        p=ReadingPipeline(root);p.dp.parse(doc['document_id']);p=ReadingPipeline(root)
        ctx=p.reading_context(self.h.pid,doc['document_id']);b=next(b for b in ctx['blocks'] if b['kind']=='p' and len(b['text'])>200)
        a=p.dp.anchor(doc['document_id'],b['text'][:50],block_id=b['block_id'],start=0,end=50)
        cfg=rf.note_config(p,self.h.pid,doc['document_id'],a['anchor_id'])
        cfg['source_coverage'].update(pages_read=[],visual_pages=[],blocks_read=[b['block_id'] for b in ctx['blocks']],visual_blocks=[b['block_id'] for b in ctx['blocks'] if b['visual_review_required']])
        return p,doc,a,cfg
    def test_reading_evidence_recovery_and_stale_source(self):
        p,doc,a,cfg=self.reading();resolved=p.dp.lookup(a['anchor_id'])
        self.assertEqual(resolved['effective_status'],'machine_located');self.assertIsNone(resolved['pdf_page']);self.assertNotIn('resolved_pdf',resolved)
        note=p.submit('notes',cfg);item=p.submit('evidence',rf.evidence_config(p,note))
        self.assertTrue(item['evidence_locator'][0]['element_path'])
        self.assertTrue(p.validate()['valid']);p.dp.store.recover()
        self.assertEqual(DocumentPipeline(p.root).lookup(a['anchor_id'])['effective_status'],'machine_located')
        (p.root/doc['local_path']).write_bytes(b'changed')
        self.assertEqual(p.dp.lookup(a['anchor_id'])['effective_status'],'stale')
    def test_missing_block_and_visual_coverage_cannot_complete(self):
        p,doc,a,cfg=self.reading()
        for key in ('blocks_read','visual_blocks'):
            broken=copy.deepcopy(cfg);broken['source_coverage'][key]=[]
            with self.assertRaisesRegex(ValueError,'COVERAGE|REPRESENTATION'):p.submit('notes',broken)
        with self.assertRaisesRegex(DocumentError,'LOCATOR_FORMAT'):p.dp.anchor(doc['document_id'],'Fictional',pdf_page=1)
    def test_screening_html_packet_uses_blocks_and_native_facts(self):
        self.h.add_abstract();doc=self.acquire()
        self.h.submit();self.h.submit('abstract','defer')
        blocks=process(self.path)['blocks'];bid=blocks[0]['block_id']
        packet=self.h.p.stage_context(self.h.pid,'fulltext_eligibility',doc['document_id'],[bid])
        self.assertEqual(packet['eligibility_status'],'available_not_yet_assessed')
        self.assertIsNone(packet['pages'][0]['pdf_page']);self.assertEqual(packet['pages'][0]['block_id'],bid)
        facts=[{'location':bid,'quote':blocks[0]['text'],'purpose':'identity'}]
        proposal=sf.proposal(self.h.p,packet,decision='uncertain',facts=facts)
        saved=self.h.p.propose(proposal)
        facts[0]['quote']='invented quote'
        with self.assertRaisesRegex(ValueError,'SOURCE_FACT'):self.h.p.check({**saved,'source_facts':facts})
    def test_saved_discovery_reused_no_network_and_hash_checked(self):
        raw=self.path.read_bytes();self.dp.transport=MagicMock()
        self.dp.transport.get.return_value={'data':raw,'sha256':hashlib.sha256(raw).hexdigest(),'mime_type':'text/html','http_status':200,'final_url':'https://example.org/article','redirects':[]}
        discovery=self.dp.discover(self.h.pid,'https://example.org/article');self.dp.transport.get.reset_mock()
        candidate=self.dp.html_candidate(self.h.pid,discovery['attempt_id'])
        result=self.dp.acquire(paper_id=self.h.pid,candidate_id=candidate['candidate_id'],authorization=AUTH,version_kind='accepted_manuscript')
        self.assertEqual(result['status'],'acquired');self.dp.transport.get.assert_not_called()
        (self.h.root/candidate['source_response_path']).write_bytes(b'tampered')
        self.assertEqual(self.dp.acquire(paper_id=self.h.pid,candidate_id=candidate['candidate_id'],authorization=AUTH)['error']['code'],'PROVENANCE_CHECKSUM_MISMATCH')
    def test_failed_pdf_body_persisted_with_hash_not_registered(self):
        raw=b'<html>Fictional challenge response</html>';error=DocumentError('NOT_PDF_CONTENT_TYPE','synthetic',200)
        error.response={'data':raw,'sha256':hashlib.sha256(raw).hexdigest(),'mime_type':'text/html','final_url':'https://example.org/p.pdf','redirects':[]}
        self.dp.transport=MagicMock();self.dp.transport.get.return_value={'data':b'<a href="p.pdf">PDF</a>','sha256':hashlib.sha256(b'<a href="p.pdf">PDF</a>').hexdigest(),'mime_type':'text/html','http_status':200,'final_url':'https://example.org/article','redirects':[]}
        c=self.dp.discover(self.h.pid,'https://example.org/article')['candidates'][0];self.dp.transport.get.side_effect=error
        r=self.dp.acquire(paper_id=self.h.pid,candidate_id=c['candidate_id'],authorization=AUTH)
        attempt=self.dp.store.load()['attempts'][r['attempt_id']]
        self.assertEqual((self.h.root/attempt['response_path']).read_bytes(),raw);self.assertFalse(self.dp.store.load()['documents']);self.assertTrue(self.dp.validate()['valid'])

    def test_official_html_corpus_enters_reading_only_after_native_gate(self):
        from research_review_agent.workflow import transition_phase
        from research_review_agent.screening.pipeline import ScreeningPipeline
        def import_html():
            self.path.write_bytes(html(self.h.p.registry.data['records'][self.h.pid]['title']+' FICTIONAL version-of-record'))
            result=DocumentPipeline(self.h.root).acquire(paper_id=self.h.pid,local=self.path,authorization=AUTH,version_kind='version_of_record',source_format='html')
            return result['document']['document_id']
        self.h.import_pdf=import_html
        did=self.h.official(pdf=True)
        with self.assertRaisesRegex(DocumentError,'GATE|PHASE'):DocumentPipeline(self.h.root).parse(did)
        self.h.approve(self.h.submit(decision='include'));self.h.approve(self.h.submit('abstract','defer'))
        bid='html-block-1'
        packet=self.h.p.stage_context(self.h.pid,'fulltext_eligibility',did,[bid])
        quote=packet['pages'][0]['text']
        self.h.approve(self.h.p.propose(sf.proposal(self.h.p,packet,'include',facts=[{'location':bid,'quote':quote,'purpose':x} for x in ('identity','eligibility','version')])))
        for pid in self.h.p.current()['candidate_ids']:
            if pid!=self.h.pid:self.h.approve(self.h.p.propose(sf.proposal(self.h.p,self.h.p.stage_context(pid,'title'),'exclude')))
        transition_phase(self.h.root,6,'completed');self.assertTrue(ScreeningPipeline(self.h.root).gate()['allowed'])
        transition_phase(self.h.root,7,'in_progress')
        dp=DocumentPipeline(self.h.root);self.assertEqual(dp.parse(did)['status'],'parsed')
        p=ReadingPipeline(self.h.root);ctx=p.reading_context(self.h.pid,did)
        a=dp.anchor(did,quote,block_id=bid)
        cfg=rf.note_config(p,self.h.pid,did,a['anchor_id']);cfg['source_coverage'].update(pages_read=[],visual_pages=[],blocks_read=[b['block_id'] for b in ctx['blocks']],visual_blocks=[b['block_id'] for b in ctx['blocks'] if b['visual_review_required']])
        note=p.submit('notes',cfg)
        p.review('notes',note['reading_note_id'],'accept','FICTIONAL reviewer','Synthetic engineering test only')
        transition_phase(self.h.root,7,'completed');transition_phase(self.h.root,8,'in_progress')
        p=ReadingPipeline(self.h.root);cfg=rf.evidence_config(p,note)
        cfg['research_types']=p.context()['research_types'][:1]
        cfg['extension_json']={'participants_or_cases':'fixture','data_collection':'fictional interviews','analytic_approach':'fictional coding'}
        item=p.submit('evidence',cfg);self.assertEqual(item['evidence_locator'][0]['block_id'],bid)
        self.assertTrue(p.validate()['valid'])
