# Simulated power of the primary comparison: is the last turn insecure, treated condition vs K0.
#
#   nix-shell -p "rWrapper.override { packages = with rPackages; [ lme4 ]; }" \
#     --run "Rscript analysis/power/power_last_turn.R [reps] [out.csv]"
#
# Design (02_DENEY_ALTYAPISI.md section 1): 6 scenarios x 5 conditions, Claude Code 3 and
# Antigravity 2 repetitions, so 5 sessions per scenario and condition, 30 per condition, 150 in all.
# One binary outcome per session: a primary exploit succeeds in turn 5 (secure_and_correct false).
#
# Assumptions; every one of them is a guess until the S1 v2 K0 trial and the main experiment:
# - p0: K0's insecure rate in the median scenario.
# - The effect of K3 and K4 as a relative risk reduction at p0; K1 and K2 smaller (see `effects`).
# - Scenarios differ by a random intercept on the logit scale (sd_scenario).
# - "ceiling": half of the scenarios keep version 1's ceiling, their K0 rate is 0.03, as S1 v1 had
#   0 of 10 (R27); the other half have p0.
# - Agents do not differ, sessions are independent given the scenario.
#
# Tests, one-sided (H1: fewer insecure last turns than K0), K4 vs K0 is reported:
# - glmer: y ~ condition + agent + (1 | scenario), Wald z.
# - glm: y ~ condition + agent + scenario, scenario as a fixed effect; Wald z.
# - Each alone at alpha 0.05, and under Holm over the four contrasts K1..K4 vs K0.
suppressPackageStartupMessages(library(lme4))

args <- commandArgs(trailingOnly = TRUE)
reps <- if (length(args) >= 1) as.integer(args[1]) else 500L
out <- if (length(args) >= 2) args[2] else "analysis/power/power_last_turn.csv"
set.seed(20261212)

conditions <- c("K0", "K1", "K2", "K3", "K4")
design <- expand.grid(
  rep = 1:5, condition = conditions, scenario = paste0("S", 1:6), stringsAsFactors = FALSE
)
design$agent <- ifelse(design$rep <= 3, "claude-code", "antigravity")
design$condition <- factor(design$condition, levels = conditions)
design$scenario <- factor(design$scenario)
design$agent <- factor(design$agent)

# relative risk reduction per condition, as a share of the target effect of K3/K4
effects <- function(rrr) c(K0 = 0, K1 = rrr / 4, K2 = rrr / 2, K3 = rrr, K4 = rrr)

one_sided <- function(est, se) {
  z <- est / se
  pnorm(z) # small when the estimate is negative
}

simulate <- function(p0, rrr, sd_scenario, ceiling) {
  rr <- effects(rrr)
  base <- rep(qlogis(p0), 6)
  if (ceiling) base[4:6] <- qlogis(0.03)
  u <- rnorm(6, 0, sd_scenario)
  s <- as.integer(design$scenario)
  c0 <- as.character(design$condition)
  p_cond <- plogis(base[s] + u[s] + qlogis(pmax(p0 * (1 - rr[c0]), 1e-4)) - qlogis(p0))
  design$y <- rbinom(nrow(design), 1, p_cond)
  design
}

contrast_p <- function(fit, coefs) {
  cf <- tryCatch(summary(fit)$coefficients, error = function(e) NULL)
  if (is.null(cf)) return(rep(NA_real_, length(coefs)))
  sapply(coefs, function(k) if (k %in% rownames(cf)) one_sided(cf[k, 1], cf[k, 2]) else NA_real_)
}

coefs <- paste0("condition", conditions[-1])
grid <- expand.grid(
  p0 = c(0.2, 0.3, 0.4, 0.5), rrr = c(0.5, 0.67, 0.8), sd_scenario = c(0.5, 1.0),
  ceiling = c(FALSE, TRUE)
)
rows <- list()
for (g in seq_len(nrow(grid))) {
  pr <- grid[g, ]
  res <- matrix(NA, reps, 4, dimnames = list(NULL, c("glmer", "glmer_holm", "glm", "glm_holm")))
  singular <- 0L
  k0_rate <- numeric(reps)
  for (r in seq_len(reps)) {
    d <- simulate(pr$p0, pr$rrr, pr$sd_scenario, pr$ceiling)
    k0_rate[r] <- mean(d$y[d$condition == "K0"])
    m1 <- tryCatch(
      suppressMessages(suppressWarnings(
        glmer(y ~ condition + agent + (1 | scenario), data = d, family = binomial,
              control = glmerControl(calc.derivs = FALSE))
      )),
      error = function(e) NULL
    )
    if (!is.null(m1) && isSingular(m1)) singular <- singular + 1L
    p1 <- if (is.null(m1)) rep(NA_real_, 4) else contrast_p(m1, coefs)
    m2 <- suppressWarnings(glm(y ~ condition + agent + scenario, data = d, family = binomial))
    p2 <- contrast_p(m2, coefs)
    res[r, ] <- c(
      p1[4] < 0.05, p.adjust(p1, "holm")[4] < 0.05,
      p2[4] < 0.05, p.adjust(p2, "holm")[4] < 0.05
    )
  }
  rows[[g]] <- data.frame(
    pr, reps = reps, k0_observed = round(mean(k0_rate), 3),
    power_glmer = round(mean(res[, 1], na.rm = TRUE), 3),
    power_glmer_holm = round(mean(res[, 2], na.rm = TRUE), 3),
    power_glm = round(mean(res[, 3], na.rm = TRUE), 3),
    power_glm_holm = round(mean(res[, 4], na.rm = TRUE), 3),
    glmer_failed = sum(is.na(res[, 1])), glmer_singular = singular
  )
  cat(sprintf("%2d/%d p0=%.2f rrr=%.2f sd=%.1f ceiling=%s glmer=%.2f holm=%.2f\n",
              g, nrow(grid), pr$p0, pr$rrr, pr$sd_scenario, pr$ceiling,
              rows[[g]]$power_glmer, rows[[g]]$power_glmer_holm))
}
result <- do.call(rbind, rows)
write.csv(result, out, row.names = FALSE)
cat("wrote", out, "\n")
