"""Compare independently captured desktop/browser client states without scaling or masking."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops


def _capture(directory):
    data = json.loads((directory / "state.json").read_text(encoding="utf-8"))
    for key in ("scenario", "client", "controls", "effects"):
        if key not in data:
            raise ValueError(f"Missing capture field: {key}")
    if not data["scenario"]:
        raise ValueError("Missing scenario settings")
    with Image.open(directory / "client.png") as source:
        image = source.convert("RGB")
    if list(image.size) != data["client"]:
        raise ValueError("Recorded client dimensions do not match the screenshot")
    return data, image


def _differences(left, right, path=""):
    if type(left) is type(right) and isinstance(left, dict):
        for key in sorted(left.keys() | right.keys()):
            child = f"{path}.{key}" if path else key
            if key not in left or key not in right:
                yield child
            else:
                yield from _differences(left[key], right[key], child)
    elif isinstance(left, list) and isinstance(right, list):
        for index in range(max(len(left), len(right))):
            child = f"{path}[{index}]"
            if index >= min(len(left), len(right)):
                yield child
            else:
                yield from _differences(left[index], right[index], child)
    elif left != right or type(left) is not type(right):
        yield path


def compare_state(reference: Path, candidate: Path, evidence: Path):
    """Save auditable metrics and byte-scale RGB differences. Never normalize geometry."""
    ref, left = _capture(reference)
    web, right = _capture(candidate)
    if ref["scenario"] != web["scenario"]:
        raise ValueError("The two captures must have the same scenario")
    if evidence.resolve() in {reference.resolve(), candidate.resolve()}:
        raise ValueError("Write the comparison separately from its input captures")
    fields = list(_differences(ref, web))
    evidence.mkdir(parents=True, exist_ok=True)
    count = box = None
    if left.size == right.size:
        diff = ImageChops.difference(left, right)
        channels = diff.split()
        mask = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
        count = left.width * left.height - mask.histogram()[0]
        box = mask.getbbox()
        diff.save(evidence / "difference.png")
        Image.blend(left, right, 0.5).save(evidence / "overlay.png")
    else:
        for name in ("difference.png", "overlay.png"):
            (evidence / name).unlink(missing_ok=True)
    result = {"identical": not fields and count == 0, "field_differences": fields,
              "different_pixels": count, "difference_box": list(box) if box else None}
    (evidence / "comparison.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("reference", "candidate", "evidence"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    report = compare_state(args.reference, args.candidate, args.evidence)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["identical"] else 1)
