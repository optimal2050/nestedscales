# Summary and product goldens: sourced by generate.R after 30-attributes.R and
# 35-labels.R, whose helpers and fuel scales it shares.
#
# `scales` holds the summary of scales that carry member tables: the printed
# summary and the three tables of row counts. `products` holds, for a few
# products, the one-line format, the printed product, its summary (printed,
# and its fields) and its size. An axis of a product is one of `axes` below,
# optionally filtered.

summary_case <- function(base, steps = list()) {
  s <- apply_steps(build_a(base), steps)
  sm <- summary(s)
  list(
    scale = construct_a(base), steps = enc_steps(steps),
    print = vec(utils::capture.output(print(sm))),
    attributes = rows(sm$attributes), aliases = rows(sm$aliases),
    labels = rows(sm$labels)
  )
}

scases <- list(
  summary_case(fuels),
  summary_case(fuels_l),
  summary_case(fuels_l, list(step("attach_labels_scale", lb_new,
                                  variant = "short"))),
  summary_case(fuels_l, list(step("filter_scale", "group", "Fossil")))
)

big_lt <- data.frame(
  g = rep(c("a", "b"), each = 600L), i = sprintf("i%04d", 1:1200),
  stringsAsFactors = FALSE
)
paxes <- list(
  example = list(build = "scale_example"),
  example2 = list(build = "scale_example2"),
  big = list(build = "scale_from_leaftable", leaftable = big_lt,
             frames = c("g", "i"), leaf = "i", name = "big")
)

product_case <- function(axes, name = "", desc = "", keys = NULL,
                         filter = list()) {
  built <- lapply(names(axes), function(a) {
    s <- build(paxes[[axes[[a]]]])
    f <- filter[[a]]
    if (is.null(f)) s else filter_scale(s, f$frame, f$member)
  })
  names(built) <- names(axes)
  p <- do.call(scale_product, c(built, list(
    name = name, desc = desc, keys = if (is.null(keys)) NULL else unlist(keys)
  )))
  sm <- summary(p)
  list(
    axes = lapply(axes, function(a) construct(paxes[[a]])),
    name = name, desc = desc, keys = keys,
    filter = if (length(filter)) filter else NULL,
    format = format(p),
    print = vec(utils::capture.output(print(p))),
    summary = vec(utils::capture.output(print(sm))),
    summary_axes = rows(sm$axes),
    total = sm$total,
    coverage = as.list(sm$coverage),
    joint_coverage = sm$joint_coverage,
    joint_weights = sm$joint_weights,
    size = list(axes = as.list(product_size(p)$axes),
                total = product_size(p)$total),
    product_keys = as.list(product_keys(p))
  )
}

pcases <- list(
  product_case(list(a = "example", b = "example2")),
  product_case(list(time = "example2", space = "example"), name = "grid",
               desc = "Two axes", keys = list(time = "t")),
  product_case(list(a = "example", b = "example2"),
               filter = list(a = list(frame = "sector", member = "P"))),
  product_case(list(a = "example", b = "example2"),
               filter = list(a = list(frame = "sector", member = "P"),
                             b = list(frame = "era", member = "E1"))),
  product_case(list(first = "big", b = "example2")),
  product_case(list(a = "big", b = "example", c = "example2"))
)

write_golden(list(scales = scases, products = pcases), "summary.json")
