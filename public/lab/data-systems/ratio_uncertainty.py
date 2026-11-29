"""Estimate session-conversion uncertainty using per-user data."""
import numpy as np


def ratio_and_se(successes, sessions):
    ratio = successes.sum() / sessions.sum()
    residuals = successes - ratio * sessions
    standard_error = np.std(residuals, ddof=1) / (np.sqrt(len(sessions)) * sessions.mean())
    return ratio, standard_error


def sample_users(rng, successes, sessions, repeats):
    draw = rng.integers(0, len(sessions), size=(repeats, len(sessions)))
    return successes[draw].sum(axis=1) / sessions[draw].sum(axis=1)


def main():
    small_successes = np.array([1, 1])
    small_sessions = np.array([2, 8])
    assert small_successes.sum() / small_sessions.sum() == 0.2
    assert (small_successes / small_sessions).mean() == 0.3125

    rng = np.random.default_rng(29)
    n = 1200
    sessions_a = 1 + rng.poisson(8, size=n)
    sessions_b = 1 + rng.poisson(9, size=n)
    purchases_a = rng.binomial(sessions_a, rng.beta(1.5, 5, size=n))
    purchases_b = rng.binomial(sessions_b, np.minimum(1, rng.beta(1.5, 5, size=n) + 0.02))

    rate_a, se_a = ratio_and_se(purchases_a, sessions_a)
    rate_b, se_b = ratio_and_se(purchases_b, sessions_b)
    difference = rate_b - rate_a
    delta_se = np.hypot(se_a, se_b)
    naive_se = np.sqrt(
        rate_a * (1 - rate_a) / sessions_a.sum() + rate_b * (1 - rate_b) / sessions_b.sum()
    )
    delta_interval = difference + np.array([-1, 1]) * 1.96 * delta_se

    bootstrap = sample_users(rng, purchases_b, sessions_b, 2000) - sample_users(
        rng, purchases_a, sessions_a, 2000
    )
    bootstrap_interval = np.quantile(bootstrap, [0.025, 0.975])
    assert delta_se > naive_se
    assert np.allclose(delta_interval, bootstrap_interval, atol=0.004)

    print("Conversions and sessions:", purchases_a.sum(), sessions_a.sum(), purchases_b.sum(), sessions_b.sum())
    print(f"A {rate_a:.2%}, B {rate_b:.2%}, B - A {100 * difference:.2f} pp")
    print(f"SEs: delta {100 * delta_se:.2f} pp; independent sessions {100 * naive_se:.2f} pp")
    print(f"Delta CI {100 * delta_interval}; user bootstrap CI {100 * bootstrap_interval} (pp)")


if __name__ == "__main__":
    main()
