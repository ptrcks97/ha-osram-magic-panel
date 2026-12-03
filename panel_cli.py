#!/usr/bin/env python3
"""Control an Osram / Ledvance SMART+ WiFi light without Home Assistant.

Uses the same codec and configuration as the Home Assistant integration.

Requirements:  pip install tinytuya

Configuration (later sources win):
  defaults  ->  .env  ->  environment variables (OSRAM_*)  ->  command line
The .env file is looked up in the current directory and next to this script,
or given with --env. Template: .env.example

Examples (credentials from .env):
  python panel_cli.py status
  python panel_cli.py watch                          # print changes live (use the app!)
  python panel_cli.py on
  python panel_cli.py off
  python panel_cli.py white 4000 --brightness 80
  python panel_cli.py color 240 100 --channel color
  python panel_cli.py brightness 30
  python panel_cli.py raw '{"20": true}'
  python panel_cli.py gradient                       # full color wheel until Ctrl+C
  python panel_cli.py gradient --from 180 --to 300 --duration 20
  python panel_cli.py effect fire                    # rainbow, water, fire, candle, sunset,
  python panel_cli.py effect water --speed 50        #   aurora, breathe, party
  python panel_cli.py status --host 192.168.1.51     # override the host from .env
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import sys
import time

_HERE = pathlib.Path(__file__).resolve().parent
_PKG = _HERE / "custom_components" / "osram_magic_panel"


def _load(name: str):
    """Load a module of the integration without importing Home Assistant."""
    spec = importlib.util.spec_from_file_location(name, _PKG / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


codec = _load("codec")
settings = _load("settings")
effects = _load("effects")

try:
    import tinytuya
except ImportError:
    sys.exit("error: tinytuya is not installed, run: pip install tinytuya")

MAX_ERRORS = 5
MIN_INTERVAL = 0.2


def fail(message: str) -> None:
    sys.exit(f"error: {message}")


def percent_to_ha(percent: float | None) -> int | None:
    """Brightness in percent (1-100) -> Home Assistant scale (1-255)."""
    return None if percent is None else max(1, round(percent * 255 / 100))


# -- configuration / connection ------------------------------------------------
def load_config(args: argparse.Namespace) -> settings.PanelConfig:
    """Defaults -> .env -> environment variables -> command line."""
    env_file = settings.find_env_file(args.env, pathlib.Path.cwd() / ".env", _HERE / ".env")
    if args.env and env_file is None:
        fail(f".env file not found: {args.env}")
    try:
        cfg = settings.PanelConfig.from_env(env_file).merged(
            {
                "host": args.host,
                "device_id": args.device_id,
                "local_key": args.local_key,
                "protocol_version": args.protocol,
                "scheme": args.scheme,
                "kelvin_min": args.kelvin_min,
                "kelvin_max": args.kelvin_max,
            }
        )
        cfg.validate()
    except settings.ConfigError as err:
        fail(
            f"incomplete configuration: {err}\n"
            "  create a .env file (see .env.example) or pass --host/--device-id/--local-key"
        )
    source = env_file or "environment/command line"
    print(f"Configuration from {source}: {cfg.redacted()}")
    return cfg


def connect(cfg: settings.PanelConfig) -> tuple[tinytuya.Device, dict]:
    versions = settings.PROTOCOLS[1:] if cfg.protocol_version == "auto" else [cfg.protocol_version]
    for ver in versions:
        dev = tinytuya.Device(
            cfg.device_id, address=cfg.host, local_key=cfg.local_key, version=float(ver)
        )
        dev.set_socketTimeout(5)
        dev.set_socketPersistent(True)
        reply = dev.status()
        if isinstance(reply, dict) and reply.get("dps"):
            print(f"Connected (protocol {ver})")
            return dev, {str(k): v for k, v in reply["dps"].items()}
        print(f"  protocol {ver}: {reply.get('Error') if isinstance(reply, dict) else reply}")
    fail(
        "no connection. Check host/device id/local key and temporarily disable other "
        "integrations connected to the light (e.g. ledvance-ha in Home Assistant)."
    )


def resolve_channel(args: argparse.Namespace, scheme, dps: dict) -> str:
    if args.channel is None and args.command in ("gradient", "effect"):
        # first channel that supports color (dp51 panels: the color light)
        colored = [ch for ch in scheme.channels(dps) if scheme.capabilities(ch, dps).color]
        if not colored:
            fail("this light reports no channel that supports color")
        return colored[0]
    channel = codec.CHANNEL_COLOR if args.channel == "color" else codec.CHANNEL_MAIN
    return channel if channel in scheme.channels(dps) else codec.CHANNEL_MAIN


# -- output ---------------------------------------------------------------------
def show(dps: dict, scheme) -> None:
    print("\nRaw datapoints:")
    for key in sorted(dps, key=lambda x: int(x) if x.isdigit() else 0):
        print(f"  DP {key:>3}: {dps[key]!r}")
    record = codec.decode_dp51(dps.get("51"))
    if record:
        names = ("flags", "hue", "sat", "val", "white_bri", "white_temp")
        print("  DP 51 decoded:", dict(zip(names, record)))
    print(f"\nDetected scheme: {scheme.key}")
    for ch in scheme.channels(dps):
        st = scheme.decode(ch, dps)
        print(
            f"  {ch:6}: {'ON ' if st.is_on else 'OFF'}  brightness={st.brightness}/255  "
            f"temp={st.color_temp_kelvin}K  hs={st.hs_color}  mode={st.color_mode}"
        )


# -- commands -------------------------------------------------------------------
def cmd_watch(dev, dps: dict, scheme) -> None:
    show(dps, scheme)
    print("\nWatching for changes, operate the light in the app now (Ctrl+C to stop)...")
    try:
        while True:
            reply = dev.receive()
            if isinstance(reply, dict) and reply.get("dps"):
                changed = {str(k): v for k, v in reply["dps"].items()}
                print(time.strftime("%H:%M:%S"), changed)
                record = codec.decode_dp51(changed.get("51"))
                if record:
                    print("          DP 51 =", record)
            else:
                dev.heartbeat(nowait=True)
    except KeyboardInterrupt:
        print("\nStopped.")


def cmd_gradient(dev, dps: dict, scheme, channel: str, args: argparse.Namespace) -> None:
    """Send a continuous color gradient until Ctrl+C is pressed."""
    if (args.hue_from is None) != (args.hue_to is None):
        fail("--from and --to must be given together")
    if args.duration <= 0 or args.interval < MIN_INTERVAL:
        fail(f"--duration must be > 0 and --interval at least {MIN_INTERVAL} s")
    brightness = percent_to_ha(args.brightness)
    span = (
        "full color wheel"
        if args.hue_from is None
        else f"{args.hue_from:g} <-> {args.hue_to:g} deg"
    )
    print(
        f"Color gradient on channel {channel}: {span}, {args.duration:g} s per cycle, "
        f"one command every {args.interval:g} s (Ctrl+C to stop)."
    )

    dps = dict(dps)
    start = time.monotonic()
    errors = 0
    try:
        while True:
            step = time.monotonic()
            hue = codec.gradient_hue((step - start) / args.duration, args.hue_from, args.hue_to)
            cmd = codec.Command(on=True, brightness=brightness, hs_color=(hue, args.saturation))
            values = scheme.encode(channel, dps, cmd)
            dps.update(values)  # so the next step builds on the new state
            if args.dry_run:
                print(f"  {hue:6.1f} deg  {values}")
            else:
                reply = dev.set_multiple_values(values)
                if isinstance(reply, dict) and "Error" in reply:
                    errors += 1
                    print(f"  warning: {reply.get('Error')} ({errors} consecutive errors)")
                    if errors >= MAX_ERRORS:
                        fail("the light stopped responding, aborting")
                else:
                    errors = 0
                    print(f"\r  hue {hue:6.1f} deg", end="", flush=True)
            # keep the interval regardless of how long sending took
            time.sleep(max(0.0, args.interval - (time.monotonic() - step)))
    except KeyboardInterrupt:
        print("\nStopped.")


def cmd_effect(dev, dps: dict, scheme, channel: str, args: argparse.Namespace) -> None:
    """Play a software effect (same as in Home Assistant) until Ctrl+C is pressed."""
    if not effects.MIN_SPEED <= args.speed <= effects.MAX_SPEED:
        fail(f"--speed must be between {effects.MIN_SPEED:g} and {effects.MAX_SPEED:g} %")
    state = scheme.decode(channel, dps)
    base_hs = state.hs_color if state.color_mode == codec.MODE_COLOR else None
    effect = effects.create(args.name, base_hs)
    if args.brightness is not None:
        brightness = percent_to_ha(args.brightness)
    else:
        brightness = state.brightness if state.is_on and state.brightness else 255
    interval = max(MIN_INTERVAL, effect.interval)
    print(
        f"Effect {effect.name} on channel {channel}, speed {args.speed:g} %, "
        f"one command every {interval:g} s (Ctrl+C to stop)."
    )

    dps = dict(dps)
    phase = 0.0
    last = time.monotonic()
    errors = 0
    try:
        while True:
            now = time.monotonic()
            step = (now - last) * (args.speed / 100.0) / effect.period
            phase += step
            last = now
            frame = effect.frame(phase, step)
            cmd = codec.Command(
                on=True,
                brightness=max(1, round(brightness * frame.brightness)),
                hs_color=(frame.hue, frame.saturation),
            )
            values = scheme.encode(channel, dps, cmd)
            dps.update(values)
            text = (
                f"hue {frame.hue:5.1f}  sat {frame.saturation:5.1f}  "
                f"brightness {frame.brightness * 100:5.1f} %"
            )
            if args.dry_run:
                print(f"  {text}  {values}")
            else:
                reply = dev.set_multiple_values(values)
                if isinstance(reply, dict) and "Error" in reply:
                    errors += 1
                    print(f"\n  warning: {reply.get('Error')} ({errors} consecutive errors)")
                    if errors >= MAX_ERRORS:
                        fail("the light stopped responding, aborting")
                else:
                    errors = 0
                    print(f"\r  {text}", end="", flush=True)
            time.sleep(max(0.0, interval - (time.monotonic() - now)))
    except KeyboardInterrupt:
        print("\nStopped.")


def build_values(args: argparse.Namespace, scheme, channel: str, dps: dict) -> dict:
    if args.command == "raw":
        try:
            return {str(k): v for k, v in json.loads(args.json).items()}
        except (ValueError, AttributeError) as err:
            fail(f"invalid JSON object: {err}")
    cmd = codec.Command(
        on=args.command != "off", brightness=percent_to_ha(getattr(args, "brightness", None))
    )
    if args.command == "white":
        cmd.color_temp_kelvin = args.kelvin
    elif args.command == "color":
        cmd.hs_color = (args.hue, args.saturation)
    elif args.command == "brightness":
        cmd.brightness = percent_to_ha(args.percent)
    return scheme.encode(channel, dps, cmd)


# -- argument parsing -----------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    conn = common.add_argument_group("connection (overrides .env / OSRAM_* variables)")
    conn.add_argument("--env", help="path to the .env file (default: ./.env or next to this script)")
    conn.add_argument("--host", "--ip", dest="host", help="IP address (OSRAM_HOST)")
    conn.add_argument("--device-id", "--id", dest="device_id", help="device id (OSRAM_DEVICE_ID)")
    conn.add_argument("--local-key", "--key", dest="local_key", help="local key (OSRAM_LOCAL_KEY)")
    conn.add_argument("--protocol", choices=list(settings.PROTOCOLS),
                      help="protocol version (OSRAM_PROTOCOL_VERSION)")
    conn.add_argument("--scheme", choices=codec.SCHEMES, help="datapoint scheme (OSRAM_SCHEME)")
    conn.add_argument("--kelvin-min", type=int, help="warmest color temperature (OSRAM_KELVIN_MIN)")
    conn.add_argument("--kelvin-max", type=int, help="coolest color temperature (OSRAM_KELVIN_MAX)")

    sending = argparse.ArgumentParser(add_help=False)
    sending.add_argument("--channel", choices=["main", "color"],
                         help="for panels with main and color light (scheme dp51); "
                              "default: main, for gradient the color light")
    sending.add_argument("--dry-run", action="store_true", help="only print what would be sent")

    bright = argparse.ArgumentParser(add_help=False)
    bright.add_argument("--brightness", type=float, metavar="PERCENT", help="brightness 1-100 %%")

    parser = argparse.ArgumentParser(
        prog="panel_cli.py", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    sub.add_parser("status", parents=[common], help="show datapoints and decoded state")
    sub.add_parser("watch", parents=[common], help="print state changes live")
    sub.add_parser("on", parents=[common, sending, bright], help="turn on")
    sub.add_parser("off", parents=[common, sending], help="turn off")

    p = sub.add_parser("white", parents=[common, sending, bright], help="white light")
    p.add_argument("kelvin", type=int, nargs="?", default=4000, help="color temperature (default 4000)")

    p = sub.add_parser("color", parents=[common, sending, bright], help="colored light")
    p.add_argument("hue", type=float, help="hue 0-360")
    p.add_argument("saturation", type=float, nargs="?", default=100.0, help="saturation 0-100 (default 100)")

    p = sub.add_parser("brightness", parents=[common, sending], help="set brightness only")
    p.add_argument("percent", type=float, help="brightness 1-100")

    p = sub.add_parser("raw", parents=[common, sending], help="send raw datapoints as JSON")
    p.add_argument("json", help='e.g. \'{"20": true}\'')

    p = sub.add_parser("gradient", parents=[common, sending, bright],
                       help="continuous color gradient until Ctrl+C")
    p.add_argument("--from", dest="hue_from", type=float, metavar="HUE",
                   help="start hue; with --to the gradient goes back and forth")
    p.add_argument("--to", dest="hue_to", type=float, metavar="HUE",
                   help="end hue (may exceed 360 to wrap around red)")
    p.add_argument("--duration", type=float, default=30.0, help="seconds per cycle (default 30)")
    p.add_argument("--interval", type=float, default=0.5,
                   help=f"seconds between commands (default 0.5, minimum {MIN_INTERVAL})")
    p.add_argument("--saturation", type=float, default=100.0, help="saturation 0-100 (default 100)")

    p = sub.add_parser("effect", parents=[common, sending, bright],
                       help="play an effect (rainbow, water, fire ...) until Ctrl+C")
    p.add_argument("name", choices=list(effects.EFFECTS), help="effect to play")
    p.add_argument("--speed", type=float, default=effects.DEFAULT_SPEED, metavar="PERCENT",
                   help=f"speed {effects.MIN_SPEED:g}-{effects.MAX_SPEED:g} %% (default 100)")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    cfg = load_config(args)
    dev, dps = connect(cfg)
    scheme = codec.make_scheme(cfg.scheme, dps, cfg.kelvin_min, cfg.kelvin_max)

    if args.command == "status":
        show(dps, scheme)
        return
    if args.command == "watch":
        cmd_watch(dev, dps, scheme)
        return

    channel = resolve_channel(args, scheme, dps)
    if args.command == "gradient":
        cmd_gradient(dev, dps, scheme, channel, args)
        return
    if args.command == "effect":
        cmd_effect(dev, dps, scheme, channel, args)
        return

    values = build_values(args, scheme, channel, dps)
    print(f"Sending ({channel}): {values}")
    if args.dry_run:
        return
    reply = dev.set_multiple_values(values)
    if isinstance(reply, dict) and "Error" in reply:
        fail(f"command failed: {reply}")
    time.sleep(1)
    reply = dev.status()
    show({**dps, **{str(k): v for k, v in (reply.get("dps") or {}).items()}}, scheme)


if __name__ == "__main__":
    main()
