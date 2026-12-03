# Osram / Ledvance Magic Panel for Home Assistant

Local control (no cloud) of Osram / Ledvance **SMART+ WiFi** lights, especially the
**SMART+ WiFi Panel Magic RGB 300×300 mm** and similar panels with a main and a color light
(Planon Backlight, Orbis Backlight ...).

Features:

| Feature | |
|---|---|
| On / off | ✅ |
| Brightness | ✅ |
| Color temperature (2700–6500 K, configurable) | ✅ |
| RGB color (color wheel) | ✅ |
| Separate main and color light (Ledvance panels with DP 51) | ✅ |
| Scenes / effects (standard Tuya lights with DP 25) | ✅ |
| Color gradient on/off (switch, adjustable duration) | ✅ |
| Send raw datapoints (for custom effects) | ✅ action `osram_magic_panel.send_dps` |

## Why a dedicated integration?

Osram/Ledvance WiFi lights are Tuya devices internally. The panels with color, however, do
not store color, brightness and white tone in the usual Tuya datapoints but bundle them in
**datapoint 51** (12 bytes, base64). When such a light is set up as a regular Tuya light,
often only on/off works. This integration detects the layout automatically.

## Installation via HACS

1. Upload this folder as your own (public) GitHub repository.
   Replace `DEIN-GITHUB-NAME` in `custom_components/osram_magic_panel/manifest.json`.
2. In Home Assistant: **HACS → ⋮ → Custom repositories** →
   enter the repository URL, type **Integration**.
3. Download "Osram / Ledvance Magic Panel" in HACS and restart Home Assistant.

Without GitHub: copy the folder `custom_components/osram_magic_panel` to
`/config/custom_components/` and restart.

## Setup

**Settings → Devices & services → Add integration → "Osram / Ledvance Magic Panel"**

* If the light is already set up in the *ledvance-ha* (or *Tuya Local*) integration, choose
  **"Import credentials from existing integration"**: device id, local key and IP are taken over.
* Otherwise enter IP address, device id and local key manually and leave the protocol on *auto*.

> ⚠️ **Important:** Tuya lights usually allow only **one** local connection at a time.
> After a successful setup, **delete or disable** the light in the old ledvance-ha
> integration, otherwise it will keep becoming "unavailable".
> The phone app keeps working (it uses the cloud).

> Give the light a **fixed IP address** in your router.

## Options

Under **Configure**:

* **Datapoint scheme**: usually *Auto detect*. If colors do not respond, try
  *Ledvance panel (DP 51)* or *Tuya standard*.
* **Color temperature range**: default 2700–6500 K (as per the datasheet).
* **Polling interval**: default 15 seconds.

## Color gradient

Lights with color get a **"Color gradient"** switch and a **"Color gradient duration"**
slider (seconds per cycle through the color wheel, 5–600 s).

* **On:** the color light cycles through the color wheel endlessly. Its brightness is kept
  (full brightness if it was off). The main light is left untouched.
* **Off:** the color light returns to its previous setting (including "off").
* **Operating the color light manually** (color, brightness, off) ends the gradient and
  keeps the new setting.

The gradient runs in Home Assistant (one command per second), not in the light. It is off
after a Home Assistant restart. If the light fails to respond 5 times in a row, it stops
by itself.

## Troubleshooting

The integration creates a diagnostic sensor **"Datapoints"**. Its state shows the detected
scheme (`dp51`, `v2`, `v1`), its attributes contain all raw values of the light (DP 51 is
decoded as well). Change the color in the phone app and watch which values change.

Verbose logging in `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.osram_magic_panel: debug
```

### Sending raw datapoints

```yaml
action: osram_magic_panel.send_dps
data:
  device_id: <device id from HA>
  dps:
    "20": true
    "51": "AAcA2wH0AmwAFAAA"
```

## Command line tool (without Home Assistant)

`panel_cli.py` uses the same codec and configuration as the integration.

```bash
pip install tinytuya
cp .env.example .env        # then fill in IP, device id and local key
python panel_cli.py status
python panel_cli.py white 4000 --brightness 80
python panel_cli.py color 240 --channel color
python panel_cli.py gradient                                  # full color wheel until Ctrl+C
python panel_cli.py gradient --from 180 --to 300 --duration 20  # blue <-> purple
python panel_cli.py --help                                    # all commands
python panel_cli.py gradient --help                           # options of one command
```

| Command | Description |
|---|---|
| `status` | show raw datapoints and decoded state |
| `watch` | print state changes live (operate the light in the app) |
| `on` / `off` | turn on / off |
| `white [KELVIN]` | white light, default 4000 K |
| `color HUE [SATURATION]` | colored light, hue 0–360, saturation 0–100 |
| `brightness PERCENT` | set brightness only |
| `raw JSON` | send raw datapoints, e.g. `'{"20": true}'` |
| `gradient` | continuous color gradient (`--from`, `--to`, `--duration`, `--interval`, `--saturation`) |

Common options: `--channel main|color`, `--brightness PERCENT`, `--dry-run` (print only).

### Configuration

The configuration lives in `custom_components/osram_magic_panel/settings.py`
(`PanelConfig`) and is resolved in layers, later layers win:

| Locally (`panel_cli.py`) | Home Assistant |
|---|---|
| defaults | defaults |
| `.env` (`./.env`, next to the script or `--env PATH`) | not read |
| environment variables `OSRAM_*` | – |
| command line (`--host`, `--device-id`, `--local-key`, `--protocol`, `--scheme`, `--kelvin-min/max`) | setup (`entry.data`), then **Configure** (`entry.options`) |

The keys are the same everywhere (`host`, `device_id`, `local_key`, `protocol_version`,
`scheme`, `kelvin_min`, `kelvin_max`, `scan_interval`); as environment variables they are
upper-cased with the prefix `OSRAM_`. The `.env` file contains the local key and is
therefore listed in `.gitignore`.

## DP 51 technical details

`flags, hue (0–360), sat (0–1000), val (0–1000), white_bri (0–1000), white_temp (0–1000)`
as six 16-bit values (big endian), base64 encoded. `flags` bit 0 = main light on,
bit 1 = color light on. DP 20 is the master switch.

## Tests

```bash
pytest tests
```

## Acknowledgements

The DP 51 layout is based on findings from the
[tuya-local](https://github.com/make-all/tuya-local) project (also used by
[ledvance-ha](https://github.com/ledvancedevsz/ledvance-ha)). The test data for the Planon
panel comes from [tuya-local issue #2683](https://github.com/make-all/tuya-local/issues/2683).
The default scene values are the standard scenes of the Tuya / Smart Life apps.
