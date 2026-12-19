"""Foreground lifetime, cancellation and packaging; Java is mocked here."""
import sys
import threading
from types import SimpleNamespace
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from src.exceptions import TranslationCancelledError
from src.translation_foreground import TranslationForegroundGuard


class ForegroundGuardTests(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        self.service = Mock()
        self.service.getState.return_value = 'running'
        self.context = object()
        self.activity = Mock()
        self.activity.getApplicationContext.return_value = self.context
        self.jnius = SimpleNamespace(autoclass=Mock(side_effect=lambda name:
            SimpleNamespace(mActivity=self.activity) if name.endswith('PythonActivity') else self.service))
        self.patch = patch.dict(sys.modules, {'jnius': self.jnius})
        self.patch.start(); self.addCleanup(self.patch.stop)
        self.guard = TranslationForegroundGuard(self.cancel, enabled=True, timeout=.1)
        self.addCleanup(self.guard.close)

    def test_native_begin_has_only_context_and_token_and_cleanup_stops_watcher(self):
        self.guard.start()
        self.service.begin.assert_called_once_with(self.context, self.guard.token)
        with self.guard:
            self.assertTrue(self.guard._watcher.is_alive())
        self.assertFalse(self.guard._watcher.is_alive())
        self.service.finish.assert_called_once_with(self.context, self.guard.token)
        self.assertFalse(self.cancel.is_set())
        self.guard.close()
        self.service.finish.assert_called_once()

    def test_desktop_never_imports_jnius_or_starts_threads(self):
        guard = TranslationForegroundGuard(self.cancel)
        guard.start()
        with guard:
            self.assertIsNone(guard._watcher)
        self.jnius.autoclass.assert_not_called()

    def test_no_activity_and_start_failure_do_not_own_a_native_service(self):
        self.activity = None
        with self.assertRaises(RuntimeError): self.guard.start()
        self.service.begin.assert_not_called()
        self.activity = Mock()
        self.service.begin.side_effect = RuntimeError('fixture')
        with self.assertRaises(RuntimeError): self.guard.start()
        self.guard.close()
        self.service.finish.assert_not_called()

    def test_worker_waits_for_running_before_entering(self):
        self.service.getState.side_effect = ['starting', 'starting', 'running']
        self.guard.timeout = 1
        self.guard.start()
        with self.guard:
            self.assertEqual(self.service.getState.call_count, 3)

    def test_start_timeout_failure_and_cancel_all_leave_no_watcher(self):
        for state, cancelled, error in [('starting', False, RuntimeError),
                                        ('failed', False, RuntimeError),
                                        ('running', True, TranslationCancelledError)]:
            with self.subTest(state=state, cancelled=cancelled):
                guard = TranslationForegroundGuard(self.cancel, enabled=True, timeout=0)
                self.service.getState.return_value = state
                guard.start()
                if cancelled: self.cancel.set()
                try:
                    with self.assertRaises(error): guard.__enter__()
                    self.assertIsNone(guard._watcher)
                finally:
                    guard.close()
                    self.cancel.clear()
        self.assertEqual(self.service.finish.call_count, 3)

    def test_service_loss_timeout_and_jni_failure_cancel_the_translation(self):
        for state in ('stopped', 'timeout', 'jni-error'):
            with self.subTest(state=state):
                guard = TranslationForegroundGuard(self.cancel, enabled=True)
                self.service.getState.side_effect = None
                self.service.getState.return_value = 'running'
                guard.start(); guard.__enter__()
                if state == 'jni-error':
                    self.service.getState.side_effect = RuntimeError('fixture')
                else:
                    self.service.getState.return_value = state
                try:
                    self.assertTrue(self.cancel.wait(2))
                    self.assertIn('süre sınırı' if state == 'timeout' else 'servisi durdu', guard.failure)
                finally:
                    guard.close(); self.cancel.clear()


class ForegroundManifestTests(unittest.TestCase):
    def test_compose_manifest_declares_foreground_and_job_services_safely(self):
        manifest = Path(__file__).resolve().parents[1] / "android_app/app/src/main/AndroidManifest.xml"
        root = ET.parse(manifest).getroot()
        ns = "{http://schemas.android.com/apk/res/android}"
        services = {s.get(ns + "name"): s for s in root.findall("./application/service")}
        fg = services.get("org.emt.background.TranslationForegroundService")
        self.assertIsNotNone(fg)
        self.assertEqual(fg.get(ns + "exported"), "false")
        self.assertEqual(fg.get(ns + "foregroundServiceType"), "dataSync")
        job = services.get("org.emt.background.UpdateCheckJobService")
        self.assertIsNotNone(job)
        self.assertEqual(job.get(ns + "exported"), "false")
        self.assertEqual(job.get(ns + "permission"), "android.permission.BIND_JOB_SERVICE")

        app = root.find("./application")
        self.assertEqual(app.get(ns + "allowBackup"), "false")
        self.assertEqual(app.get(ns + "usesCleartextTraffic"), "false")
        self.assertEqual(app.get(ns + "dataExtractionRules"), "@xml/data_extraction_rules")

        rules = Path(__file__).resolve().parents[1] / "android_app/app/src/main/res/xml/data_extraction_rules.xml"
        rules_text = rules.read_text(encoding="utf-8")
        self.assertIn("emt-data/gemini_api_key.enc", rules_text)
        self.assertIn("emt-data/logs/", rules_text)
