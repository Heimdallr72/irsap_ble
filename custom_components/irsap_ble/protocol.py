"""IRSAP BLE protocol: building command packets and decoding the radiator state (no I/O).

Reverse engineered from Bluetooth traces of the IRSAP NOW app (Ares electric towel warmer).
All temperatures are sent and received in tenths of a degree Celsius, little-endian.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import struct
import time
import zlib

UUID_ANNOUNCE = "8b146310-44bd-4821-9030-100f0b89693d"       # handle 0x3c: announces length / requests state
UUID_CONFIG = "58ff39ce-05d6-42bd-9385-ca5066eabadf"         # handle 0x3e: configuration table
UUID_STATUS_HEADER = "61d4260b-a6a5-4682-b9ae-1f2984ce4a0d"  # handle 0x3a: status header (declared length)
UUID_STATUS_DATA = "aa5032db-5d67-49a0-9598-0aa1c60bd7a4"    # handle 0x40: status data, returned in chunks

CMD_OFF = 1        # off: the radiator goes to antifreeze (5 C)
CMD_PROGRAM = 2    # on, back to the normal program; also rewrites the Comfort preset
CMD_TEMPORARY = 3  # temporary setpoint until a given hour, then back to the program
CMD_MANUAL = 4     # manual setpoint without expiry ("until next modification" in the app)

MODE_MANUAL = "manual"
MODE_PROGRAM = "program"

TEMPLATES: dict[int, str] = {
    1: "0ffce06a0200000003000000000000000000000000000000000000000000000000000000000004000018010011011002081104100ffce06a1b1101100019110110001a110110001811011000071101203c27110940050000120000180000281105400000000000002101100201210110001221012002172101100119210210080709218c40010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff05210220f00008210220c80006210220f0000721011000132101200001410110000241044000000000004101100005410040efddca3b",
    2: "3ffce06a0200000003000000000000000000000000000000000000000000000000000000000004000018010011011002081104103dfce06a1b1101100019110110001a110110001811011000071101203c27110940050000120000180000281105400000000000002101100201210110011221012002172101100119210210080709218c40010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff05210220f00008210220c80006210220f00007210110001321012000014101100002410440000000000041011000054100402499dd8b",
    3: "9bfce06a020000000300000000000000000000000000000000000000000000000000000000000400001b010011011002081104109afce06a1b1101100019110110001a110110001811011000071101203c27110940050000120000180000281105400000000000002101100201210110011221012002172101100119210210080709218c40010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff05210220f00008210220c80006210220e60007210410d010e16a13210120000141011000024104400000000000410110000541004030314e0d",
    4: "5741e46a0200000003000000000000000000000000000000000000000000000000000000000004000018010011011002081104105741e46a1b1101100019110110001a110110001811011000071101203c27110940050000110000170000281105400000000000002101100101210110011221012002172101100119210210080709218c40010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff010600020900010c00020e0001120002160001ff05210220dc0008210220c80006210220f00007210110001321012000014101100002410440000000000041011000054100404f8fb304",
}


@dataclass(frozen=True)
class RadiatorState:
    """Decoded radiator state."""

    mode: str | None            # "manual" or "program"
    is_on: bool
    current_temp: float | None  # measured temperature, C
    target_temp: float | None   # effective setpoint, C
    expiry: datetime | None     # program: next program change; manual with timer: end of the timer
    presets: dict[str, float | None]
    timed_until: datetime | None = None  # end of a running temporary setpoint (record 07), None otherwise
    program: bytes | None = None         # weekly program (record 09): one entry per day, as stored by the radiator
    settings: dict[tuple[int, int], bytes] = field(default_factory=dict)  # raw values of TABLE_RECORDS


def _set_record(blob: bytearray, record_id: int, tenths: int) -> None:
    """Set a 2-byte temperature record (id, 0x21, 0x02, 0x20, value) in a configuration table."""
    k = blob.find(bytes([record_id, 0x21, 0x02, 0x20]))
    if k < 0:
        raise ValueError(f"record {record_id:#x} not found in template")
    blob[k + 4 : k + 6] = struct.pack("<H", tenths)


PROGRAM_RECORD = 0x09  # weekly program: 7 day entries (Sunday, Monday..Friday, Saturday), each ends with 0xff
# Offset of the 2-byte payload length in a command blob: it counts every byte after it except the final CRC
PAYLOAD_LENGTH_OFFSET = 41


def find_program(data: bytes) -> bytes | None:
    """Return the value of the weekly program record found in a state or command table, None if absent/invalid."""
    k = data.find(bytes([PROGRAM_RECORD, 0x21]))
    while k >= 0:
        if k + 4 <= len(data) and data[k + 3] == 0x40:
            length = data[k + 2]
            program = bytes(data[k + 4 : k + 4 + length])
            if len(program) == length and program.count(0xFF) == 7 and program.endswith(b"\xff"):
                return program
        k = data.find(bytes([PROGRAM_RECORD, 0x21]), k + 1)
    return None


def _set_program(blob: bytearray, program: bytes) -> None:
    """Replace the weekly program in a command table and fix the length fields that depend on it."""
    k = blob.find(bytes([PROGRAM_RECORD, 0x21, 0x8C, 0x40]))
    if k < 0:
        raise ValueError("program record not found in template")
    blob[k + 2 : k + 4 + 0x8C] = bytes([len(program), 0x40]) + program
    struct.pack_into("<H", blob, PAYLOAD_LENGTH_OFFSET, len(blob) - PAYLOAD_LENGTH_OFFSET - 6)


# Settings that no command is meant to change, but that every command overwrites, by record group: (group, id).
# See PROTOCOL.md for what is known about them.
PRESERVED_RECORDS = frozenset(
    [(0x11, i) for i in (0x07, 0x18, 0x19, 0x1A, 0x1B, 0x27, 0x28)] + [(0x21, i) for i in (0x08, 0x12, 0x13, 0x17, 0x19)]
)
# Records that the commands set: mode, on/off, Comfort or manual setpoint, temporary setpoint and its end
COMMAND_RECORDS = frozenset((0x21, i) for i in (0x00, 0x01, 0x05, 0x06, 0x07))
TABLE_RECORDS = PRESERVED_RECORDS | COMMAND_RECORDS

# Settings that can be changed on their own, see build_settings_command
SETTING_KEY_LOCK = (0x11, 0x19)          # 1 on, 0 off
SETTING_WINDOW_DETECTION = (0x21, 0x17)  # 1 on, 0 off
SETTING_TEMP_OFFSET = (0x21, 0x13)       # signed tenths of a degree

STATE_STARTS = (bytes([0x00, 0x11, 0x01, 0x10]), bytes([0x00, 0x21, 0x01, 0x10]))  # first record of groups 11 and 21
COMMAND_START = 56  # offset of the first record of a command table, after the second timestamp


def _find_settings(data: bytes, start: int) -> dict[tuple[int, int], slice]:
    """Locate the values of TABLE_RECORDS, walking the table record by record from `start`."""
    found: dict[tuple[int, int], slice] = {}
    k = start
    while 0 <= k and k + 4 <= len(data) and data[k + 1] in (0x11, 0x21):
        value = slice(k + 4, k + 4 + data[k + 2])
        if value.stop > len(data):
            break
        if (key := (data[k + 1], data[k])) in TABLE_RECORDS:
            found[key] = value
        k = value.stop
    return found


def read_settings(state: bytes) -> dict[tuple[int, int], bytes]:
    """Raw values of TABLE_RECORDS in the state data."""
    settings: dict[tuple[int, int], bytes] = {}
    for marker in STATE_STARTS:
        for key, value in _find_settings(state, state.find(marker)).items():
            settings.setdefault(key, bytes(state[value]))
    return settings


def _set_settings(
    blob: bytearray, settings: dict[tuple[int, int], bytes], records: frozenset[tuple[int, int]] = PRESERVED_RECORDS
) -> None:
    """Put the settings read from the radiator in a command table (same length only)."""
    for key, value in _find_settings(blob, COMMAND_START).items():
        current = settings.get(key) if key in records else None
        if current is not None and len(current) == value.stop - value.start:
            blob[value] = current


def build_command(
    command: int,
    *,
    temp: float | None = None,
    hours: float | None = None,
    comfort: float | None = None,
    program: bytes | None = None,
    settings: dict[tuple[int, int], bytes] | None = None,
    now: int | None = None,
) -> tuple[bytes, bytes]:
    """Return (announce, blob) to write on UUID_ANNOUNCE then UUID_CONFIG.

    command 3: temp (C) and hours (rounded to the full hour) are used.
    command 4: temp (C) is the manual setpoint.
    command 2: comfort (C) is the Comfort preset written back (the template value is 24.0).
    program: the weekly program currently stored in the radiator. Every command carries the whole configuration
    table, so without it the program captured in the template would overwrite the one set in the app.
    settings: RadiatorState.settings, sent back unchanged for the same reason.
    """
    now = int(now or time.time())
    blob = bytearray(bytes.fromhex(TEMPLATES[command]))
    if program is not None:
        _set_program(blob, program)
    if settings:
        _set_settings(blob, settings)
    if command == CMD_TEMPORARY:
        if temp is not None:
            _set_record(blob, 0x06, round(temp * 10))
        if hours is not None:
            k = blob.find(bytes([0x07, 0x21, 0x04, 0x10]))
            if k < 0:
                raise ValueError("expiry record not found in template")
            blob[k + 4 : k + 8] = struct.pack("<I", (now + int(hours * 3600)) // 3600 * 3600)
    elif command == CMD_MANUAL:
        if temp is None:
            raise ValueError("command 4 needs a temperature")
        _set_record(blob, 0x05, round(temp * 10))
    elif command == CMD_PROGRAM and comfort is not None:
        _set_record(blob, 0x05, round(comfort * 10))
    return _finish(blob, now)


def decode_offset(value: bytes) -> float:
    """Temperature sensor offset (C) from the raw value of SETTING_TEMP_OFFSET."""
    return int.from_bytes(value, "little", signed=True) / 10


def encode_offset(offset: float) -> bytes:
    """Raw value of SETTING_TEMP_OFFSET for an offset in C."""
    return struct.pack("<b", round(offset * 10))


def build_settings_command(
    state: RadiatorState, changes: dict[tuple[int, int], bytes], *, now: int | None = None
) -> tuple[bytes, bytes]:
    """Return (announce, blob) that change only the given settings (SETTING_*).

    There is no known command for a single setting: the table sent back is the one the radiator has now, so mode,
    on/off, setpoints and a running timer stay as they are. `state` must be fresh.
    """
    now = int(now or time.time())
    if state.program is None or not COMMAND_RECORDS | set(changes) <= set(state.settings):
        raise ValueError("the state of the radiator is incomplete")
    settings = {**state.settings, **changes}
    timed = state.timed_until is not None and state.timed_until.timestamp() > now
    # the end of the temporary setpoint (record 07) is 4 bytes long only in the table of the timed mode
    blob = bytearray(bytes.fromhex(TEMPLATES[CMD_TEMPORARY if timed else CMD_PROGRAM]))
    _set_program(blob, state.program)
    _set_settings(blob, settings, TABLE_RECORDS)
    return _finish(blob, now)


def _finish(blob: bytearray, now: int) -> tuple[bytes, bytes]:
    """Set timestamps and CRC of a command table and build its announce packet."""
    blob[0:4] = struct.pack("<I", now)    # leading timestamp
    blob[52:56] = struct.pack("<I", now)  # second timestamp
    blob[-4:] = struct.pack("<I", zlib.crc32(bytes(blob[:-4])) & 0xFFFFFFFF)  # CRC32 of everything before it
    announce = bytearray(44)
    announce[0:4] = bytes([1, 0, 0, 1])
    announce[4:6] = struct.pack("<H", len(blob))
    announce[-4:] = struct.pack("<I", now)
    return bytes(announce), bytes(blob)


def build_status_requests(now: int | None = None) -> list[bytes]:
    """Two small writes on UUID_ANNOUNCE make the radiator prepare its state for reading."""
    ts = struct.pack("<I", int(now or time.time()))
    return [bytes([op, 0, 0, 1]) + bytes(36) + ts for op in (0, 2)]


def declared_length(header: bytes) -> int:
    """Length of the state data, as declared in the status header."""
    return struct.unpack("<H", header[4:6])[0]


def parse_state(raw: bytes) -> RadiatorState | None:
    """Decode the state data (concatenated chunks read from UUID_STATUS_DATA)."""
    start = raw.find(bytes([0x01, 0x21, 0x01, 0x10]))
    if start < 0:
        return None
    area = raw[start:]

    def rec(record_id: int) -> int | None:
        # record layout: id, group (0x21), length, type, value (little-endian)
        k = area.find(bytes([record_id, 0x21]))
        while k >= 0:
            length = area[k + 2] if k + 2 < len(area) else 0
            if length in (1, 2, 4) and k + 4 + length <= len(area):
                return int.from_bytes(area[k + 4 : k + 4 + length], "little")
            k = area.find(bytes([record_id, 0x21]), k + 1)
        return None

    mode = None
    if start >= 5 and raw[start - 5 : start - 1] == bytes([0x00, 0x21, 0x01, 0x10]):
        mode = {1: MODE_MANUAL, 2: MODE_PROGRAM}.get(raw[start - 1])
    on = rec(0x01)
    measured, setpoint, expiry = rec(0x0A), rec(0x0B), rec(0x0C)
    timed = rec(0x07)
    if on is None or setpoint is None:
        return None

    def tenth(value: int | None) -> float | None:
        return None if value is None else value / 10

    return RadiatorState(
        mode=mode,
        is_on=bool(on),
        current_temp=tenth(measured),
        target_temp=tenth(setpoint),
        expiry=None if expiry in (None, 0, 0xFFFFFFFF) else datetime.fromtimestamp(expiry, tz=UTC),
        timed_until=None if timed in (None, 0, 0xFFFFFFFF) else datetime.fromtimestamp(timed, tz=UTC),
        presets={"antifreeze": tenth(rec(0x02)), "eco": tenth(rec(0x03)), "comfort": tenth(rec(0x05))},
        program=find_program(raw),
        settings=read_settings(raw),
    )


def is_timed(state: RadiatorState, now: datetime | None = None) -> bool:
    """True when the radiator is in the timed mode (HVAC mode "heat").

    The radiator keeps reporting "program" while a temporary setpoint runs. The temporary setpoint is recognised by
    its end time (record 07, empty when no temporary setpoint is running). Manual mode counts as timed mode too.
    """
    if not state.is_on:
        return False
    if state.mode == MODE_MANUAL:
        return True
    now = now or datetime.now(UTC)
    return state.timed_until is not None and state.timed_until > now
