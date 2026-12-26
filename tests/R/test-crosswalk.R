# R twin of the crosswalk summary: recount crosswalk/summary.csv from
# crosswalk/player_ids.csv in base R. local_players and
# dropped_by_override come from the database and the overrides file, so
# they are read, not recounted.

test_that("crosswalk summary recounts from the committed table", {
  tab <- read.csv(file.path(REPO, "crosswalk", "player_ids.csv"),
                  colClasses = "character", na.strings = character())
  summ <- read.csv(file.path(REPO, "crosswalk", "summary.csv"),
                   colClasses = "character")
  for (lg in c("nba", "wnba")) {
    r <- tab[tab$league == lg, ]
    loc <- r[r$in_local == "yes", ]
    gap <- suppressWarnings(as.integer(loc$birth_gap_days))
    got <- c(
      wikidata_ids = nrow(r),
      with_bbref = sum(r$bbref_id != ""),
      local_matched = nrow(loc),
      local_matched_with_bbref = sum(loc$bbref_id != ""),
      not_in_local = nrow(r) - nrow(loc),
      birth_match = sum(loc$birth_check == "match"),
      birth_mismatch = sum(loc$birth_check == "mismatch"),
      birth_missing = sum(loc$birth_check == "missing"),
      birth_gap_over_365 = sum(!is.na(gap) & gap > 365),
      name_match = sum(loc$name_check == "match"),
      name_differs = sum(loc$name_check == "differs"),
      conflicts = sum(r$conflict != "")
    )
    want <- summ[summ$league == lg, names(got)]
    expect_equal(got, setNames(as.integer(unlist(want)), names(got)))
  }
})

test_that("crosswalk keys are unique and ids numeric", {
  tab <- read.csv(file.path(REPO, "crosswalk", "player_ids.csv"),
                  colClasses = "character", na.strings = character())
  expect_false(any(duplicated(tab[, c("league", "player_id")])))
  expect_true(all(grepl("^[0-9]+$", tab$player_id)))
  expect_true(all(tab$league %in% c("nba", "wnba")))
})
