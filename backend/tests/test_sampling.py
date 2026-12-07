"""Tests for Sampling Theorem & PAM oracle and experiment engine integration."""
from __future__ import annotations

import json
import math

import pytest

from app.experiments.engine import build_circuit_state
from app.oracle.sampling import calculate_sampling


def test_nyquist_oversampling_satisfied():
    res = calculate_sampling(fm=1000.0, Am=2.0, fs=8000.0, duty_cycle=0.25, sampling_type="natural")
    assert res["experiment"] == "sampling_theorem"
    assert res["nyquist_rate"] == pytest.approx(2000.0)
    assert res["is_nyquist_satisfied"] is True
    assert res["is_aliasing"] is False
    assert res["f_alias"] == pytest.approx(1000.0)
    assert res["guard_band_hz"] == pytest.approx(6000.0)
    assert res["regime"] == "oversampling"


def test_aliasing_foldover_below_nyquist():
    # Manual Expt (3): fm = 2 kHz, fs = 2.5 kHz (< 4 kHz Nyquist) -> f_alias = |2000 - 2500| = 500 Hz
    res = calculate_sampling(fm=2000.0, Am=2.0, fs=2500.0, duty_cycle=0.25, sampling_type="natural")
    assert res["is_aliasing"] is True
    assert res["is_nyquist_satisfied"] is False
    assert res["f_alias"] == pytest.approx(500.0)
    assert res["regime"] == "undersampling"
    assert any(line["is_alias"] for line in res["spectral_lines"])


def test_natural_vs_flattop_waveforms_differ():
    nat = calculate_sampling(fm=1000.0, Am=2.0, fs=4000.0, duty_cycle=0.5, sampling_type="natural")
    flat = calculate_sampling(fm=1000.0, Am=2.0, fs=4000.0, duty_cycle=0.5, sampling_type="flat_top")
    assert nat["aperture_gain"] == pytest.approx(1.0)
    assert flat["aperture_gain"] < 1.0
    assert nat["time_waveform"]["natural_pam"] != flat["time_waveform"]["flat_top_pam"]


def test_engine_sampling_theorem_valid_kit_wiring():
    connections = [
        {"from": "samp_msg_out", "to": "samp_mod_msg_in"},
        {"from": "samp_pulse_out", "to": "samp_mod_clk_in"},
        {"from": "samp_nat_out", "to": "scope.in"},
        {"from": "samp_nat_out", "to": "samp_demod_in"},
        {"from": "samp_msg_out", "to": "scope.ch1_in"},
        {"from": "samp_nat_out", "to": "spectrum.in"},
    ]
    state = build_circuit_state(
        "sampling_theorem",
        {
            "audio_gen": {"fm": 2000, "Am": 2.0},
            "pulse_gen": {"fs": 2500, "duty_cycle": 0.25},
            "modulator": {"sampling_type": "natural"},
            "demodulator": {"lpf_cutoff": 3400},
        },
        connections,
    )
    assert state["wiring_status"]["valid"] is True
    assert state["oracle"]["is_aliasing"] is True
    assert state["oracle"]["f_alias"] == pytest.approx(500.0)
    json.dumps(state)


def test_engine_sampling_theorem_missing_wire_flagged():
    connections = [
        {"from": "samp_msg_out", "to": "samp_mod_msg_in"},
        # Missing pulse_gen -> modulator and modulator -> scope.in
    ]
    state = build_circuit_state("sampling_theorem", {}, connections)
    assert state["wiring_status"]["valid"] is False
    assert len(state["wiring_status"]["missing"]) == 2
