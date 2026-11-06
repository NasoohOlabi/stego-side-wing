#!/usr/bin/env python3
"""Label Wren annotation packets one item at a time. Does not open sealed keys or a1."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import uuid4

_REPO = Path(__file__).resolve().parent.parent
_SRC = _REPO / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from infrastructure.json_logging import bind_trace_id, reset_trace_id  # noqa: E402
from infrastructure.stdio_utf8 import configure_stdio_utf8  # noqa: E402
from services.wren_labeling import WrenLabelingSession, resolve_packet  # noqa: E402

_PACKET_HELP = (
    "parent_fit | rhetorical | w2 | w4 "
    "(aliases: parent_fit_audit, rhetorical_audit, w2_annotation, w4_annotation)"
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Examples:\n"
            "  uv run python scripts/label_wren_packets.py parent_fit\n"
            "  uv run python scripts/label_wren_packets.py rhetorical\n"
            "  uv run python scripts/label_wren_packets.py w2\n"
            "  uv run python scripts/label_wren_packets.py w2 --annotator annotator2\n"
            "  uv run python scripts/label_wren_packets.py w4\n"
            "Keys: y/n, or conversational_act enums; s skip; q quit. Resume skips completed ids."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("packet", help=_PACKET_HELP)
    parser.add_argument(
        "--annotator",
        default="nasouh",
        choices=("nasouh", "annotator2"),
        help="w2 dual sheet only uses annotator2; other packets write nasouh_labels.jsonl",
    )
    parser.add_argument("--packet-dir", default=None, help="override packet directory (tests)")
    return parser.parse_args(argv)


def _write_tty(text: str) -> None:
    sys.stdout.write(text if text.endswith("\n") else text + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    configure_stdio_utf8()
    args = parse_args(argv)
    spec = resolve_packet(args.packet)
    packet_dir = Path(args.packet_dir) if args.packet_dir else _REPO / spec.relative_dir
    token = bind_trace_id(str(uuid4()))
    try:
        session = WrenLabelingSession(
            spec,
            packet_dir,
            args.annotator,
            read_line=input,
            write=_write_tty,
        )
        return session.run()
    finally:
        reset_trace_id(token)


if __name__ == "__main__":
    raise SystemExit(main())
