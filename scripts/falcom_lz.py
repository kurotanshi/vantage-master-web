"""Falcom byte-oriented LZ used by Vantage Master V2 scenario scripts.

A stored file is one chunk:

    u16 size | payload | 0x00

``size == len(payload) + 2`` and the trailing 0x00 marks the last chunk.
Opcodes in the payload (the non-bitstream branch of Falcom's LB DIR codec):

    0x01-0x1F             copy that many literal bytes
    0x20-0x3F, u8         copy ((op & 0x1F) << 8 | u8) literal bytes
    0x40-0x4F, u8         repeat u8, (op & 0x0F) + 4 times
    0x50-0x5F, u8, u8     repeat the second u8, (((op & 0x0F) << 8 | first) + 4) times
    0x80-0xFF, u8, ...    look-back (distance/length below)

Literal runs may contain any byte, including values that are opcodes on their
own, so Big5 lead bytes (>= 0x81) are safe once they sit inside a run. The
compressor in this module emits only literal and run-length opcodes.
"""

from __future__ import annotations

_MAX_RLE = 0xFFF + 4
_MAX_SHORT_LITERAL = 31


def decompress_payload(buffer: bytes, size: int) -> tuple[bytes, int]:
    """Decompress one payload window.

    ``size`` is the u16 stored in front of the payload. The decompressor stops
    two bytes before ``size``; those two bytes are the framing, not opcodes.
    Returns ``(output, bytes_consumed)``.
    """
    output = bytearray()
    offset = 0
    while size > offset + 2:
        save1 = buffer[offset]
        offset += 1
        if (save1 & 0x80) == 0:
            if (save1 & 0x40) == 0:
                length = save1 & 31
                if (save1 & 0x20) == 0:
                    output += buffer[offset : offset + length]
                    offset += length
                else:
                    length = (length << 8) + buffer[offset]
                    offset += 1
                    output += buffer[offset : offset + length]
                    offset += length
            elif (save1 & 0x10) == 0:
                length = (save1 & 15) + 4
                fill = buffer[offset]
                offset += 1
                output += bytes((fill,)) * length
            else:
                length = ((save1 & 15) << 8) + buffer[offset] + 4
                offset += 1
                fill = buffer[offset]
                offset += 1
                output += bytes((fill,)) * length
        else:
            distance = ((save1 & 31) << 8) + buffer[offset]
            offset += 1
            pointer = len(output) - distance
            length = ((save1 >> 5) & 3) + 4
            if size > offset + 2:
                extra = buffer[offset]
                while (extra & 0xE0) == 0x60:
                    length += extra & 31
                    offset += 1
                    extra = buffer[offset] if size > offset + 2 else 0
            if distance <= 0 or pointer < 0:
                raise ValueError(f"bad look-back distance {distance}")
            for _ in range(length):
                output.append(output[pointer])
                pointer += 1
    return bytes(output), offset


def decompress(blob: bytes) -> bytes:
    """Decompress a single-chunk script file (u16 size, payload, 0x00)."""
    if len(blob) < 3:
        raise ValueError("chunk is too short")
    size = int.from_bytes(blob[:2], "little")
    if size + 1 != len(blob):
        raise ValueError(f"chunk length {len(blob)} does not match size field {size}")
    if size == 2:
        if blob[2] != 0:
            raise ValueError("empty chunk is not terminated")
        return b""
    # A payload that starts with 0x00 is the bitstream codec (images), not script text.
    if blob[2] == 0:
        raise ValueError("bitstream chunks are not script text")
    data, consumed = decompress_payload(blob[2:], size)
    if consumed != size - 2:
        raise ValueError(f"consumed {consumed} bytes, expected {size - 2}")
    if blob[-1] != 0:
        raise ValueError("chunk is not terminated")
    return data


def _emit_literal(out: bytearray, literal: bytes) -> None:
    pos = 0
    while pos < len(literal):
        # Long form carries a 13-bit count. 32 is the first length the short form cannot hold.
        chunk = literal[pos : pos + 0x1FFF]
        length = len(chunk)
        if length <= _MAX_SHORT_LITERAL:
            out.append(length)
        else:
            out.append(0x20 | (length >> 8))
            out.append(length & 0xFF)
        out += chunk
        pos += length


