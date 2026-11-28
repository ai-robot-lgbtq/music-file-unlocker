"""Extract the original audio with the bundled Windows converters."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import re
import subprocess
import sys

from mutagen import File, MutagenError
from mutagen.asf import ASF
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggflac import OggFLAC
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from metadata import decode_lyrics, read_ncm_metadata, save_tags


INPUT_FORMATS = {
    "网易云音乐": (".ncm",),
    "QQ 音乐": (
        ".qmc0", ".qmc2", ".qmc3", ".qmc4", ".qmc6", ".qmc8", ".qmcflac", ".qmcogg", ".tkm", ".mmp4",
        *(f".{base}{variant}" for base in ("mflac", "mgg") for variant in ("", "0", "1", "a", "h", "l", "m")),
    ),
    "酷狗音乐": (".kgm.flac", ".vpr.flac", ".kgm", ".kgma", ".vpr"),
    "酷我音乐": (".kwm",),
}

OUTPUT_FORMATS = {
    FLAC: "FLAC", MP3: "MP3", MP4: "M4A", OggVorbis: "OGG", OggFLAC: "OGG", OggOpus: "OPUS",
    WAVE: "WAV", ASF: "WMA",
}


def input_format(path: Path) -> tuple[str, str] | None:
    name = path.name.lower()
    for platform, suffixes in INPUT_FORMATS.items():
        for suffix in suffixes:
            if name.endswith(suffix) and len(name) > len(suffix):
                return platform, suffix
    return None


class ConversionError(Exception):
    pass


@dataclass(frozen=True)
class ConversionResult:
    path: Path
    codec: str


def bundled_tool() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "tools" / "ncmdump.exe"
    return Path(__file__).parent / ".build" / "ncmdump-1.5.1" / "ncmdump.exe"


def unlock_music_tool() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "tools" / "um.exe"
    return Path(__file__).parent / ".build" / "unlock-music-0.2.12" / "um.exe"


def move_without_replace(source: Path, target: Path) -> None:
    if os.name == "nt":
        source.rename(target)
    else:
        os.link(source, target)
        source.unlink()


def publish(staged: Path, requested: Path, lyrics: Path | None = None, original_lyrics: Path | None = None) -> Path:
    # The staging directory is on the output volume, so rename cannot replace an existing file.
    candidate = requested
    suffix = 2
    while True:
        lyric_target = candidate.with_suffix(".lrc")
        copy_lyrics = lyrics is not None and lyric_target != original_lyrics
        try:
            if copy_lyrics and lyric_target.exists():
                raise FileExistsError(lyric_target)
            move_without_replace(staged, candidate)
            try:
                if copy_lyrics:
                    move_without_replace(lyrics, lyric_target)
            except OSError:
                move_without_replace(candidate, staged)
                raise
            return candidate
        except FileExistsError:
            candidate = requested.with_stem(f"{requested.stem} ({suffix})")
            suffix += 1


def audio_codec(path: Path) -> str:
    with path.open("rb") as audio:
        header = audio.read(10)
        if header[:4] == b"fLaC" and len(header) >= 8 and header[4] & 0x7F == 0:
            if int.from_bytes(header[5:8], "big") == 34 and path.stat().st_size > 42:
                return "FLAC"
        if header.startswith(b"ID3"):
            if len(header) != 10 or any(byte >= 128 for byte in header[6:10]):
                raise ConversionError("提取文件的 MP3 标签不完整。")
            tag_size = int.from_bytes(header[6:10], "big")
            tag_size = sum(((tag_size >> (8 * i)) & 0x7F) << (7 * i) for i in range(4))
            audio.seek(10 + tag_size + (10 if header[3] == 4 and header[5] & 0x10 else 0))
            header = audio.read(4)
        if len(header) >= 4 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0:
            version = (header[1] >> 3) & 3
            layer = (header[1] >> 1) & 3
            bitrate = header[2] >> 4
            sample_rate = (header[2] >> 2) & 3
            if version != 1 and layer == 1 and bitrate != 15 and sample_rate != 3:
                return "MP3"
    raise ConversionError("未识别到有效的 FLAC 或 MP3 音频。")


def restored_format(path: Path) -> str:
    try:
        audio = File(path, options=tuple(OUTPUT_FORMATS))
    except MutagenError as error:
        raise ConversionError("提取结果的音频头无效，无法确认输出格式。") from error
    if audio is None or audio.info.length <= 0:
        raise ConversionError("未识别到有效的标准音频。")
    if isinstance(audio, MP4) and audio.info.codec.startswith(("ac-3", "ec-3")):
        return "MP4"
    return OUTPUT_FORMATS[type(audio)]


def extract(source: Path, staged_dir: Path, platform: str, is_ncm: bool) -> Path:
    tool = (bundled_tool() if is_ncm else unlock_music_tool()).resolve()
    if not tool.is_file():
        raise ConversionError(f"缺少 {tool.name}，请检查程序目录是否完整。")
    arguments = [str(tool), "--output", str(staged_dir)]
    if not is_ncm:
        arguments += ["--input", str(source), "--kgg-db", str(staged_dir / "KGMusicV3.db")]
    else:
        arguments.append(str(source))
    process = subprocess.run(
        arguments,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=180,
        check=False,
    )
    outputs = [path for path in staged_dir.iterdir() if path.is_file()]
    if process.returncode or len(outputs) != 1:
        diagnostic = process.stdout.decode("utf-8", errors="replace")
        diagnostic = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", diagnostic).strip()
        if "doesn't contains media key" in diagnostic or "mmkv vault not loaded" in diagnostic.lower():
            raise ConversionError("此 QQ 音乐文件需要客户端密钥，当前离线版本无法提取。")
        if "unsupported crypto version" in diagnostic or "kgm init crypto v5" in diagnostic:
            raise ConversionError("此酷狗文件使用当前版本未接入的加密版本。")
        raise ConversionError(f"{platform}文件提取失败。{diagnostic[-450:]}")
    return outputs[0]


def convert(source: Path, output_dir: Path | None = None) -> ConversionResult:
    source = source.resolve()
    destination = output_dir.resolve() if output_dir else source.parent
    detected = input_format(source)
    if not detected:
        raise ConversionError("此文件扩展名未在当前版本的支持列表中。")
    platform, suffix = detected
    is_ncm = suffix == ".ncm"
    stem = source.name[:-len(suffix)]
    try:
        metadata = {}
        if is_ncm:
            with source.open("rb") as input_file:
                if input_file.read(8) != b"CTENFDAM":
                    raise ConversionError("文件头无效，无法读取这个 NCM 文件。")
            metadata = read_ncm_metadata(source)
        original_lyrics = source.with_name(f"{stem}.lrc")
        if not original_lyrics.is_file():
            original_lyrics = source.with_suffix(".lrc")
        lyric_data = original_lyrics.read_bytes() if original_lyrics.is_file() else None
        with TemporaryDirectory(prefix=".audio-", dir=destination) as work:
            staged_dir = Path(work)
            staged = extract(source, staged_dir, platform, is_ncm)
            codec = audio_codec(staged) if is_ncm else restored_format(staged)
            save_tags(staged, codec, metadata, decode_lyrics(lyric_data or b""))
            staged_lyrics = None
            if lyric_data is not None:
                staged_lyrics = staged.with_suffix(".lrc")
                staged_lyrics.write_bytes(lyric_data)
            output = publish(staged, destination / f"{stem}.{codec.lower()}", staged_lyrics, original_lyrics)
            return ConversionResult(output, codec)
    except subprocess.TimeoutExpired as error:
        raise ConversionError("提取超时，请重试。") from error
    except OSError as error:
        raise ConversionError(f"无法读取文件或写入输出目录。{error.strerror or error}") from error
    except (ValueError, MutagenError) as error:
        raise ConversionError(f"无法完整保存音乐标签。{error}") from error
