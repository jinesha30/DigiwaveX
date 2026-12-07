"""Scalar facts shared by tutor prompts, answers, and verification."""

from typing import Any

EXPERIMENT_FIELDS = {
    "am_modulation": {
        "m": ("Modulation index", ""),
        "m_graphical": ("Graphical modulation index", ""),
        "m_trapezoidal": ("Trapezoidal modulation index", ""),
        "pattern_type": ("Trapezoidal pattern", ""),
        "Em": ("Message amplitude", " V"),
        "Ec": ("Carrier amplitude", " V"),
        "fm": ("Message frequency", " Hz"),
        "fc": ("Carrier frequency", " Hz"),
        "Emax": ("Maximum envelope amplitude", " V"),
        "Emin": ("Minimum envelope amplitude", " V"),
        "Pc": ("Carrier power", " W"),
        "Psb": ("Sideband power", " W"),
        "Pt": ("Total power", " W"),
        "efficiency_percent": ("Efficiency", "%"),
        "rf_link": ("RF link", ""),
    },
    "sampling_theorem": {
        "nyquist_rate": ("Nyquist rate", " Hz"),
        "is_aliasing": ("Aliasing", ""),
        "f_alias": ("Alias frequency", " Hz"),
        "fm": ("Message frequency", " Hz"),
        "fs": ("Sampling frequency", " Hz"),
        "sampling_type": ("Sampling type", ""),
        "regime": ("Sampling regime", ""),
        "duty_cycle": ("Duty cycle (fraction)", ""),
        "lpf_cutoff": ("Low-pass cutoff", " Hz"),
        "aperture_loss_db": ("Aperture loss", " dB"),
    },
}


def experiment_facts(oracle: dict[str, Any]) -> dict[str, tuple[str, str]]:
    return EXPERIMENT_FIELDS.get(oracle.get("experiment"), {})


def render_experiment_values(oracle: dict[str, Any]) -> str:
    lines = []
    for field, (label, unit) in experiment_facts(oracle).items():
        value = oracle[field]
        if isinstance(value, bool):
            value = "Yes" if value else "No"
        elif field in {"m", "efficiency_percent"}:
            value = f"{value:.2f}"
        elif field == "pattern_type":
            value = oracle["pattern_desc"]
        lines.append(f"{label}: {value}{unit}")
    return "\n".join(lines)
