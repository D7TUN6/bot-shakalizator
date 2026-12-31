import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

_TEMP = tempfile.mkdtemp(prefix="shakalizator-test-")
os.environ.setdefault("BOT_TOKEN", "test-token")
os.environ["SHAKALIZATOR_TEMP_DIR"] = str(Path(_TEMP) / "tmp")
os.environ["SHAKALIZATOR_DATA_DIR"] = str(Path(_TEMP) / "data")

from src import config  # noqa: E402
from src.db import Database  # noqa: E402
from src.effects import HiFiManualParams, photo_gamut  # noqa: E402
from src.handlers import AppState, ProcessingTracker  # noqa: E402
from src.i18n import _load_lang, t  # noqa: E402
from src.ui import (  # noqa: E402
    MediaConfig,
    parse_bitrate,
    supports_aac_flanger,
    supports_chew,
    supports_dtunizer,
    supports_hifi,
    supports_sstv,
    supports_vol5000,
)


class ConfigTests(unittest.TestCase):
    def test_level_endpoints(self):
        self.assertEqual(config.level_to_t(1), 0.0)
        self.assertEqual(config.level_to_t(10), 1.0)

    def test_clamp(self):
        self.assertEqual(config.clamp(5, 1, 3), 3)
        self.assertEqual(config.clamp(0, 1, 3), 1)

    def test_safe_name_strips_unsafe_characters(self):
        self.assertEqual(config.safe_name("../../etc/passwd", "photo"), "passwd.jpg")
        self.assertEqual(config.safe_name("", "audio"), "audio.mp3")

    def test_src_suffix_keeps_known_extension(self):
        self.assertEqual(config.src_suffix("clip.MKV", "video"), ".mkv")
        self.assertEqual(config.src_suffix("noext", "video"), ".mp4")

    def test_admin_lookup(self):
        class User:
            def __init__(self, user_id, username):
                self.id = user_id
                self.username = username

        self.assertTrue(config.is_admin(User(1, "d7tun6")))
        self.assertTrue(config.is_admin(User(1, "@D7TUN6")))
        self.assertFalse(config.is_admin(User(1, "someone")))
        self.assertFalse(config.is_admin(None))


class LocaleTests(unittest.TestCase):
    def test_all_locales_have_the_same_keys(self):
        base = set(_load_lang("en"))
        self.assertTrue(base)
        for lang in ("be", "de", "fr", "it", "nl", "ru", "uk"):
            self.assertEqual(set(_load_lang(lang)), base, lang)

    def test_fallback_to_english(self):
        self.assertEqual(t("already_processing", "en"), "already processing, wait a bit")
        self.assertNotEqual(t("no_such_key", "de"), "")


class ProcessingTests(unittest.TestCase):
    def test_lock_blocks_until_finish(self):
        tracker = ProcessingTracker()
        token = tracker.begin(7, "process", now=100.0)
        self.assertIsNotNone(token)
        self.assertIsNone(tracker.begin(7, "process", now=101.0))
        self.assertEqual(tracker.active(7, now=101.0)["label"], "process")
        tracker.finish(7, token)
        self.assertIsNone(tracker.active(7, now=102.0))
        self.assertIsNotNone(tracker.begin(7, "process", now=102.0))

    def test_stale_lock_does_not_block_the_user(self):
        tracker = ProcessingTracker()
        tracker.stale_after = 10.0
        old = tracker.begin(7, "old", now=0.0)
        self.assertIsNotNone(old)
        self.assertIsNone(tracker.active(7, now=11.0))
        new = tracker.begin(7, "new", now=11.0)
        self.assertIsNotNone(new)
        self.assertNotEqual(old, new)

    def test_late_finish_does_not_release_a_newer_job(self):
        tracker = ProcessingTracker()
        tracker.stale_after = 1.0
        old = tracker.begin(7, "old", now=0.0)
        new = tracker.begin(7, "new", now=2.0)
        tracker.finish(7, old)
        self.assertEqual(tracker.active(7, now=2.5)["token"], new)
        tracker.finish(7, new)
        self.assertIsNone(tracker.active(7, now=3.0))

    def test_duplicate_callback_is_ignored(self):
        state = AppState(None, None, "testbot")
        self.assertFalse(state.duplicate_callback(1, "process"))
        self.assertTrue(state.duplicate_callback(1, "process"))
        self.assertFalse(state.duplicate_callback(1, "sstv"))
        self.assertFalse(state.duplicate_callback(2, "process"))


