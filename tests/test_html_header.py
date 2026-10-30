"""Fictional source text: locators and version evidence checks, no scientific judgments."""
import copy
import unittest
from unittest.mock import patch
from research_review_agent.documents.html_source import process
from research_review_agent.documents.pipeline import DocumentPipeline
from research_review_agent.screening.pipeline import ScreeningPipeline
from research_review_agent.reading.pipeline import ReadingPipeline
import test_html_documents as fixtures
import test_reading as reading

class HeaderTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.HTMLTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
 def raw(self,header='Author manuscript;',head=''):
  raw=fixtures.html().decode().replace('<html>','<html><head>'+head+'</head>')
  return raw.replace('<article>','<article><div id="version">'+header+'</div><nav><div>Fake Author manuscript navigation</div></nav><script>Fake header</script>')
 def parse(self,raw):
  self.h.path.write_text(raw);return process(self.h.path)
 def test_header_exact_raw_span_and_stable_body_numbers(self):
  base=self.parse(fixtures.html().decode())['blocks']
  raw=self.raw();parsed=self.parse(raw);body=[b for b in parsed['blocks'] if not b.get('source_region')]
  self.assertEqual([(b['block_id'],b['text']) for b in base],[(b['block_id'],b['text']) for b in body])
  h=next(b for b in parsed['blocks'] if b.get('source_region')=='article_header')
  span=h['source_char_span'];self.assertEqual(raw[span['start']:span['end']],'Author manuscript;')
  changed=self.parse(raw.replace('Author manuscript;','Accepted manuscript;'))
  self.assertEqual(h['block_id'],next(b['block_id'] for b in changed['blocks'] if b.get('source_region')=='article_header'))
  self.assertFalse(any('navigation' in b['text'] or 'Fake header' in b['text'] for b in parsed['blocks']))
 def test_metadata_whitelist_and_missing_declaration(self):
  raw=self.raw('', '<meta name="citation_journal_title" content="Fictional Journal"><meta name="tracking" content="ignore">')
  blocks=self.parse(raw)['blocks'];meta=[b for b in blocks if b.get('source_region')=='scholarly_meta']
  self.assertEqual([b['text'] for b in meta],['Fictional Journal'])
  self.assertFalse(any('Author manuscript' in b['text'] for b in blocks))
 def test_citation_cluster_keeps_journal_rights_but_excludes_menu_text(self):
  section='<section aria-label="Article citation and metadata"><button aria-controls="journal_context_menu">Fictional Journal</button><div>© 2024 Fixture</div><div role="menu"><button aria-controls="journal_context_menu">Ignore menu</button><div>Fake Author manuscript</div></div></section>'
  parsed=self.parse(self.raw('').replace('<article>','<article>'+section))
  b=next(b for b in parsed['blocks'] if 'journal_citation' in b.get('metadata_roles',[]))
  self.assertEqual(b['journal_labels'],['Fictional Journal']);self.assertIn('© 2024 Fixture',b['text'])
  self.assertFalse(any('Fake Author manuscript' in b['text'] or 'Ignore menu' in b['text'] for b in parsed['blocks']))
 def header_reading(self,statement):
  self.h.path.write_text(self.raw(statement))
  p,doc,a,cfg=self.h.reading()
  ctx=p.reading_context(self.h.h.pid,doc['document_id'])
  block=next(b for b in ctx['blocks'] if b.get('source_region')=='article_header')
  return p,doc,block,cfg
 def test_anchor_lookup_recovery_and_reading_evidence(self):
  p,doc,b,cfg=self.header_reading('Author manuscript;')
  aid=p.dp.anchor(doc['document_id'],'Author manuscript;',block_id=b['block_id'])['anchor_id']
  resolved=p.dp.lookup(aid);self.assertEqual(resolved['effective_status'],'machine_located')
  raw=(p.root/doc['local_path']).read_text();r=resolved['raw_quote_span'];self.assertEqual(raw[r['start']:r['end']],'Author manuscript;')
  cfg['content']['research_problem']['source_anchor_ids']=[aid]
  note=p.submit('notes',cfg);ev=p.submit('evidence',reading.evidence_config(p,note))
  self.assertEqual(ev['evidence_locator'][0]['block_id'],b['block_id'])
  p.dp.store.recover();self.assertEqual(DocumentPipeline(p.root).lookup(aid)['effective_status'],'machine_located')
  (p.root/doc['local_path']).write_text('changed')
  self.assertEqual(p.dp.lookup(aid)['effective_status'],'stale')
 def test_repeated_quote_ambiguous_until_explicit_span(self):
  p,doc,b,cfg=self.header_reading('Author manuscript; Author manuscript;')
  a=p.dp.anchor(doc['document_id'],'Author manuscript;',block_id=b['block_id'])
  self.assertEqual(a['verification_status'],'ambiguous')
  a=p.dp.anchor(doc['document_id'],'Author manuscript;',block_id=b['block_id'],start=0,end=18)
  self.assertEqual(p.dp.lookup(a['anchor_id'])['effective_status'],'machine_located')
  self.assertIsNone(a['raw_quote_span']) # never invent a raw match for repeated text
 def test_old_parser_records_stay_preserved_and_stale(self):
  with patch('research_review_agent.documents.html_source.VERSION','rra-html-1'):
   p,doc,b,cfg=self.header_reading('Author manuscript;')
   a=p.dp.anchor(doc['document_id'],'Author manuscript;',block_id=b['block_id'])
  self.assertEqual(p.dp.lookup(a['anchor_id'])['effective_status'],'stale')
  p.dp.parse(doc['document_id']);p.dp.store.recover()
  self.assertEqual(len(p.dp.store.load()['documents'][doc['document_id']]['parse_refs']),2)
  self.assertEqual(p.dp.lookup(a['anchor_id'])['effective_status'],'stale')
 def test_entities_are_bound_to_original_markup_without_fake_raw_quote(self):
  p,doc,b,cfg=self.header_reading('Author manuscript; &copy; Fictional')
  a=p.dp.anchor(doc['document_id'],'© Fictional',block_id=b['block_id'])
  self.assertEqual(p.dp.lookup(a['anchor_id'])['resolved_text'],'© Fictional')
  self.assertIsNone(a['raw_quote_span'])

