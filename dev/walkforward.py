#!/usr/bin/env python3
"""Paired walk-forward: challenger vs standing entry (shipped main.py Bot).

Windows: 356 disjoint 288-step windows from steps.pkl, chronological.
Folds: 6 chronological folds; tuning folds 0-3, held-out folds 4-5.
Also reports the practice (dev) window score for both.
"""
import importlib.util, json, math, os, pickle, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Engine, PBTC
import challenger

DATA = os.path.expanduser("~/workspace/makefun/btc-ledger-entry/dev/data")
STANDING_MAIN = os.path.expanduser("~/workspace/makefun/btc-ledger-entry/main.py")
W = 288
SPLIT_T = 1767225600000


def load_standing_bot():
    spec = importlib.util.spec_from_file_location("standing_main", STANDING_MAIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Bot


StandingBot = load_standing_bot()


def standing_decide():
    bot = StandingBot()
    def decide(asset, candle, engine, E, k):
        a, t, o, h, l, c = candle
        return bot.on_line(a, t, o, h, l, c)
    return decide


def load_windows():
    with open(os.path.join(DATA, "steps.pkl"), "rb") as f:
        segs = pickle.load(f)
    wins = []
    for seg in segs:
        for i in range(0, len(seg) - W + 1, W):
            wins.append(seg[i:i + W])
    wins.sort(key=lambda w: w[0][0][1])
    return wins


def run_window(steps, decide):
    eng = Engine(steps)
    score, F, (num, den) = eng.run(decide)
    return dict(score=score / PBTC, F=F / PBTC, dd=1 - num / den, trades=eng.trades,
                score_pbtc=score, F_pbtc=F, t0=steps[0][0][1])


def folds_of(wins, nfold=6):
    n = len(wins)
    return [wins[i * n // nfold:(i + 1) * n // nfold] for i in range(nfold)]


def paired(wins, params):
    rows = []
    for w in wins:
        s = run_window(w, standing_decide())
        c = run_window(w, challenger.make_decide(params))
        rows.append((s, c))
    return rows


def summarise(rows, label):
    n = len(rows)
    ss = [s["score"] for s, _ in rows]
    cs = [c["score"] for _, c in rows]
    diffs = [c - s for s, c in zip(ss, cs)]
    wins = sum(1 for d in diffs if d > 0)
    ties = sum(1 for d in diffs if d == 0)
    out = dict(
        label=label, n=n,
        s_med=statistics.median(ss), s_mean=statistics.mean(ss),
        c_med=statistics.median(cs), c_mean=statistics.mean(cs),
        win_rate=wins / n, ties=ties, mean_diff=statistics.mean(diffs),
        med_diff=statistics.median(diffs),
        c_med_dd=statistics.median([c["dd"] for _, c in rows]),
        s_med_dd=statistics.median([s["dd"] for s, _ in rows]),
        c_med_tr=statistics.median([c["trades"] for _, c in rows]),
        c_p10=sorted(cs)[int(0.10 * n)], s_p10=sorted(ss)[int(0.10 * n)],
        c_worst=min(cs), s_worst=min(ss),
    )
    print(f"{label}: n={n} stand med={out['s_med']:.4f} mean={out['s_mean']:.4f} | "
          f"chal med={out['c_med']:.4f} mean={out['c_mean']:.4f} | paired win={out['win_rate']:.1%} "
          f"ties={ties} meanDiff={out['mean_diff']:+.4f} medDiff={out['med_diff']:+.4f} | "
          f"DD med s={out['s_med_dd']:.2%} c={out['c_med_dd']:.2%} | trades med c={out['c_med_tr']} | "
          f"p10 s={out['s_p10']:.4f} c={out['c_p10']:.4f} worst s={out['s_worst']:.4f} c={out['c_worst']:.4f}")
    return out


def dev_scores(params):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from devwindow import practice_steps
    steps = practice_steps()
    s = run_window(steps, standing_decide())
    c = run_window(steps, challenger.make_decide(params))
    print(f"DEV practice: standing score={s['score_pbtc']} F={s['F']:.6f} dd={s['dd']:.4%} trades={s['trades']}")
    print(f"DEV practice: challenger score={c['score_pbtc']} F={c['F']:.6f} dd={c['dd']:.4%} trades={c['trades']}")
    return s, c


if __name__ == "__main__":
    params = json.loads(sys.argv[1]) if len(sys.argv) > 1 else None
    wins = load_windows()
    print(f"windows: {len(wins)}")
    dev_scores(params)
    folds = folds_of(wins)
    all_rows = []
    for i, fw in enumerate(folds):
        rows = paired(fw, params)
        all_rows.extend(rows)
        summarise(rows, f"fold{i} ({'tune' if i < 4 else 'HELDOUT'})")
    summarise(all_rows[:sum(len(f) for f in folds[:4])], "TUNE folds0-3")
    summarise(all_rows[sum(len(f) for f in folds[:4]):], "HELDOUT folds4-5")
    summarise(all_rows, "ALL")
    tr = [r for r in all_rows if r[0]["t0"] < SPLIT_T]
    te = [r for r in all_rows if r[0]["t0"] >= SPLIT_T]
    summarise(tr, "2024-25")
    summarise(te, "2026")
