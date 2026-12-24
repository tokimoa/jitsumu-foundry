"""反復信頼性メトリクス — 「一回できた」ではなく「毎回できるか」を測る。

段階スコア（0〜2のルーブリック採点や連続値F1）を持つLLM評価タスクに、
τ-benchのpass^k（Yao et al., 2024, arXiv:2406.12045）を適応するための参照実装。

指標:
- pass^k     : 同一問題をn回実行してc回成功したとき、k回連続で全回成功する確率の
               不偏推定 E[C(c,k)/C(n,k)] を全問題で平均したもの
- worst-of-k : 問題ごとのk回中の最悪スコアの平均。実務では平均より最悪ケースが効く
- range      : 問題ごとのスコア範囲（max-min）の平均。ばらつきの素朴な指標

前提（重要）:
- 反復はサンプリングを有効にして行うこと。greedy（temperature 0）はローカル推論では
  決定的であり、反復しても同一出力になるため「ばらつき」を測れない。
  実運用相当のサンプリング設定＋反復ごとのシード変更を推奨する
- 「成功」の二値化はタスク所有者が定義する（このモジュールは述語を受け取るだけ）
"""

from __future__ import annotations

from collections import defaultdict
from math import comb
from typing import Callable, Iterable, Sequence


def pass_hat_k(c: int, n: int, k: int) -> float:
    """n回中c回成功した問題について、k回すべて成功する確率の不偏推定 C(c,k)/C(n,k)。"""
    if k < 1 or n < 1:
        raise ValueError("k, n は1以上であること")
    if k > n:
        raise ValueError(f"k={k} > n={n}: 実行回数より大きいkは推定できません")
    if not 0 <= c <= n:
        raise ValueError(f"c={c} は 0..n の範囲であること")
    if c < k:
        return 0.0
    return comb(c, k) / comb(n, k)


def pass_k_curve(
    success_counts: Iterable[tuple[int, int]], k_max: int | None = None
) -> dict[int, float]:
    """問題ごとの (成功回数c, 実行回数n) の列から、k=1..k_max の pass^k 曲線を返す。"""
    pairs = list(success_counts)
    if not pairs:
        raise ValueError("空の入力です")
    n_min = min(n for _, n in pairs)
    if k_max is None:
        k_max = n_min
    if k_max < 1:
        raise ValueError("k_max と各問題の実行回数は1以上にしてください")
    if k_max > n_min:
        raise ValueError(f"k_max={k_max} > 最小実行回数{n_min}")
    return {k: sum(pass_hat_k(c, n, k) for c, n in pairs) / len(pairs) for k in range(1, k_max + 1)}


def worst_of_k(scores_per_item: Sequence[Sequence[float]]) -> float:
    """問題ごとの反復スコア列から、各問題の最悪値の平均を返す。"""
    items = [s for s in scores_per_item if s]
    if not items:
        raise ValueError("空の入力です")
    return sum(min(s) for s in items) / len(items)


def score_range(scores_per_item: Sequence[Sequence[float]]) -> float:
    """問題ごとの反復スコア列から、各問題のレンジ（max-min）の平均を返す。"""
    items = [s for s in scores_per_item if s]
    if not items:
        raise ValueError("空の入力です")
    return sum(max(s) - min(s) for s in items) / len(items)


def aggregate(
    rows: Iterable[dict],
    success: Callable[[dict], bool],
    graded_metrics: Sequence[str] = (),
    id_key: str = "id",
) -> dict:
    """反復実行の採点行（1行=1問題×1反復）から信頼性サマリを作る。

    rows の各行は問題ID（id_key）を持つこと。反復回数は行数から自動推定し、
    問題間で回数が異なる場合は最小回数に切り詰めて揃える。

    返り値: {
      n_items, n_reps,
      pass_k:      {k: 値},
      worst_of_k:  {metric: 値},
      mean:        {metric: 値},
      range_mean:  {metric: 値},
      flaky_items: [id, ...],   # 成功と失敗が混在した問題
    }
    """
    by_item: dict = defaultdict(list)
    for row in rows:
        by_item[row[id_key]].append(row)
    if not by_item:
        raise ValueError("空の入力です")
    n_reps = min(len(v) for v in by_item.values())
    if n_reps < 2:
        raise ValueError("反復が2回未満です（--repeat 2以上の実行結果を渡してください）")

    def checked_success(row: dict) -> bool:
        value = success(row)
        if type(value) is not bool:
            raise TypeError(f"success は bool を返してください（受け取った型 {type(value).__name__}）")
        return value

    counts = {item: sum(checked_success(row) for row in reps[:n_reps]) for item, reps in by_item.items()}
    cn = [(count, n_reps) for count in counts.values()]
    result: dict = {
        "n_items": len(by_item),
        "n_reps": n_reps,
        "pass_k": pass_k_curve(cn),
        "worst_of_k": {},
        "mean": {},
        "range_mean": {},
        "flaky_items": sorted(item for item, count in counts.items() if 0 < count < n_reps),
    }
    for metric in graded_metrics:
        # Noneは「その問題では非該当」として除外する（例: NG語照合のF1は
        # そもそもNG語がゴールドに無い問題ではNoneになる）。非該当を含む問題を
        # そのまま渡すと worst_of_k で None 同士の比較になり落ちるため、ここで弾く。
        per_item = [
            [r[metric] for r in reps[:n_reps] if r.get(metric) is not None] for reps in by_item.values()
        ]
        per_item = [v for v in per_item if v]
        if not per_item:
            continue
        result["worst_of_k"][metric] = worst_of_k(per_item)
        result["mean"][metric] = sum(sum(v) / len(v) for v in per_item) / len(per_item)
        result["range_mean"][metric] = score_range(per_item)
    return result
