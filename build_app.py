#!/usr/bin/env python3
"""Build and verify a temporary Mac bundle; never install it."""
import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile


def main():
    root=Path(__file__).resolve().parent
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args();destination=args.output.resolve()
    if destination.exists() or destination.suffix!=".app": parser.error("Choose a new .app destination")
    version=(root/"VERSION").read_text().strip()
    if len(version.split("."))!=3 or not all(x.isdigit() for x in version.split(".")): parser.error("Invalid VERSION")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="band-tuner-build-",dir=destination.parent) as temporary:
        bundle=Path(temporary)/destination.name
        contents=bundle/"Contents";resources=contents/"Resources";executable=contents/"MacOS"/"IC7300BandTuner"
        resources.mkdir(parents=True);executable.parent.mkdir()
        for name in ("band_tuner.py","hardware.py","session.py","simulator.py","reports.py","tuner.py","radio_io.py","policy.py","probe.py","timing.py","VERSION"):
            (resources/name).write_bytes((root/name).read_bytes())
        info={"CFBundleName":"IC-7300 Band Tuner","CFBundleDisplayName":"IC-7300 Band Tuner","CFBundleIdentifier":"local.ic7300.band-tuner","CFBundleExecutable":executable.name,"CFBundlePackageType":"APPL","CFBundleShortVersionString":version,"CFBundleVersion":version,"LSMinimumSystemVersion":"13.0","NSHighResolutionCapable":True}
        (contents/"Info.plist").write_bytes(plistlib.dumps(info))
        environment=os.environ.copy();environment["MACOSX_DEPLOYMENT_TARGET"]="13.0"
        environment["CLANG_MODULE_CACHE_PATH"]=str(Path(temporary)/"module-cache")
        subprocess.run(["xcrun","swiftc","-swift-version","5","-warnings-as-errors","-O","-framework","Cocoa",str(root/"BandTunerApp.swift"),"-o",str(executable)],check=True,env=environment)
        subprocess.run(["/usr/bin/xattr","-cr",str(bundle)],check=True)
        subprocess.run(["codesign","--force","--sign","-","--timestamp=none",str(bundle)],check=True)
        subprocess.run(["codesign","--verify","--deep","--strict",str(bundle)],check=True)
        subprocess.run([str(executable),"--self-check"],check=True)
        if destination.exists(): raise FileExistsError("Destination appeared during build")
        bundle.rename(destination)
    print("Built "+str(destination))


if __name__=="__main__": main()
