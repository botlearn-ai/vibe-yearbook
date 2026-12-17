"""Embed a local Layer III stream. Checks framing, not the decoded audio."""
import base64
import os
from pathlib import Path
import stat


MAX_BYTES = 16 * 1024 * 1024
MPEG1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
MPEG2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)


def _untag(data):
    start = 0
    if data.startswith(b"ID3"):
        # ID3v2 uses four 7-bit size bytes, excluding its header and optional footer.
        if (len(data) < 10 or data[3] not in (2, 3, 4) or data[4] == 255
                or data[5] & (255 >> data[3]) or max(data[6:10]) > 127):
            raise ValueError("ID3v2 标签无效")
        start = 10 + sum(v << shift for v, shift in zip(data[6:10], (21, 14, 7, 0)))
        if data[5] & 16:
            if data[start:start+10] != b"3DI" + data[3:10]:
                raise ValueError("ID3v2 尾部不完整")
            start += 10
    end = len(data) - 128 if data[-128:-125] == b"TAG" else len(data)
    return data[start:end]


def _trim(frame, side):
    """Xing/Info is a metadata frame. Read optional gapless delay and padding."""
    flags = int.from_bytes(frame[side+4:side+8], "big")
    pos = side + 8 + sum(n for bit, n in ((1, 4), (2, 4), (4, 100), (8, 4)) if flags & bit)
    if pos > len(frame):
        raise ValueError("MP3 索引不完整")
    if frame[pos:pos+4] in (b"LAME", b"Lavc", b"Lavf") and pos+24 <= len(frame):
        gap = int.from_bytes(frame[pos+21:pos+24], "big")
        return (gap >> 12) + (gap & 4095)
    return 0


def _seconds(data):
    pos = frames = samples = rate = 0
    while pos + 4 <= len(data):
        sync, head, info, mode = data[pos:pos+4]
        version, index, freq = (head >> 3) & 3, info >> 4, (info >> 2) & 3
        if (sync != 255 or head & 0xe6 != 0xe2 or version == 1 or index in (0, 15)
                or freq == 3 or mode & 3 == 2):
            raise ValueError("需要连续的 MP3 音频帧，请移除附加数据或重新编码")
        hz = (44100, 48000, 32000)[freq] // {3: 1, 2: 2, 0: 4}[version]
        if rate and hz != rate:
            raise ValueError("MP3 中途改变了采样率")
        rate = hz
        block, kbps = (1152, MPEG1[index]) if version == 3 else (576, MPEG2[index])
        size = block * kbps * 125 // rate + ((info >> 1) & 1)
        if pos + size > len(data):
            raise ValueError("MP3 末帧不完整")
        if not pos:
            mono = mode >> 6 == 3
            side = 4 + ((17, 32) if version == 3 else (9, 17))[not mono]
            if data[side:side+4] in (b"Xing", b"Info"):
                samples = -_trim(data[:size], side)
                pos += size
                continue
        samples += block
        frames += 1
        pos += size
    if pos != len(data) or frames < 2 or samples <= 0:
        raise ValueError("MP3 音频过短或有多余数据")
    return samples / rate


def mp3_payload(path: Path):
    """Return only the base64 audio stream and its duration, never the path or ID3."""
    try:
        path = Path(path)
        if (path.suffix.lower() != ".mp3" or str(path).startswith(("//", "\\\\"))
                or not stat.S_ISREG(path.lstat().st_mode)):
            raise ValueError("请选择本地普通 .mp3 文件，不支持符号链接")
        flags = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with open(path, "rb", opener=lambda p, f: os.open(p, f | flags)) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("需要本地普通文件")
            data = stream.read(MAX_BYTES + 1)
    except (OSError, TypeError):
        raise ValueError("无法读取本地 MP3 文件") from None
    if len(data) > MAX_BYTES:
        raise ValueError("配乐不能超过 16 MiB")
    audio = _untag(data)
    seconds = _seconds(audio)
    return {"data": base64.b64encode(audio).decode("ascii"), "seconds": seconds}
