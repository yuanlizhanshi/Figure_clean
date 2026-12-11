"""Generate single-page Matplotlib figures with geometric ground truth.

The PDFs are vector Matplotlib exports.  ``ground_truth.json`` records the
top-down PDF-point axes rectangles, tick strings and text roles that were known
before export, so structure recovery can be scored without guessing from the
rendered page.
"""

import json
import math
from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle


def axes_record(ax, figure, ident, role="Plot"):
    width, height = figure.get_size_inches() * 72
    position = ax.get_position()
    x0, x1 = position.x0 * width, (position.x0 + position.width) * width
    y_top = height - (position.y0 + position.height) * height
    y_bottom = height - position.y0 * height
    return dict(
        id=ident,
        role=role,
        bbox_pt=[float(x0), float(y_top), float(x1), float(y_bottom)],
        x_ticks=[t.get_text() for t in ax.get_xticklabels() if t.get_text().strip()],
        y_ticks=[t.get_text() for t in ax.get_yticklabels() if t.get_text().strip()],
        title=ax.get_title() or None,
        xlabel=ax.get_xlabel() or None,
        ylabel=ax.get_ylabel() or None,
    )


def finish(figure, path, payload):
    figure.canvas.draw()
    width, height = figure.get_size_inches() * 72
    payload = dict(payload, page_pt=[float(width), float(height)], pdf=str(path))
    figure.savefig(path, format="pdf")
    plt.close(figure)
    return payload


def scatter_annotated(folder, rng):
    figure, ax = plt.subplots(figsize=(4.4, 3.2))
    x, y = rng.normal(size=(500, 2)).T
    groups = rng.integers(0, 3, len(x))
    ax.scatter(x, y, c=groups, cmap="viridis", s=10, alpha=0.8)
    names = ["GENE1", "GENE2", "GENE3", "GENE4", "GENE5", "GENE6", "GENE7", "GENE8"]
    points = rng.choice(len(x), len(names), replace=False)
    for name, index in zip(names, points):
        ax.annotate(
            name,
            (x[index], y[index]),
            xytext=(x[index] + 0.35, y[index] + 0.35),
            fontsize=6,
            arrowprops=dict(arrowstyle="-", color="#555555", lw=0.5),
        )
    ax.set_xlabel("PC1")
    ax.set_ylabel("PC2")
    ax.set_title("Annotated PCA")
    ax.legend(["A", "B", "C"], title="Group", loc="upper left", fontsize=5, title_fontsize=6)
    payload = finish(
        figure,
        folder / "scatter_annotated.pdf",
        dict(
            axes=[axes_record(ax, figure, "ax0")],
            texts=[dict(text=name, role="Annotation") for name in names]
            + [
                dict(text="PC1", role="XAxisTitle"),
                dict(text="PC2", role="YAxisTitle"),
                dict(text="Annotated PCA", role="PlotTitle"),
                dict(text="Group", role="Legend"),
            ],
        ),
    )
    return payload


def heatmap_colorbar(folder, rng):
    figure, ax = plt.subplots(figsize=(4.0, 3.4))
    data = rng.normal(size=(8, 10))
    image = ax.imshow(data, aspect="auto", cmap="RdBu_r")
    ax.set_xticks(range(10), [f"C{i}" for i in range(10)], fontsize=5)
    ax.set_yticks(range(8), [f"R{i}" for i in range(8)], fontsize=5)
    ax.set_xlabel("Columns")
    ax.set_ylabel("Rows")
    ax.set_title("Clustered matrix")
    bar = figure.colorbar(image, ax=ax, fraction=0.045, pad=0.03)
    bar.set_label("z-score")
    payload = finish(
        figure,
        folder / "heatmap_colorbar.pdf",
        dict(
            axes=[axes_record(ax, figure, "ax0", "Heatmap")],
            texts=[
                dict(text=f"C{i}", role="XTickLabel") for i in range(10)
            ]
            + [
                dict(text=f"R{i}", role="YTickLabel") for i in range(8)
            ]
            + [
                dict(text="Columns", role="XAxisTitle"),
                dict(text="Rows", role="YAxisTitle"),
                dict(text="Clustered matrix", role="PlotTitle"),
                dict(text="z-score", role="ColorbarTitle"),
            ],
        ),
    )
    return payload


def facet_grid(folder, rng):
    figure, axes = plt.subplots(2, 2, figsize=(4.6, 3.6), sharex=True, sharey=True)
    records = []
    for index, ax in enumerate(axes.flat):
        x, y = rng.normal(size=(120, 2)).T
        ax.scatter(x, y, s=6, c=[f"C{index}"])
        ax.set_title(f"Facet {index + 1}")
        records.append(axes_record(ax, figure, f"ax{index}"))
    for ax in axes[-1]:
        ax.set_xlabel("Shared X")
    for ax in axes[:, 0]:
        ax.set_ylabel("Shared Y")
    payload = finish(
        figure,
        folder / "facet_grid.pdf",
        dict(
            axes=records,
            relations=[dict(kind="shares_axis_with", first=f"ax{i}", second="ax0") for i in range(4)],
            texts=[
                dict(text=f"Facet {i + 1}", role="PlotTitle") for i in range(4)
            ]
            + [
                dict(text="Shared X", role="XAxisTitle"),
                dict(text="Shared Y", role="YAxisTitle"),
            ],
        ),
    )
    return payload


