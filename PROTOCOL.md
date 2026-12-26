# Radiator tables

Unofficial notes, reverse engineered from Bluetooth traces. There is no public specification.

State and command tables are lists of records: `id` (1 byte), `group` (1), `length` (1), `type` (1), value
(`length` bytes, little-endian). Observed types: `0x10` number or flag, `0x20` temperature in tenths of a degree,
`0x40` raw data. A command always carries the whole table, so every record in it overwrites the radiator's value.

Settings, group `0x21`:

| Id | Meaning | Confidence | In a command |
|---|---|---|---|
| `00` | mode: 1 manual, 2 program | used by the integration | set |
| `01` | on/off | used by the integration | set |
| `02` | antifreeze temperature | used by the integration | not sent |
| `03` | Eco temperature | used by the integration | not sent |
| `05` | Comfort temperature, manual setpoint in manual mode | used by the integration | set (template value unless given) |
| `06` | temporary setpoint | used by the integration | set (template value unless given) |
| `07` | end of the temporary setpoint, Unix time | used by the integration | set |
| `08` | 20.0 C in all captures | unknown | preserved |
| `09` | weekly program | used by the integration | preserved |
| `0a` | measured temperature, correction included | used by the integration | not sent |
| `0b` | effective setpoint | used by the integration | not sent |
| `0c` | end of the current phase, Unix time | used by the integration | not sent |
| `12` | 0.2 C in all captures, hysteresis? | guess | preserved |
| `13` | temperature sensor offset, signed | verified: writing -3.0 lowered `0a` by 3.0 and shows as -3.0 in the app | preserved |
| `17` | open-window detection: 1 on, 0 off | verified: changed by the switch in the app | preserved |
| `19` | 1800 in all captures, open-window pause in seconds? | guess: a 30 minute pause was observed | preserved |

Device, group `0x11`. The state also holds identifiers and a cloud token here: do not post raw dumps publicly.

| Id | Meaning | Confidence | In a command |
|---|---|---|---|
| `04` | firmware version | plain text | not sent |
| `08` | clock, Unix time | follows the current time | not sent |
| `19` | key lock: 1 on, 0 off | verified: changed by the switch in the app | preserved |
| `07`, `18`, `1a`, `1b`, `27`, `28` | unknown | unknown | preserved |

Groups `0x31` (status) and `0x41` are not decoded. Commands still send the template values of group `0x41`.

There is no known command for a single setting. To change one, the integration reads the radiator and sends its whole
table back with that value changed, so records `00`, `01`, `05`, `06` and `07` keep their value too.

Known limit: the Comfort temperature (`05`) is still overwritten by the climate commands.