class UiTests(unittest.TestCase):
    def test_media_config_roundtrip(self):
        original = MediaConfig("/x/src.mp4", "video", "/x", "out.mp4")
        original.level = 7
        original.pix = True
        original.pix_deg = 12
        original.hifi = original.hifi.from_mode("manual", HiFiManualParams(gamma=1.5))
        original.codec = "msvideo1_mp4"
        original.glitch = True
        original.chew = True
        restored = MediaConfig.from_dict(original.to_dict())
        self.assertEqual(restored.level, 7)
        self.assertTrue(restored.pix)
        self.assertEqual(restored.pix_deg, 12)
        self.assertEqual(restored.codec, "msvideo1_mp4")
        self.assertTrue(restored.glitch)
        self.assertTrue(restored.chew)
        self.assertEqual(restored.hifi.mode, "manual")
        self.assertAlmostEqual(restored.hifi.manual_params().gamma, 1.5)

    def test_codec_table_has_expected_outputs(self):
        from src.codecs import CODECS, get_codec

        self.assertEqual(get_codec("msvideo1")["ext"], ".avi")
        self.assertEqual(get_codec("msvideo1_mp4")["ext"], ".mp4")
        self.assertTrue(get_codec("msvideo1_mp4")["wrap_mp4"])
        self.assertEqual(get_codec("unknown")["codec"], "libx264")
        for key, codec in CODECS.items():
            self.assertTrue(codec["ext"].startswith("."), key)
            self.assertTrue(codec["pix_fmt"], key)

    def test_bitrate_parser(self):
        self.assertEqual(parse_bitrate("800k"), "800k")
        self.assertEqual(parse_bitrate("1M"), "1m")
        with self.assertRaises(ValueError):
            parse_bitrate("fast")
        with self.assertRaises(ValueError):
            parse_bitrate("0")

    def test_hifi_lite_mode_roundtrip(self):
        from src.ui import hifi_mode_label

        data = MediaConfig("/x/a.jpg", "photo", "/x", "a.jpg")
        data.hifi = data.hifi.from_mode("lite")
        restored = MediaConfig.from_dict(data.to_dict())
        self.assertTrue(restored.hifi.is_lite())
        self.assertFalse(restored.hifi.is_enhancing())
        self.assertFalse(restored.hifi.is_off())
        self.assertEqual(hifi_mode_label(restored.hifi, "en"), "lite")

    def test_chew_supports_photos_and_audio(self):
        self.assertTrue(supports_chew("photo"))
        self.assertTrue(supports_chew("audio"))
        self.assertTrue(supports_hifi("photo"))
        self.assertFalse(supports_hifi("video"))

    def test_vol5000_supported_media(self):
        self.assertTrue(supports_vol5000("audio"))
        self.assertTrue(supports_vol5000("video"))
        self.assertTrue(supports_vol5000("voice"))
        self.assertFalse(supports_vol5000("photo"))

    def test_aac_flanger_and_dtunizer_media(self):
        self.assertTrue(supports_aac_flanger("audio"))
        self.assertFalse(supports_aac_flanger("voice"))
        self.assertFalse(supports_aac_flanger("photo"))
        self.assertTrue(supports_dtunizer("photo"))
        self.assertTrue(supports_dtunizer("video"))
        self.assertTrue(supports_dtunizer("video_note"))
        self.assertFalse(supports_dtunizer("audio"))

    def test_sstv_media(self):
        self.assertTrue(supports_sstv("photo"))
        self.assertTrue(supports_sstv("video"))
        self.assertTrue(supports_sstv("video_note"))
        self.assertFalse(supports_sstv("audio"))
        self.assertFalse(supports_sstv("voice"))

    def test_aac_flanger_and_dtunizer_roundtrip(self):
        data = MediaConfig("/x/a", "audio", "/x", "a.mp3")
        data.aac_flanger = True
        data.dtunizer = True
        data.sstv = True
        data.sstv_arthouse = True
        restored = MediaConfig.from_dict(data.to_dict())
        self.assertTrue(restored.aac_flanger)
        self.assertTrue(restored.dtunizer)
        self.assertTrue(restored.sstv)
        self.assertTrue(restored.sstv_arthouse)

    def test_vol5000_and_ultra_overrides_roundtrip(self):
        data = MediaConfig("/x/src.mp4", "video", "/x", "out.mp4")
        data.vol5000 = True
        data.crf = 45
        data.qscale = 27
        data.scale_w = 360
        data.scale_h = -2
        data.audio_rate = 8000
        restored = MediaConfig.from_dict(data.to_dict())
        self.assertTrue(restored.vol5000)
        self.assertEqual(restored.crf, 45)
        self.assertEqual(restored.qscale, 27)
        self.assertEqual(restored.scale_w, 360)
        self.assertEqual(restored.scale_h, -2)
        self.assertEqual(restored.audio_rate, 8000)


