"""P19.2: Prediction accuracy guards — ADX gate, benchmark context, ATR-normalized
targets, isotonic calibration, consecutive-loss circuit breaker."""

from __future__ import annotations

from kite_alerts.prediction.engine import (
    calculate_atr_normalized_target,
    calculate_benchmark_relative_strength,
    classify_market_regime,
    consecutive_loss_circuit_breaker,
    isotonic_calibrate,
)


class TestMarketRegimeGatekeeper:
    """ADX filter: skips choppy sideways symbols (ADX < 18)."""

    def test_adx_above_threshold_passes(self) -> None:
        """ADX above 18 should allow trading."""
        result = classify_market_regime(adx=25.0)
        assert result["allowed"] is True
        assert result["reason"] == "normal"

    def test_adx_at_threshold_passes(self) -> None:
        """ADX exactly at 18 should allow trading."""
        result = classify_market_regime(adx=18.0)
        assert result["allowed"] is True

    def test_adx_below_threshold_blocks(self) -> None:
        """ADX below 18 should block trading (choppy sideways market)."""
        result = classify_market_regime(adx=15.0)
        assert result["allowed"] is False
        assert result["reason"] == "choppy_market"

    def test_adx_zero_blocks(self) -> None:
        """ADX of 0 should block trading."""
        result = classify_market_regime(adx=0.0)
        assert result["allowed"] is False


class TestBenchmarkRelativeStrength:
    """Multi-timeframe & benchmark context: relative strength vs NIFTY/BTC."""

    def test_above_benchmark_passes(self) -> None:
        """Symbol outperforming benchmark should pass."""
        result = calculate_benchmark_relative_strength(symbol_return=0.05, benchmark_return=0.02)
        assert result["alpha"] > 0
        assert result["passes"] is True

    def test_below_benchmark_blocks(self) -> None:
        """Symbol underperforming benchmark should block."""
        result = calculate_benchmark_relative_strength(symbol_return=0.01, benchmark_return=0.05)
        assert result["alpha"] < 0
        assert result["passes"] is False

    def test_equal_benchmark_neutral(self) -> None:
        """Equal return to benchmark is neutral (passes)."""
        result = calculate_benchmark_relative_strength(symbol_return=0.03, benchmark_return=0.03)
        assert result["alpha"] == 0.0
        assert result["passes"] is True


class TestATRNormalizedTargets:
    """ATR-normalized targets: regressor predicts ATR multiples scaled by
    sqrt(Remaining Minutes / 375)."""

    def test_atr_normalized_target_calculation(self) -> None:
        """ATR-normalized target should scale by sqrt(remaining minutes / 375)."""
        result = calculate_atr_normalized_target(
            current_price=100.0,
            target_price=105.0,
            atr=2.0,
            remaining_minutes=375,
        )
        # change / atr = 5 / 2 = 2.5, scaled by sqrt(375/375) = 1.0
        assert abs(result - 2.5) < 0.001

    def test_atr_normalized_target_with_half_time(self) -> None:
        """With half time remaining, scaling factor is sqrt(0.5)."""
        result = calculate_atr_normalized_target(
            current_price=100.0,
            target_price=105.0,
            atr=2.0,
            remaining_minutes=187.5,
        )
        import math

        expected = (5.0 / 2.0) * math.sqrt(187.5 / 375.0)
        assert abs(result - expected) < 0.001

    def test_zero_atr_returns_zero(self) -> None:
        """Zero ATR should return zero target to avoid division by zero."""
        result = calculate_atr_normalized_target(
            current_price=100.0,
            target_price=105.0,
            atr=0.0,
            remaining_minutes=375,
        )
        assert result == 0.0


class TestIsotonicCalibration:
    """Isotonic Probability Calibration: wraps predictions to reflect true rates."""

    def test_isotonic_calibration_monotonic(self) -> None:
        """Calibration should be monotonic: higher input -> higher or equal output."""
        calibrator = isotonic_calibrate(
            raw_scores=[0.1, 0.3, 0.5, 0.7, 0.9],
            actual_outcomes=[0, 0, 1, 1, 1],
        )
        result_low = calibrator(0.2)
        result_high = calibrator(0.8)
        assert result_low <= result_high

    def test_isotonic_calibration_bounds(self) -> None:
        """Calibrated probabilities should be in [0, 1]."""
        calibrator = isotonic_calibrate(
            raw_scores=[0.1, 0.3, 0.5, 0.7, 0.9],
            actual_outcomes=[0, 0, 1, 1, 1],
        )
        for p in [0.0, 0.25, 0.5, 0.75, 1.0]:
            result = calibrator(p)
            assert 0.0 <= result <= 1.0


class TestConsecutiveLossCircuitBreaker:
    """Circuit breaker: raises confidence threshold after consecutive losses."""

    def test_no_losses_no_adjustment(self) -> None:
        """No losses means no adjustment to confidence threshold."""
        result = consecutive_loss_circuit_breaker(
            recent_outcomes=[1, 1, 1, 1, 1],
            current_threshold=0.5,
        )
        assert result == 0.5

    def test_consecutive_losses_raises_threshold(self) -> None:
        """Consecutive losses should raise the threshold."""
        result = consecutive_loss_circuit_breaker(
            recent_outcomes=[0, 0, 0, 0, 0],
            current_threshold=0.5,
        )
        assert result > 0.5

    def test_consecutive_losses_capped_at_1(self) -> None:
        """Threshold should not exceed 1.0 even with many losses."""
        result = consecutive_loss_circuit_breaker(
            recent_outcomes=[0] * 20,
            current_threshold=0.5,
        )
        assert result <= 1.0
        assert result > 0.5

    def test_single_loss_small_increase(self) -> None:
        """Single loss should slightly raise threshold."""
        result = consecutive_loss_circuit_breaker(
            recent_outcomes=[0, 1, 1, 1, 1],
            current_threshold=0.5,
        )
        assert result > 0.5
        assert result < 0.7


class TestPredictionEngineIntegration:
    """Integration tests for the prediction engine guardrails."""

    def test_all_guardrails_pass_for_good_signal(self) -> None:
        """A strong signal should pass all guardrails."""
        # ADX check
        regime = classify_market_regime(adx=25.0)
        assert regime["allowed"] is True

        # Benchmark check
        brs = calculate_benchmark_relative_strength(0.05, 0.02)
        assert brs["passes"] is True

        # ATR target
        atr_result = calculate_atr_normalized_target(100.0, 105.0, 2.0, 375)
        assert atr_result > 0

        # Circuit breaker
        cb = consecutive_loss_circuit_breaker([1, 1, 1, 1, 1], 0.5)
        assert cb == 0.5

    def test_all_guardrails_block_for_choppy_market(self) -> None:
        """A choppy market should block all signals."""
        regime = classify_market_regime(adx=10.0)
        assert regime["allowed"] is False
