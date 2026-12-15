# =========================================================================== #
# recast_scale(): the conversion engine.
#
# Aggregation and disaggregation are one operation, so most tests state a
# CONSERVATION or IDENTITY law rather than a hard-coded number.
# =========================================================================== #

.d6 <- function(v = c(1, 2, 3, 4, 5, 6)) {
  data.frame(
    item = c("U1", "U2", "U3", "U4", "U5", "U6"), value = v,
    stringsAsFactors = FALSE
  )
}

test_that("sum conserves the total going up", {
  s <- scale_example()
  out <- recast_scale(.d6(), s, source = "item", target = "sector", rule = "sum")
  expect_named(out, c("sector", "value"))
  # U1..U4 are sector P (1+2+3+4), U5..U6 are S (5+6); OTH has no sector
  expect_equal(out$value[out$sector == "P"], 10)
  expect_equal(out$value[out$sector == "S"], 11)
  expect_equal(sum(out$value, na.rm = TRUE), 21)
})

test_that("sum splits proportionally to the weight going down", {
  s <- scale_example()
  y <- data.frame(
    sector = c("P", "S"), value = c(10, 20),
    stringsAsFactors = FALSE
  )
  out <- recast_scale(y, s,
    source = "sector", target = "class", rule = "sum",
    weight = "size"
  )
  # P's classes: G1 (size 100+200) and G2 (300+400) -> 3/7 and 4/7 of 10
  expect_equal(out$value[out$class == "G1"], 10 * 300 / 1000)
  expect_equal(out$value[out$class == "G2"], 10 * 700 / 1000)
  # S has one class, so it takes all 20
  expect_equal(out$value[out$class == "S1"], 20)
  expect_equal(sum(out$value, na.rm = TRUE), 30)
})

test_that("down-then-up round-trips an extensive quantity", {
  s <- scale_example()
  y <- data.frame(
    sector = c("P", "S"), value = c(10, 20),
    stringsAsFactors = FALSE
  )
  down <- recast_scale(y, s,
    source = "sector", target = "item", rule = "sum",
    weight = "size"
  )
  # `down` is completed to the full member vocabulary, so it carries an NA row
  # for the unassigned leaf -- the return trip warns about it, as designed
  up <- suppressWarnings(
    recast_scale(down, s, source = "item", target = "sector", rule = "sum")
  )
  expect_equal(up$value[up$sector == "P"], 10)
  expect_equal(up$value[up$sector == "S"], 20)
})

test_that("weighted_mean weights by the leaf weight, mean does not", {
  s <- scale_example()
  d <- .d6()
  wm <- recast_scale(d, s,
    source = "item", target = "class",
    rule = "weighted_mean", weight = "size"
  )
  mn <- recast_scale(d, s, source = "item", target = "class", rule = "mean")
  # class G1 = U1 (size 100, v 1) and U2 (size 200, v 2)
  expect_equal(wm$value[wm$class == "G1"], (1 * 100 + 2 * 200) / 300)
  expect_equal(mn$value[mn$class == "G1"], 1.5)
  # they differ exactly because the weights differ
  expect_false(isTRUE(all.equal(
    wm$value[wm$class == "G1"],
    mn$value[mn$class == "G1"]
  )))
})

test_that("weighted_mean is invariant going down and back up", {
  s <- scale_example()
  z <- data.frame(
    class = c("G1", "G2", "S1"), eff = c(0.3, 0.5, 0.6),
    stringsAsFactors = FALSE
  )
  down <- recast_scale(z, s,
    source = "class", target = "item",
    rule = "weighted_mean", weight = "size"
  )
  up <- suppressWarnings(
    recast_scale(down, s,
      source = "item", target = "class",
      rule = "weighted_mean", weight = "size"
    )
  )
  expect_equal(up$eff[up$class == "G1"], 0.3)
  expect_equal(up$eff[up$class == "G2"], 0.5)
  expect_equal(up$eff[up$class == "S1"], 0.6)
})

