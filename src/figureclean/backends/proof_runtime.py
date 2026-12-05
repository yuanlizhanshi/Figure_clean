"""Shared native page preparation and PROOF writing, without Adobe runtime calls."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from .proof_geometry import adapt


class NativeRuntime:
    def __init__(self, font_files=None, font=None):
        root = Path(os.environ.get("FIGURECLEAN_ROOT", Path.cwd()))
        inkscape = os.environ.get(
            "FIGURECLEAN_INKSCAPE", str(Path.home() / ".local/opt/figureclean/squashfs-root/AppRun")
        )
        si = Path(os.environ.get("FIGURECLEAN_SI_PATH", root / "third_party/Scientific-Inkscape"))
        proof = os.environ.get("FIGURECLEAN_PROOF")
        env = os.environ.copy()
        env["INKSCAPE_COMMAND"] = inkscape
        config = Path.home() / ".local/opt/figureclean/fonts.conf"
        if config.exists():
            env.setdefault("FONTCONFIG_FILE", str(config))
        fonts = (
            list(font_files)
            if font_files
            else [p for p in os.environ.get("FIGURECLEAN_FONT_FILES", "").split(os.pathsep) if p]
        )
        if not fonts:
            fonts = [str(p) for p in Path("/mnt/c/Windows/Fonts").glob("arial*.ttf")]
        if font:
            # Fontconfig locates installed faces; configured_text verifies the exact family/style.
            for style in ("Regular", "Bold", "Italic", "Bold Italic"):
                matched = subprocess.run(
                    ["fc-match", "-f", "%{file}", f"{font}:style={style}"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                candidate = matched.stdout.strip()
                if matched.returncode == 0 and Path(candidate).is_file() and candidate not in fonts:
                    fonts.append(candidate)
        if not si.joinpath("scientific_inkscape/flatten_plots.py").exists():
            raise ValueError("Configure FIGURECLEAN_SI_PATH with Scientific Inkscape")
        work = Path(os.environ.get("FIGURECLEAN_WORKDIR", root / ".figureclean-work")).resolve()
        work.mkdir(parents=True, exist_ok=True)
        self.root, self.inkscape, self.si = root.resolve(), inkscape, si
        self.proof, self.env, self.fonts, self.work = proof, env, fonts, work

    def command(self, args):
        if self.proof:
            return [self.proof, *args]
        mapped = [a.replace(str(self.root), "/project") for a in args]
        return [
            "docker",
            "exec",
            "-e",
            "LD_LIBRARY_PATH=/opt/proof-deps/lib:/opt/proof-deps/lib/x86_64-linux-gnu:/work/build/lib",
            "-e",
            "FONTCONFIG_FILE=/work/fonts.conf",
            "-e",
            "INKSCAPE_DATADIR=/work/PROOF-vector-workspace/share",
            "figureclean-proof-build",
            "/work/build/bin/inkscape",
            *mapped,
        ]

    def prepare(self, pdf_bytes, folder, options):
        from .proof_export import run, logger

        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        original, imported, flat, geometry = [
            folder / n for n in ("input.pdf", "import.svg", "flat.svg", "geometry.svg")
        ]
        original.write_bytes(pdf_bytes)
        self.stage = "PDF import"
        logger.info("Stage: %s", self.stage)
        run(
            [
                self.inkscape,
                str(original),
                "--pdf-font-strategy=keep",
                "--export-type=svg",
                "--export-filename=" + str(imported),
            ],
            self.env,
        )
        self.stage = "logical text restoration"
        logger.info("Stage: %s", self.stage)
        run(
            [
                sys.executable,
                str(Path(__file__).with_name("scientific_worker.py")),
                str(imported),
                str(flat),
                str(self.si),
                json.dumps(
                    dict(
                        fixtext=True,
                        deepungroup=True,
                        removerectw=options.get("remove_backgrounds", True),
                        removeduppaths=options.get("remove_duplicates", True),
                        removetextclips=options.get("release_text_clipping", True),
                    )
                ),
            ],
            self.env,
        )
        self.stage = "original glyph geometry adaptation"
        logger.info("Stage: %s", self.stage)
        geometry_options = {
            k: v
            for k, v in options.items()
            if k
            in (
                "font",
                "min_font_size",
                "max_font_size",
                "remove_backgrounds",
                "canvas_width",
                "canvas_height",
            )
        }
        try:
            scene = adapt(pdf_bytes, flat, geometry, self.fonts, **geometry_options)
        except KeyError as exc:
            raise ValueError(f"Missing original font or text resource: {exc}. Supply font_files.") from exc
        return geometry, scene

    def write(self, geometry, output):
        from .proof_export import run, logger

        if not self.proof and not Path(geometry).resolve().is_relative_to(self.root):
            raise ValueError("Docker PROOF requires temporary files inside FIGURECLEAN_ROOT")
        logger.info("Stage: native AI serialization")
        run(
            self.command(
                [
                    str(geometry),
                    "--export-extension=org.inkscape.output.ai.native",
                    "--export-filename=" + str(output),
                ]
            ),
            self.env,
        )

    def fingerprint(self):
        """Include actual engine, adapter, SI source and font identities in cache keys."""
        digest = hashlib.sha256()
        sources = list(self.si.rglob("*.py")) + [
            Path(__file__),
            Path(__file__).with_name("proof_geometry.py"),
            Path(__file__).with_name("native_ai.py"),
        ]
        sources += [Path(p) for p in self.fonts]
        for path in sorted(sources):
            digest.update(str(path).encode())
            digest.update(path.read_bytes())
        if self.proof:
            digest.update(Path(self.proof).read_bytes())
            cmd = self.command(["--version"])
        else:
            cmd = ["docker", "exec", "figureclean-proof-build", "sha256sum", "/work/build/bin/inkscape"]
        identity = subprocess.run(cmd, env=self.env, capture_output=True, timeout=60, check=True)
        digest.update(identity.stdout)
        digest.update(os.environ.get("FIGURECLEAN_BACKEND_VERSION", "").encode())
        importer = subprocess.run(
            [self.inkscape, "--version"], env=self.env, capture_output=True, timeout=30, check=True
        )
        digest.update(importer.stdout)
        return digest.hexdigest()