class VersionEvidenceTests(unittest.TestCase):
 def check(self,kind,quotes,**extra):
  packet={'version_kind':kind,'pages':[{'block_id':'journal','metadata_name':'citation_journal_title','text':'Fictional Journal'}],**extra}
  facts=[{'purpose':'version','location':location,'quote':quote} for location,quote in quotes]
  ScreeningPipeline.check_version_basis(None,{'source_facts':facts,'version_basis_explanation':extra.get('explanation','')},packet)
 def test_dates_alone_rejected_for_both_versions(self):
  for kind in ('accepted_manuscript','version_of_record'):
   with self.assertRaisesRegex(ValueError,'BASIS_INSUFFICIENT'):self.check(kind,[('date','Received 2024 Jan; Accepted 2024 Feb; Issue date 2024 Mar')])
 def test_explicit_manuscript_and_record_statements(self):
  self.check('accepted_manuscript',[('header','Author manuscript;')])
  self.check('version_of_record',[('header','Version of Record')])
 def test_journal_rights_explanation_combination_and_conflict(self):
  facts=[('journal','Fictional Journal'),('rights','© 2024 Fictional Authors')]
  with self.assertRaises(ValueError):self.check('version_of_record',facts)
  self.check('version_of_record',facts,explanation='Fictional test assessment; not real scientific signoff')
  with self.assertRaisesRegex(ValueError,'CONFLICT'):self.check('version_of_record',facts,explanation='fixture',author_manuscript_statement_present=True)
