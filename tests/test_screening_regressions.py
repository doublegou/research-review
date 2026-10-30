"""Fictional fixtures: schema dispatch, source reuse and integrity, no research approvals."""
import csv
import json
import os
import unittest
from unittest.mock import patch
import test_screening as fixtures
from research_review_agent.screening.pipeline import ScreeningPipeline
from research_review_agent.screening.contracts import FIELDS
from research_review_agent.validation import validate_project, _project_csv_fields
from research_review_agent.project import initialize_project
from research_review_agent.state import load_state
from research_review_agent.scholarly.normalization import normalize_provider_records


class SchemaDispatchTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ScreeningTests();self.h.setUp();self.addCleanup(self.h.tearDown)
        self.h.official()
    def test_native_schema_accepted_but_pending_human_review_still_blocks(self):
        h=self.h
        h.submit()
        issues=validate_project(h.root,allow_example_data=True)
        self.assertFalse([i.to_dict() for i in issues if i.severity=='error'],issues)
        gate=ScreeningPipeline(h.root).gate()
        self.assertFalse(gate['allowed']);self.assertTrue(any('PENDING_REVIEW' in b for b in gate['blockers']))
    def test_legacy_header_cannot_replace_native_projection(self):
        path=self.h.root/'research/screening/SCREENING_MASTER.csv'
        path.write_text(','.join(_project_csv_fields(self.h.root)['screening'])+'\n')
        issues=validate_project(self.h.root,allow_example_data=True)
        self.assertTrue(any(i.code=='missing_columns' and 'screening_stage' in i.message for i in issues))
        self.assertTrue(any(i.code=='screening_v1_invalid' for i in issues))
    def test_missing_native_projection_is_still_an_error(self):
        (self.h.root/'research/screening/EXCLUSION_LOG.csv').unlink()
        self.assertTrue(any(i.code=='missing_file' and 'EXCLUSION_LOG' in i.path for i in validate_project(self.h.root,allow_example_data=True)))
    def test_legacy_project_does_not_select_native_schema_by_header(self):
        root=self.h.base/'legacy';initialize_project(root,'Fictional standalone legacy draft','test')
        self.assertFalse([i for i in validate_project(root,allow_example_data=True) if i.severity=='error'])
        (root/'research/screening/SCREENING_MASTER.csv').write_text(','.join(FIELDS)+'\n')
        self.assertTrue(any(i.code=='missing_columns' and 'criteria_version' in i.message for i in validate_project(root,allow_example_data=True)))


class AbstractSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ScreeningTests();self.h.setUp();self.addCleanup(self.h.tearDown)
        self.p=self.h.p
        self.relative='.review/discovery/raw/shared-europepmc.json'
        self.path=self.h.root/self.relative;self.path.parent.mkdir(parents=True,exist_ok=True)
        self.rows=[]
        for n,(pid,r) in enumerate(self.p.registry.data['records'].items()):
            identity='MED:'+str(100+n)
            r['provider_ids']={'europepmc':[identity]}
            r['provenance']=[{'provider':'europepmc','raw_response_path':self.relative,'raw_record_index':n}]
            self.rows.append({'id':str(100+n),'source':'MED','title':r['title'],'abstractText':'Fictional abstract '+str(n),'pubYear':'2099'})
        self.write()
        self.ids=list(self.p.registry.data['records'])
    def write(self):
        self.path.write_text(json.dumps({'resultList':{'result':self.rows}}))
    def test_normalizes_once_per_snapshot_and_preserves_identity_binding(self):
        sources={}
        with patch('research_review_agent.scholarly.normalization.normalize_provider_records',wraps=normalize_provider_records) as normalize:
            result=[self.p.abstract(pid,_sources=sources) for pid in self.ids]
            self.assertEqual(normalize.call_count,1)
        self.assertEqual([r['text'] for r in result],['Fictional abstract '+str(i) for i in range(3)])
        self.assertEqual(result,[self.p.abstract(pid) for pid in self.ids])
        self.p.registry.data['records'][self.ids[0]]['provider_ids']={'europepmc':['MED:unknown']}
        self.assertIsNone(self.p.abstract(self.ids[0],_sources=sources)['text'])
    def test_coverage_reuses_sources_only_inside_each_call(self):
        with patch('research_review_agent.scholarly.normalization.normalize_provider_records',wraps=normalize_provider_records) as normalize:
            first=self.p.coverage()
            self.assertEqual(first['missing_abstracts'],0)
            self.assertEqual(normalize.call_count,1)
            for row in self.rows:row['abstractText']=None
            self.write()
            second=self.p.coverage()
            self.assertEqual(second['missing_abstracts'],3)
            self.assertEqual(normalize.call_count,2)
    def test_change_in_snapshot_rejected_even_if_mtime_restored(self):
        sources={};self.p.abstract(self.ids[0],_sources=sources);before=self.path.stat()
        self.rows[0]['abstractText']='Altered abstract 0';self.write()
        os.utime(self.path,ns=(before.st_atime_ns,before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):self.p.abstract(self.ids[1],_sources=sources)
    def test_missing_source_in_snapshot_rejected(self):
        sources={};self.p.abstract(self.ids[0],_sources=sources);self.path.unlink()
        with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):self.p.abstract(self.ids[1],_sources=sources)
    def test_new_operation_rereads_bytes_and_hash(self):
        old=self.p.abstract(self.ids[0]);self.rows[0]['abstractText']='Changed in next operation';self.write()
        new=self.p.abstract(self.ids[0]);self.assertNotEqual(old['raw_sha256'],new['raw_sha256'])
        self.assertEqual(new['text'],'Changed in next operation')
    def test_failed_source_parse_not_cached(self):
        self.path.write_text('{broken');sources={}
        with self.assertRaises(ValueError):self.p.abstract(self.ids[0],_sources=sources)
        self.assertEqual(sources,{})
        self.write();self.assertEqual(self.p.abstract(self.ids[0],_sources=sources)['text'],'Fictional abstract 0')
