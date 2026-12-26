"""Bot paper-trading bar 1 jam: beli dip tajam, jual di target/stop/umur.

Deterministik penuh: tidak ada network, tidak ada acak, tidak ada jam.
Keputusan diambil dari close yang sudah tiba; order terisi di open bar
berikutnya oleh harness.
"""

import os
import sys

SYMBOLS = ("FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF")

MIN_NOTIONAL = 1_000_000          # micro quote units
MAX_SLIPPAGE_BPS = 300
MAX_IMPACT_BPS = 200
WEIGHT_CAP_PCT = 25               # bobot maksimum satu simbol, % equity
CASH_BUDGET_PCT = 98              # porsi cash awal bar yang boleh dibelanjakan
DIP_DESIRE_PCT = 24               # keinginan ukuran buy dip, % equity
PROBE_DESIRE_PERMILLE = 3         # keinginan ukuran probe, per mil equity
HISTORY_KEEP = 24                 # close disimpan sampai seq-24
MAX_BUYS_PER_BAR = 3
MAX_OPEN_POSITIONS = 5
COOLDOWN_BARS = 2


class Bot:
    """Strategi dip-buying dengan probe momentum mungil sesekali."""

    def __init__(self):
        # closes[symbol][seq] = close (satuan harga harness)
        self.closes = {symbol: {} for symbol in SYMBOLS}
        # meta[symbol] = dict(kind, entry_seq, entry_close, peak_close)
        self.meta = {}
        # last_sell_seq[symbol] = seq order jual terakhir diterbitkan
        self.last_sell_seq = {}
        self.orders_issued = 0

    # -- riwayat harga -------------------------------------------------

    def _remember_closes(self, seq, bars):
        """Simpan close bar ini, buang yang lebih tua dari seq-24.

        Mengembalikan himpunan simbol yang bar-nya fresh pada batch ini.
        """
        fresh = set()
        for bar in bars:
            symbol = bar.get("symbol")
            if symbol not in self.closes:
                continue
            self.closes[symbol][seq] = int(bar["c"])
            fresh.add(symbol)
        floor = seq - HISTORY_KEEP
        for history in self.closes.values():
            for old_seq in [s for s in history if s < floor]:
                del history[old_seq]
        return fresh

    def _close_at(self, symbol, seq):
        return self.closes[symbol].get(seq)

    def _return_ratio(self, symbol, seq, lookback):
        """close[seq] / close[seq-lookback], atau None bila data kurang."""
        now = self._close_at(symbol, seq)
        then = self._close_at(symbol, seq - lookback)
        if now is None or then is None or then <= 0:
            return None
        return now / then

    # -- ukuran buy ----------------------------------------------------

    def _buy_size(self, state, symbol, desire, cash_start, spent_this_bar):
        """Ukuran buy final dalam micro, atau None bila harus batal.

        Dibatasi keinginan, ruang bobot 25% equity, dan sisa budget
        98% cash awal bar; lalu dikecilkan bila impact melewati 200 bps.
        """
        held = state.positions.get(symbol)
        held_value = state.value(symbol, held.qty) if held is not None else 0
        weight_room = state.equity * WEIGHT_CAP_PCT // 100 - held_value
        budget_room = cash_start * CASH_BUDGET_PCT // 100 - spent_this_bar
        size = min(desire, weight_room, budget_room)
        if size < MIN_NOTIONAL:
            return None
        impact = state.impact_bps(symbol, size)
        if impact is None:
            return None
        if impact > MAX_IMPACT_BPS:
            size = size * MAX_IMPACT_BPS // impact
            if size < MIN_NOTIONAL:
                return None
        return int(size)

    # -- rekonsiliasi meta ---------------------------------------------

    def _reconcile(self, state, seq):
        """Selaraskan meta dengan posisi nyata di awal bar.

        Meta yatim (simbol tidak dipegang dan seq sudah lewat seq masuk,
        artinya buy-nya tidak terisi) dibuang. Posisi tanpa meta diadopsi
        sebagai dip yang masuk sekarang pada close kini.
        """
        for symbol in list(self.meta):
            if symbol not in state.positions and seq > self.meta[symbol]["entry_seq"]:
                del self.meta[symbol]
        for symbol in state.positions:
            if symbol not in self.meta:
                close_now = state.close(symbol)
                self.meta[symbol] = {
                    "kind": "dip",
                    "entry_seq": seq,
                    "entry_close": close_now,
                    "peak_close": close_now,
                }

    # -- exit -----------------------------------------------------------

    def _exit_orders(self, state, seq):
        """Order jual untuk posisi bermeta, urut alfabetis simbol."""
        orders = []
        for symbol in sorted(state.positions):
            meta = self.meta.get(symbol)
            if meta is None:
                continue
            age = seq - meta["entry_seq"]
            should_sell = False
            if meta["kind"] == "probe":
                should_sell = age >= 2
            else:
                close_now = state.close(symbol)
                if close_now is not None:
                    if meta["peak_close"] is None or close_now > meta["peak_close"]:
                        meta["peak_close"] = close_now
                    entry_close = meta["entry_close"]
                    if entry_close:
                        # gain >= +9% atau gain <= -4%, tanpa trailing stop
                        if close_now * 100 >= entry_close * 109:
                            should_sell = True
                        elif close_now * 100 <= entry_close * 96:
                            should_sell = True
                if age >= 71:
                    should_sell = True
            if not should_sell:
                continue
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": state.positions[symbol].qty,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
            self.last_sell_seq[symbol] = seq
            del self.meta[symbol]
            self.orders_issued += 1
        return orders

    # -- entry ----------------------------------------------------------

    def _eligible(self, state, seq, fresh):
        """Simbol yang boleh dibeli bar ini: bukan posisi/meta, fresh,
        dan tidak sedang cooldown sesudah jual."""
        result = []
        for symbol in SYMBOLS:
            if symbol in state.positions or symbol in self.meta:
                continue
            if symbol not in fresh:
                continue
            sold_at = self.last_sell_seq.get(symbol)
            if sold_at is not None and seq - sold_at <= COOLDOWN_BARS:
                continue
            result.append(symbol)
        return result

    def _place_buy(self, state, seq, symbol, desire, kind, cash_start, spent):
        """Terbitkan satu buy bila ukurannya lolos; kembalikan (order, size)
        atau (None, 0). Meta dicatat hanya bila order benar diterbitkan."""
        size = self._buy_size(state, symbol, desire, cash_start, spent)
        if size is None:
            return None, 0
        close_now = self._close_at(symbol, seq)
        self.meta[symbol] = {
            "kind": kind,
            "entry_seq": seq,
            "entry_close": close_now,
            "peak_close": close_now,
        }
        self.orders_issued += 1
        order = {
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": size,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }
        return order, size

    def _entry_orders(self, state, seq, fresh, cash_start):
        orders = []
        spent = 0
        buys = 0

        # Kandidat dip: turun >= 8% dalam 12 bar, bar terakhir tidak
        # jatuh lebih dari 0,3% (jatuhnya mulai berhenti).
        candidates = []
        for symbol in self._eligible(state, seq, fresh):
            ratio12 = self._return_ratio(symbol, seq, 12)
            ratio1 = self._return_ratio(symbol, seq, 1)
            if ratio12 is None or ratio1 is None:
                continue
            if ratio12 <= 0.92 and ratio1 >= 0.997:
                candidates.append((ratio12, symbol))
        candidates.sort(key=lambda item: (item[0], item[1]))

        desire = state.equity * DIP_DESIRE_PCT // 100
        for _, symbol in candidates:
            if buys >= MAX_BUYS_PER_BAR:
                break
            if len(state.positions) + buys >= MAX_OPEN_POSITIONS:
                break
            order, size = self._place_buy(
                state, seq, symbol, desire, "dip", cash_start, spent)
            if order is None:
                continue
            orders.append(order)
            spent += size
            buys += 1

        # Probe momentum mungil: sesekali, sangat kecil, hanya bila
        # belum ada probe terbuka dan total order masih sedikit.
        probe_open = any(m["kind"] == "probe" for m in self.meta.values())
        if (seq >= 40 and self.orders_issued < 16 and not probe_open
                and buys < MAX_BUYS_PER_BAR
                and len(state.positions) + buys < MAX_OPEN_POSITIONS):
            best = None
            for symbol in self._eligible(state, seq, fresh):
                ratio1 = self._return_ratio(symbol, seq, 1)
                if ratio1 is None:
                    continue
                # return 1 bar tertinggi; seri dimenangkan alfabetis pertama
                key = (-ratio1, symbol)
                if best is None or key < best[0]:
                    best = (key, symbol)
            if best is not None:
                probe_desire = state.equity * PROBE_DESIRE_PERMILLE // 1000
                order, size = self._place_buy(
                    state, seq, best[1], probe_desire, "probe",
                    cash_start, spent)
                if order is not None:
                    orders.append(order)
                    spent += size
                    buys += 1
        return orders

    # -- titik masuk -----------------------------------------------------

    def on_batch(self, state, batch):
        seq = state.seq
        fresh = self._remember_closes(seq, batch.get("bars", []))
        if state.warming_up:
            return []
        self._reconcile(state, seq)
        cash_start = state.cash
        orders = self._exit_orders(state, seq)
        if state.equity <= 0 or state.cash <= 0:
            return orders
        orders.extend(self._entry_orders(state, seq, fresh, cash_start))
        return orders


_bot = Bot()


def on_batch(state, batch):
    return _bot.on_batch(state, batch)


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "vendor"))
    import makefun_bars

    makefun_bars.run(on_batch)
