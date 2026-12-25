"""VoxForge masaüstü paketi. Hiçbir şey indirmez; yalnız önbellekteki Electron ZIP'ini ve kurulu Python'u kullanır.

  python scripts/desktop/package.py            kaynak koddan açmak için pencere çalışma zamanını hazırlar
  python scripts/desktop/package.py --portable taşınabilir klasörü ve ZIP'i üretir, sonra ZIP'i açıp denetler
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESKTOP, RELEASE = ROOT / "desktop", ROOT / "desktop" / "release"
ELECTRON_VERSION = "45.7.0"
ELECTRON_SHA256 = "911cf1d9f6f0af55971f53a3e316b5c22706eaba6c54095f976446932c3cfd82"  # Electron'un SHASUMS256.txt kaydı
# Yalnız çekirdek ve ekranlar. Motor paketleri (torch, TTS, voxcpm) ve modeller pakete girmez.
PACKAGES = ("fastapi", "uvicorn", "starlette", "pydantic", "python-multipart", "numpy", "scipy")
CORE = ("voxforge", "scripts", "examples", "docs/QUICKSTART.md", "docs/OTOMASYON.md", "docs/DESKTOP.md", "docs/MODEL_MANAGER.md", "docs/GAME_VOICE_STUDIO.md", "docs/AI_DIRECTOR.md", "docs/EDITOR_BOOK_DUBBING.md", "docs/QUALITY_DIRECTOR.md")
SKIP_LIB = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "__pycache__", "pydoc_data"}
PRIVATE = ("profiles/", "studio_projects/", "outputs/", "datasets/", "recordings/", "checkpoints/", "experiments/")
PRIVATE_SUFFIX = (".wav", ".mp3", ".flac", ".m4a", ".safetensors", ".pth", ".pt", ".ckpt", ".gguf", ".onnx", ".sqlite3", ".db", ".env")

README = """VoxForge {version}, taşınabilir sürüm adayı

Açmak için VoxForge.exe dosyasını çalıştırın. Kurulum yapmaz, kayıt defterine yazmaz.
Kısa kullanım: uygulamadaki Rehber sayfası veya resources\\core\\docs\\QUICKSTART.md dosyası.
Program imzalanmamıştır; Windows ilk açılışta uyarı gösterebilir.

Projeleriniz ve sesleriniz bu klasördeki data klasöründe durur. Yeni sürüme geçerken data klasörünü taşıyın.
Var olan VoxForge klasörünüzü açmak için voxforge.json içindeki "data" değerine o klasörün yolunu yazın.

Ses modelleri pakette yoktur ve program onları indirmez. Modeller sayfası hangi dosyanın nereye konacağını gösterir.
Model yokken "Deneme sesi (TEST)" ile bütün ekranlar çalışır; o ses yalnız bip üretir.
MP3, M4B ve video için bilgisayarda FFmpeg kurulu olmalıdır.

