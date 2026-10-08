import importlib.util
import unittest
import os
import tempfile
from unittest.mock import Mock, patch
from pathlib import Path
s=importlib.util.spec_from_file_location('runner',Path(__file__).with_name('run_counterfactual_baseline.py'))
r=importlib.util.module_from_spec(s)
with patch.dict(os.environ,{'LOCALAPPDATA':'test-only'}):s.loader.exec_module(r)
class RunnerGuards(unittest.TestCase):
 def test_marker_write_failure_still_cleans(self):
  ctrl=Mock();ctrl.__truediv__=Mock(return_value=Mock());ctrl.__truediv__.return_value.write_text.side_effect=OSError('marker failed')
  with patch.object(r,'cleanup_owned') as cleanup:
   with self.assertRaisesRegex(OSError,'marker failed'):r.signal_and_cleanup(ctrl,None,None,'new-owned',{},False)
   cleanup.assert_called_once_with(None,None,'new-owned',{},False)
 def test_query_failure_is_unknown(self):
  with patch.object(r.subprocess,'run',return_value=Mock(returncode=5,stdout=b'')):
   with self.assertRaisesRegex(RuntimeError,'query failed'):r.logger('new-owned')
 def test_first_child_failure_does_not_skip_other_cleanup(self):
  work=Mock();pm=Mock();work.poll.return_value=None;pm.poll.return_value=None
  work.wait.side_effect=TimeoutError('work wait timed out')
  with patch.object(r,'logger',return_value={'found':True}),patch.object(r.subprocess,'run',return_value=Mock(returncode=0,stdout=b'',stderr=b'')) as stop:
   with self.assertRaisesRegex(RuntimeError,'cleanup incomplete'):r.cleanup_owned(work,pm,'new-owned',{},True)
   pm.terminate.assert_called_once();pm.wait.assert_called_once();self.assertEqual(stop.call_args.args[0][-1],'new-owned')
 def test_failed_query_never_stops_logger(self):
  with patch.object(r,'logger',side_effect=RuntimeError('query failed')),patch.object(r.subprocess,'run') as stop:
   with self.assertRaisesRegex(RuntimeError,'query failed'):r.cleanup_owned(None,None,'new-owned',{})
   stop.assert_not_called()
 def test_nonzero_stop_is_failure(self):
  with patch.object(r,'logger',return_value={'found':True}),patch.object(r.subprocess,'run',return_value=Mock(returncode=5,stdout=b'',stderr=b'')):
   with self.assertRaisesRegex(RuntimeError,'stop failed'):r.cleanup_owned(None,None,'new-owned',{},True)
 def test_collision_logger_is_never_stopped_without_confirmed_ownership(self):
  record={}
  with patch.object(r,'logger',return_value={'found':True}),patch.object(r.subprocess,'run') as stop:
   r.cleanup_owned(None,None,'colliding-session',record,False)
   stop.assert_not_called()
  self.assertTrue(record['unowned_session_cleanup_skipped'])
 def test_stuck_owned_child_uses_verified_process_tree_termination(self):
  child=Mock();child.pid=123;child.poll.side_effect=[None,None,None,0]
  child.wait.side_effect=[r.subprocess.TimeoutExpired('child',10),None]
  record={}
  with patch.object(r,'logger',return_value={'found':False}),patch.object(r.subprocess,'run',return_value=Mock(returncode=0,stdout=b'terminated',stderr=b'')) as kill:
   r.cleanup_owned(child,None,'owned-session',record,False)
   self.assertEqual(kill.call_args.args[0],['taskkill.exe','/PID','123','/T','/F'])
  self.assertTrue(record['workload_terminate_timeout'])
  self.assertEqual(record['workload_tree_kill_rc'],0)
 def test_terminate_error_still_uses_process_tree_termination(self):
  child=Mock();child.pid=456;child.poll.side_effect=[None,None,0]
  child.terminate.side_effect=OSError('terminate failed')
  child.wait.side_effect=[r.subprocess.TimeoutExpired('child',10),None]
  record={}
  with patch.object(r,'logger',return_value={'found':False}),patch.object(r.subprocess,'run',return_value=Mock(returncode=0,stdout=b'',stderr=b'')) as kill:
   r.cleanup_owned(child,None,'owned-session',record,False)
   self.assertEqual(kill.call_args.args[0],['taskkill.exe','/PID','456','/T','/F'])
  self.assertEqual(record['workload_terminate_error'],'terminate failed')
  self.assertEqual(record['workload_tree_kill_rc'],0)
 def test_duplicate_variant_list_is_rejected_before_output_creation(self):
  with tempfile.TemporaryDirectory() as temp:
   output=Path(temp)/'cohort'
   with self.assertRaisesRegex(ValueError,'unique subset'):r.run_variants(output,['standard1','standard1'])
   self.assertFalse(output.exists())
if __name__=='__main__':unittest.main()
