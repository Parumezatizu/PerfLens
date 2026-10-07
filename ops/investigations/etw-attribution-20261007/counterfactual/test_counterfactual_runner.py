import importlib.util
import unittest
import os
from unittest.mock import Mock, patch
from pathlib import Path
s=importlib.util.spec_from_file_location('runner',Path(__file__).with_name('run_counterfactual_baseline.py'))
r=importlib.util.module_from_spec(s)
with patch.dict(os.environ,{'LOCALAPPDATA':'test-only'}):s.loader.exec_module(r)
class RunnerGuards(unittest.TestCase):
 def test_marker_write_failure_still_cleans(self):
  ctrl=Mock();ctrl.__truediv__=Mock(return_value=Mock());ctrl.__truediv__.return_value.write_text.side_effect=OSError('marker failed')
  with patch.object(r,'cleanup_owned') as cleanup:
   with self.assertRaisesRegex(OSError,'marker failed'):r.signal_and_cleanup(ctrl,None,None,'new-owned',{})
   cleanup.assert_called_once_with(None,None,'new-owned',{})
 def test_query_failure_is_unknown(self):
  with patch.object(r.subprocess,'run',return_value=Mock(returncode=5,stdout=b'')):
   with self.assertRaisesRegex(RuntimeError,'query failed'):r.logger('new-owned')
 def test_first_child_failure_does_not_skip_other_cleanup(self):
  work=Mock();pm=Mock();work.poll.return_value=None;pm.poll.return_value=None
  work.wait.side_effect=TimeoutError('work wait timed out')
  with patch.object(r,'logger',return_value={'found':True}),patch.object(r.subprocess,'run',return_value=Mock(returncode=0)) as stop:
   with self.assertRaisesRegex(RuntimeError,'cleanup incomplete'):r.cleanup_owned(work,pm,'new-owned',{})
   pm.terminate.assert_called_once();pm.wait.assert_called_once();self.assertEqual(stop.call_args.args[0][-1],'new-owned')
 def test_failed_query_never_stops_logger(self):
  with patch.object(r,'logger',side_effect=RuntimeError('query failed')),patch.object(r.subprocess,'run') as stop:
   with self.assertRaisesRegex(RuntimeError,'query failed'):r.cleanup_owned(None,None,'new-owned',{})
   stop.assert_not_called()
 def test_nonzero_stop_is_failure(self):
  with patch.object(r,'logger',return_value={'found':True}),patch.object(r.subprocess,'run',return_value=Mock(returncode=5)):
   with self.assertRaisesRegex(RuntimeError,'stop failed'):r.cleanup_owned(None,None,'new-owned',{})
if __name__=='__main__':unittest.main()