def joint_plot(folder, rng):
    figure = plt.figure(figsize=(4.4, 4.0))
    grid = figure.add_gridspec(
        2, 2, width_ratios=(4, 1), height_ratios=(1, 4), wspace=0.05, hspace=0.05
    )
    main = figure.add_subplot(grid[1, 0])
    top = figure.add_subplot(grid[0, 0], sharex=main)
    right = figure.add_subplot(grid[1, 1], sharey=main)
    x, y = rng.multivariate_normal([0, 0], [[1, 0.6], [0.6, 1]], 500).T
    main.scatter(x, y, s=6, alpha=0.6)
    top.hist(x, bins=30, color="#777777")
    right.hist(y, bins=30, orientation="horizontal", color="#777777")
    main.set_xlabel("X value")
    main.set_ylabel("Y value")
    top.tick_params(labelbottom=False)
    right.tick_params(labelleft=False)
    payload = finish(
        figure,
        folder / "joint_plot.pdf",
        dict(
            axes=[
                axes_record(main, figure, "main"),
                axes_record(top, figure, "top", "MarginalDistribution"),
                axes_record(right, figure, "right", "MarginalDistribution"),
            ],
            relations=[
                dict(kind="shares_axis_with", first="top", second="main"),
                dict(kind="shares_axis_with", first="right", second="main"),
            ],
            texts=[dict(text="X value", role="XAxisTitle"), dict(text="Y value", role="YAxisTitle")],
        ),
    )
    return payload


def inset_plot(folder, rng):
    figure, main = plt.subplots(figsize=(4.4, 3.4))
    x, y = rng.normal(size=(300, 2)).T
    main.scatter(x, y, s=8, alpha=0.7)
    main.set_xlabel("Value A")
    main.set_ylabel("Value B")
    main.set_title("Main panel with inset")
    inset = main.inset_axes([0.62, 0.62, 0.32, 0.32])
    small_x, small_y = rng.normal(size=(80, 2)).T * 0.25
    inset.scatter(small_x, small_y, s=6, color="tab:orange")
    inset.set_xticks([])
    inset.set_yticks([])
    payload = finish(
        figure,
        folder / "inset_plot.pdf",
        dict(
            axes=[axes_record(main, figure, "main"), axes_record(inset, figure, "inset", "InsetPlot")],
            relations=[dict(kind="contains", first="main", second="inset")],
            texts=[
                dict(text="Value A", role="XAxisTitle"),
                dict(text="Value B", role="YAxisTitle"),
                dict(text="Main panel with inset", role="PlotTitle"),
            ],
        ),
    )
    return payload


def legend_grid(folder, rng):
    figure, ax = plt.subplots(figsize=(4.6, 3.2))
    categories = [f"Category {i}" for i in range(8)]
    for index, category in enumerate(categories):
        ax.scatter(rng.normal(index, 0.15, 20), rng.normal(index, 0.2, 20), s=8, label=category)
    ax.set_xlabel("Index")
    ax.set_ylabel("Signal")
    ax.legend(ncol=2, fontsize=5, title="Classes", loc="upper left")
    payload = finish(
        figure,
        folder / "legend_grid.pdf",
        dict(
            axes=[axes_record(ax, figure, "ax0")],
            texts=[dict(text=name, role="LegendText") for name in categories]
            + [
                dict(text="Classes", role="LegendTitle"),
                dict(text="Index", role="XAxisTitle"),
                dict(text="Signal", role="YAxisTitle"),
            ],
        ),
    )
    return payload


def main():
    folder = Path(".figureclean-work/layout-v2/synthetic")
    (folder / "pdfs").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(20261211)
    figures = [
        scatter_annotated(folder / "pdfs", rng),
        heatmap_colorbar(folder / "pdfs", rng),
        facet_grid(folder / "pdfs", rng),
        joint_plot(folder / "pdfs", rng),
        inset_plot(folder / "pdfs", rng),
        legend_grid(folder / "pdfs", rng),
    ]
    (folder / "ground_truth.json").write_text(json.dumps(figures, indent=2))
    (folder / "matplotlib-manifest.json").write_text(
        json.dumps([item["pdf"] for item in figures], indent=2)
    )
    print(json.dumps({"figures": len(figures), "folder": str(folder)}))


if __name__ == "__main__":
    main()
