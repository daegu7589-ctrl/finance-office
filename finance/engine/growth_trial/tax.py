"""세금(E9, 규칙 7-5절). 취득가는 원화 이동평균, 차익은 결제일 환율, 이득의 해도 결제일의 해다."""
from __future__ import annotations

from finance.engine.growth_trial.rules import SETTINGS


class Basis:
    """상품 하나의 원화 취득가."""

    def __init__(self, rate_div=SETTINGS["data"]["tax"]["dividend"]):
        self.won, self.rate = 0.0, rate_div

    def buy(self, usd, c, fx):
        self.won += usd * (1 + c) * fx   # 환전 비용은 넣지 않는다(불리한 쪽)

    def sell(self, usd, held, c, fx) -> float:
        part = min(1.0, usd / held)
        gain = usd * (1 - c) * fx - part * self.won
        self.won *= 1 - part
        return gain

    def dividend(self, usd, fx) -> float:
        """배당세(달러). 세금 뒤 배당은 다시 산 것으로 보아 취득가에 더한다."""
        self.won += (1 - self.rate) * usd * fx
        return self.rate * usd


class Book:
    """한 번 돌리는 동안의 세금 장부. panel은 panel.load의 결과."""

    def __init__(self, panel: dict, s=SETTINGS):
        self.p, self.t = panel, s["data"]["tax"]
        if self.t["deduction_krw"] or self.t["carry_loss"]:
            raise ValueError("공제와 손실 넘기기는 만들지 않았다")

    def begin(self, src, start, krw=()):
        """krw: 상품마다 원화 상품(한국 국채)인지. 양도세가 아니라 이득의 15.4%를 팔 때와 해마다 끝에 뗀다."""
        self.krw = list(krw) or [False] * len(src)
        self.krw_tax = 0.0
        self.src, self.b, self.gains, self.paid = src, [Basis(self.t["dividend"]) for _ in src], {}, set()
        self.prev, self.dividend_tax, self.bills = [0.0] * len(src), 0.0, {}

    def withheld(self, hold) -> list[float]:
        """판 금액에서 떼는 몫. 원화 상품만 있다. 평균 취득가라 얼마를 팔든 몫이 같고, 손실이면 0이다."""
        return [self.t["krw_bond"]["rate"] * max(0.0, 1 - b.won / h) if k and h > 0 else 0.0
                for k, b, h in zip(self.krw, self.b, hold)]

    def trades(self, t, hold, done, c):
        p = self.p
        now, fx, year = p["usdkrw_first_day"][t], p["usdkrw_settle_first_day"][t], p["settle_date_first_day"][t][:4]
        for b, h, o, k, cut in zip(self.b, hold, done, self.krw, self.withheld(hold)):
            if k:   # 매매 비용은 취득가에도 이득에도 넣지 않는다(불리한 쪽)
                self.krw_tax += cut * max(0.0, -o)
                b.won = b.won + o if o > 0 else b.won * max(0.0, 1 + o / h) if h > 0 else 0.0
            elif o > 0:
                b.buy(o / now, c, fx)
            elif o < 0:
                self.gains[year] = self.gains.get(year, 0.0) + b.sell(-o / now, h / now, c, fx)

    def dividends(self, t, hold, cash):
        p, fx, out = self.p, self.p["usdkrw_last_day"][t], []
        year_end = t + 1 < len(p["week_last_day"]) and p["week_last_day"][t + 1][:4] != p["week_last_day"][t][:4]
        for i, (s, b, h) in enumerate(zip(self.src, self.b, hold)):
            if self.krw[i]:   # 해마다 마지막 주말에 그때까지의 이득을 모두 분배받아 다시 산 것으로 친다
                cut = self.withheld(hold)[i] * h if year_end and self.t["krw_bond"]["every_year_end"] else 0.0
                self.krw_tax += cut
                b.won = h - cut if cut else b.won
                out.append(h - cut)
                continue
            usd, first = h / fx, p[f"{s}_div_first_day"][t]
            due = self.prev[i] / p[f"{s}_raw_close"][t - 1] * first
            due += usd / p[f"{s}_raw_close"][t] * (p[f"{s}_div"][t] - first)
            if due:
                cut = b.dividend(due, fx)
                self.dividend_tax += cut * fx
                if cut > usd:   # 배당락 날 시가에 다 판 경우: 모자란 배당세는 원화 현금에서 낸다
                    cash, cut = cash - (cut - usd) * fx, usd
                usd -= cut
            if usd <= 0:
                b.won = 0.0
            self.prev[i] = usd
            out.append(usd * fx)
        return out, cash

    def bill(self, t) -> float:
        """5월 첫 주말: 지난해까지의 이득 가운데 아직 안 낸 세금."""
        year = self.p["week_last_day"][t][:4]
        return self._owe(lambda y: y < year) if int(self.p["week_last_day"][t][5:7]) == self.t["pay_month"] else 0.0

    def _owe(self, pick) -> float:
        total = 0.0
        for y in sorted(self.gains):
            if y not in self.paid and pick(y):
                self.paid.add(y)
                self.bills[y] = self.t["capital_gain"] * max(0.0, self.gains[y])
                total += self.bills[y]
        return total

    def finish(self, hold, sell_all) -> float:
        """끝날: 모두 판 것으로 치고(매도 비용 없음) 남은 세금을 한꺼번에 낸다."""
        p, y, last = self.p, self.p["week_last_day"][-1][:4], 0.0
        if sell_all:
            for b, h, k, cut in zip(self.b, hold, self.krw, self.withheld(hold)):
                if k:
                    self.krw_tax, last = self.krw_tax + cut * h, last + cut * h
                    continue
                self.gains[y] = self.gains.get(y, 0.0) + h / p["usdkrw_last_day"][-1] * p["usdkrw_settle_last_day"][-1] - b.won
        return last + self._owe(lambda _: True)