test_that("copy requires constancy within a target member", {
  s <- scale_example()
  ok <- data.frame(
    item = c("U1", "U2"), r = c(0.5, 0.5),
    stringsAsFactors = FALSE
  )
  out <- suppressWarnings(
    recast_scale(ok, s, source = "item", target = "class", rule = "copy")
  )
  expect_equal(out$r[out$class == "G1"], 0.5)

  bad <- data.frame(
    item = c("U1", "U2"), r = c(0.5, 0.9),
    stringsAsFactors = FALSE
  )
  expect_error(
    suppressWarnings(
      recast_scale(bad, s, source = "item", target = "class", rule = "copy")
    ),
    "not constant"
  )
})

test_that("sd aggregates over the leaves", {
  s <- scale_example()
  d <- .d6()
  out <- recast_scale(d, s, source = "item", target = "class", rule = "sd")
  expect_equal(out$value[out$class == "G1"], stats::sd(c(1, 2)))
  expect_equal(out$value[out$class == "G2"], stats::sd(c(3, 4)))
})

test_that("share sums to 1 within each parent and stays keyed at `from`", {
  s <- scale_example()
  out <- suppressWarnings(
    recast_scale(.d6(), s, source = "item", target = "sector", rule = "share")
  )
  expect_true("item" %in% names(out))
  tot <- tapply(out$value, scale_leaftable(s)$sector[
    match(out$item, scale_leaftable(s)$item)
  ], sum, na.rm = TRUE)
  expect_equal(unname(tot[["P"]]), 1)
  expect_equal(unname(tot[["S"]]), 1)
  # U1's share of sector P is 1/(1+2+3+4)
  expect_equal(out$value[out$item == "U1"], 1 / 10)
})

test_that("logshare is the same computation as share", {
  s <- scale_example()
  a <- suppressWarnings(
    recast_scale(.d6(), s, source = "item", target = "sector", rule = "share")
  )
  b <- suppressWarnings(
    recast_scale(.d6(), s, source = "item", target = "sector", rule = "logshare")
  )
  expect_equal(a, b)
})

test_that("share refuses to mix with other rules", {
  s <- scale_example()
  d <- .d6()
  d$other <- 1
  expect_error(
    suppressWarnings(
      recast_scale(d, s,
        source = "item", target = "sector",
        rule = c(value = "share", other = "sum")
      )
    ),
    "cannot be mixed"
  )
})

test_that("share requires `from` to nest within the parent", {
  s <- scale_example()
  d <- data.frame(
    group = c("G1", "GB", "GC"), value = c(1, 2, 3),
    stringsAsFactors = FALSE
  )
  # group cross-cuts class, so shares within class are not well-defined
  expect_error(
    suppressWarnings(
      recast_scale(d, s, source = "group", target = "class", rule = "share")
    ),
    "must nest within the parent"
  )
})

test_that("cross-cutting frames recast through the leaf layer", {
  s <- scale_example()
  d <- data.frame(
    class = c("G1", "G2", "S1"), value = c(10, 20, 30),
    stringsAsFactors = FALSE
  )
  out <- suppressWarnings(
    recast_scale(d, s,
      source = "class", target = "group", rule = "sum",
      weight = "size"
    )
  )
  # totals still conserve even though class and group cross-cut
  expect_equal(sum(out$value, na.rm = TRUE), 60)
})

test_that("identifier columns are preserved as groups", {
  s <- scale_example()
  d <- rbind(cbind(.d6(), year = 2020), cbind(.d6(c(2, 4, 6, 8, 10, 12)),
    year = 2021
  ))
  out <- recast_scale(d, s,
    source = "item", target = "sector", rule = "sum",
    values = "value"
  )
  expect_true(all(c("sector", "year", "value") %in% names(out)))
  expect_equal(out$value[out$sector == "P" & out$year == 2020], 10)
  expect_equal(out$value[out$sector == "P" & out$year == 2021], 20)
})

