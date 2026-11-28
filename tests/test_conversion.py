from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
import unittest
import wave

from conversion import ConversionError, convert, input_format, publish, unlock_music_tool
from metadata import lyric_credits


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_publish_retains_existing_output_and_uses_real_extension(self):
        original = self.root / "夜航.mp3"
        original.write_bytes(b"existing")
        staged = self.root / "staged"
        staged.write_bytes(b"ID3audio")

        output = publish(staged, original)

        self.assertEqual(output.name, "夜航 (2).mp3")
        self.assertEqual(output.read_bytes(), b"ID3audio")
        self.assertEqual(original.read_bytes(), b"existing")

    def test_invalid_input_leaves_source_and_output_untouched(self):
        original = self.root / "坏文件.ncm"
        original.write_bytes(b"invalid")

        with self.assertRaises(ConversionError):
            convert(original, self.root)

        self.assertEqual(original.read_bytes(), b"invalid")
        self.assertEqual(list(self.root.iterdir()), [original])

    def test_audio_and_lyrics_share_the_same_collision_suffix(self):
        requested = self.root / "歌曲.flac"
        requested.with_suffix(".lrc").write_bytes(b"previous lyrics")
        staged = self.root / "temp-audio"
        lyrics = self.root / "temp-lyrics"
        staged.write_bytes(b"audio")
        lyrics.write_bytes(b"new lyrics")

        output = publish(staged, requested, lyrics)

        self.assertEqual(output.name, "歌曲 (2).flac")
        self.assertEqual(output.with_suffix(".lrc").read_bytes(), b"new lyrics")
        self.assertEqual(requested.with_suffix(".lrc").read_bytes(), b"previous lyrics")

    def test_detects_composer_and_lyricist_credits_in_lrc(self):
        credits = lyric_credits("[00:00.000] 作词 : 词作者\n[00:01.000][00:03.000] 作曲：曲作者\n其他歌词")
        self.assertEqual(credits, {"lyricist": "词作者", "composer": "曲作者"})

    def test_identifies_mixed_platforms_and_compound_suffixes(self):
        for name, expected in {
            "网易云.NCM": ("网易云音乐", ".ncm"),
            "QQ.MGG1": ("QQ 音乐", ".mgg1"),
            "酷狗.KGM.FLAC": ("酷狗音乐", ".kgm.flac"),
            "酷我.kwm": ("酷我音乐", ".kwm"),
            "ordinary.flac": None,
            "unsupported.kgg": None,
        }.items():
            with self.subTest(name=name):
                self.assertEqual(input_format(Path(name)), expected)

    def test_kuwo_restores_original_audio_and_copies_lyrics(self):
        if not unlock_music_tool().is_file():
            self.skipTest("run build.ps1 to build the Unlock Music backend")
        audio = BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x01\x00" * 800)
        header = bytearray(1024)
        header[:16] = b"yeelion-kuwo-tme"
        header[0x18:0x20] = (1).to_bytes(8, "little")
        header[0x30:0x38] = b"128wav\x00\x00"
        # Known Kuwo fixture with the numeric seed 1.
        mask = bytes(value ^ ord("1") for value in b"MoOtOiTvINGwd2E6n0E1i7L5t2IoOoNk")
        encrypted = bytes(value ^ mask[i % len(mask)] for i, value in enumerate(audio.getvalue()))
        source = self.root / "双语.KWM"
        source.write_bytes(header + encrypted)
        lyrics = "[00:01.00]作曲：测试".encode("utf-8")
        source.with_suffix(".lrc").write_bytes(lyrics)
        destination = self.root / "导出"
        destination.mkdir()

        result = convert(source, destination)

        self.assertEqual(result.codec, "WAV")
        self.assertEqual(result.path.name, "双语.wav")
        self.assertEqual(result.path.read_bytes(), audio.getvalue())
        self.assertEqual(result.path.with_suffix(".lrc").read_bytes(), lyrics)
        self.assertEqual(source.read_bytes(), header + encrypted)


if __name__ == "__main__":
    unittest.main()
