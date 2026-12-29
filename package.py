"""Create a local install archive. It never connects to Home Assistant."""

import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "custom_components" / "house_lookout"
KINDS = (".py", ".json", ".js", ".woff2", ".txt", ".wav", ".png")


def main() -> Path:
    """Pack the integration and its README. The tests and the preview stay out."""
    version = json.loads((SOURCE / "manifest.json").read_text())["version"]
    destination = ROOT / "dist" / f"house-lookout-{version}.zip"
    destination.parent.mkdir(exist_ok=True)
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for path in sorted(SOURCE.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix in KINDS:
                archive.write(path, path.relative_to(ROOT))
        archive.write(ROOT / "README.md", "house-lookout-docs/README.md")
    print(destination)
    return destination


if __name__ == "__main__":
    main()
