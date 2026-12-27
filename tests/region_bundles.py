"""The archive an export saves, unpacked for its replay as a researcher unpacks it."""
import zipfile
from pathlib import Path


def unpacked(output: Path) -> Path:
    """The folder of `output/analysis.zip`, beside it."""
    bundle = output / "bundle"
    with zipfile.ZipFile(output / "analysis.zip") as archive:
        archive.extractall(bundle)
    return bundle
