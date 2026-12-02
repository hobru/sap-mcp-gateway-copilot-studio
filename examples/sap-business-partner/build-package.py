"""Build the flat Cowork ZIP and standard Microsoft 365 app-package ZIP."""

import argparse
import json
import zipfile
from pathlib import Path


def build_packages(source, output):
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8-sig"))
    tools = (source / "toolDescription.json").read_bytes()
    json.loads(tools)
    skill = (source / "skills" / "sap-business-partner" / "SKILL.md").read_bytes()
    shared = {
        "color.png": (source / "color.png").read_bytes(),
        "outline.png": (source / "outline.png").read_bytes(),
        "toolDescription.json": tools,
    }
    flat_manifest = {key: value for key, value in manifest.items() if key != "agentSkills"}
    variants = [
        ("sap-business-partner-cowork-upload.zip", flat_manifest, "SKILL.md"),
        ("sap-business-partner-app-package.zip", manifest, "skills/sap-business-partner/SKILL.md"),
    ]
    output.mkdir(parents=True, exist_ok=True)
    for filename, package_manifest, skill_path in variants:
        files = {
            **shared,
            "manifest.json": (json.dumps(package_manifest, indent=2) + "\n").encode("utf-8"),
            skill_path: skill,
        }
        destination = output / filename
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in sorted(files.items()):
                entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, content)
        with zipfile.ZipFile(destination) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"ZIP integrity check failed: {destination}")
        print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Output directory (default: this script's folder)")
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    build_packages(source, args.output or source)
