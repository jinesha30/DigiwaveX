"""app/oracle/sampling.py — deterministic oracle for Sampling Theorem & PAM Techniques.

Implements exact mathematical ground truth matching the Sampling Theorem Lab Manual:
- Nyquist Sampling Theorem: f_s >= 2 * f_m (Nyquist rate = 2 * f_m)
- Natural Sampling: s(t) = c(t) * x(t) (pulse tops follow message envelope)
- Flat-Top Sampling: s(t) = x_delta(t) * h(t) (sample & hold for pulse width tau)
- Sample & Hold (Zero-Order Hold): staircase waveform held over full T_s
- Aliasing Effect: fold-over frequency f_alias = |f_m - k * f_s| when f_s < 2 * f_m
- Aperture Effect: sinc(f * tau) attenuation for finite pulse width tau
- PAM Demodulation: Low-Pass Filter (f_c = 3.4 kHz) reconstruction
"""

from __future__ import annotations

import math
from typing import Any


def _sinc(x: float) -> float:
    """Normalized sinc(x) = sin(pi*x) / (pi*x)."""
    if abs(x) < 1e-9:
        return 1.0
    return math.sin(math.pi * x) / (math.pi * x)


def calculate_sampling(
    fm: float = 1000.0,
    Am: float = 2.0,
    fs: float = 8000.0,
    duty_cycle: float = 0.25,
    sampling_type: str = "natural",
    lpf_cutoff: float = 3400.0,
    num_samples: int = 800,
) -> dict[str, Any]:
    """Calculate deterministic Sampling Theorem metrics, waveforms, and spectrum."""
    fm = max(100.0, min(10000.0, float(fm)))
    Am = max(0.0, min(10.0, float(Am)))
    fs = max(500.0, min(50000.0, float(fs)))
    duty_cycle = max(0.05, min(0.95, float(duty_cycle)))
    lpf_cutoff = max(500.0, min(20000.0, float(lpf_cutoff)))

    sampling_type = str(sampling_type).lower().strip()
    if sampling_type not in ("natural", "flat_top", "sample_hold"):
        sampling_type = "natural"

    Ap = Am / 2.0  # Peak amplitude from Vpp (manual specifies 2 Vpp -> 1 V peak)
    Ts = 1.0 / fs
    tau = duty_cycle * Ts

    # Nyquist theorem metrics
    nyquist_rate = 2.0 * fm
    nyquist_ratio = fs / fm
    is_aliasing = fs < nyquist_rate
    is_critical = abs(fs - nyquist_rate) <= 1.0
    guard_band_hz = max(0.0, fs - nyquist_rate)

    if is_aliasing:
        k_alias = round(fm / fs)
        f_alias = abs(fm - k_alias * fs)
        regime = "undersampling"
        regime_desc = (
            f"Undersampling (Aliasing! f_s = {fs:.0f} Hz < 2*f_m = {nyquist_rate:.0f} Hz, "
            f"f_alias = {f_alias:.0f} Hz)"
        )
    elif is_critical:
        f_alias = fm
        regime = "nyquist_critical"
        regime_desc = f"Critical Nyquist Rate (f_s = 2*f_m = {nyquist_rate:.0f} Hz)"
    else:
        f_alias = fm
        regime = "oversampling"
        regime_desc = (
            f"Nyquist Satisfied (f_s = {fs:.0f} Hz > 2*f_m = {nyquist_rate:.0f} Hz, "
            f"Guard Band = {guard_band_hz:.0f} Hz)"
        )

    # Aperture effect (sinc roll-off for flat-top / sample-and-hold)
    aperture_tau = Ts if sampling_type == "sample_hold" else tau
    aperture_gain = (
        1.0 if sampling_type == "natural" else abs(_sinc(fm * aperture_tau))
    )
    aperture_loss_db = (
        20.0 * math.log10(max(1e-6, aperture_gain)) if aperture_gain > 0 else -120.0
    )

    # Time-domain simulation over 2 cycles of the message signal
    t_window = 2.0 / fm
    dt = t_window / num_samples
    time_pts: list[float] = []
    msg_pts: list[float] = []
    pulse_pts: list[float] = []
    nat_pts: list[float] = []
    flat_pts: list[float] = []
    sh_pts: list[float] = []
    rec_pts: list[float] = []

    for i in range(num_samples):
        t = i * dt
        time_pts.append(t)

        # Baseband modulating sine wave x(t)
        x_t = Ap * math.sin(2.0 * math.pi * fm * t)
        msg_pts.append(x_t)

        # Sampling pulse train c(t) with period Ts and pulse width tau
        phase_in_period = (t % Ts) / Ts
        gate = 1.0 if phase_in_period < duty_cycle else 0.0
        pulse_pts.append(5.0 * gate)  # 5V TTL gating pulse

        # Sample instant at start of each Ts interval
        n_idx = math.floor(t / Ts)
        t_sample = n_idx * Ts
        x_sample = Ap * math.sin(2.0 * math.pi * fm * t_sample)

        # (a) Natural sampling: s(t) = c(t) * x(t)
        nat_pts.append(gate * x_t)
        # (b) Flat-top sampling: s(t) = x_delta(t) * h(t)
        flat_pts.append(gate * x_sample)
        # (c) Sample & Hold (zero-order hold)
        sh_pts.append(x_sample)

        # Demodulated / Reconstructed signal after 3.4 kHz LPF
        if Ap <= 0.0:
            rec_t = 0.0
        elif is_aliasing:
            # LPF passes aliased frequency f_alias if within passband
            if f_alias < 1e-6:
                rec_t = 0.0
            elif f_alias <= lpf_cutoff * 1.15:
                lpf_att = 1.0 / math.sqrt(1.0 + (f_alias / lpf_cutoff) ** 6)
                rec_t = Ap * aperture_gain * lpf_att * math.sin(2.0 * math.pi * f_alias * t)
            else:
                rec_t = 0.0
        else:
            # Clean reconstruction if fm <= lpf_cutoff
            lpf_att = 1.0 / math.sqrt(1.0 + (fm / lpf_cutoff) ** 6)
            rec_t = Ap * aperture_gain * lpf_att * math.sin(2.0 * math.pi * fm * t)
        rec_pts.append(rec_t)

    # Frequency-domain spectral lines (for PAM spectrum & aliasing visualization)
    spectral_lines: list[dict[str, Any]] = []
    # Baseband line at fm
    base_weight = (
        duty_cycle if sampling_type == "natural"
        else (1.0 if sampling_type == "sample_hold" else duty_cycle)
    )
    base_amp = Ap * base_weight * (1.0 if sampling_type == "natural" else abs(_sinc(fm * aperture_tau)))
    spectral_lines.append({
        "freq_hz": fm,
        "amplitude": base_amp,
        "dbm": 20.0 * math.log10(max(1e-5, base_amp)) + 10.0,
        "kind": "baseband",
        "label": f"fm ({fm/1000:.2f} kHz)",
        "is_alias": False,
    })

    # Spectral replicas around k * fs (k = 1..5)
    for k in range(1, 6):
        center = k * fs
        pulse_harm_weight = (
            1.0 if sampling_type == "sample_hold"
            else duty_cycle * abs(_sinc(k * duty_cycle))
        )
        for sign, tag in ((-1, "LSB"), (1, "USB")):
            f_comp = center + sign * fm
            f_abs = abs(f_comp)
            if f_abs > 45000.0:
                continue
            env_scale = 1.0 if sampling_type == "natural" else abs(_sinc(f_abs * aperture_tau))
            if sampling_type == "sample_hold":
                amp = Ap * abs(_sinc(f_abs * Ts))
            else:
                amp = Ap * pulse_harm_weight * env_scale
            is_folded_alias = is_aliasing and sign == -1 and f_abs <= lpf_cutoff and abs(f_abs - f_alias) < 1.0
            spectral_lines.append({
                "freq_hz": f_abs,
                "amplitude": amp,
                "dbm": 20.0 * math.log10(max(1e-5, amp)) + 10.0,
                "kind": "alias" if is_folded_alias else f"replica_k{k}_{tag.lower()}",
                "label": (
                    f"ALIAS |{k}fs-fm| ({f_abs/1000:.2f} kHz)"
                    if is_folded_alias
                    else f"{k}fs{'+' if sign > 0 else '-'}fm ({f_abs/1000:.1f} kHz)"
                ),
                "is_alias": is_folded_alias,
            })

    return {
        "experiment": "sampling_theorem",
        "kind": "sampling_theorem",
        "fm": fm,
        "Am": Am,
        "Ap": Ap,
        "fs": fs,
        "duty_cycle": duty_cycle,
        "tau_us": tau * 1e6,
        "Ts_us": Ts * 1e6,
        "sampling_type": sampling_type,
        "lpf_cutoff": lpf_cutoff,
        "nyquist_rate": nyquist_rate,
        "nyquist_ratio": nyquist_ratio,
        "is_nyquist_satisfied": not is_aliasing,
        "is_aliasing": is_aliasing,
        "is_critical": is_critical,
        "f_alias": f_alias,
        "guard_band_hz": guard_band_hz,
        "regime": regime,
        "regime_desc": regime_desc,
        "aperture_gain": aperture_gain,
        "aperture_loss_db": aperture_loss_db,
        "spectral_lines": spectral_lines,
        "num_samples": num_samples,
        "time_waveform": {
            "t": time_pts,
            "message": msg_pts,
            "gating_pulse": pulse_pts,
            "natural_pam": nat_pts,
            "flat_top_pam": flat_pts,
            "sample_hold": sh_pts,
            "recovered": rec_pts,
        },
    }
