"""Calculate v0.6 layout quality scores from two reviewer-owned JSON files.

This CLI consumes trusted measurements. It does not run tools, verify a GDS,
or authorize a submission to certify its own inputs. Both physical checks
and post-layout simulation must pass before a quality score is available.
"""
import argparse
import json
import math
from pathlib import Path
import sys

import scorecard


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key: {key}")
        obj[key] = value
    return obj


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite JSON number")
    return number


def read_object(path):
    data = json.loads(path.read_bytes(), object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} should contain a JSON object")
    return data


def calculate(evidence, reference):
    if set(evidence) != {"gates", "project", "measurements"}:
        raise ValueError("expected gates, project and measurements from the reviewer")
    if any(not isinstance(part, dict) for part in evidence.values()):
        raise ValueError("reviewer inputs must be JSON objects")
    if not isinstance(reference, dict):
        raise ValueError("expected a reference object")
    # The core derives nonregression again from the same measurement vector.
    return scorecard.evaluate(**evidence, reference=reference)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True, help="Reviewer gates, project checks and measurements")
    parser.add_argument("--reference", type=Path, required=True, help="Independently frozen targets and guard limits")
    parser.add_argument("--out", type=Path, help="New JSON file (default: stdout)")
    args = parser.parse_args()
    try:
        result = calculate(read_object(args.evidence), read_object(args.reference))
        raw = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.out:
            with args.out.open("x", encoding="utf-8", newline="\n") as output:
                output.write(raw)
        else:
            sys.stdout.write(raw)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as error:
        parser.error(str(error))
    return 0 if result["rankable"] else 1


if __name__ == "__main__":
    sys.exit(main())
