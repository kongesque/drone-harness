"""Download what `sources.json` lists into a folder of its own, for build.py: python3 -I scripts/demo-room/fetch.py <folder>

About 300 MB, from polyhaven.com and blenderkit.com, all CC0; anything that no longer says so is refused. The files are
other people's: nothing in them is run, here or in build.py. The BlenderKit models come compressed in a way Blender's
Python module cannot read; this program ends by naming the command that unpacks them.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import urllib.request
import uuid

HAVEN, KIT = "https://api.polyhaven.com", "https://www.blenderkit.com/api/v1"


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "asset-fetch/1.0"}), timeout=300) as answer:
        return answer.read()


def save(url: str, folder: Path, name: str):
    to = (folder / name).resolve()
    if not to.is_relative_to(folder.resolve()):
        raise ValueError(f"{name} would be saved outside its folder")
    if not to.exists():
        to.parent.mkdir(parents=True, exist_ok=True)
        part = to.with_name(to.name + ".part")
        part.write_bytes(get(url))
        part.rename(to)


def haven_files(name: str) -> dict:
    return json.loads(get(f"{HAVEN}/files/{name}"))


def model(root: Path, name: str, size: str, kind: str = "gltf", folder: str | None = None, called: str | None = None):
    main = haven_files(name)[kind][size][kind]
    folder = root / (folder or name)
    save(main["url"], folder, called or f"{name}.{kind}")
    for path, part in main["include"].items():
        save(part["url"], folder, path)


def texture(root: Path, name: str, size: str):
    files = haven_files(name)
    for kind in ("Diffuse", "nor_gl"):
        save(files[kind][size]["jpg"]["url"], root / "tex", f"{name}_{kind}.jpg")


def photo(root: Path, name: str):
    save(haven_files(name)["tonemapped"]["url"], root / "tex", f"{name}.jpg")


def kit(root: Path, name: str, asset: str):
    found = json.loads(get(f"{KIT}/search/?query=asset_base_id:{asset}"))["results"][0]
    if found["license"] != "cc_zero":
        raise ValueError(f"{name} is no longer CC0: {found['license']}")
    link = next(f["downloadUrl"] for f in found["files"] if f["fileType"] == "gltf")
    save(json.loads(get(f"{link}?scene_uuid={uuid.uuid4()}"))["filePath"], root / name, f"{name}.glb")


def main():
    root, sources = Path(sys.argv[1]), json.loads(Path(__file__).with_name("sources.json").read_text(encoding="utf-8"))
    only = set(sys.argv[2:])
    jobs = [(name, model, (root, name, size)) for name, size in sources["polyhaven_models"].items()]
    jobs += [(name, model, (root, name, size, "blend", "book_set", "book_set.blend")) for name, size in sources["polyhaven_blend"].items()]
    jobs += [(name, texture, (root, name, size)) for name, size in sources["polyhaven_textures"].items()]
    jobs += [(sources["polyhaven_photo"], photo, (root, sources["polyhaven_photo"]))]
    jobs += [(name, kit, (root, name, each["asset"])) for name, each in sources["blenderkit_models"].items()]
    with ThreadPoolExecutor(6) as pool:
        running = [(name, pool.submit(job, *args)) for name, job, args in jobs if not only or name in only]
        for name, each in running:
            each.result()
            print(name)
    print("Now unpack the BlenderKit models, each in its folder:")
    for name in sources["blenderkit_models"]:
        print(f"  npx @gltf-transform/cli@4.5.1 copy {root / name / name}.glb {root / name}/plain.glb")


if __name__ == "__main__":
    main()
