"""Preserve container metadata and accompanying lyrics in standard audio tags."""

from base64 import b64decode
from pathlib import Path
from struct import unpack
import json
import re

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from mutagen import File
from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError, Frames, TXXX, USLT
from mutagen.mp4 import MP4
from mutagen.oggflac import OggFLAC
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis


# Container metadata layout from taurusxin/ncmdump (MIT), src/ncmcrypt.cpp.
METADATA_KEY = bytes.fromhex("2331346c6a6b5f215c5d2630553c2728")
METADATA_PREFIX = b"163 key(Don't modify):"
TIMESTAMPS = re.compile(r"^(?:\s*\[\d+:\d+(?:[.:]\d+)?\])+")
CREDITS = re.compile(r"^\[?\s*(作词|作詞|词作者|填词|lyricist|作曲|曲作者|composer)\s*[:：]\s*(.+)$", re.I)
FIELDS = {
    "title": (("musicName", "title"), "TIT2"),
    "artist": (("artist", "artists"), "TPE1"),
    "album": (("album",), "TALB"),
    "albumartist": (("albumArtist", "albumartist"), "TPE2"),
    "composer": (("composer", "composers"), "TCOM"),
    "lyricist": (("lyricist", "lyricists", "textWriter"), "TEXT"),
    "date": (("releaseDate", "date", "year"), "TDRC"),
    "tracknumber": (("trackNumber", "track"), "TRCK"),
    "discnumber": (("discNumber", "disc"), "TPOS"),
    "genre": (("genre",), "TCON"),
}


def read_ncm_metadata(source: Path) -> dict:
    def read_length(stream) -> int:
        value = stream.read(4)
        if len(value) != 4:
            raise ValueError("NCM 元数据长度不完整。")
        return unpack("<I", value)[0]

    with source.open("rb") as stream:
        stream.seek(10)
        stream.seek(read_length(stream), 1)
        length = read_length(stream)
        if length == 0:
            return {}
        if length > 16 * 1024 * 1024:
            raise ValueError("NCM 元数据长度异常。")
        block = stream.read(length)
        if len(block) != length:
            raise ValueError("NCM 元数据不完整。")
    stored = bytes(value ^ 0x63 for value in block)
    if not stored.startswith(METADATA_PREFIX):
        raise ValueError("无法识别 NCM 元数据。")
    cipher = AES.new(METADATA_KEY, AES.MODE_ECB)
    plain = unpad(cipher.decrypt(b64decode(stored[len(METADATA_PREFIX):], validate=True)), 16)
    payload = plain.partition(b":")[2]
    metadata = json.loads(payload)
    if not isinstance(metadata, dict):
        raise ValueError("NCM 元数据不是有效的标签对象。")
    return metadata


def decode_lyrics(data: bytes) -> str:
    encodings = ("utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "gb18030")
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    return ""


def lyric_credits(text: str) -> dict[str, str]:
    credits = {}
    for line in text.splitlines():
        entry = CREDITS.match(TIMESTAMPS.sub("", line.strip()))
        if entry:
            role, name = entry.groups()
            key = "composer" if role.lower() in {"作曲", "曲作者", "composer"} else "lyricist"
            credits.setdefault(key, name.rstrip("]").strip())
    return credits


def field_values(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, int) and not isinstance(value, bool):
        return [str(value)]
    if isinstance(value, list):
        return [name for item in value for name in field_values(item[0] if isinstance(item, list) and item else item)]
    if isinstance(value, dict):
        return field_values(value.get("name"))
    return []


def save_tags(path: Path, codec: str, metadata: dict, sidecar: str) -> None:
    if not metadata and not sidecar:
        return
    raw = json.dumps(metadata, ensure_ascii=False, separators=(",", ":")) if metadata else ""
    fields = {}
    for field, (keys, frame) in FIELDS.items():
        for key in keys:
            values = field_values(metadata.get(key))
            if values:
                fields[field] = (frame, values)
                break

    lyrics = metadata.get("lyrics") or metadata.get("lyric") or metadata.get("lrc")
    if isinstance(lyrics, dict):
        lyrics = lyrics.get("lyric")
    lyrics = sidecar or (lyrics if isinstance(lyrics, str) else "")
    for key, name in lyric_credits(lyrics).items():
        fields.setdefault(key, (FIELDS[key][1], [name]))

    if codec in {"FLAC", "OGG", "OPUS"}:
        audio = FLAC(path) if codec == "FLAC" else File(path, options=(OggFLAC, OggOpus, OggVorbis))
        if audio.tags is None:
            audio.add_tags()
        changed = False
        for key, (_, values) in fields.items():
            if not audio.get(key):
                audio[key] = values
                changed = True
        if lyrics and not audio.get("lyrics") and not audio.get("unsyncedlyrics"):
            audio["lyrics"] = lyrics
            changed = True
        if raw and raw not in audio.get("ncm_metadata", []):
            audio["ncm_metadata"] = [*audio.get("ncm_metadata", []), raw]
            changed = True
        if changed:
            audio.save()
        return

    if codec in {"M4A", "MP4"}:
        audio = MP4(path)
        if audio.tags is None:
            audio.add_tags()
        additions = {}
        if lyrics:
            additions["©lyr"] = [lyrics]
        if "composer" in fields:
            additions["©wrt"] = fields["composer"][1]
        if "lyricist" in fields:
            additions["----:com.apple.iTunes:LYRICIST"] = [name.encode("utf-8") for name in fields["lyricist"][1]]
        missing = {key: values for key, values in additions.items() if not audio.get(key)}
        if missing:
            audio.tags.update(missing)
            audio.save()
        return

    if codec != "MP3":
        return

    try:
        tags = ID3(path, translate=False)
    except ID3NoHeaderError:
        tags = ID3()
    version = 3 if tags.version[:2] == (2, 3) else 4
    for _, (frame, values) in fields.items():
        if frame == "TDRC" and version == 3:
            frame = "TYER"
            values = [date[:4] for date in values if re.match(r"^\d{4}(?:$|-)", date)]
            if not values:
                continue
        if not tags.getall(frame):
            tags.add(Frames[frame](encoding=3, text=values))
    if lyrics and not (tags.getall("USLT") or tags.getall("SYLT")):
        tags.add(USLT(encoding=3, lang="und", desc="", text=lyrics))
    if raw and not tags.getall("TXXX:NCM_METADATA"):
        tags.add(TXXX(encoding=3, desc="NCM_METADATA", text=[raw]))
    tags.save(path, v2_version=version)
