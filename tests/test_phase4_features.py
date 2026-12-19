"""Faz 4 yeni ürün özellikleri için testler: Arc Omnibus EPUB, Okundu, Dahili Okuyucu, Sözlük Yedek, Kota Özeti."""

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

from src.checkpoint import TranslationState
from src.epub_builder import build_arc_omnibus_epub
from src.glossary import Glossary
from src.read_status import ReadStatusStore


class Phase4CoreFeaturesTests(unittest.TestCase):
    def test_build_arc_omnibus_epub_sorts_chapters_and_embeds_cover(self):
        with tempfile.TemporaryDirectory() as tmp:
            cover = Path(tmp) / "cover.jpg"
            cover.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32)
            s2 = TranslationState(
                arc_number=10,
                chapter_id="arc10_chapter2",
                chapter_key="2",
                source_type="syosetu",
                arc_title="Arc 10: Aslan Kralın Ülkesi",
                translated_chapter_title="Bölüm 2: İkinci Adım",
                total_paragraphs=1,
                current_index=1,
                original_paragraphs=["p2"],
                translated_paragraphs=["İkinci bölüm metni."],
                status="completed",
                title_status="completed",
                text_status="completed",
            )
            s1 = TranslationState(
                arc_number=10,
                chapter_id="arc10_chapter1",
                chapter_key="1",
                source_type="syosetu",
                arc_title="Arc 10: Aslan Kralın Ülkesi",
                translated_chapter_title="Bölüm 1: İlk Adım",
                total_paragraphs=1,
                current_index=1,
                original_paragraphs=["p1"],
                translated_paragraphs=["Birinci bölüm metni."],
                status="completed",
                title_status="completed",
                text_status="completed",
            )
            out = build_arc_omnibus_epub(
                [s2, s1],
                output_dir=tmp,
                arc_number=10,
                source_type="syosetu",
                cover_path=str(cover),
            )
            self.assertTrue(Path(out).is_file())
            with zipfile.ZipFile(out, "r") as zf:
                nav = zf.read("OEBPS/nav.xhtml").decode("utf-8")
                self.assertLess(nav.index("İlk Adım"), nav.index("İkinci Adım"))
                self.assertIn("OEBPS/cover.jpg", zf.namelist())

    def test_read_status_store_and_library_badge(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReadStatusStore(Path(tmp))
            self.assertFalse(store.is_read("arc10_chapter1"))
            self.assertTrue(store.toggle_read("arc10_chapter1"))
            self.assertTrue(store.is_read("arc10_chapter1"))
            self.assertFalse(store.toggle_read("arc10_chapter1"))
            store.set_read("arc10_chapter1", True)
            self.assertEqual(store.get_read_ids(), {"arc10_chapter1"})

    def test_glossary_export_and_import_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "g.json"
            base.write_text('{"characters": {"Subaru": "Subaru"}}', encoding="utf-8")
            dir_a = Path(tmp) / "a"
            dir_b = Path(tmp) / "b"
            backup = Path(tmp) / "backup.json"
            gl_a = Glossary(str(base), user_dir=dir_a)
            gl_a.add_user_term("Halibel", "Halibel")
            gl_a.add_user_term("Chaosflame", "Kaosalevi")
            exported = gl_a.export_user_terms_json(backup)
            self.assertEqual(exported, 2)

            gl_b = Glossary(str(base), user_dir=dir_b)
            imported = gl_b.import_user_terms_json(backup)
            self.assertEqual(imported, 2)
            self.assertEqual(gl_b.user_custom_terms.get("Chaosflame"), "Kaosalevi")

    def test_open_epub_file_starts_direct_action_view_without_create_chooser(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from src.android_notify import AndroidBackgroundManager

        with tempfile.TemporaryDirectory() as tmp:
            epub = Path(tmp) / "ReZero_Arc10_Chap48.epub"
            epub.write_bytes(b"PK\x03\x04demo")

            started_intents = []
            chooser_called = []

            class FakeIntent:
                ACTION_VIEW = "android.intent.action.VIEW"

                def __init__(self, action):
                    self.action = action
                    self.data = None
                    self.mime = None
                    self.flags = 0

                def setDataAndType(self, uri, mime):
                    self.data = uri
                    self.mime = mime

                def addFlags(self, flags):
                    self.flags |= flags

                @staticmethod
                def createChooser(intent, title):
                    chooser_called.append((intent, title))
                    return intent

            fake_activity = SimpleNamespace(
                startActivity=lambda intent: started_intents.append(intent),
                getContentResolver=lambda: SimpleNamespace(
                    query=lambda *a, **kw: SimpleNamespace(
                        moveToFirst=lambda: True,
                        getLong=lambda idx: 42,
                        close=lambda: None,
                    )
                ),
                getPackageName=lambda: "org.emt.test",
            )
            classes = {
                "org.kivy.android.PythonActivity": SimpleNamespace(mActivity=fake_activity),
                "android.content.Intent": FakeIntent,
                "android.net.Uri": SimpleNamespace(parse=lambda s: s),
                "java.lang.String": lambda s: s,
                "android.os.Build$VERSION": SimpleNamespace(SDK_INT=34),
                "android.provider.MediaStore$Downloads": SimpleNamespace(EXTERNAL_CONTENT_URI="content://downloads"),
                "android.provider.MediaStore$MediaColumns": SimpleNamespace(
                    _ID="_id", DISPLAY_NAME="_display_name", RELATIVE_PATH="relative_path"
                ),
                "android.content.ContentUris": SimpleNamespace(withAppendedId=lambda u, i: f"{u}/{i}"),
            }
            fake_jnius = SimpleNamespace(autoclass=lambda name: classes[name])

            mgr = AndroidBackgroundManager()
            mgr.is_android = True
            mgr._context = fake_activity
            mgr._init_android_handles = lambda: True
            with patch.dict(sys.modules, {"jnius": fake_jnius}):
                ok, msg = mgr.open_epub_file(str(epub))

            self.assertTrue(ok, msg)
            self.assertEqual(len(started_intents), 1)
            self.assertEqual(started_intents[0].action, FakeIntent.ACTION_VIEW)
            self.assertEqual(chooser_called, [])

    def test_share_file_android_casts_parcelable_sets_clipdata_and_stages_images(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from src.android_notify import AndroidBackgroundManager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files_dir = root / "files"
            cache_dir = root / "cache"
            out_dir = files_dir / "emt-data" / "output"
            out_dir.mkdir(parents=True, exist_ok=True)
            cache_dir.mkdir(parents=True, exist_ok=True)

            private_epub = out_dir / "ReZero_WCT_Arc9_Chap23.epub"
            private_epub.write_bytes(b"PK\x03\x04epub")
            external_epub = root / "External_Arc10_Chap1.epub"
            external_epub.write_bytes(b"PK\x03\x04ext")
            cached_img = root / "a1b2c3d4.jpg"
            cached_img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)

            started_intents = []
            cast_calls = []
            clip_calls = []
            chooser_calls = []

            class FakeIntent:
                ACTION_SEND = "android.intent.action.SEND"
                ACTION_VIEW = "android.intent.action.VIEW"
                EXTRA_STREAM = "android.intent.extra.STREAM"
                FLAG_GRANT_READ_URI_PERMISSION = 1
                FLAG_ACTIVITY_NEW_TASK = 268435456

                def __init__(self, action):
                    self.action = action
                    self.mime = None
                    self.extras = {}
                    self.clip_data = None
                    self.flags = 0
                    self.data = None

                def setType(self, mime):
                    self.mime = mime

                def setDataAndType(self, uri, mime):
                    self.data = uri
                    self.mime = mime

                def putExtra(self, key, value):
                    self.extras[key] = value

                def setClipData(self, clip):
                    self.clip_data = clip

                def addFlags(self, flags):
                    self.flags |= flags

                @staticmethod
                def createChooser(intent, title):
                    chooser_calls.append((intent, title))
                    wrapped = FakeIntent("android.intent.action.CHOOSER")
                    wrapped.target_intent = intent
                    wrapped.title = title
                    return wrapped

            def fake_cast(java_type, value):
                cast_calls.append((java_type, value))
                return ("CAST", java_type, value)

            def fake_new_raw_uri(label, uri):
                clip_calls.append((label, uri))
                return ("CLIP", label, uri)

            fake_activity = SimpleNamespace(
                startActivity=lambda intent: started_intents.append(intent),
                getPackageName=lambda: "org.emt.test",
                getFilesDir=lambda: SimpleNamespace(getAbsolutePath=lambda: str(files_dir)),
                getCacheDir=lambda: SimpleNamespace(getAbsolutePath=lambda: str(cache_dir)),
            )
            classes = {
                "org.kivy.android.PythonActivity": SimpleNamespace(mActivity=fake_activity),
                "android.content.Intent": FakeIntent,
                "android.net.Uri": SimpleNamespace(parse=lambda s: s),
                "android.content.ClipData": SimpleNamespace(newRawUri=fake_new_raw_uri),
                "java.lang.String": lambda s: s,
                "android.os.Build$VERSION": SimpleNamespace(SDK_INT=28),
                "android.os.Environment": SimpleNamespace(
                    DIRECTORY_DOWNLOADS="Download",
                    getExternalStoragePublicDirectory=lambda _d: SimpleNamespace(
                        getAbsolutePath=lambda: str(root / "public_dl")
                    ),
                ),
            }
            fake_jnius = SimpleNamespace(autoclass=lambda name: classes[name], cast=fake_cast)

            mgr = AndroidBackgroundManager()
            mgr.is_android = True
            mgr._context = fake_activity
            mgr._init_android_handles = lambda: True

            with patch.dict(sys.modules, {"jnius": fake_jnius}):
                ok1, msg1 = mgr.share_file(
                    str(private_epub),
                    mime_type="application/epub+zip",
                    title="EPUB Paylaş",
                    display_name=private_epub.name,
                )
                ok2, msg2 = mgr.share_file(
                    str(external_epub),
                    mime_type="application/epub+zip",
                    title="Harici EPUB",
                )
                ok3, msg3 = mgr.share_file(
                    str(cached_img),
                    mime_type="image/jpeg",
                    title="Paylaş: Cilt 44",
                    display_name="Vol44_02.webp",
                )
                ok_view, msg_view = mgr.open_epub_file(str(private_epub))

            self.assertTrue(ok1, msg1)
            self.assertTrue(ok2, msg2)
            self.assertTrue(ok3, msg3)
            self.assertTrue(ok_view, msg_view)
            self.assertEqual(len(started_intents), 4)

            chooser1 = started_intents[0]
            self.assertEqual(chooser1.action, "android.intent.action.CHOOSER")
            self.assertEqual(chooser1.title, ("CAST", "java.lang.CharSequence", "EPUB Paylaş"))
            self.assertTrue(chooser1.flags & FakeIntent.FLAG_GRANT_READ_URI_PERMISSION)
            send1 = chooser1.target_intent
            self.assertEqual(
                send1.extras[FakeIntent.EXTRA_STREAM],
                ("CAST", "android.os.Parcelable", "content://org.emt.test.epubprovider/output/ReZero_WCT_Arc9_Chap23.epub"),
            )
            self.assertTrue(send1.flags & FakeIntent.FLAG_GRANT_READ_URI_PERMISSION)
            self.assertEqual(
                send1.clip_data,
                ("CLIP", ("CAST", "java.lang.CharSequence", "ReZero_WCT_Arc9_Chap23.epub"), "content://org.emt.test.epubprovider/output/ReZero_WCT_Arc9_Chap23.epub"),
            )

            send2 = started_intents[1].target_intent
            self.assertIn(
                "content://org.emt.test.epubprovider/share/External_Arc10_Chap1.epub",
                send2.extras[FakeIntent.EXTRA_STREAM][2],
            )
            self.assertTrue((cache_dir / "emt-share" / "External_Arc10_Chap1.epub").is_file())

            send3 = started_intents[2].target_intent
            self.assertEqual(
                send3.extras[FakeIntent.EXTRA_STREAM][2],
                "content://org.emt.test.epubprovider/share/Vol44_02.jpg",
            )
            self.assertTrue((cache_dir / "emt-share" / "Vol44_02.jpg").is_file())

            self.assertEqual(started_intents[3].action, FakeIntent.ACTION_VIEW)
            self.assertEqual(
                started_intents[3].data,
                "content://org.emt.test.epubprovider/output/ReZero_WCT_Arc9_Chap23.epub",
            )

if __name__ == "__main__":
    unittest.main()