test_that("the result is completed to the full target vocabulary", {
  s <- scale_example()
  d <- data.frame(
    item = c("U1", "U2"), value = c(1, 2),
    stringsAsFactors = FALSE
  )
  out <- suppressWarnings(
    recast_scale(d, s, source = "item", target = "class", rule = "sum")
  )
  expect_setequal(out$class, scale_members(s, "class"))
  expect_true(anyNA(out$value))
})

test_that("na_action controls uncovered leaves", {
  s <- scale_example()
  d <- .d6()
  d <- rbind(d, data.frame(item = "OTH", value = 100))
  # OTH has no sector: "drop" warns and loses it
  expect_warning(
    out <- recast_scale(d, s, source = "item", target = "sector", rule = "sum"),
    "dropped|no code"
  )
  expect_equal(sum(out$value, na.rm = TRUE), 21)
  # "keep" retains it in an explicit NA row, conserving the total
  kept <- recast_scale(d, s,
    source = "item", target = "sector", rule = "sum",
    na_action = "keep"
  )
  expect_true(anyNA(kept$sector))
  expect_equal(sum(kept$value, na.rm = TRUE), 121)
  # "error" refuses
  expect_error(
    recast_scale(d, s,
      source = "item", target = "sector", rule = "sum",
      na_action = "error"
    ),
    "no code at"
  )
})

test_that("per-column rules and weights are honoured", {
  s <- scale_example()
  d <- data.frame(
    item = c("U1", "U2"), cap = c(1, 2), eff = c(0.4, 0.6),
    stringsAsFactors = FALSE
  )
  out <- suppressWarnings(
    recast_scale(d, s,
      source = "item", target = "class",
      rule = c(cap = "sum", eff = "weighted_mean"),
      weight = c(cap = "size", eff = "size")
    )
  )
  expect_equal(out$cap[out$class == "G1"], 3)
  expect_equal(out$eff[out$class == "G1"], (0.4 * 100 + 0.6 * 200) / 300)
})

test_that("a value column with no rule is an error, never a guess", {
  s <- scale_example()
  expect_error(
    recast_scale(.d6(), s, source = "item", target = "sector"),
    "no aggregation rule for value column"
  )
})

test_that("the rule registry supplies the default", {
  s <- scale_example()
  withr::defer(clear_scale_rules("value"))
  register_scale_rule("value", "sum")
  out <- recast_scale(.d6(), s, source = "item", target = "sector")
  expect_equal(out$value[out$sector == "P"], 10)
})

test_that("unknown source codes warn and are dropped", {
  s <- scale_example()
  d <- rbind(.d6(), data.frame(item = "NOPE", value = 99))
  expect_warning(
    recast_scale(d, s, source = "item", target = "sector", rule = "sum"),
    "not present at"
  )
})

test_that("no matching source code at all is an error", {
  s <- scale_example()
  d <- data.frame(
    item = c("X", "Y"), value = c(1, 2),
    stringsAsFactors = FALSE
  )
  expect_error(
    suppressWarnings(
      recast_scale(d, s, source = "item", target = "sector", rule = "sum")
    ),
    "no rows matched"
  )
})

test_that("reserved working-column names are rejected", {
  s <- scale_example()
  d <- .d6()
  d$.ms_f <- 1
  expect_error(
    recast_scale(d, s, source = "item", target = "sector", rule = "sum"),
    "reserved column name"
  )
})

test_that("`from` is inferred from the data's columns", {
  s <- scale_example()
  out <- recast_scale(.d6(), s, target = "sector", rule = "sum")
  expect_equal(out$value[out$sector == "P"], 10)
})

test_that("a registered crosswalk short-circuits the derivation", {
  s <- scale_example()
  withr::defer(clear_scale_maps())
  fake <- data.frame(
    item = c("U1", "U2"), sector = c("P", "P"),
    n_from = 1L, n_overlap = 1L, w = 1, w_from = 1,
    stringsAsFactors = FALSE
  )
  register_scale_map(s, "item", "sector", fake)
  out <- suppressWarnings(
    recast_scale(.d6(), s, source = "item", target = "sector", rule = "sum")
  )
  # only U1 and U2 exist in the registered map
  expect_equal(out$value[out$sector == "P"], 3)
})

