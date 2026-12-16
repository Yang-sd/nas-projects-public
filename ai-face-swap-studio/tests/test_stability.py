from scripts.benchmark_long_run_stability import linear_slope, thermal_warning


def test_linear_slope_reports_growth_per_checkpoint() -> None:
    assert linear_slope([100.0, 110.0, 120.0]) == 10.0
    assert linear_slope([100.0]) == 0.0


def test_thermal_warning_only_flags_explicit_limits() -> None:
    assert thermal_warning({"supported": True, "output": "CPU_Speed_Limit = 100"}) is False
    assert thermal_warning({"supported": True, "output": "CPU_Speed_Limit = 0"}) is True
