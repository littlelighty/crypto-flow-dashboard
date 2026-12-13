"""US credit proxies. Windows are calendar days, thresholds are fractions."""
from decimal import Decimal as D

BASKET = ("ARCC", "OWL", "ARES", "APO")
GROUPS = {"shadow": ("BIZD", *BASKET), "benchmark": ("SPY", "XLF"), "credit": ("HYG", "IEI")}
TICKERS = tuple(t for group in GROUPS.values() for t in group)
PAIRS = {"BIZD_XLF": ("BIZD", "XLF"), "HYG_IEI": ("HYG", "IEI")}
CORE = ("BIZD", "XLF", "SPY", "HYG", "IEI")
WINDOWS = (30, 90, 130)
DEFAULT_WINDOW = 90
MIN_BARS = 200
MIN_COVERAGE = D("0.90")
MISSING_BAR_WARN_RATIO = D("0.02")
JUMP_THRESHOLD = D("0.40")
UNIFORM_FACTOR_TOL = D("0.0005")
DIV_FACTOR_TOL = D("0.0001")
SPLIT_TOL = D("0.08")
PACING_SECONDS = 1.5
TIME_BUDGET_SECONDS = 120
CONSECUTIVE_TRANSPORT_FAILURES = 2

RULES_VERSION = 1
HYSTERESIS_RATIO = D("0.8")
MIN_SIGNALS = 3
# label, watch, stress
STRESS_RULES = {
    "bizd_xlf_30d": ("BIZD/XLF · 30D", D("-0.05"), D("-0.10")),
    "hyg_iei_30d": ("HYG/IEI · 30D", D("-0.015"), D("-0.03")),
    "basket_excess_30d": ("私募信貸籃子對 SPY · 30D", D("-0.08"), D("-0.15")),
    "bizd_drawdown_130d": ("BIZD 距 130D 高點", D("-0.08"), D("-0.15")),
}
