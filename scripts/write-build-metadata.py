"""Write the sidecar for a completed v1.0 release rebuild."""

from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import sys


from vivado_reports import report_value, required_match, timing_summary


source_commit = sys.argv[1]
run = Path("fpga/B210_Project_Firmwire.runs/impl_1")
log = Path("vivado.log").read_text(errors="replace")
timing = (run / "b200_timing_summary_routed.rpt").read_text(errors="replace")
utilisation = (run / "b200_utilization_placed.rpt").read_text(errors="replace")
power = (run / "b200_power_routed.rpt").read_text(errors="replace")

tool = required_match(r"^# (Vivado v[^\r\n]+)", log, "Vivado version")
builds = [
    required_match(rf"^# {name} Build (\d+)", log, name)
    for name in ("SW", "IP", "SharedData")
]
summary = timing_summary(timing)
luts = int(report_value(utilisation, "Slice LUTs"))
bram = report_value(utilisation, "Block RAM Tile")
dsps = report_value(utilisation, "DSPs")
watts = report_value(power, "Total On-Chip Power (W)")
confidence = report_value(power, "Confidence Level").lower()

image = Path("rebuilt.bin").read_bytes()
release = Path("released.bin").read_bytes()
comparison = "Byte-for-byte match" if image == release else "Binary differs"
date = datetime.now(timezone.utc).date()

Path("rebuilt.md").write_text(
    f"""# B210 Kintex-7 release rebuild

- Source: tag `v1.0`, commit `{source_commit}`
- Project and part: `fpga/B210_Project_Firmwire.xpr`, `xc7k325tffg676-2`
- Tool: {tool}. Software build `{builds[0]}`, IP build `{builds[1]}`,
  SharedData build `{builds[2]}`.
- Build date: {date} (UTC)
- Raw image: {len(image):,} bytes, SHA-256 `{sha256(image).hexdigest()}`
- Release image SHA-256: `{sha256(release).hexdigest()}`
- Release comparison: {comparison}.

| Metric | Result |
| --- | ---: |
| Routed setup slack (WNS) | {summary['setup_slack_ns']:+.3f} ns |
| Routed hold slack (WHS) | {summary['hold_slack_ns']:+.3f} ns |
| Slice LUTs | {luts:,} |
| BRAM tiles / DSPs | {bram} / {dsps} |
| Estimated on-chip power | {watts} W ({confidence} confidence) |

{summary['status']} Power is a tool estimate.
"""
)
