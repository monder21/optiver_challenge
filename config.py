from common import *

# TODO setup at beginning
TICK_SIZE = 0.01


INSTRUMENTS = {
    "C1": InstrumentParam("C1", {
        "position_limit": 50,
        "inventory_risk_factor": 1,
        "history_window_size": 5,
        "base_spread": 0.1,
        "volatility_factor": 5,
        "imbalance_factor": 1,
        "max_tick_deviation": 3,
    }),
    "C2": InstrumentParam("C2", {
        "position_limit": 50,
        "inventory_risk_factor": 1,
        "history_window_size": 5,
        "base_spread": 0.1,
        "volatility_factor": 5,
        "imbalance_factor": 1,
        "max_tick_deviation": 3,
    })
}


BASKETS = {
    "ETF1": Basket("ETF1", {
        "position_limit": 50,
        "inventory_risk_factor": 1,
        "history_window_size": 5,
        "base_spread": 0.1,
        "volatility_factor": 5,
        "imbalance_factor": 1,
        "max_tick_deviation": 3,
        # sa parameters:
        "entry_parameter": 1.5,
        "exit_parameter": 0.3,
        "epsilon": 0.05
    }, components=[
        (INSTRUMENTS["C1"], 2),
        (INSTRUMENTS["C2"], 1)
    ])
}
