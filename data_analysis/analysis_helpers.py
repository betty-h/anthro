import math
from typing import Callable, Iterable, Sequence

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

try:
    from statsmodels.stats.power import TTestIndPower, TTestPower

    HAVE_STATSMODELS = True
except Exception:
    HAVE_STATSMODELS = False


DEFAULT_VERSION_PAIRS = ((1, 2), (3, 4))
DEFAULT_TAUS = (0.2, 0.3, 0.5)
DEFAULT_TAU_MULTIPLIERS = (0.5, 1.0, 1.5)
DEFAULT_SMALL_EFFECT_FRACTION = 0.125
TAU_MODE = "scale_small"
DEFAULT_SCALE_BY_PREFIX = {
    "g1_": (0.0, 4.0),
    "g2_": (1.0, 3.0),
    "g3_": (0.0, 4.0),
    "g4_": (0.0, 1.0),
    "soc_": (0.0, 4.0),
}


def load_survey_data(path: str) -> tuple[pd.DataFrame, str]:
    dataframe = pd.read_csv(path).dropna(axis=1, how="all")
    version_col = dataframe.columns[0]
    return dataframe, version_col


def standardize_text(value):
    if pd.isna(value):
        return np.nan
    if isinstance(value, str):
        return value.strip()
    return value


def encode_categorical_series(
    series: pd.Series,
    mapping: dict,
    missing_labels: Iterable[str] = ("Unsure",),
) -> pd.Series:
    missing_labels = {standardize_text(label) for label in missing_labels}
    standardized = series.map(standardize_text)
    return standardized.map(
        lambda value: np.nan if value in missing_labels else mapping.get(value, np.nan)
    ).astype(float)


def percent_of_label(block: pd.DataFrame, label: str = "Unsure") -> float:
    flat = block.map(standardize_text).to_numpy().ravel()
    flat = flat[~pd.isna(flat)]
    if flat.size == 0:
        return np.nan
    return float(np.mean(flat == standardize_text(label)) * 100.0)


def to_float_or_nan(value):
    if pd.isna(value):
        return np.nan
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return np.nan
        try:
            return float(stripped)
        except Exception:
            return np.nan
    try:
        return float(value)
    except Exception:
        return np.nan


def cohen_d_independent(a: pd.Series, b: pd.Series) -> float:
    if len(a) < 2 or len(b) < 2:
        return np.nan
    s1 = np.var(a, ddof=1)
    s2 = np.var(b, ddof=1)
    pooled = np.sqrt((s1 + s2) / 2)
    if pooled == 0:
        return np.nan
    return float((a.mean() - b.mean()) / pooled)


def cohen_dz(diffs: np.ndarray) -> float:
    diffs = diffs.astype(float)
    diffs = diffs[~np.isnan(diffs)]
    if diffs.size < 2:
        return np.nan
    sd = np.std(diffs, ddof=1)
    if sd == 0:
        return np.nan
    return float(np.mean(diffs) / sd)


def paired_ttest_and_power(pre: pd.Series, post: pd.Series, alpha: float = 0.05) -> dict:
    paired = pd.DataFrame({"pre": pre, "post": post}).dropna()
    n = paired.shape[0]
    if n < 2:
        return {
            "n_paired": int(n),
            "t": np.nan,
            "p": np.nan,
            "mean_diff": np.nan,
            "sd_diff": np.nan,
            "cohen_dz": np.nan,
            "power_posthoc": np.nan,
            "n_for_80_power": np.nan,
        }

    diffs = (paired["post"] - paired["pre"]).to_numpy()
    t_stat, p_value = stats.ttest_rel(paired["post"], paired["pre"], nan_policy="omit")
    effect_size = cohen_dz(diffs)

    result = {
        "n_paired": int(n),
        "t": float(t_stat),
        "p": float(p_value),
        "mean_diff": float(np.mean(diffs)),
        "sd_diff": float(np.std(diffs, ddof=1)),
        "cohen_dz": effect_size,
        "power_posthoc": np.nan,
        "n_for_80_power": np.nan,
    }

    if HAVE_STATSMODELS and not (np.isnan(effect_size) or effect_size == 0):
        power = TTestPower()
        result["power_posthoc"] = float(
            power.power(effect_size=abs(effect_size), nobs=n, alpha=alpha)
        )
        result["n_for_80_power"] = float(
            power.solve_power(effect_size=abs(effect_size), power=0.80, alpha=alpha)
        )

    return result


