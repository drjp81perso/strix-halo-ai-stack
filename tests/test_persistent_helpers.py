import copy,importlib.util,shlex,unittest
from pathlib import Path
s=importlib.util.spec_from_file_location('m',Path(__file__).resolve().parents[1]/'scripts/migrate-persistent-helpers.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Tests(unittest.TestCase):
 def base(self):return {'apiKeys':['PRIVATE_TEST_KEY'],'models':{'large':{'cmd':'admit-run 7 4 -- llama-server --ctx-size 1048576 --fit-ctx 16384','ttl':3600},'helper':{'cmd':'admit-run 7 4 -- llama-server --ctx-size 262144 --fit-ctx 16384 --cache-ram 8192','ttl':3600}},'routing':{'router':{'use':'group','settings':{'groups':{'heavy':{'swap':True,'exclusive':True,'members':['large','helper']}}}}},'hooks':{'on_startup':{'preload':['large']}}}
 def test_large_untouched(self):
  b=self.base();r,s=m.migrate(b,['helper']);self.assertEqual(b['models']['large'],r['models']['large']);self.assertTrue(s['nonhelper_model_definitions_preserved'])
 def test_input_untouched(self):
  b=self.base();original=copy.deepcopy(b);m.migrate(b,['helper']);self.assertEqual(original,b)
 def test_persistent_nonexclusive_group(self):
  r,_=m.migrate(self.base(),['helper']);g=r['routing']['router']['settings']['groups'];self.assertEqual(['large'],g['heavy']['members']);self.assertEqual({'persistent':True,'swap':False,'exclusive':False,'members':['helper']},g['local-helpers-persistent'])
 def test_exact_budget_flags(self):
  r,_=m.migrate(self.base(),['helper']);w=shlex.split(r['models']['helper']['cmd']);self.assertEqual('65536',w[w.index('--ctx-size')+1]);self.assertEqual('65536',w[w.index('--fit-ctx')+1]);self.assertEqual('512',w[w.index('--cache-ram')+1]);self.assertEqual(1,w.count('--ctx-size'))
 def test_admission_preserved(self):
  r,_=m.migrate(self.base(),['helper']);self.assertEqual(['admit-run','7','4','--'],shlex.split(r['models']['helper']['cmd'])[:4])
 def test_preload_and_ttl(self):
  r,_=m.migrate(self.base(),['helper']);self.assertEqual(0,r['models']['helper']['ttl']);self.assertEqual(['large','helper'],r['hooks']['on_startup']['preload'])
 def test_matrix_refused(self):
  b=self.base();b['routing']['router']['use']='matrix'
  with self.assertRaises(ValueError):m.migrate(b,['helper'])
 def test_missing_model_refused(self):
  with self.assertRaises(ValueError):m.migrate(self.base(),['wrong'])
 def test_shell_script_refused(self):
  b=self.base();b['models']['helper']['cmd']='llama-server --ctx-size 1 && echo wrong'
  with self.assertRaises(ValueError):m.migrate(b,['helper'])
 def test_ambiguous_nonhelper_routing_refused(self):
  b=self.base();b['models']['other']={'cmd':'llama-server'}
  with self.assertRaises(ValueError):m.migrate(b,['helper'])
 def test_summary_has_no_credentials(self):
  import json
  r,s=m.migrate(self.base(),['helper']);self.assertEqual(['PRIVATE_TEST_KEY'],r['apiKeys']);self.assertNotIn('PRIVATE_TEST_KEY',json.dumps(s))
 def test_idempotent_group(self):
  r,_=m.migrate(self.base(),['helper']);again,_=m.migrate(r,['helper']);self.assertEqual(r,again)
 def test_minimal_config_preserves_default_large_group(self):
  b=self.base();del b['routing'];r,_=m.migrate(b,['helper']);self.assertEqual(['large'],r['routing']['router']['settings']['groups']['existing-models']['members'])
 def test_untrusted_launcher_refused(self):
  b=self.base();b['models']['helper']['cmd']='echo llama-server --ctx-size 262144'
  with self.assertRaises(ValueError):m.migrate(b,['helper'])
 def test_null_capabilities_normalized(self):
  b=self.base();b['models']['helper']['capabilities']=None;r,_=m.migrate(b,['helper']);self.assertEqual(65536,r['models']['helper']['capabilities']['context'])
 def test_absolute_binary_is_supported(self):
  b=self.base();b['models']['helper']['cmd']='/usr/bin/llama-server --ctx-size 262144';r,_=m.migrate(b,['helper']);self.assertIn('--ctx-size 65536',r['models']['helper']['cmd'])
if __name__=='__main__':unittest.main()