class SstvTests(unittest.TestCase):
    def test_sstv_limits_chunk_height(self):
        from unittest.mock import patch
        import numpy as np
        from src.media import sstv

        source = np.zeros((97, 64, 3), dtype=np.float32)
        original = sstv._apply_sstv_chunk
        with patch.object(sstv, "_apply_sstv_chunk", wraps=original) as transform:
            result = sstv.apply_sstv_array(source, seed=3)
        self.assertEqual(result.shape, source.shape)
        self.assertEqual(transform.call_count, 4)
        self.assertTrue(all(call.args[0].shape[0] <= sstv.SSTV_CHUNK_ROWS for call in transform.call_args_list))

    def test_sstv_transform_and_arthouse_variant(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is not available")
        from src.media.sstv import apply_sstv_array

        source = np.zeros((24, 32, 3), dtype=np.float32)
        source[..., 0] = 0.8
        source[..., 1] = 0.3
        source[..., 2] = 0.2
        normal = apply_sstv_array(source, arthouse=False, seed=1)
        arthouse = apply_sstv_array(source, arthouse=True, seed=1)
        self.assertEqual(normal.shape, source.shape)
        self.assertEqual(arthouse.shape, source.shape)
        self.assertGreater(float(np.abs(normal - source).mean()), 0.0)
        self.assertGreater(float(np.abs(normal - arthouse).mean()), 0.01)


class PresetAudioFormatTests(unittest.TestCase):
    def test_preset_extension_matches_encoder(self):
        from src.handlers.process import _preset_audio_extension

        voice = MediaConfig("/tmp/input.ogg", "voice", "/tmp", "input.ogg")
        audio = MediaConfig("/tmp/input.mp3", "audio", "/tmp", "input.mp3")
        self.assertEqual(_preset_audio_extension(voice, "ultra"), "ogg")
        self.assertEqual(_preset_audio_extension(audio, "ultra"), "mp3")
        audio.aac_flanger = True
        self.assertEqual(_preset_audio_extension(audio, "ultra"), "ogg")
        self.assertEqual(_preset_audio_extension(voice, "dumbphone"), "aac")
        self.assertEqual(_preset_audio_extension(voice, "lobit"), "mp3")


class LevelTests(unittest.TestCase):
    def test_more_mode_level_has_no_upper_cap(self):
        import asyncio
        from types import SimpleNamespace

        from src.handlers import FsmData, FsmState
        from src.handlers import config_flow

        async def delete_message(*args, **kwargs):
            return None

        async def run_custom(text):
            data = MediaConfig("/x/a.jpg", "photo", "/x", "a.jpg")
            state = SimpleNamespace(
                fsm={
                    1: FsmData(
                        state=FsmState.WAITING_CUSTOM_LEVEL,
                        data=data,
                        extra={"owner_id": 1},
                    )
                },
                bot=SimpleNamespace(delete_message=delete_message),
            )
            msg = SimpleNamespace(
                from_user=SimpleNamespace(id=1),
                text=str(text),
                chat=SimpleNamespace(id=1),
                message_id=1,
                message_thread_id=None,
            )
            await config_flow.handle_waiting_custom_level(state, msg)
            return data.level

        async def run_button(level):
            data = MediaConfig("/x/a.jpg", "photo", "/x", "a.jpg")
            state = SimpleNamespace(
                fsm={1: FsmData(state=FsmState.CONFIG, data=data)},
                bot=SimpleNamespace(delete_message=delete_message),
            )
            await config_flow.handle_level(state, 1, level)
            return data.level

        self.assertEqual(asyncio.run(run_custom(1000)), 1000)
        self.assertEqual(asyncio.run(run_button(500)), 500)
        self.assertEqual(asyncio.run(run_custom(1)), 1)


class PhotoTests(unittest.TestCase):
    def test_pure_black_image_has_no_division_warning(self):
        from PIL import Image

        result = photo_gamut(Image.new("RGB", (4, 4), (0, 0, 0)), 2.0)
        self.assertEqual(result.size, (4, 4))


class DatabaseTests(unittest.TestCase):
    def test_migrates_legacy_default_and_resets_hifi_mode(self):
        path = Path(_TEMP) / "legacy" / "users.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.execute(
            "CREATE TABLE users ("
            "user_id INTEGER PRIMARY KEY, "
            "lang TEXT NOT NULL DEFAULT 'ru', "
            "show_vpn_warning INTEGER NOT NULL DEFAULT 1, "
            "hifi_mode TEXT NOT NULL DEFAULT 'auto'"
            ")"
        )
        conn.execute("INSERT INTO users (user_id, hifi_mode) VALUES (42, 'auto')")
        conn.commit()
        conn.close()

        db = Database(str(path))
        try:
            self.assertEqual(db.get_hifi_mode(42), "off")
            columns = {
                row[1]: row for row in db.conn.execute("PRAGMA table_info(users)")
            }
            self.assertEqual(columns["hifi_mode"][4], "'off'")
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