def _select_block(dataframe: pd.DataFrame, columns) -> pd.DataFrame:
    if isinstance(columns, (list, tuple)):
        return dataframe.iloc[:, list(columns)].copy()
    return dataframe.iloc[:, [columns]].copy()


def summarize_pre_post_scale(
    dataframe: pd.DataFrame,
    version_col: str,
    pre_col: str,
    post_col: str,
    diff_col: str,
    interpretation_fn: Callable[[float], str],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    calc_table = (
        dataframe.groupby(version_col)
        .agg(
            n_participants=(pre_col, "size"),
            pre_mean=(pre_col, "mean"),
            post_mean=(post_col, "mean"),
            pre_sd=(pre_col, "std"),
            post_sd=(post_col, "std"),
            mean_post_minus_pre=(diff_col, "mean"),
        )
        .reset_index()
        .rename(columns={version_col: "Version"})
    )

    interp_table = calc_table[["Version", "mean_post_minus_pre"]].copy()
    interp_table["interpretation"] = interp_table["mean_post_minus_pre"].apply(
        interpretation_fn
    )

    stats_rows = []
    for version, subset in dataframe.groupby(version_col):
        stats_rows.append(
            {"Version": version, **paired_ttest_and_power(subset[pre_col], subset[post_col])}
        )

    stats_table = pd.DataFrame(stats_rows)
    return calc_table, interp_table, stats_table


def analyze_pre_post_scale(
    dataframe: pd.DataFrame,
    version_col: str,
    label: str,
    pre_cols,
    post_cols,
    encoder: Callable[[pd.Series], pd.Series],
    interpretation_fn: Callable[[float], str],
) -> dict:
    working = dataframe.copy()
    pre_raw = _select_block(dataframe, pre_cols)
    post_raw = _select_block(dataframe, post_cols)

    pre_encoded = pre_raw.apply(encoder)
    post_encoded = post_raw.apply(encoder)

    pre_col = f"{label}_pre"
    post_col = f"{label}_post"
    diff_col = f"{label}_diff"

    working[pre_col] = pre_encoded.mean(axis=1, skipna=True)
    working[post_col] = post_encoded.mean(axis=1, skipna=True)
    working[diff_col] = working[post_col] - working[pre_col]

    calc_table, interp_table, stats_table = summarize_pre_post_scale(
        working, version_col, pre_col, post_col, diff_col, interpretation_fn
    )

    return {
        "dataframe": working,
        "pre_col": pre_col,
        "post_col": post_col,
        "diff_col": diff_col,
        "pre_unsure_pct": percent_of_label(pre_raw),
        "post_unsure_pct": percent_of_label(post_raw),
        "calc_table": calc_table,
        "interp_table": interp_table,
        "stats_table": stats_table,
    }


def between_version_test(
    dataframe: pd.DataFrame,
    version_col: str,
    varname: str,
    v1,
    v2,
) -> dict:
    group_1 = dataframe.loc[dataframe[version_col] == v1, varname].dropna().astype(float)
    group_2 = dataframe.loc[dataframe[version_col] == v2, varname].dropna().astype(float)

    t_stat, p_value = stats.ttest_ind(group_1, group_2, equal_var=False)
    mean_1 = group_1.mean()
    mean_2 = group_2.mean()
    diff = mean_1 - mean_2
    effect_size = cohen_d_independent(group_1, group_2)

    result = {
        "varname": varname,
        "version_1": v1,
        "version_2": v2,
        "n1": int(len(group_1)),
        "n2": int(len(group_2)),
        "mean1": float(mean_1),
        "mean2": float(mean_2),
        "diff_hat": float(diff),
        "t": float(t_stat),
        "p": float(p_value),
        "cohen_d": effect_size,
        "power_posthoc": np.nan,
    }

    if HAVE_STATSMODELS and not np.isnan(effect_size) and len(group_1) > 0 and len(group_2) > 0:
        power_model = TTestIndPower()
        result["power_posthoc"] = float(
            power_model.power(
                effect_size=abs(effect_size),
                nobs1=len(group_1),
                ratio=len(group_2) / len(group_1),
                alpha=0.05,
            )
        )

    result["interpretation"] = (
        "Significant difference between versions."
        if result["p"] < 0.05
        else "No significant difference between versions."
    )
    return result


def _norm_pdf(x: float, mean: float, sd: float) -> float:
    return (1.0 / (math.sqrt(2 * math.pi) * sd)) * math.exp(
        -0.5 * ((x - mean) / sd) ** 2
    )


def expected_bayes_factor(
    diff_hat: float,
    se_diff: float,
    tau: float,
) -> float:
    p_data_h0 = _norm_pdf(diff_hat, mean=0.0, sd=se_diff)
    p_data_h1 = _norm_pdf(diff_hat, mean=0.0, sd=math.sqrt(se_diff**2 + tau**2))
    return float(p_data_h1 / p_data_h0)


def _scale_from_varname(varname: str) -> tuple[float, float] | None:
    for prefix, scale in DEFAULT_SCALE_BY_PREFIX.items():
        if varname.startswith(prefix):
            return scale
    return None


def _normalize_scale(
    varname: str,
    scale_min: float | None = None,
    scale_max: float | None = None,
) -> tuple[float, float]:
    if scale_min is not None and scale_max is not None:
        return float(scale_min), float(scale_max)

    inferred = _scale_from_varname(varname)
    if inferred is not None:
        return inferred

    raise ValueError(
        f"Could not infer a response scale for '{varname}'. "
        "Pass scale_min and scale_max explicitly."
    )


def default_tau_for_scale(
    scale_min: float,
    scale_max: float,
    small_effect_fraction: float = DEFAULT_SMALL_EFFECT_FRACTION,
) -> float:
    width = float(scale_max) - float(scale_min)
    if width <= 0:
        raise ValueError("scale_max must be greater than scale_min.")
    return width * float(small_effect_fraction)


def default_taus_for_scale(
    scale_min: float,
    scale_max: float,
    multipliers: Sequence[float] = DEFAULT_TAU_MULTIPLIERS,
    small_effect_fraction: float = DEFAULT_SMALL_EFFECT_FRACTION,
) -> tuple[float, ...]:
    base_tau = default_tau_for_scale(
        scale_min, scale_max, small_effect_fraction=small_effect_fraction
    )
    return tuple(base_tau * float(multiplier) for multiplier in multipliers)


def _parse_outcome_spec(outcome_spec) -> dict:
    if isinstance(outcome_spec, dict):
        if "varname" not in outcome_spec or "label" not in outcome_spec:
            raise ValueError("Outcome spec dicts must include 'varname' and 'label'.")
        return {
            "varname": outcome_spec["varname"],
            "label": outcome_spec["label"],
            "scale_min": outcome_spec.get("scale_min"),
            "scale_max": outcome_spec.get("scale_max"),
            "taus": outcome_spec.get("taus"),
        }

    if len(outcome_spec) == 2:
        varname, label = outcome_spec
        return {
            "varname": varname,
            "label": label,
            "scale_min": None,
            "scale_max": None,
            "taus": None,
        }

    if len(outcome_spec) == 4:
        varname, label, scale_min, scale_max = outcome_spec
        return {
            "varname": varname,
            "label": label,
            "scale_min": scale_min,
            "scale_max": scale_max,
            "taus": None,
        }

    raise ValueError(
        "Outcome specs must be (varname, label), (varname, label, scale_min, scale_max), "
        "or a dict with varname/label and optional scale/tau metadata."
    )


def between_version_bayes(
    dataframe: pd.DataFrame,
    version_col: str,
    varname: str,
    v1,
    v2,
    tau: float | None = None,
    scale_min: float | None = None,
    scale_max: float | None = None,
) -> dict | None:
    group_1 = dataframe.loc[dataframe[version_col] == v1, varname].dropna().astype(float)
    group_2 = dataframe.loc[dataframe[version_col] == v2, varname].dropna().astype(float)

    n1 = len(group_1)
    n2 = len(group_2)
    if n1 < 2 or n2 < 2:
        return None

    mean_1 = group_1.mean()
    mean_2 = group_2.mean()
    diff_hat = mean_1 - mean_2

    s1 = group_1.std(ddof=1)
    s2 = group_2.std(ddof=1)
    se_diff = math.sqrt((s1**2 / n1) + (s2**2 / n2))
    if se_diff == 0 or np.isnan(se_diff):
        return None

    scale_min, scale_max = _normalize_scale(varname, scale_min=scale_min, scale_max=scale_max)
    if tau is None:
        tau = default_tau_for_scale(scale_min, scale_max)

    bf10 = expected_bayes_factor(diff_hat, se_diff, tau)
    if bf10 > 10:
        interpretation = "Strong evidence for a between-version difference."
    elif bf10 > 3:
        interpretation = "Moderate evidence for a between-version difference."
    elif bf10 > 1:
        interpretation = "Weak or anecdotal evidence for a between-version difference."
    elif bf10 > 1 / 3:
        interpretation = "Inconclusive evidence."
    elif bf10 > 1 / 10:
        interpretation = "Moderate evidence for no meaningful between-version difference."
    else:
        interpretation = "Strong evidence for no meaningful between-version difference."

    return {
        "varname": varname,
        "version_1": v1,
        "version_2": v2,
        "n1": int(n1),
        "n2": int(n2),
        "mean1": float(mean_1),
        "mean2": float(mean_2),
        "diff_hat": float(diff_hat),
        "se_diff": float(se_diff),
        "scale_min": float(scale_min),
        "scale_max": float(scale_max),
        "tau_mode": TAU_MODE,
        "tau": float(tau),
        "BF10": float(bf10),
        "BF01": float(1.0 / bf10),
        "interpretation": interpretation,
    }


def between_version_bayes_design_analysis(
    dataframe: pd.DataFrame,
    version_col: str,
    varname: str,
    v1,
    v2,
    tau: float | None = None,
    scale_min: float | None = None,
    scale_max: float | None = None,
    bf_threshold: float = 3.0,
    max_multiplier: int = 200,
) -> dict | None:
    observed = between_version_bayes(
        dataframe,
        version_col,
        varname,
        v1,
        v2,
        tau=tau,
        scale_min=scale_min,
        scale_max=scale_max,
    )
    if observed is None:
        return None

    group_1 = dataframe.loc[dataframe[version_col] == v1, varname].dropna().astype(float)
    group_2 = dataframe.loc[dataframe[version_col] == v2, varname].dropna().astype(float)

    n1_current = len(group_1)
    n2_current = len(group_2)
    diff_hat = observed["diff_hat"]
    tau_value = observed["tau"]
    s1 = float(group_1.std(ddof=1))
    s2 = float(group_2.std(ddof=1))

    if n1_current < 2 or n2_current < 2 or np.isnan(s1) or np.isnan(s2):
        return None

    lower_bf_threshold = 1.0 / bf_threshold
    reached_threshold = observed["BF10"] >= bf_threshold or observed["BF10"] <= lower_bf_threshold
    n1_required = n1_current if reached_threshold else np.nan
    n2_required = n2_current if reached_threshold else np.nan
    bf10_at_required_n = observed["BF10"] if reached_threshold else np.nan
    multiplier_used = 1 if reached_threshold else np.nan

    if not reached_threshold and diff_hat != 0:
        for multiplier in range(1, max_multiplier + 1):
            n1_candidate = max(2, int(math.ceil(n1_current * multiplier)))
            n2_candidate = max(2, int(math.ceil(n2_current * multiplier)))
            se_candidate = math.sqrt((s1**2 / n1_candidate) + (s2**2 / n2_candidate))
            bf10_candidate = expected_bayes_factor(diff_hat, se_candidate, tau_value)
            if bf10_candidate >= bf_threshold or bf10_candidate <= lower_bf_threshold:
                n1_required = n1_candidate
                n2_required = n2_candidate
                bf10_at_required_n = bf10_candidate
                multiplier_used = multiplier
                reached_threshold = True
                break

    return {
        "varname": varname,
        "version_1": v1,
        "version_2": v2,
        "tau_mode": TAU_MODE,
        "tau": tau_value,
        "bf_threshold": float(bf_threshold),
        "bf10_lower_threshold": float(lower_bf_threshold),
        "observed_n1": int(n1_current),
        "observed_n2": int(n2_current),
        "observed_diff_hat": float(diff_hat),
        "observed_se_diff": float(observed["se_diff"]),
        "observed_bf10": float(observed["BF10"]),
        "n1_required_for_threshold": (
            int(n1_required) if not np.isnan(n1_required) else np.nan
        ),
        "n2_required_for_threshold": (
            int(n2_required) if not np.isnan(n2_required) else np.nan
        ),
        "additional_n1_needed": (
            int(n1_required - n1_current) if not np.isnan(n1_required) else np.nan
        ),
        "additional_n2_needed": (
            int(n2_required - n2_current) if not np.isnan(n2_required) else np.nan
        ),
        "bf10_at_required_n": (
            float(bf10_at_required_n) if not np.isnan(bf10_at_required_n) else np.nan
        ),
        "multiplier_used": (
            int(multiplier_used) if not np.isnan(multiplier_used) else np.nan
        ),
        "conclusive_at_current_n": bool(
            observed["BF10"] >= bf_threshold or observed["BF10"] <= lower_bf_threshold
        ),
        "threshold_reached_within_search": bool(reached_threshold),
        "max_multiplier_searched": int(max_multiplier),
    }


def bayes_sensitivity_table(
    dataframe: pd.DataFrame,
    version_col: str,
    outcome_specs: Sequence,
    comparisons: Sequence[tuple] = DEFAULT_VERSION_PAIRS,
    taus: Sequence[float] | None = None,
    tau_multipliers: Sequence[float] = DEFAULT_TAU_MULTIPLIERS,
) -> pd.DataFrame:
    rows = []
    for outcome_spec in outcome_specs:
        parsed_spec = _parse_outcome_spec(outcome_spec)
        varname = parsed_spec["varname"]
        outcome_label = parsed_spec["label"]
        scale_min, scale_max = _normalize_scale(
            varname,
            scale_min=parsed_spec["scale_min"],
            scale_max=parsed_spec["scale_max"],
        )
        taus_for_outcome = parsed_spec["taus"]
        if taus_for_outcome is None:
            taus_for_outcome = taus
        if taus_for_outcome is None:
            taus_for_outcome = default_taus_for_scale(
                scale_min,
                scale_max,
                multipliers=tau_multipliers,
            )

        for v1, v2 in comparisons:
            for tau in taus_for_outcome:
                result = between_version_bayes(
                    dataframe,
                    version_col,
                    varname,
                    v1,
                    v2,
                    tau=tau,
                    scale_min=scale_min,
                    scale_max=scale_max,
                )
                if result is None:
                    continue
                rows.append(
                    {
                        "Outcome": outcome_label,
                        "Comparison": f"{v1} vs {v2}",
                        "Scale_min": result["scale_min"],
                        "Scale_max": result["scale_max"],
                        "Tau_mode": result["tau_mode"],
                        "tau": tau,
                        "N_v1": result["n1"],
                        "N_v2": result["n2"],
                        "Mean_v1": result["mean1"],
                        "Mean_v2": result["mean2"],
                        "Difference_v1_minus_v2": result["diff_hat"],
                        "SE_difference": result["se_diff"],
                        "BF10": result["BF10"],
                        "BF01": result["BF01"],
                        "Interpretation": result["interpretation"],
                    }
                )
    return pd.DataFrame(rows)


def bayes_design_analysis_table(
    dataframe: pd.DataFrame,
    version_col: str,
    outcome_specs: Sequence,
    comparisons: Sequence[tuple] = DEFAULT_VERSION_PAIRS,
    taus: Sequence[float] | None = None,
    tau_multipliers: Sequence[float] = DEFAULT_TAU_MULTIPLIERS,
    bf_threshold: float = 3.0,
    max_multiplier: int = 200,
) -> pd.DataFrame:
    rows = []
    for outcome_spec in outcome_specs:
        parsed_spec = _parse_outcome_spec(outcome_spec)
        varname = parsed_spec["varname"]
        outcome_label = parsed_spec["label"]
        scale_min, scale_max = _normalize_scale(
            varname,
            scale_min=parsed_spec["scale_min"],
            scale_max=parsed_spec["scale_max"],
        )

        taus_for_outcome = parsed_spec["taus"]
        if taus_for_outcome is None:
            taus_for_outcome = taus
        if taus_for_outcome is None:
            taus_for_outcome = default_taus_for_scale(
                scale_min,
                scale_max,
                multipliers=tau_multipliers,
            )

        for v1, v2 in comparisons:
            for tau in taus_for_outcome:
                result = between_version_bayes_design_analysis(
                    dataframe,
                    version_col,
                    varname,
                    v1,
                    v2,
                    tau=tau,
                    scale_min=scale_min,
                    scale_max=scale_max,
                    bf_threshold=bf_threshold,
                    max_multiplier=max_multiplier,
                )
                if result is None:
                    continue
                rows.append(
                    {
                        "Outcome": outcome_label,
                        "Comparison": f"{v1} vs {v2}",
                        "Scale_min": scale_min,
                        "Scale_max": scale_max,
                        "Tau_mode": result["tau_mode"],
                        "tau": result["tau"],
                        "BF10_upper_threshold": result["bf_threshold"],
                        "BF10_lower_threshold": result["bf10_lower_threshold"],
                        "Observed_N_v1": result["observed_n1"],
                        "Observed_N_v2": result["observed_n2"],
                        "Observed_difference": result["observed_diff_hat"],
                        "Observed_SE_difference": result["observed_se_diff"],
                        "Observed_BF10": result["observed_bf10"],
                        "Required_N_v1": result["n1_required_for_threshold"],
                        "Required_N_v2": result["n2_required_for_threshold"],
                        "Additional_N_v1_needed": result["additional_n1_needed"],
                        "Additional_N_v2_needed": result["additional_n2_needed"],
                        "BF10_at_required_n": result["bf10_at_required_n"],
                        "Conclusive_at_current_n": result["conclusive_at_current_n"],
                        "Threshold_reached_within_search": result[
                            "threshold_reached_within_search"
                        ],
                        "Search_multiplier_used": result["multiplier_used"],
                        "Max_multiplier_searched": result["max_multiplier_searched"],
                    }
                )
    return pd.DataFrame(rows)


def compare_pair_differences(
    dataframe: pd.DataFrame,
    varname: str,
    version_col: str,
    pair1: tuple = (1, 2),
    pair2: tuple = (3, 4),
) -> dict | None:
    a1, a2 = pair1
    b1, b2 = pair2
    target_versions = [a1, a2, b1, b2]

    subset = dataframe.loc[
        dataframe[version_col].isin(target_versions), [version_col, varname]
    ].dropna().copy()

    if subset.empty:
        return None

    subset["anthro"] = subset[version_col].isin([a1, b1]).astype(int)
    subset["pair"] = subset[version_col].isin([b1, b2]).astype(int)

    means = subset.groupby(version_col)[varname].mean().to_dict()
    sizes = subset.groupby(version_col)[varname].size().to_dict()

    diff_12 = means.get(a1, np.nan) - means.get(a2, np.nan)
    diff_34 = means.get(b1, np.nan) - means.get(b2, np.nan)

    model = smf.ols(f"{varname} ~ anthro * pair", data=subset).fit()
    interaction = "anthro:pair"

    return {
        "varname": varname,
        "pair1": pair1,
        "pair2": pair2,
        "n1": int(sizes.get(a1, 0)),
        "n2": int(sizes.get(a2, 0)),
        "n3": int(sizes.get(b1, 0)),
        "n4": int(sizes.get(b2, 0)),
        "mean1": means.get(a1, np.nan),
        "mean2": means.get(a2, np.nan),
        "mean3": means.get(b1, np.nan),
        "mean4": means.get(b2, np.nan),
        "diff_12": diff_12,
        "diff_34": diff_34,
        "diff_of_diffs": diff_12 - diff_34,
        "estimate": -float(model.params.get(interaction, np.nan)),
        "se": float(model.bse.get(interaction, np.nan)),
        "t": -float(model.tvalues.get(interaction, np.nan)),
        "p": float(model.pvalues.get(interaction, np.nan)),
    }

def interpret_one_sample_bf(bf10: float) -> str:
    if bf10 > 10:
        return "Strong evidence for a non-zero pre-post change."
    if bf10 > 3:
        return "Moderate evidence for a non-zero pre-post change."
    if bf10 > 1:
        return "Weak or anecdotal evidence for a non-zero pre-post change."
    if bf10 > 1 / 3:
        return "Inconclusive evidence."
    if bf10 > 1 / 10:
        return "Moderate evidence for no meaningful pre-post change."
    return "Strong evidence for no meaningful pre-post change."

def doomsday_one_sample_bayes(
    dataframe: pd.DataFrame,
    version_col: str,
    varname: str,
    tau: float | None = None,
    scale_min: float | None = None,
    scale_max: float | None = None,
    doomsday_version: int | float = 5,
) -> dict | None:
    """Calculate a two-sided one-sample BF for Doomsday post-minus-pre scores.

    H0 fixes the population mean change at zero. Under H1, the population mean
    change has a Normal(0, tau^2) prior. The marginal likelihood calculation
    follows the normal-prior Bayes-factor method used elsewhere in this project.
    """
    changes = (
        dataframe.loc[dataframe[version_col] == doomsday_version, varname]
        .dropna()
        .astype(float)
    )
    n = len(changes)
    if n < 2:
        return None

    mean_change = float(changes.mean())
    sd_change = float(changes.std(ddof=1))
    se_change = float(sd_change / math.sqrt(n))
    if se_change == 0 or np.isnan(se_change):
        return None

    scale_min, scale_max = _normalize_scale(
        varname, scale_min=scale_min, scale_max=scale_max
    )
    if tau is None:
        tau = default_tau_for_scale(scale_min, scale_max)

    t_stat, p_value = stats.ttest_1samp(changes, popmean=0.0, nan_policy="omit")
    bf10 = expected_bayes_factor(mean_change, se_change, tau)

    return {
        "varname": varname,
        "version": doomsday_version,
        "n": int(n),
        "mean_change": mean_change,
        "sd_change": sd_change,
        "se_change": se_change,
        "t": float(t_stat),
        "p": float(p_value),
        "scale_min": float(scale_min),
        "scale_max": float(scale_max),
        "tau": float(tau),
        "BF10": float(bf10),
        "BF01": float(1.0 / bf10),
        "interpretation": interpret_one_sample_bf(bf10),
    }