def _emit_rle(out: bytearray, fill: int, length: int) -> None:
    while length > 0:
        run = min(length, _MAX_RLE)
        if run < 4:
            _emit_literal(out, bytes((fill,)) * run)
        else:
            coded = run - 4
            if coded <= 0x0F:
                out.append(0x40 | coded)
            else:
                out.append(0x50 | (coded >> 8))
                out.append(coded & 0xFF)
            out.append(fill)
        length -= run


def _emit_lookback(out: bytearray, distance: int, length: int) -> None:
    """Emit a look-back. Length is at least 4 and distance is 1..0x1FFF.

    Extension bytes live in 0x60-0x7F. The compressor never emits those values
    as opcodes, so the decompressor will not swallow the following opcode.
    """
    if not 1 <= distance <= 0x1FFF or length < 4:
        raise ValueError(f"bad look-back distance {distance} length {length}")
    high = distance >> 8
    low = distance & 0xFF
    if length <= 7:
        band = 0x80 + (length - 4) * 0x20
        out.append(band | high)
        out.append(low)
        return
    out.append(0xE0 | high)
    out.append(low)
    remainder = length - 7
    while remainder > 0:
        take = min(remainder, 31)
        out.append(0x60 | take)
        remainder -= take


def _find_match(data: bytes, index: int, table: dict[bytes, list[int]]) -> tuple[int, int]:
    """Longest earlier match of at least 4 bytes within distance 0x1FFF."""
    if index + 4 > len(data):
        return 0, 0
    best_len = 0
    best_dist = 0
    window = index - 0x1FFF
    candidates = table.get(data[index : index + 4], ())
    # Recent candidates are at the end. A handful is enough; repetitive bytes share one key.
    for pos in candidates[-64:]:
        if pos < window:
            continue
        distance = index - pos
        length = 4
        limit = len(data) - index
        while length < limit and data[pos + length] == data[index + length]:
            length += 1
        if length > best_len:
            best_len = length
            best_dist = distance
    return best_len, best_dist


def compress_payload(data: bytes) -> bytes:
    """Compress ``data``. Round-trips through :func:`decompress_payload`."""
    out = bytearray()
    table: dict[bytes, list[int]] = {}
    index = 0

    def remember(pos: int) -> None:
        if pos + 4 <= len(data):
            table.setdefault(data[pos : pos + 4], []).append(pos)

    while index < len(data):
        fill = data[index]
        run = 1
        while index + run < len(data) and data[index + run] == fill and run < _MAX_RLE:
            run += 1
        match_len, distance = _find_match(data, index, table)
        # A same-byte run is a match of distance 1 once one byte is behind us, but the
        # dedicated RLE opcode is shorter than a look-back for long runs and also works
        # at the start of the buffer.
        if run >= 4 and run >= match_len:
            _emit_rle(out, fill, run)
            for pos in range(index, index + run):
                remember(pos)
            index += run
            continue
        if match_len >= 4:
            _emit_lookback(out, distance, match_len)
            for pos in range(index, index + match_len):
                remember(pos)
            index += match_len
            continue
        start = index
        remember(index)
        index += 1
        while index < len(data):
            fill = data[index]
            run = 1
            while index + run < len(data) and data[index + run] == fill and run < 4:
                run += 1
            match_len, _distance = _find_match(data, index, table)
            if run >= 4 or match_len >= 4:
                break
            remember(index)
            index += 1
        _emit_literal(out, data[start:index])
    return bytes(out)


def compress(data: bytes) -> bytes:
    """Compress ``data`` into one script chunk."""
    payload = compress_payload(data)
    size = len(payload) + 2
    if size > 0xFFFF:
        raise ValueError(f"compressed chunk is {size} bytes, max 65535")
    return size.to_bytes(2, "little") + payload + b"\x00"
