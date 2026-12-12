"""Regression tests for capacity, residency and honest cache classification."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
s=importlib.util.spec_from_file_location('improved_diag',Path(__file__).resolve().parents[1]/'scripts/cache-diagnostic.py');d=importlib.util.module_from_spec(s);s.loader.exec_module(d)
class Fake:
 def __init__(self,tokens=10):self.tokens=tokens;self.paths=[]
 def call(self,path,body=None,*args,**kwargs):
  self.paths.append(path)
  if path.endswith('/apply-template'):return {'status':200,'data':{'prompt':'PRIVATE_SYNTHETIC_PROMPT'}}
  if path.endswith('/tokenize'):return {'status':200,'data':{'tokens':list(range(self.tokens))}}
  raise AssertionError('Unexpected inference or other request: '+path)
class SafetyTests(unittest.TestCase):
 def cf(self):return {'isolation':'model','backend_test_model':'test/model','backend_working_model':'work/model','test_model':'test/model','prompt_words':128,'request_timeout':1,'max_seconds':10}
 def rows(self):return [{'id':1,'model':'work/model','timestamp':'2026-01-01T00:00:00Z','tokens':{'input_tokens':745,'cache_tokens':13}}, {'id':2,'model':'work/model','timestamp':'2026-01-01T00:25:30Z','resp_status_code':200,'tokens':{'input_tokens':178723,'cache_tokens':0}}]
 def test_unknown_ttl_not_assumed(self):
  r=d.summarize_history(self.rows());self.assertIsNone(r['ttl_seconds']);self.assertTrue(r['cache_loss_events'][0]['ttl_unknown'])
 def test_short_and_ttl_are_both_candidates(self):
  e=d.summarize_history(self.rows(),ttl_seconds=900)['cache_loss_events'][0];self.assertEqual(['same-model-short-request','ttl-expiry-candidate'],e['candidate_causes']);self.assertEqual('correlation-only',e['classification'])
 def test_zero_ttl_disables_expiry(self):
  e=d.summarize_history(self.rows(),ttl_seconds=0)['cache_loss_events'][0];self.assertNotIn('ttl-expiry-candidate',e['candidate_causes'])
 def test_nonfinite_and_bool_counts_excluded(self):
  rows=self.rows()+[dict(self.rows()[1],id=3,tokens={'input_tokens':float('inf'),'cache_tokens':0}),dict(self.rows()[1],id=4,tokens={'input_tokens':True,'cache_tokens':0})];self.assertEqual(2,d.summarize_history(rows)['usable_records'])
 def test_partial_reuse_never_reported_healthy(self):
  r=[{'stage':'direct','label':x,'http_status':200,'has_final_text':True,'reuse_ratio':v} for x,v in [('follow-up',.6),('after-unrelated',.1)]];self.assertEqual('inconclusive',d.findings(r)[0]['finding'])
 def test_measured_strong_reuse_passes(self):
  r=[{'stage':'direct','label':x,'http_status':200,'has_final_text':True,'reuse_ratio':.99} for x in ['follow-up','after-unrelated']];self.assertEqual('reuse-retained',d.findings(r)[0]['finding'])
 def test_other_resident_model_blocks(self):
  with patch.object(d,'running_models',return_value={'other/model':{}}),self.assertRaisesRegex(RuntimeError,'Other models'):d.protect_working_model(None,self.cf())
 def test_absent_test_model_blocks_loading(self):
  with patch.object(d,'running_models',return_value={}),self.assertRaisesRegex(RuntimeError,'not already resident'):d.protect_working_model(None,self.cf())
 def test_only_test_resident_is_allowed(self):
  with patch.object(d,'running_models',return_value={'test/model':{}}):self.assertEqual({'test/model':{}},d.protect_working_model(None,self.cf()))
 def test_capacity_includes_output_reserve(self):
  f=Fake(100);r=d.prompt_budget(f,{'messages':[],'max_tokens':128},self.cf(),{'slots':[{'n_ctx':200}]});self.assertFalse(r['fits']);self.assertEqual(228,r['required_tokens']);self.assertNotIn('PRIVATE_SYNTHETIC_PROMPT',json.dumps(r));self.assertTrue(all('/chat/' not in p for p in f.paths))
 def test_capacity_boundary_equality(self):
  r=d.prompt_budget(Fake(100),{'messages':[],'max_tokens':128},self.cf(),{'slots':[{'n_ctx':228}]});self.assertTrue(r['fits'])
 def test_minimum_slot_used(self):
  r=d.prompt_budget(Fake(100),{'messages':[],'max_tokens':128},self.cf(),{'slots':[{'n_ctx':300},{'n_ctx':200}]});self.assertEqual(200,r['minimum_slot_context']);self.assertFalse(r['fits'])
 def test_missing_capacity_is_unknown(self):
  r=d.prompt_budget(Fake(100),{'messages':[],'max_tokens':128},self.cf(),{'slots':[]});self.assertIsNone(r['fits'])
 def test_oversized_request_blocked_before_inference(self):
  cf=dict(self.cf(),isolation='endpoint');f=Fake(300)
  with tempfile.TemporaryDirectory() as td,patch.object(d,'snapshot',return_value={'slots':[{'n_ctx':200}]}):
   report={'run_id':'safe-test','requests':[]}
   with self.assertRaisesRegex(RuntimeError,'exceeds measured'):d.test_sequence(f,f,cf,'direct',Path(td),report,d.time.monotonic()+10)
   self.assertEqual([],report['requests']);self.assertFalse(any('/chat/completions' in p for p in f.paths));self.assertFalse(json.loads((Path(td)/'report.json').read_text())['prompt_budgets'][0]['fits'])
 def test_long_unknown_tokenizer_stops_before_inference(self):
  cf=dict(self.cf(),isolation='endpoint',long_run=True);f=Fake()
  with tempfile.TemporaryDirectory() as td,patch.object(d,'snapshot',return_value={'slots':[{'n_ctx':1048576}]}),patch.object(d,'prompt_budget',return_value={'evidence':'unavailable'}),self.assertRaisesRegex(RuntimeError,'requires measured'):
   d.test_sequence(f,f,cf,'direct',Path(td),{'run_id':'safe-test','requests':[]},d.time.monotonic()+10)
  self.assertEqual([],f.paths)
 def test_busy_slot_stops_before_tokenizing(self):
  cf=dict(self.cf(),isolation='endpoint');f=Fake()
  with tempfile.TemporaryDirectory() as td,patch.object(d,'snapshot',return_value={'slots':[{'n_ctx':1048576,'is_processing':True}]}),self.assertRaisesRegex(RuntimeError,'became busy'):
   d.test_sequence(f,f,cf,'direct',Path(td),{'run_id':'safe-test','requests':[]},d.time.monotonic()+10)
  self.assertEqual([],f.paths)
 def test_large_tokenizer_limit_is_bounded(self):
  class Recording(Fake):
   def call(self,path,body=None,*args,**kwargs):
    self.last_limit=kwargs.get('max_response_bytes');return super().call(path,body,*args,**kwargs)
  f=Recording();d.prompt_budget(f,{'messages':[],'max_tokens':128},self.cf(),{'slots':[{'n_ctx':300}]});self.assertEqual(8*1024*1024,f.last_limit)
 def test_invalid_response_limits_fail_before_io(self):
  c=d.Client('http://127.0.0.1:1','',1)
  for n in [0,True,17*1024*1024]:
   with self.assertRaises(ValueError):c.call('/tokenize',max_response_bytes=n)
 def test_oversized_cache_warning_preserves_numeric_evidence(self):
  e=d.log_event('prompt state size 12000.125 MiB exceeds cache size limit 8192.000 MiB, skipping SECRET')
  self.assertEqual('oversized-cache-state',e['kind']);self.assertEqual(12000.125,e['state_mib']);self.assertEqual(8192,e['limit_mib']);self.assertNotIn('SECRET',json.dumps(e))
 def test_cache_eviction_warning_preserves_numeric_evidence(self):
  e=d.log_event('making room for prompt cache entry, removing oldest entry (size = 7000.500 MiB)')
  self.assertEqual('cache-entry-evicted',e['kind']);self.assertEqual(7000.5,e['state_mib'])
 def test_budget_reduction_warning_preserves_numeric_evidence(self):
  e=d.log_event('cache size limit reduced to 2048.000 MiB')
  self.assertEqual('cache-budget-reduced',e['kind']);self.assertEqual(2048,e['limit_mib'])
 def test_actual_http_response_above_two_mib(self):
  from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
  import threading
  raw=json.dumps({'padding':'x'*(3*1024*1024)}).encode()
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_GET(self):
    self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers()
    try:self.wfile.write(raw)
    except (BrokenPipeError,ConnectionResetError):pass
  server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:
   c=d.Client('http://127.0.0.1:'+str(server.server_port),'',2)
   with self.assertRaisesRegex(ValueError,'Response exceeded'):c.call('/tokenize')
   r=c.call('/tokenize',max_response_bytes=8*1024*1024);self.assertEqual(3*1024*1024,len(r['data']['padding']))
  finally:server.shutdown();server.server_close();thread.join(timeout=3)
if __name__=='__main__':unittest.main()