test_that("recast() dispatches to recast_scale()", {
  s <- scale_example()
  expect_equal(
    recast(.d6(), s, target = "sector", rule = "sum"),
    recast_scale(.d6(), s, target = "sector", rule = "sum")
  )
})

test_that("`year` is an identifier without being named", {
  s <- scale_example()
  d <- rbind(cbind(.d6(), year = 2020), cbind(.d6(c(2, 4, 6, 8, 10, 12)),
    year = 2021
  ))
  out <- recast_scale(d, s, source = "item", target = "sector", rule = "sum")
  expect_setequal(unique(out$year), c(2020, 2021))
  expect_equal(out$value[out$sector == "P" & out$year == 2021], 20)
})

test_that("one rule for several numeric columns is refused", {
  s <- scale_example()
  d <- cbind(.d6(), plant = rep(c(101, 102), 3))
  expect_error(
    recast_scale(d, s, source = "item", target = "sector", rule = "sum"),
    "would apply to 2 numeric columns"
  )
  by_ids <- recast_scale(d, s,
    source = "item", target = "sector", rule = "sum", ids = "plant"
  )
  by_values <- recast_scale(d, s,
    source = "item", target = "sector", rule = "sum", values = "value"
  )
  expect_equal(by_ids, by_values)
  expect_setequal(unique(by_ids$plant), c(101, 102))
  # a named rule says which columns are values
  expect_no_error(recast_scale(d, s,
    source = "item", target = "sector",
    rule = c(value = "sum", plant = "mean")
  ))
})

test_that("a registered identifier is never a value column by default", {
  s <- scale_example()
  on.exit(clear_scale_rules("plant"))
  register_scale_rule("plant", "identifier")
  d <- cbind(.d6(), plant = rep(c(101, 102), 3))
  out <- recast_scale(d, s, source = "item", target = "sector", rule = "sum")
  expect_setequal(unique(out$plant), c(101, 102))
  expect_error(
    recast_scale(d, s,
      source = "item", target = "sector", values = c("value", "plant"),
      rule = c(value = "sum")
    ),
    "is an identifier column"
  )
})

test_that("`ids` is checked against the data and against `values`", {
  s <- scale_example()
  d <- cbind(.d6(), plant = rep(c(101, 102), 3))
  expect_error(
    recast_scale(d, s,
      source = "item", target = "sector", rule = "sum", ids = "nope"
    ),
    "identifier column.s. not in"
  )
  expect_error(
    recast_scale(d, s,
      source = "item", target = "sector", rule = "sum",
      values = c("value", "plant"), ids = "plant"
    ),
    "both `values` and `ids`"
  )
})

# ---- recast_frames() ---------------------------------------------------------

test_that("recast_frames() stacks one recast_scale() block per frame", {
  s <- scale_example()
  d <- .d6()
  out <- recast_frames(d, s, rule = "sum")
  expect_identical(names(out), c("frame", "member", "value"))
  expect_identical(unique(out$frame), S7::prop(s, "frames"))
  expect_type(out$member, "character")
  for (f in c("sector", "class", "group")) {
    ref <- recast_scale(d, s, source = "item", target = f, rule = "sum")
    got <- out[out$frame == f, ]
    expect_identical(got$member, as.character(ref[[f]]))
    expect_equal(got$value, ref$value)
  }
  expect_equal(
    as.vector(tapply(out$value, out$frame, sum)),
    rep(sum(d$value), 4L)
  )
})

