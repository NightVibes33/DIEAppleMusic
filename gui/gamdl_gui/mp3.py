"""Optional MP3 conversion for downloaded songs.

Apple Music only delivers AAC, ALAC and Dolby Atmos, so an MP3 has to be made
after the download: the song is decoded and re-encoded with LAME (through
PyAV's bundled FFmpeg), every tag and the artwork are copied across as ID3v2.4,
and the original .m4a is removed once the MP3 is safely in place.
"""

from __future__ import annotations

import os
from pathlib import Path

BITRATES = ["320", "256", "192", "128"]


def convert(src: Path, bitrate: int = 320, keep_original: bool = False) -> Path:
    """Convert one .m4a to .mp3 next to it; returns the MP3's path."""
    import av

    src = Path(src)
    dst = src.with_suffix(".mp3")
    tmp = dst.with_name(dst.stem + ".part.mp3")
    with av.open(str(src)) as inp:
        stream = next((s for s in inp.streams if s.type == "audio"), None)
        if stream is None:
            raise RuntimeError("no audio track")
        rate = stream.codec_context.sample_rate or 44100
        if rate not in (32000, 44100, 48000):
            rate = 48000 if rate > 48000 else 44100
        with av.open(str(tmp), "w", format="mp3") as out:
            ost = out.add_stream("libmp3lame", rate=rate)
            ost.bit_rate = int(bitrate) * 1000
            ost.layout = "stereo"
            resampler = av.AudioResampler(format=ost.format.name, layout="stereo", rate=rate)
            for frame in inp.decode(stream):
                for rf in resampler.resample(frame):
                    for packet in ost.encode(rf):
                        out.mux(packet)
            for rf in resampler.resample(None):
                for packet in ost.encode(rf):
                    out.mux(packet)
            for packet in ost.encode(None):
                out.mux(packet)
    try:
        copy_tags(src, tmp)
    except Exception:  # noqa: BLE001 - audio is fine even if a tag can't be copied
        pass
    os.replace(tmp, dst)
    if not keep_original:
        for _ in range(3):
            try:
                src.unlink()
                break
            except PermissionError:
                import time

                time.sleep(0.5)
    return dst


def copy_tags(src: Path, dst: Path) -> None:
    from mutagen.id3 import (
        APIC, COMM, ID3, TALB, TCMP, TCOM, TCON, TCOP, TDRC, TIT2, TPE1, TPE2,
        TPOS, TRCK, TXXX, USLT,
    )
    from mutagen.mp4 import MP4, MP4Cover

    tags = MP4(str(src)).tags or {}

    def first(key):
        value = tags.get(key)
        return str(value[0]) if value else ""

    id3 = ID3()
    for frame, key in ((TIT2, "\xa9nam"), (TPE1, "\xa9ART"), (TALB, "\xa9alb"), (TPE2, "aART"),
                       (TCON, "\xa9gen"), (TCOM, "\xa9wrt"), (TCOP, "cprt")):
        if first(key):
            id3.add(frame(encoding=3, text=first(key)))
    if first("\xa9day"):
        id3.add(TDRC(encoding=3, text=first("\xa9day")[:19]))
    for frame, key in ((TRCK, "trkn"), (TPOS, "disk")):
        value = tags.get(key)
        if value:
            num, total = (list(value[0]) + [0, 0])[:2]
            id3.add(frame(encoding=3, text=f"{num}/{total}" if total else str(num)))
    if tags.get("cpil") and tags["cpil"][0]:
        id3.add(TCMP(encoding=3, text="1"))
    if first("\xa9lyr"):
        id3.add(USLT(encoding=3, lang="eng", desc="", text=first("\xa9lyr")))
    if first("\xa9cmt"):
        id3.add(COMM(encoding=3, lang="eng", desc="", text=first("\xa9cmt")))
    # Keep the Apple Music IDs so the library still recognises the song.
    for key in ("cnID", "plID", "rtng"):
        if tags.get(key):
            id3.add(TXXX(encoding=3, desc=key, text=str(tags[key][0])))
    covers = tags.get("covr")
    if covers:
        cover = covers[0]
        mime = "image/png" if getattr(cover, "imageformat", None) == MP4Cover.FORMAT_PNG else "image/jpeg"
        id3.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=bytes(cover)))
    id3.save(str(dst), v2_version=4)


def read_tags(path: Path) -> dict:
    """The fields the library needs from an MP3 made by convert()."""
    from mutagen.mp3 import MP3

    audio = MP3(str(path))
    tags = audio.tags or {}

    def text(key):
        frame = tags.get(key)
        return str(frame.text[0]) if frame and frame.text else ""

    covers = tags.getall("APIC") if hasattr(tags, "getall") else []
    return {
        "title": text("TIT2"),
        "artist": text("TPE1") or text("TPE2"),
        "album": text("TALB"),
        "cnID": text("TXXX:cnID"),
        "rtng": text("TXXX:rtng"),
        "duration": int((audio.info.length or 0) * 1000),
        "cover": bytes(covers[0].data) if covers else b"",
    }
