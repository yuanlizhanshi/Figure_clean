# Generate ggplot2 and ComplexHeatmap PDFs with textual role ground truth.
# Run from the repository root: Rscript scripts/make_synthetic_layout_corpus.R

suppressPackageStartupMessages({
  library(ggplot2)
  library(ComplexHeatmap)
  library(jsonlite)
})

out <- ".figureclean-work/layout-v2/synthetic/pdfs"
dir.create(out, recursive = TRUE, showWarnings = FALSE)
truth <- list()

set.seed(20261211)
df <- data.frame(
  x = rnorm(600),
  y = rnorm(600),
  group = sample(c("A", "B", "C"), 600, replace = TRUE),
  facet = factor(rep(c("Day 0", "Day 1", "Day 2", "Day 3"), length.out = 600))
)
p <- ggplot(df, aes(x, y, colour = group)) +
  geom_point(size = 0.7, alpha = 0.8) +
  facet_wrap(~facet, ncol = 2) +
  labs(x = "PC1", y = "PC2", colour = "Group", title = "Faceted ggplot") +
  theme_bw(base_size = 7) +
  theme(legend.position = "right")
ggsave(file.path(out, "ggplot_facet.pdf"), p, width = 4.4, height = 3.6, units = "in")
truth[[length(truth) + 1]] <- list(
  pdf = file.path(out, "ggplot_facet.pdf"),
  axes = list(),
  texts = c(
    lapply(c("A", "B", "C"), function(x) list(text = x, role = "LegendText")),
    lapply(c("Day 0", "Day 1", "Day 2", "Day 3"), function(x) list(text = x, role = "PlotTitle")),
    list(
      list(text = "PC1", role = "XAxisTitle"),
      list(text = "PC2", role = "YAxisTitle"),
      list(text = "Group", role = "LegendTitle"),
      list(text = "Faceted ggplot", role = "PlotTitle")
    )
  )
)

mat <- matrix(rnorm(6 * 10), nrow = 6,
              dimnames = list(paste0("R", 1:6), paste0("C", 1:10)))
pdf(file.path(out, "complex_heatmap.pdf"), width = 4.6, height = 4.0)
heatmap <- Heatmap(
  mat,
  name = "z-score",
  row_names_side = "left",
  column_names_side = "bottom",
  cluster_rows = TRUE,
  cluster_columns = TRUE,
  row_title = "Rows",
  column_title = "ComplexHeatmap",
  column_title_side = "top",
  row_names_gp = grid::gpar(fontsize = 6),
  column_names_gp = grid::gpar(fontsize = 6),
  heatmap_legend_param = list(title_gp = grid::gpar(fontsize = 6),
                              labels_gp = grid::gpar(fontsize = 5))
)
draw(heatmap)
dev.off()
truth[[length(truth) + 1]] <- list(
  pdf = file.path(out, "complex_heatmap.pdf"),
  axes = list(),
  texts = c(
    lapply(paste0("R", 1:6), function(x) list(text = x, role = "YTickLabel")),
    lapply(paste0("C", 1:10), function(x) list(text = x, role = "XTickLabel")),
    list(
      list(text = "z-score", role = "ColorbarTitle"),
      list(text = "Rows", role = "YAxisTitle"),
      list(text = "ComplexHeatmap", role = "PlotTitle")
    )
  )
)

write_json(truth, ".figureclean-work/layout-v2/synthetic/ground_truth_r.json",
           auto_unbox = TRUE, pretty = TRUE)
cat(length(truth), "R figures\n")
