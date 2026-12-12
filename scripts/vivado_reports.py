"""Read timing and utilisation values from Vivado reports."""

import re


def required_match(pattern, contents, label):
    match = re.search(pattern, contents, re.MULTILINE)
    if match is None:
        raise ValueError(f"Could not find {label} in the Vivado reports")
    return match.group(1)


def report_value(report, label):
    return required_match(
        rf"^\|\s*{re.escape(label)}\s*\|\s*([^|]+)", report, label
    ).strip()


def timing_summary(report):
    summary = report.split("| Design Timing Summary", 1)[1]
    row = required_match(
        r"^\s*-{3,}[^\n]*\n[ \t]*([+-]?\d[^\n]*)", summary, "timing summary"
    )
    wns, _, setup_failures, _, whs, _, hold_failures, *_ = row.split()
    status = required_match(
        r"^\s*(All user specified timing constraints are met\.|"
        r"Timing constraints are not met\.)",
        summary,
        "timing status",
    )
    return {
        "setup_slack_ns": float(wns),
        "hold_slack_ns": float(whs),
        "setup_failing_endpoints": int(setup_failures),
        "hold_failing_endpoints": int(hold_failures),
        "status": status,
    }
