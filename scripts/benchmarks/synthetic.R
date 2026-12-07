# Deterministic R fixtures. Ground truth records known data and device geometry.
args <- commandArgs(trailingOnly = TRUE)
output <- if (length(args)) args[[1]] else ".figureclean-work/synthetic-r-v1"
dir.create(output, recursive = TRUE, showWarnings = FALSE)
set.seed(301458)
x <- rnorm(80)
y <- 0.4 * x + rnorm(80)
write.csv(data.frame(x = x, y = y), file.path(output, "data.csv"), row.names = FALSE)
pdf(file.path(output, "base-r.pdf"), width = 4, height = 3, family = "Helvetica")
par(mar = c(4, 4, 2, 1), cex = 0.7)
plot(x, y, pch = 16, col = rgb(0.1, 0.4, 0.7, 0.7),
     xlab = "RNA abundance", ylab = "Protein abundance")
write.csv(data.frame(x_pt = grconvertX(x, "user", "inches") * 72,
                     y_pt = 216 - grconvertY(y, "user", "inches") * 72),
          file.path(output, "base-r.centers.csv"), row.names = FALSE)
dev.off()
if (requireNamespace("ggplot2", quietly = TRUE)) {
  library(ggplot2)
  plot <- ggplot(data.frame(x, y), aes(x, y)) +
    geom_point(color = "#1966B3", alpha = 0.7) +
    labs(x = "RNA abundance", y = "Protein abundance") + theme_bw(base_size = 8)
  ggsave(file.path(output, "ggplot2.pdf"), plot, width = 4, height = 3)
}
if (requireNamespace("ComplexHeatmap", quietly = TRUE)) {
  values <- matrix(seq(-2, 2, length.out = 48), nrow = 8)
  write.csv(values, file.path(output, "complexheatmap.matrix.csv"), row.names = FALSE)
  pdf(file.path(output, "complexheatmap.pdf"), width = 4, height = 3)
  ComplexHeatmap::draw(ComplexHeatmap::Heatmap(
    values, name = "signal", cluster_rows = FALSE, cluster_columns = FALSE,
    use_raster = FALSE, row_names_gp = grid::gpar(fontsize = 8)
  ))
  dev.off()
}
writeLines(capture.output(sessionInfo()), file.path(output, "environment.txt"))
