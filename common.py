import logging
from datetime import datetime


class InstrumentParam:
    def __init__(self, instrument_id, config):
        for key, value in config.items():
            setattr(self, key, value)


class Basket(InstrumentParam):
    def __init__(self, instrument_id, config, components):
        super().__init__(config)
        self.instrument_id = instrument_id
        self.components = components  # list of (InstrumentParam, weight)

    def get_components(self):
        return {component.instrument_id: weight for (component, weight) in self.components}

    def get_component_ids(self):
        return [component.instrument_id for component, _ in self.components]


def logger(filename):
    logging.basicConfig(
        level=logging.INFO,
        format='%(message)s',
        handlers=[
            logging.FileHandler(datetime.now().strftime(f"{filename}_%Y%m%d_%H%M%S.csv")),
            logging.StreamHandler()
        ]
    )
    return logging.getLogger(filename)


def microprice(volume_ask, volume_bid, bid_price, ask_price):
    return (volume_bid * ask_price + volume_ask * bid_price) / (volume_ask + volume_bid)


def microprice_from_book(book):
    if not book or not book.bids or not book.asks:
        return None
    best_bid, best_ask = book.bids[0], book.asks[0]
    return microprice(best_ask.volume, best_bid.volume, best_bid.price, best_ask.price)


def close_positions(exchange, instrument_ids):
    positions = exchange.get_positions()
    for instrument_id, position in positions.items():
        if position == 0 or instrument_id not in instrument_ids:
            continue
        book = exchange.get_last_price_book(instrument_id)
        if not book or (position > 0 and not book.asks) or (position < 0 and not book.bids):
            continue
        if position > 0:
            best_ask = book.asks[0]
            price = best_ask.price
            volume = min(position, best_ask.volume)
            side = 'ask'
        else:
            best_bid = book.bids[0]
            price = best_bid.price
            volume = min(-position, best_bid.volume)
            side = 'bid'
        if volume > 0:
            exchange.insert_order(instrument_id, price=price, volume=volume, side=side, order_type='limit')