test_that("recast_frames() keeps the source rows and the order of `frames`", {
  s <- scale_example()
  d <- .d6()
  out <- recast_frames(d, s, frames = c("item", "sector"), rule = "sum")
  expect_identical(unique(out$frame), c("item", "sector"))
  own <- out[out$frame == "item", ]
  expect_identical(own$member, d$item)
  expect_equal(own$value, d$value)

  # A code the scale does not know belongs to no frame
  d2 <- rbind(d, data.frame(item = "ZZ", value = 99))
  out2 <- suppressWarnings(
    recast_frames(d2, s, frames = c("sector", "item"), rule = "sum")
  )
  expect_false("ZZ" %in% out2$member)
})

test_that("recast_frames() splits to a frame below the source", {
  s <- scale_example()
  y <- data.frame(sector = c("P", "S"), value = c(10, 20), year = 2030)
  out <- recast_frames(y, s,
    frames = c("sector", "class"), rule = "sum", weight = "size"
  )
  ref <- recast_scale(y, s,
    source = "sector", target = "class", rule = "sum", weight = "size"
  )
  expect_identical(names(out), c("frame", "member", "year", "value"))
  expect_equal(out$value[out$frame == "class"], ref$value)
  expect_equal(out$value[out$frame == "sector"], y$value)
  expect_true(all(out$year == 2030))
})

test_that("recast_frames() takes a rule per value column", {
  s <- scale_example()
  d <- cbind(.d6(), price = c(2, 4, 6, 8, 10, 12))
  rule <- c(value = "sum", price = "mean")
  out <- recast_frames(d, s, frames = c("sector", "item"), rule = rule)
  ref <- recast_scale(d, s, source = "item", target = "sector", rule = rule)
  top <- out[out$frame == "sector", ]
  expect_equal(top$value, ref$value)
  expect_equal(top$price, ref$price)
})

test_that("recast_frames() returns the input's class, unbound", {
  s <- scale_example()
  d <- .d6()
  expect_identical(
    class(recast_frames(d, s, frames = c("sector", "item"), rule = "sum")),
    "data.frame"
  )
  b <- recast_frames(bind_scale(d, s), s,
    frames = c("sector", "item"), rule = "sum"
  )
  expect_identical(class(b$member), "character")
  skip_if_not_installed("tibble")
  expect_s3_class(
    recast_frames(tibble::as_tibble(d), s, rule = "sum"), "tbl_df"
  )
  skip_if_not_installed("data.table")
  expect_s3_class(
    recast_frames(data.table::as.data.table(d), s, rule = "sum"),
    "data.table"
  )
})

test_that("recast_frames() stays lazy on a lazy input", {
  skip_if_not_installed("arrow")
  s <- scale_example()
  d <- .d6()
  q <- recast_frames(arrow::arrow_table(d), s,
    frames = c("sector", "item"), rule = "sum"
  )
  expect_false(is.data.frame(q))
  got <- as.data.frame(dplyr::collect(q))
  ref <- recast_frames(d, s, frames = c("sector", "item"), rule = "sum")
  key <- function(t) t[order(t$frame, t$member), ]
  expect_equal(key(got), key(ref), ignore_attr = TRUE)
  now <- recast_frames(arrow::arrow_table(d), s,
    frames = c("sector", "item"), rule = "sum", collect = TRUE
  )
  expect_true(is.data.frame(now))
})

test_that("recast_frames() refuses what it cannot stack", {
  s <- scale_example()
  d <- .d6()
  expect_error(recast_frames(d, s, frames = "nope", rule = "sum"))
  expect_error(
    recast_frames(d, s, frames = c("sector", "sector"), rule = "sum"),
    "more than once"
  )
  expect_error(recast_frames(d, s, rule = "share"), "source")
  expect_error(
    recast_frames(d, s, target = "sector", rule = "sum"),
    "not an argument"
  )
  expect_error(
    recast_frames(cbind(d, frame = "a"), s, rule = "sum"),
    "already has a column named `frame`"
  )
  expect_error(
    recast_frames(cbind(d, member = "a"), s, rule = "sum"),
    "already has a column named `member`"
  )
})
