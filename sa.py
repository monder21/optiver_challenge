from time import sleep
import numpy as np
from optibook.synchronous_client import Exchange
from enum import Enum
from concurrent.futures import ThreadPoolExecutor, wait
from config import *
from mm import market_making

SA_ATTEMPTS = 2

exchange = Exchange()
# exchange.disconnect()
exchange.connect()
# print(exchange.get_instruments().items())

logger = logger('sa')

# TODO adapt for many baskets
spread_history = []
current_position = None
unfulfilled_orders = {}  # {instrument_id: (unfilled_volume, unfulfilled_price), ...}


class HedgeAction(Enum):
    ENTER_SHORT_BASKET = "enter short basket (sell basket, buy components)"
    ENTER_LONG_BASKET = "enter long basket (buy basket, sell components)"
    EXIT_SHORT_BASKET = "exit short basket (buy basket, sell components to flatten positions)"
    EXIT_LONG_BASKET = "exit long basket (sell basket, buy components to flatten positions)"


side_map = {
    "buy": ("bid", lambda book: book.asks[0]),
    "sell": ("ask", lambda book: book.bids[0])
}


def order(instrument_id, volume, direction, attempts=3, add_previous_unfilled=False):
    side, price_func = side_map[direction]
    book = exchange.get_last_price_book(instrument_id)
    price = price_func(book).price
    if add_previous_unfilled:  # bad idea because we trade old unfulfilled orders at new price -> disabled by default
        volume += unfulfilled_orders.get(instrument_id, (0, 0))[0]

    while volume > 0 and attempts > 0:
        attempts -= 1
        if (direction == "buy" and not book.asks) or (direction == "sell" and not book.bids):
            continue

        response = exchange.insert_order(instrument_id, price=price, volume=volume, side=side, order_type='limit')
        if not response.success:
            continue

        sleep(0.05)  # TODO find sweet spot
        exchange.delete_orders(instrument_id)
        new_trades = exchange.poll_new_trades(instrument_id)
        volume -= sum(t.volume for t in new_trades if t.order_id == response.order_id)  # -filled

    return instrument_id, volume, price  # unfilled


def hedge_position(basket_id, action):
    global unfulfilled_orders
    basket = BASKETS[basket_id]
    positions = exchange.get_positions()

    with ThreadPoolExecutor() as executor:
        transactions = []

        def threaded_order(_instrument_id, _volume, _direction):
            transactions.append(executor.submit(order, _instrument_id, _volume, _direction, SA_ATTEMPTS, False))

        match action:

            case HedgeAction.ENTER_SHORT_BASKET:
                positions = exchange.get_positions()
                volume = min(
                    [basket.position_limit + positions[basket_id]] +  # sell
                    [(comp.position_limit - positions[comp.instrument_id]) // weight for comp, weight in
                     basket.components]  # buy
                )
                if volume > 0:
                    threaded_order(basket_id, volume, "sell")
                    for comp, weight in basket.components:
                        threaded_order(comp.instrument_id, weight * volume, "buy")

            case HedgeAction.ENTER_LONG_BASKET:
                volume = min(
                    [basket.position_limit - positions[basket_id]] +  # buy
                    [(comp.position_limit + positions[comp.instrument_id]) // weight for comp, weight in
                     basket.components]  # sell
                )
                if volume > 0:
                    threaded_order(basket_id, volume, "buy")
                    for comp, weight in basket.components:
                        threaded_order(comp.instrument_id, volume * weight, "sell")

            case HedgeAction.EXIT_SHORT_BASKET:
                basket_position = positions.get(basket_id, 0)
                if basket_position != 0:
                    threaded_order(basket_id, abs(basket_position), "buy")
                for comp, weight in basket.components:
                    comp_pos = positions.get(comp.instrument_id, 0)
                    if comp_pos != 0:
                        threaded_order(comp.instrument_id, abs(comp_pos), "buy")

            case HedgeAction.EXIT_LONG_BASKET:
                basket_position = positions.get(basket_id, 0)
                if basket_position != 0:
                    threaded_order(basket_id, abs(basket_position), "sell")
                for comp, weight in basket.components:
                    comp_pos = positions.get(comp.instrument_id, 0)
                    if comp_pos != 0:
                        threaded_order(comp.instrument_id, abs(comp_pos), "sell")

        results = [t.result() for t in transactions]
        unfulfilled_orders = {instrument_id: (unfilled_volume, unfulfilled_price)
                              for instrument_id, unfilled_volume, unfulfilled_price in results}  # TODO log


def spread(basket, basket_microprice, component_microprices):
    return basket_microprice - sum((component_weight * component_microprices[component_id])  # basket_mp - basket_value
                                   for component_id, component_weight in basket.get_components().items())


def threaded_mm(instrument_ids, iterations=1):
    with ThreadPoolExecutor() as executor:
        transactions = [executor.submit(market_making, instr_id, iterations) for instr_id in instrument_ids]
        done, _ = wait(transactions)
    # unfilled orders deleted in next sa iteration


def stat_arb(basket_id, mm=True):
    global current_position, spread_history
    basket = BASKETS[basket_id]

    while True:
        basket_book = exchange.get_last_price_book(basket_id)
        basket_mp = microprice_from_book(basket_book)
        if basket_mp is None:
            continue

        comp_books = {inst_id: exchange.get_last_price_book(inst_id) for inst_id in basket.get_component_ids()}
        comp_mps = {comp_id: microprice_from_book(book) for comp_id, book in comp_books.items()}
        if any(mp is None for mp in comp_mps.values()):
            continue

        sp = spread(basket, basket_mp, comp_mps)
        spread_history.append(sp)
        if len(spread_history) > basket.history_window_size:
            spread_history.pop(0)
        else:
            continue

        std_dev = np.std(spread_history)
        if std_dev == 0:
            continue  # TODO correct?

        mean = np.mean(spread_history)
        z_score = (sp - mean) / std_dev

        entry_thresh = basket.entry_parameter * std_dev + basket.epsilon
        exit_thresh = basket.exit_parameter * std_dev

        if current_position is None:
            if z_score > entry_thresh:
                hedge_position(basket_id, HedgeAction.ENTER_SHORT_BASKET)
                current_position = "short_basket"
            elif z_score < -entry_thresh:
                hedge_position(basket_id, HedgeAction.ENTER_LONG_BASKET)
                current_position = "long_basket"
            elif mm:
                threaded_mm([basket_id] + basket.get_component_ids(), 1)

        elif current_position == "long_basket":
            if z_score > -exit_thresh:
                hedge_position(basket_id, HedgeAction.EXIT_LONG_BASKET)
                current_position = None
            elif mm:
                threaded_mm([basket_id] + basket.get_component_ids(), 1)

        elif current_position == "short_basket":
            if z_score < exit_thresh:
                hedge_position(basket_id, HedgeAction.EXIT_SHORT_BASKET)
                current_position = None
            elif mm:
                threaded_mm([basket_id] + basket.get_component_ids(), 1)

        logger.info(f"sa: {sp:.4f}, {std_dev:.4f}, {current_position}")


stat_arb('ETF1')  # TODO timer
close_positions(exchange, INSTRUMENTS.keys())
logger.info(f"pnl: {exchange.get_pnl():.2f}")
