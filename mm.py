from optibook.synchronous_client import Exchange
import numpy as np
from config import *
from time import sleep

exchange = Exchange()
# exchange.disconnect()
exchange.connect()
# print(exchange.get_instruments().items())

logger = logger('mm')


def inventory_risk(inventory, inventory_factor, position_limit, tick_size):
    abs_inventory = min(abs(inventory), position_limit)
    scaling_factor = abs_inventory / position_limit
    return inventory_factor * scaling_factor * tick_size


def volatility(microprice_history, window):
    returns = np.diff(np.log(microprice_history[-window:]))
    return np.sqrt(np.sum(np.square(returns)))


def order_imbalance(ask_volume, bid_volume, tick_size):
    imbalance = (bid_volume - ask_volume) / (bid_volume + ask_volume)
    return np.tanh(imbalance) * tick_size


def inventory_aware_volume_limit(position, limit, market_bid_volume, market_ask_volume, max_volume):
    bid_capacity = max(0, limit - position)
    ask_capacity = max(0, limit + position)
    return min(bid_capacity, max_volume), min(ask_capacity, max_volume)


def market_making(instrument_id, iterations=-1):  # infinite by default
    instrument = INSTRUMENTS[instrument_id]
    mp_history = []

    while iterations != 0:
        book = exchange.get_last_price_book(instrument_id)
        mp = microprice_from_book(book)
        if mp is None:
            continue

        mp_history.append(mp)
        if len(mp_history) > instrument.history_window_size:
            mp_history.pop(0)
        else:
            continue

        best_bid, best_ask = book.bids[0], book.asks[0]
        vol = volatility(mp_history, instrument.history_window_size) * instrument.volatility_factor
        imb = order_imbalance(best_ask.volume, best_bid.volume, TICK_SIZE) * instrument.imbalance_factor

        ask_price = mp + instrument.base_spread / 2 + vol + imb
        bid_price = mp - instrument.base_spread / 2 - vol + imb

        if iterations < 0:  # delete orders only when mm is exclusively running, with no sa position
            exchange.delete_orders(instrument_id)  # delete stale orders of previous iteration at last possible moment
        position = exchange.get_positions().get(instrument_id, 0)
        risk = inventory_risk(position, instrument.inventory_risk_factor, instrument.position_limit, TICK_SIZE)

        if position > 0:
            ask_price -= risk
            bid_price -= risk
        elif position < 0:
            ask_price += risk
            bid_price += risk

        max_dev = instrument.max_tick_deviation * TICK_SIZE
        ask_price = max(min(ask_price, mp + max_dev), mp - TICK_SIZE)  # in [mp-tick, mp+max_dev]
        bid_price = max(min(bid_price, mp + TICK_SIZE), mp - max_dev)  # in [mp-max_dev, mp+tick]

        min_spread = instrument.base_spread
        if bid_price >= ask_price - min_spread:
            bid_price = mp - min_spread / 2
            ask_price = mp + min_spread / 2

        bid_price = round(bid_price / TICK_SIZE) * TICK_SIZE
        ask_price = round(ask_price / TICK_SIZE) * TICK_SIZE

        bid_vol, ask_vol = inventory_aware_volume_limit(position, instrument.position_limit, best_bid.volume,
                                                        best_ask.volume, instrument.max_post_volume)

        exchange.delete_orders(instrument_id)
        if bid_vol > 0:
            exchange.insert_order(instrument_id, price=bid_price, volume=bid_vol, side='bid',
                                  order_type='limit')  # TODO limit orders or else?
        if ask_vol > 0:
            exchange.insert_order(instrument_id, price=ask_price, volume=ask_vol, side='ask', order_type='limit')
        sleep(0.05)  # TODO find sweet spot
        logger.info(f"mm: {instrument_id}, {mp:.2f}, {vol:.4f}, {imb:.4f}, {position}, {bid_price}, {bid_vol}, {ask_price}, {ask_vol}")
        iterations -= 1


market_making("C1")
close_positions(exchange, INSTRUMENTS.keys())
logger.info(f"pnl: {exchange.get_pnl():.2f}")
