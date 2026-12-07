"""Generate deterministic plot fixtures with artist-level ground truth."""

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path

import numpy as np

SEED = 301458


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sources", nargs="+", default=["matplotlib", "seaborn", "scanpy"])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"pdf.fonttype": 42, "font.family": "DejaVu Sans", "font.size": 8})
    rng = np.random.default_rng(SEED)
    coordinates = rng.normal(size=(80, 2))
    labels = np.arange(80) % 3
    manifest = []
    for source in args.sources:
        fig, ax = plt.subplots(figsize=(4, 3), dpi=100)
        if source == "matplotlib":
            ax.scatter(*coordinates.T, c=labels, s=12, cmap="viridis", alpha=0.7)
        elif source == "seaborn":
            import seaborn as sns

            sns.scatterplot(
                x=coordinates[:, 0],
                y=coordinates[:, 1],
                hue=labels,
                palette="viridis",
                s=12,
                alpha=0.7,
                ax=ax,
                legend=False,
            )
        elif source == "scanpy":
            import scanpy as sc
            import anndata

            data = anndata.AnnData(np.ones((80, 2)))
            data.obsm["X_umap"] = coordinates.copy()
            sc.pl.umap(data, ax=ax, show=False, size=12)
        else:
            raise ValueError(f"Unknown plotting source: {source}")
        ax.set_xlabel("RNA abundance")
        ax.set_ylabel("Protein abundance")
        ax.set_title("Independent synthetic scatter")
        ax.text(0.04, 0.95, r"$R = 0.084,\ p < 10^{-4}$", transform=ax.transAxes, va="top")
        fig.canvas.draw()
        collection = ax.collections[0]
        face_colors = collection.get_facecolors()
        face_colors = np.asarray([face_colors[i % len(face_colors)] for i in range(len(coordinates))])
        width, height = fig.get_size_inches() * 72
        centers = ax.transData.transform(coordinates) * 72 / fig.dpi
        centers[:, 1] = height - centers[:, 1]
        ground_truth = dict(
            schema_version=1,
            seed=SEED,
            source=source,
            version=importlib.metadata.version(source),
            size_pt=[width, height],
            data_coordinates=coordinates.tolist(),
            marker_centers_pt=centers.tolist(),
            marker_fill_rgba=face_colors.tolist(),
            text=[
                dict(
                    text=text.get_text(),
                    font_size_pt=text.get_fontsize(),
                    font_family=text.get_fontfamily(),
                    rotation=text.get_rotation(),
                )
                for text in fig.findobj(matplotlib.text.Text)
                if text.get_text()
            ],
            coverage=dict(
                data_centers=True,
                semantic_text=True,
                artist_styles=True,
                full_pdf_operator_ground_truth=False,
            ),
        )
        target = args.output / (source + ".pdf")
        fig.savefig(target)
        plt.close(fig)
        truth = target.with_suffix(".ground-truth.json")
        truth.write_text(json.dumps(ground_truth, indent=2))
        manifest.append(
            dict(
                source=source,
                source_version=ground_truth["version"],
                split="synthetic",
                path=target.name,
                sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                ground_truth=truth.name,
                seed=SEED,
                independent_real_world_evidence=False,
            )
        )
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