VoxForge'un kendi lisansı henüz seçilmedi. Paketi başkalarına dağıtmayın. Bileşenlerin lisansları lisanslar klasöründedir.
"""


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def electron_zip() -> Path:
    data = Path(os.environ.get("AVENOX_DATA_ROOT") or Path(ROOT.anchor) / "AvenoxData")
    return data / "Cache" / "electron-dl" / f"electron-v{ELECTRON_VERSION}-win32-x64.zip"


def unpack_electron(source: Path, target: Path) -> None:
    if not source.is_file():
        raise SystemExit(f"WAITING_RUNTIME: Electron {ELECTRON_VERSION} önbellekte yok: {source}\nPencere yerine tarayıcıyla açabilirsiniz: run_desktop.ps1 -Browser")
    if digest(source) != ELECTRON_SHA256:
        raise SystemExit(f"Electron dosyası beklenen özetle eşleşmiyor: {source}")
    shutil.rmtree(target, ignore_errors=True)
    with zipfile.ZipFile(source) as archive:
        archive.extractall(target)


def requirements(names: tuple[str, ...]) -> dict[str, metadata.Distribution]:
    """Installed distributions needed at run time, followed through their own metadata."""
    from packaging.requirements import Requirement

    found: dict[str, metadata.Distribution] = {}
    queue = list(names)
    while queue:
        name = queue.pop().lower().replace("_", "-")
        if name in found:
            continue
        found[name] = item = metadata.distribution(name)
        for text in item.requires or []:
            need = Requirement(text)
            if need.marker is None or need.marker.evaluate({"extra": ""}):
                queue.append(need.name)
    return found


def copy_python(target: Path) -> None:
    base = Path(sys.base_prefix)
    target.mkdir(parents=True)
    for name in ("python.exe", "python3.dll", f"python{sys.version_info.major}{sys.version_info.minor}.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        shutil.copy2(base / name, target / name)
    drop = shutil.ignore_patterns("__pycache__", "*.pdb", "_test*.pyd", "_tkinter.pyd", "tcl*.dll", "tk*.dll", "_ctypes_test.pyd")
    shutil.copytree(base / "DLLs", target / "DLLs", ignore=drop)
    shutil.copytree(base / "Lib", target / "Lib", ignore=lambda folder, names: {n for n in names if n in SKIP_LIB})
    site = target / "Lib" / "site-packages"
    for item in requirements(PACKAGES).values():
        for file in item.files or []:
            source = Path(item.locate_file(file))
            if ".." in file.parts or "__pycache__" in file.parts or "tests" in file.parts or not source.is_file():
                continue
            place = site / Path(*file.parts)
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, place)


def core_files() -> list[str]:
    """Source files Git knows or would accept, so ignored personal data can never be picked up."""
    listed = subprocess.run(["git", "ls-files", "-z", "-co", "--exclude-standard", "--", *CORE], cwd=ROOT, capture_output=True, check=True).stdout
    names = sorted({name for name in listed.decode("utf-8").split("\0") if name and (ROOT / name).is_file()})
    return [name for name in names if not name.startswith("scripts/desktop/")]


def forbidden(names: list[str]) -> list[str]:
    ours = [name for name in names if not name.startswith(("runtime/", "locales/"))]
    return [name for name in ours if name.lower().endswith(PRIVATE_SUFFIX) or any(f"/{part}" in f"/{name}" for part in PRIVATE)]


def portable(source: Path) -> Path:
    version = json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))["version"]
    if not (DESKTOP / "dist" / "index.html").is_file():
        raise SystemExit("Önce ekranları derleyin: cd desktop; npx --offline vite build")
    name = f"VoxForge-{version}-win-x64-imzasiz"
    folder = RELEASE / name
    if (folder / "data").exists():
        raise SystemExit(f"{folder} içinde kullanıcı verisi (data) var; üzerine yazılmadı. Klasörü taşıyın.")
    unpack_electron(source, folder)
    (folder / "electron.exe").rename(folder / "VoxForge.exe")
    resources = folder / "resources"
    (resources / "default_app.asar").unlink(missing_ok=True)
    app = resources / "app"
    shutil.copytree(DESKTOP / "electron", app / "electron")
    shutil.copytree(DESKTOP / "dist", app / "dist")
    (app / "package.json").write_text(json.dumps({"name": "voxforge", "productName": "VoxForge", "version": version, "main": "electron/main.cjs"}), encoding="utf-8")
    for name_ in core_files():
        place = resources / "core" / name_
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name_, place)
    copy_python(folder / "runtime")
    licenses = folder / "lisanslar"
    licenses.mkdir()
    for file in ("LICENSE", "LICENSES.chromium.html"):
        shutil.move(folder / file, licenses / f"electron-{file}")
    for module in ("react", "react-dom", "scheduler"):
        shutil.copy2(DESKTOP / "node_modules" / module / "LICENSE", licenses / f"{module}-LICENSE")
    lines = [f"{item.metadata['Name']} {item.version}: {item.metadata.get('License-Expression') or (item.metadata.get('License') or '').splitlines()[0:1] or 'dist-info klasöründe'}" for item in requirements(PACKAGES).values()]
    (licenses / "python-paketleri.txt").write_text("Lisans metinleri runtime/Lib/site-packages altındaki dist-info klasörlerindedir.\n" + "\n".join(sorted(lines)) + "\n", encoding="utf-8")
    (folder / "voxforge.json").write_text(json.dumps({"data": "", "python": ""}, indent=2), encoding="utf-8")
    (folder / "OKU.txt").write_text(README.format(version=version), encoding="utf-8-sig")
    listing = {path.relative_to(folder).as_posix(): {"size": path.stat().st_size, "sha256": digest(path)} for path in sorted(folder.rglob("*")) if path.is_file()}
    leaked = forbidden(list(listing))
    if leaked:
        raise SystemExit(f"Pakete kişisel veri veya model girmemeli: {leaked[:5]}")
    (folder / "dosyalar.json").write_text(json.dumps({"version": version, "signed": False, "files": listing}, indent=1), encoding="utf-8")
    archive = RELEASE / f"{name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as handle:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                handle.write(path, f"{name}/{path.relative_to(folder).as_posix()}")
    return archive


def verify(archive: Path) -> dict:
    """Open the finished ZIP in a clean folder and compare every file with the list inside it."""
    with tempfile.TemporaryDirectory(prefix="voxforge-paket-") as temporary, zipfile.ZipFile(archive) as handle:
        broken = handle.testzip()
        if broken:
            raise SystemExit(f"ZIP bozuk (CRC): {broken}")
        handle.extractall(temporary)
        folder = Path(temporary) / archive.stem
        listed = json.loads((folder / "dosyalar.json").read_text(encoding="utf-8"))
        found = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()} - {"dosyalar.json"}
        if found != set(listed["files"]):
            raise SystemExit("ZIP içindeki dosyalar listeyle aynı değil.")
        wrong = [name for name, item in listed["files"].items() if digest(folder / name) != item["sha256"]]
        if wrong:
            raise SystemExit(f"İçeriği farklı dosyalar: {wrong[:5]}")
        env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")} | {"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        test = "import sys, voxforge.api.app as a, numpy, scipy.signal, sqlite3, ssl; print(a.VERSION, sys.prefix)"
        ran = subprocess.run([folder / "runtime" / "python.exe", "-X", "utf8", "-c", test], cwd=folder / "resources" / "core", env=env, capture_output=True, text=True, encoding="utf-8")
        if ran.returncode or not ran.stdout.startswith(listed["version"]):
            raise SystemExit(f"Paketteki Python çekirdeği açamadı: {ran.stderr[-800:]}")
        return {"zip": str(archive), "bytes": archive.stat().st_size, "sha256": digest(archive), "files": len(found), "version": listed["version"], "signed": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--electron-zip", type=Path, default=electron_zip())
    args = parser.parse_args()
    if args.portable:
        print(json.dumps(verify(portable(args.electron_zip)), ensure_ascii=False, indent=2))
    else:
        unpack_electron(args.electron_zip, RELEASE / "electron")
        print(f"Hazır: {RELEASE / 'electron' / 'electron.exe'}")


if __name__ == "__main__":
    main()
