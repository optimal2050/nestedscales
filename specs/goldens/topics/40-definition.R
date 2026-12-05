# Definition-file goldens: sourced by generate.R.
#
# R writes definitions under specs/goldens/definitions/ (single JSON files,
# single YAML files and bundle directories, schema version 2);
# definition.json describes what each must read back as. Bindings read every
# file, compare the description, and write the scale again to compare the
# header they produce with R's (the `nestedscales` version field excepted).
#
# A YAML header is compared by what it reads back as, not by its text: the
# YAML writers differ in how they spell a missing value (R: `.na.character`,
# `.na.real`), in which strings they quote, and R writes a sequence of one
# element as a scalar (one frame, a frame with one member, a table with one
# row).
#
# specs/goldens/definitions_v1/ holds definitions of schema version 1, written
# by nestedscales 0.2.0. They are an input and are never regenerated;
# definition_v1.json describes what each reads back as.

def_dir <- file.path(out_dir, "definitions")
unlink(def_dir, recursive = TRUE)
dir.create(def_dir)

# a scale held in `meta` is written as a reference and reads back as one
meta_refs <- function(m) {
  Filter(function(z) is.list(z) && identical(names(z), "_scale"), m)
}

def_desc <- function(s) {
  m <- S7::prop(s, "meta")
  c(tables_desc(s), list(
    weights = vec(scale_weights(s)), default_weight = m[["default_weight"]],
    name = m[["name"]], desc = m[["desc"]],
    tokens = if (is.null(m[["tokens"]])) NULL else as.list(m[["tokens"]]),
    parent_name = m[["parent_name"]],
    coverage = num(m[["coverage"]]), parent_totals = num(m[["parent_totals"]]),
    residuals = if (is.null(m[["residuals"]])) NULL else
      lapply(m[["residuals"]], vec),
    refs = meta_refs(m),
    id = scale_id(s),
    leaftable = rows(scale_leaftable(s))
  ))
}

lt_ex <- scale_leaftable(scale_example())

# attribute rows with missing bounds, and no `note`
fuels_at_na <- fuels_at
fuels_at_na$lower[c(1L, 4L)] <- NA
fuels_at_na$upper[c(1L, 4L, 6L)] <- NA
fuels_na <- fuels
fuels_na$attributes <- fuels_at_na

# one frame, one weight, and member tables of one row each
flat <- scale_from_leaftable(
  data.frame(item = c("a", "b"), w = c(1, 2)), frames = "item", name = "flat",
  attributes = data.frame(
    frame = "item", member = "a", attribute = "k", kind = "factor",
    value = 2, unit_of_measure = "x/y", source = "s"
  ),
  aliases = data.frame(frame = "item", member = "b", alias = "bee",
                       source = "s")
)

# codes a YAML reader could take for a number, a logical or a missing value
codes_lt <- data.frame(
  grp = c("01", "01", "1_000", "0b11", "y", "N", "NO", "NO", "1,000", "+.5",
          "1e3", "~", "null", "2024-01-01"),
  code = c("1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12",
           "13", "a b"),
  n = c(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14),
  stringsAsFactors = FALSE
)

defs <- list(
  list(file = "example.json", tables = "inline", scale = scale_example()),
  list(file = "fuels.json", tables = "inline", scale = build_a(fuels)),
  list(file = "labelled.json", tables = "inline",
       scale = attach_labels_scale(build_a(fuels_l), lb_new,
                                   variant = "short", default = "short")),
  list(file = "sample.json", tables = "inline",
       scale = filter_scale(
         scale_from_leaftable(lt_ex, frames = c("sector", "class", "group",
                                                "item"),
                              name = "example", residuals = list(item = "U6")),
         "sector", c("P", "S")
       )),
  list(file = "linked.json", tables = "inline",
       scale = scale_from_leaftable(scale_leaftable(scale_example2()),
                                    frames = c("era", "period"),
                                    name = "linked",
                                    based_on = scale_example())),
  list(file = "grid.scale", tables = "arrow",
       scale = scale_from_leaftable(grid, frames = c("m", "h"), leaf = "item",
                                    weights = "hours", name = "grid",
                                    tokens = c(m = "month", h = "hour"))),
  list(file = "tree.scale", tables = "csv", scale = build_a(fuels_tree)),
  list(file = "labelled.scale", tables = "csv", scale = build_a(fuels_tree_l)),
  # YAML headers
  # missing values in the frame columns
  list(file = "missing.yaml", tables = "inline", scale = scale_example()),
  # an attribute table with missing values
  list(file = "attributes.yaml", tables = "inline", scale = build_a(fuels_na)),
  # a filtered scale with a frame of one member
  list(file = "one_member.yaml", tables = "inline",
       scale = filter_scale(scale_example2(), "era", "E1")),
  # a scale of one frame
  list(file = "one_frame.yaml", tables = "inline", scale = flat),
  list(file = "codes.yaml", tables = "inline",
       scale = scale_from_leaftable(codes_lt, frames = c("grp", "code"),
                                    name = "codes"))
)
dcases <- lapply(defs, function(d) {
  path <- write_scale(d$scale, file.path(def_dir, d$file), tables = d$tables)
  back <- read_scale(path)
  stopifnot(identical(scale_frames(back), scale_frames(d$scale)),
            identical(scale_id(back), scale_id(d$scale)))
  list(file = d$file, tables = d$tables, value = def_desc(back))
})

write_golden(dcases, "definition.json")

v1_dir <- file.path(out_dir, "definitions_v1")
v1cases <- lapply(sort(list.files(v1_dir)), function(f) {
  list(file = f, value = def_desc(read_scale(file.path(v1_dir, f))))
})

write_golden(v1cases, "definition_v1.json")
